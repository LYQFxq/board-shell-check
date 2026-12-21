"""Replacement-board workbench. Worker payloads never carry Tk controls."""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Thread
import os
import time
from tkinter import filedialog, ttk

from . import ui_retro_form as form, ui_retro_plan as plot
from .core import ValidationError
from .eda import project_matches_snapshot, read_project
from .retro_board import SHAPES, pose, sample
from .retro_input import native, read_board, from_snapshot
from .retro_report import state, edits, cooling, guidance
from .retro_export import publish, replay, REPORT
from .retrofit import METHODS, DECISIONS, study
from .ui_theme import RED, GREEN, MUTED, AMBER, INK


def open_retro(app):
    if getattr(app,"retro_page",None):
        return app.retro_page
    if (app.busy or app.shell_page or app.print_page or app.service_page or app.layout_page
            or app.curve_page or app.bench_page or (app.joint_window and app.joint_window.active)
            or app.settings_dialog or app.stl_dialog):
        return None
    page=app.retro_page=RetroPage(app)
    page.enter()
    return page


def _number(v):
    try:
        return float(v)
    except (ValueError,TypeError):
        raise ValidationError("请填入有效数字，空白可选项请整组留空。") from None


def _fingerprint(path):
    if Path(path).stat().st_size>48*1024**2:
        raise ValidationError("输入模型或表格超过 48 MiB，请精简文件。")
    return sha256(Path(path).read_bytes()).hexdigest()


def _unchanged(guard):
    if guard.get("project") and not project_matches_snapshot(*guard["project"]):
        raise ValidationError("原生工程已经变化，请重读工程。")
    for path,digest in guard.get("files",{}).items():
        if _fingerprint(path)!=digest:
            raise ValidationError("板模型或输入表已变化，请重新计算。")


def _compute(q,progress):
    v=q["values"]
    kind,source=q["source"]
    guard=dict(files={})
    if kind=="demo":
        b=sample(source)
    elif kind=="snapshot":
        b=from_snapshot(source)
    elif kind in ("board","model"):
        guard["files"][source]=_fingerprint(source)
        b=(read_board(source,z=v["base"],mount_diameter=v["mount"] or None) if kind=="model"
           else read_board(source,v["variant"]))
    else:
        profile=q["profile"]
        if profile:
            guard["files"][profile]=_fingerprint(profile)
        pcb=q["pcb"]
        if not pcb:
            if not q["cli"]:
                raise ValidationError("请先在主界面“路径与容差”指定嘉立创 EDA 专业版程序。")
            pcb=read_project(q["cli"],source,q["id"],q["work"],progress,read_single=True)
        guard["project"]=(source,pcb)
        _unchanged(guard)
        b=native(pcb,profile,v["base"],v["thick"],q["selected"])
    mode=next(k for k,t in METHODS.items() if t==v["mode"])
    shift=[_number(v[k]) for k in ("x","y","z")]
    angle=int(v["angle"])
    if mode!="fixed" and (angle or any(shift[:2])):
        raise ValidationError("要手动平移 XY 或旋转，请将板位切换为“按当前坐标”。")
    if v["part"] and not v["part"].isdecimal():
        raise ValidationError("壳件序号请填正整数，单壳文件可留空。")
    module=[v[k] for k in ("length","width","height")]
    if any(module) and not all(module):
        raise ValidationError("找位需填齐附加模块的长、宽和高。")
    out=study(q["cover"],pose(b,angle,*shift),part=int(v["part"]) if v["part"] else None,
              mode=mode,gap=v["gap"],wall=v["wall"],drop=v["drop"] or 0,allow=v["allow"],module=module if any(module) else None,
              power=v["power"] or None,rise=v["rise"],flow=v["flow"] or None,hot=v["hot"] or None,
              progress=progress)
    _unchanged(guard)
    return out,guard


def _job(action,q,events,cancel):
    def progress(message):
        if cancel.is_set():
            raise ValidationError("已取消旧条件的计算。")
        events.put(("progress",message))
    try:
        if action=="save":
            _unchanged(q["guard"])
            value=publish(q["result"],q["cover"],q["dest"])
        else:
            if action=="review":
                out,guard=replay(q["cover"],q["record"],progress),{}
            else:
                out,guard=_compute(q,progress)
            from .tray import _decoded
            value=out,guard,list(plot.paths(out.report["silhouette"])),{n:_decoded(v) for n,v in out.files.items()}
        events.put(("done",value))
    except Exception as exc:
        events.put(("error",str(exc)))


class RetroPage:
    def __init__(self,app):
        self.app,self.root,self.p=app,app.root,app._px
        self.page=ttk.Frame(self.root,style="Ground.TFrame")
        self.source,self.cover,self.profile=("demo","rect"),self.demo_cover(),None
        self.busy=self.setting=False
        self.events=Queue()
        self.details=[]
        self.paint_id=self.poll_id=self.result=self.last=None
        self.pcb=self.ident=self.selected=None
        self.controls=[]
        self.guard={}
        self.token=0
        self.action=""
        self.lines=[]
        self.view=self.drag=None
        self.meshes={}
        self.zoom=1.
        self.views=[None]
        form.build(self)
        from .ui_trial_preview import TrialPreview
        self.preview=TrialPreview(self.canvas)

    def demo_cover(self):
        return self.app.project_root/"samples"/"curved"/"dome.stl"

    def button(self,parent,text,fn,style="Tint"):
        widget=ttk.Button(parent,text=text,style=style+".TButton",command=fn,cursor="hand2")
        self.controls.append(widget)
        return widget

    def enter(self):
        self.title,self.focus=self.root.title(),self.root.focus_get()
        self.layout=[(w,w.pack_info()) for w in self.root.pack_slaves()]
        for w,_ in self.layout:
            w.pack_forget()
        self.root.title("旧壳换板　·　"+self.title)
        self.page.pack(fill="both",expand=True)
        if self.app.project_path:
            self.use_current()
        else:
            self.example("rect")
        self.run_btn.focus_set()

    def close(self,*,exit_app=False):
        if self.busy:
            # A title-bar close supersedes Back. Never interrupt a file write.
            self.pending_exit |= exit_app
            if self.action!="save":
                self.cancel.set()
                self.pending_close=True
                self.notice("已取消，正在收尾…",AMBER)
            else:
                self.notice("正在写入试件，完成后退出软件。" if self.pending_exit else
                            "正在写入试件，完成后可返回。",AMBER)
            return False
        for timer in (self.paint_id,self.poll_id):
            if timer:
                self.root.after_cancel(timer)
        self.app.retro_page=None
        self.app.destroy_page(self.page)
        for w,options in self.layout:
            w.pack(**options)
        self.root.title(self.title)
        if self.focus and self.focus.winfo_exists():
            self.focus.focus_set()
        else:
            self.root.focus_set()
        return True

    def shortcut(self,event):
        if event.keysym in ("Escape","F2"):
            self.close()
        elif event.keysym=="s":
            self.save_btn.invoke()
        elif event.keysym=="Return":
            self.run_btn.invoke()
        return "break"

    def notice(self,text,color=MUTED):
        self.status.configure(text=str(text).replace("\n"," ")[:270],foreground=color)

    def _label(self):
        kind,source=self.source
        name={"demo":lambda:"试验板 · "+SHAPES[source],"snapshot":lambda:"复核快照 · "+source["label"]}
        self.names["board"].set(name[kind]() if kind in name else Path(source).name)
        self.names["profile"].set(self.profile.name if self.profile else (
            "可配同版 OBJ，或先导出尺寸空表" if kind=="project" else
            "板厚随模型读取，孔径在坐标页填写" if kind=="model" else "尺寸随当前板读取"))
        self.names["shell"].set("示例监控壳 · dome.stl" if self.cover==self.demo_cover() else self.cover.name)
        self.choose_case.set(SHAPES[source] if kind=="demo" else "自选板")

    def _text(self,widget,lines):
        widget.configure(state="normal")
        widget.delete("1.0","end")
        widget.insert("1.0","\n".join(lines))
        widget.configure(state="disabled")

    def invalidate(self,*unused):
        if self.setting:
            return
        self.token+=1
        if self.busy and self.action!="save":
            self.cancel.set()
        self.last=self.result=None
        self.view=None
        self.meshes={}
        self.preview.clear()
        self.view_box.configure(state="disabled",values=["原壳俯视"])
        self.view_box.current(0)
        self.lines=[]
        self.guard={}
        self.open_btn.state(["disabled"])
        self.save_btn.state(["disabled"])
        self.canvas.delete("all")
        self.table.delete(*self.table.get_children())
        for w in self.details:
            self._text(w,[])
        self.head.configure(text="等待重新计算",foreground=INK)
        self.notice("输入已更新，按 Ctrl + Enter 重新计算。")

    def set_source(self,kind,value):
        self.source=(kind,value)
        self.profile=self.pcb=self.ident=self.selected=None
        self.setting=True
        for k,val in form.DEFAULTS.items():
            self.vars[k].set(METHODS["register"] if kind in ("project","model") and k=="mode" else val)
        self.setting=False
        self._label()
        self.invalidate()

    def example(self,key):
        if self.busy:
            return
        self.set_source("demo",key)
        self.compute()

    def use_current(self):
        if not self.app.project_path:
            self.notice("请在主界面读入 PCB，或点击“打开工程”。",AMBER)
            return
        self.set_source("project",Path(self.app.project_path))
        self.ident=self.app._selected_pcb_id()
        if self.app.pcb and self.app.pcb.get("pcb_id")==self.ident:
            self.pcb=self.app.pcb
            if self.app.hole_selected_vars:
                self.selected=[k for k,v in self.app.hole_selected_vars.items() if v.get()]
        self.compute()

    def _choose(self,title,pattern):
        name=filedialog.askopenfilename(parent=self.root,title=title,filetypes=[(title,pattern)])
        return Path(name) if name else None

    def choose_project(self):
        path=self._choose("嘉立创专业版工程","*.eprj3")
        if path:
            self.set_source("project",path)
            self.compute()

    def choose_board(self):
        path=self._choose("板位快照、共壳复核或包络清单","*.json")
        if path:
            self.set_source("board",path)
            self.compute()

    def choose_model(self):
        path=self._choose("嘉立创装配 OBJ、ZIP 或毫米裸板 STL",("*.obj","*.zip","*.stl"))
        if path:
            self.set_source("model",path)
            self.compute()

    def choose_profile(self):
        if self.source[0]!="project":
            self.notice("尺寸表用于嘉立创工程，请先打开工程或使用当前 PCB。",AMBER)
            return
        path=self._choose("同版 OBJ 或元件尺寸表",("*.json","*.csv","*.obj","*.zip"))
        if path:
            self.profile=path
            self.invalidate()
            self._label()
            self.compute()

    def clear_profile(self):
        if self.profile:
            self.profile=None
            self.invalidate()
            self._label()

    def choose_cover(self):
        path=self._choose("选择原壳，单位为毫米","*.stl")
        if path:
            self.reset_cover(path)

    def reset_cover(self,path=None):
        self.cover=path or self.demo_cover()
        self.vars["part"].set("")
        self._label()
        self.compute()

    def _sync(self):
        for button in self.controls:
            button.state(["disabled"] if self.busy else ["!disabled"])
        self.choose_case.configure(state="disabled" if self.busy else "readonly")
        for widget in [*self.entries.values(),self.allow]:
            widget.state(["disabled"] if self.busy and self.action=="save" else ["!disabled"])
        kind=self.source[0]
        if kind!="project":
            self.bind_model.state(["disabled"])
        if not self.profile:
            self.forget_model.state(["disabled"])
        for k,allowed in (("base",("project","model")),("thick",("project",)),("variant",("board",)),("mount",("model",))):
            if kind not in allowed:
                self.entries[k].state(["disabled"])
        if not self.result:
            self.save_btn.state(["disabled"])
        if not self.last:
            self.open_btn.state(["disabled"])

    def compute(self):
        if self.busy:
            return
        self.invalidate()
        values={k:(v.get() if k=="allow" else v.get().strip()) for k,v in self.vars.items()}
        self.start("compute",values=values,source=self.source,profile=self.profile,pcb=self.pcb,
                   cli=self.app.exe_var.get(),id=self.ident,selected=self.selected,
                   work=self.app.runtime_dir/"eda")

    def recheck(self,record=None):
        if self.busy:
            return
        path=record or self._choose("换板复核记录 · retrofit.json","retrofit.json")
        if path:
            self.invalidate()
            self.start("review",record=Path(path))

    def save(self,place=None):
        if self.busy or not self.result:
            return
        if not place:
            folder=filedialog.askdirectory(parent=self.root,title="选择保存位置，将在下面创建新的换板方案文件夹")
            if not folder:
                return
            place=Path(folder)/time.strftime("换板方案_%Y%m%d_%H%M%S")
        self.start("save",result=self.result,dest=place,guard=self.guard)

    def open_report(self):
        if self.last and self.last.is_file():
            try:
                os.startfile(self.last)
            except OSError as exc:
                self.notice(exc,RED)
        else:
            self.notice("找不到原报告，请重新导出。",AMBER)

    def start(self,action,**args):
        self.cancel=Event()
        self.pending_close=self.pending_exit=False
        self.job_token=self.token
        self.action=action
        self.busy=True
        self.args=dict(args,cover=self.cover)
        self._sync()
        if action!="save":
            self.head.configure(text="正在复查" if action=="review" else "正在试装",foreground=INK)
        self.notice("正在写入并校对试件…" if action=="save" else "正在读取输入…")
        try:
            from .retro_worker import isolated
            arguments=(action,self.args,self.events,self.cancel)
            target=_job if action=="save" else isolated
            if action!="save":
                arguments=(_job,*arguments)
            Thread(target=target,args=arguments,daemon=True,name="retrofit").start()
        except RuntimeError as exc:
            self.events.put(("error",str(exc)))
        self.poll_id=self.root.after(40,self.poll)

    def poll(self):
        self.poll_id=None
        while True:
            try:
                tag,value=self.events.get_nowait()
            except Empty:
                self.poll_id=self.root.after(45,self.poll)
                return
            if tag=="progress":
                if self.job_token==self.token and not self.pending_close:
                    self.notice(value)
                continue
            self.busy=False
            if self.pending_exit:
                self.pending_exit=False
                if self.action!="save" or tag=="done":
                    self.args={}
                    self.app.close()
                    return
                # A failed export needs a visible error and a retryable page.
            if self.pending_close:
                self.close()
                return
            if self.job_token!=self.token:
                self.args={}
                self._sync()
                return
            if tag=="error":
                if self.action!="save":
                    self.head.configure(text="需要检查输入",foreground=RED)
                self.notice(value,RED)
            elif self.action=="save":
                self.last=value
                self.notice("已保存并核对文件。"+str(value.parent),GREEN)
            else:
                result,guard,lines,meshes=value
                if self.action=="review":
                    self.load_values(result.report)
                    self.last=self.args["record"].parent/REPORT
                if "project" in guard:
                    self.pcb=guard["project"][1]
                self.result,self.guard,self.lines=result,guard,lines
                self.meshes=meshes
                self.populate()
            self._sync()
            self.args={}
            return

    def load_values(self,r):
        self.set_source("snapshot",r["input"])
        self.setting=True
        opt=r["options"]
        for key in ("gap","wall","hot","power","rise","flow","part","allow"):
            self.vars[key].set(opt[key] if opt[key] is not None else "")
        self.vars["drop"].set(opt.get("drop",0))
        self.vars["mode"].set(METHODS[r["method"]])
        for key,val in zip(("length","width","height"),opt["module"] or ()):
            self.vars[key].set(val)
        self.setting=False

    def populate(self):
        from .retro_report import NAMES
        self.views=[None,*self.meshes]
        self.view_box.configure(state="readonly",values=["原壳俯视",*["3D · "+NAMES[k] for k in self.meshes]])
        self.show_view(None)
        r=self.result.report
        d=r["decision"]
        warning=d not in ("retain","relieve")
        color=RED if d in ("blocked","conflict") else AMBER if warning else GREEN
        self.head.configure(text=DECISIONS[d],foreground=color)
        first=None
        for i,(old,new) in enumerate(zip(r["before"]["rows"],r["after"]["rows"])):
            pt=old["witness_mm"]
            pos="，".join(f"{n:.2f}" for n in pt) if pt else "—"
            flag=old["state"]!="clear"
            if flag and (first is None or old["state"]=="hit"):
                first=str(i)
            self.table.insert("","end",iid=str(i),values=(old["ref"],state(old),state(new),pos),
                              tags=("bad",) if new["state"]!="clear" else ())
        if first is not None:
            self.table.selection_set(first)
            self.table.see(first)
        notes=list(guidance(r))
        self._text(self.details[0],[*notes,*edits(r),*r["board"]["notes"],
            "原壳与试算均只检查所选件。装配前核实接触面、螺钉、插拔路径、强度和防护。"])
        self._text(self.details[1],[*cooling(r),
            "虚线标示板顶候选位置。散热片与风量分别试算，需实测温升和实际风量。"])
        self.tabs.select(1 if warning else 0)
        m=r["mounts"]
        count=len(r["before"]["rows"])-r["before"]["counts"].get("clear",0)
        summary=(f'原壳 {count} 项需处理   /   调整 {len(r["changes"])} 处   /   '
                 f'孔位对中 {m["matched"]}/{m["holes"]}   /   静态试算，待试装')
        if r["board"]["missing"]:
            summary="缺少尺寸或封装不符，未检查 "+"、".join(r["board"]["missing"])+"。导出后可补尺寸表。"
        elif d=="adapter":
            summary="已生成转接试件，请核对螺钉和支承。" if "adapter.stl" in self.result.files else r["adapter"].get("reason",summary)
        elif d=="blocked":
            summary=next((line for line in notes if "参考位置" in line),summary)
        if r["options"].get("drop"):
            summary=f'下移 {r["trials"][r["chosen"]-1]["drop_mm"]:g} mm   /   '+summary
        if r["air"]["status"]=="short":
            summary+="   /   风量不足"
            if color==GREEN:
                color=AMBER
                self.head.configure(text="风量不足 · 结构可试装",foreground=AMBER)
        if self.action=="review":
            summary="复查一致。"+summary
        self.notice(summary,color)
        self.repaint()

    def select_map(self,event):
        if self.view:
            self.drag=(event.x,event.y,self.yaw,self.pitch)
            return
        tags=self.canvas.gettags("current")
        for key in tags:
            if key.startswith("row") and self.table.exists(key[3:]):
                self.table.selection_set(key[3:])
                self.table.see(key[3:])
                self.tabs.select(0)
                break

    def repaint(self,event=None):
        if self.paint_id is None:
            self.paint_id=self.root.after(24,self.render)

    def show_view(self,name):
        self.preview.clear()
        self.canvas.delete("all")
        self.drag=None
        self.yaw,self.pitch,self.zoom=24,(-42 if name=="cover.stl" else 42),1.
        self.view=name
        self.view_box.current(self.views.index(name))
        self.view_hint.configure(text="拖动旋转，滚轮缩放，双击复位" if name else
                                 "红色为原问题，点表中位号定位，滚轮缩放")
        self.repaint()

    def drag_move(self,event):
        if self.drag and self.view:
            from .orbit import orbit_angles
            x,y,a,b=self.drag
            self.yaw,self.pitch=orbit_angles(a,b,event.x-x,event.y-y)
            self.repaint()

    def wheel(self,event):
        from .orbit import zoom_step
        self.zoom=zoom_step(self.zoom,event.delta)
        self.repaint()
        return "break"

    def render(self):
        self.paint_id=None
        if not self.view:
            plot.draw(self)
            return
        if self.view not in self.meshes:
            return
        w,h=self.canvas.winfo_width(),self.canvas.winfo_height()
        if w<60 or h<60:
            return
        self.preview.show(self.meshes[self.view],(min(1620,w),min(1080,h)),(w//2,h//2),
                          self.p(8),self.yaw,self.pitch,self.zoom)
