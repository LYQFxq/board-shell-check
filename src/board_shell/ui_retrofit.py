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


def open_retro(app,example=None):
    if getattr(app,"retro_page",None):
        return app.retro_page
    if (app.busy or app.shell_page or app.print_page or app.service_page or app.layout_page
            or app.curve_page or app.bench_page or (app.joint_window and app.joint_window.active)
            or app.settings_dialog or app.stl_dialog):
        return None
    page=app.retro_page=RetroPage(app)
    page.enter(example)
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


def _reserves(value):
    if not value:
        return None
    import re
    areas=[]
    for raw in re.split(r"[;；]",value.strip()):
        row=re.split(r"[\s,，]+",raw.strip())
        if len(row)!=4:
            raise ValidationError("每块禁入区请填 X、Y、宽、深，多个范围用分号分隔。")
        areas.append(row)
    return areas


def _compute(q,progress,*,display=False,plans=False):
    v={**form.DEFAULTS,**q["values"]}
    kind,source=q["source"]
    guard=dict(files={})
    if kind=="demo":
        b=sample(source)
    elif kind=="snapshot":
        b=from_snapshot(source)
    elif kind=="blank":
        from .native_blank import read_blank
        progress("只读板框与独立圆孔，不检查器件…")
        b,pcb=read_blank(source,q["id"],z=v["base"],thickness=v["thick"],mount_diameter=v["mount"] or None)
        guard["project"]=(source,pcb)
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
    pad=[v[k] for k in ("pt","pmin","pmax","ptol")] if v["contact"] else None
    size=[] if pad else [v[k] for k in ("sw","sd","sh")]
    if any(size) and not all(size):
        raise ValidationError("试装需填齐散热片长、宽、总高，或全部留空。")
    part=int(v["part"]) if v["part"] else None
    batch=None
    if plans:
        from .retrofit import _CoverBatch
        progress("正在核对上盖与各档共用的网格…")
        batch=_CoverBatch(q["cover"],"mm",part)
    out=study(q["cover"],pose(b,angle,*shift),part=part,
              mode=mode,gap=v["gap"],wall=v["wall"],drop=v["drop"] or 0,allow=v["allow"],module=module if any(module) else None,
              pad=pad,power=None if pad else v["power"] or None,rise=10. if pad else v["rise"],
              flow=None if pad else v["flow"] or None,hot=v["hot"] or None,
              progress=progress,sink_size=size if any(size) else None,frame=v["frame"],
              avoid=_reserves(v["avoid"]) if v["frame"] else None,_display=display,_batch=batch)
    if batch is not None and out.report["changes"]:
        # The unshifted trial is independently exportable from the plans page.
        progress("正在裁切原方案的试打小件…")
        batch.finish(out,batch.last_cover)
    _unchanged(guard)
    return out,guard,batch


def _job(action,q,events,cancel):
    def progress(message):
        if cancel.is_set():
            raise ValidationError("已取消旧条件的计算。")
        events.put(("progress",message))
    try:
        if action!="save" and cancel.is_set():
            raise ValidationError("已取消旧条件的计算。")
        if action=="compare":
            from .fit_plans import review
            from .spacer_compare import export_comparison
            from .retrofit import Result
            _unchanged(q["guard"])
            base=Result(q["report"],{},from_snapshot(q["report"]["board"]))
            linked=review(q["cover"],base,progress=progress,**q["params"])
            table=linked.table
            _unchanged(q["guard"])
            progress("正在另存并核对隔套对比…")
            try:
                path=export_comparison(table,q["cover"],q["dest"])
            except Exception as exc:
                # Back can cancel the search, but a failed file write still
                # needs a visible error if the window is being closed.
                events.put(("write_error",str(exc)))
                return
            detail=""
            if "ranges" in table.report:
                from .tolerance_report import selection_hint
                detail=selection_hint(table.report)
            value=dict(path=path,report=table.report,detail=detail,
                       original=linked.original,scenes=linked.scenes,plans=linked.plans)
        elif action=="save":
            _unchanged(q["guard"])
            if "stock" in q:
                from .trial_pack import save_selection
                value=save_selection(q["cover"],q["result"],q["stock"],q["height"],q["dest"],
                                     progress,lambda:_unchanged(q["guard"]))
            else:
                value=publish(q["result"],q["cover"],q["dest"])
        else:
            if action=="plans":
                from .fit_request import inspect_inputs, obstacles
                from .fit_plans import review
                issues, params = inspect_inputs(q)
                if issues:
                    raise ValidationError("请核对以下条件。"+"；".join(issues))
            if action=="review":
                out,guard=replay(q["cover"],q["record"],progress),{}
            else:
                out,guard,batch=_compute(q,progress,display=action=="compute",plans=action=="plans")
            # Keep trial meshes binary across the process boundary. Decode only the visible part.
            value=out,guard,list(plot.paths(out.report["silhouette"])),out.files
            if action=="plans":
                issues = obstacles(out.report)
                linked = None
                if not issues:
                    try:
                        linked = review(q["cover"],out,progress=progress,_batch=batch,**params)
                    except ValidationError as exc:
                        issues = [str(exc)]
                _unchanged(guard)
                value += (linked if linked is not None else issues,)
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
        self.rerun_token=None
        self.action=""
        self.lines=[]
        self.view=self.drag=None
        self.meshes={}
        self.zoom=1.
        self.cameras={}
        self.last_view=self.camera_key=None
        self.views=[None]
        self.spacers=self._spacer_form=self.spacer_inputs=self.sink_offer=None
        self.stock_origin=self.stock_panel=self.stock_report=None
        self.scenes=self.plans=self.plan_buttons=[]
        self.active_scene=self.original_scene=self.choice_button=self.fit_focus=None
        self.auto_stock=False
        self.inventory=None
        self.plan_form=None
        self.tolerance_demo=False
        self._cleared=False
        self.pending_exit=self.pending_close=False
        form.build(self)
        self.left.bind("<<NotebookTabChanged>>",lambda e:self._build_panel(self.left.index("current")))
        from .ui_trial_preview import TrialPreview
        self.preview=TrialPreview(self.canvas)

    def demo_cover(self):
        return self.app.project_root/"samples"/"curved"/"dome.stl"

    def b_example(self):
        return self.demo_cover().with_name("jlc-b-registered.json")

    def compare_inventory(self):
        if self.busy or not self.result:
            return
        if self.spacers:
            self.spacers.window.lift()
            return
        from .spacer_compare import seating
        from .ui_spacer import SpacerDialog
        try:
            seating(self.result.report)
        except ValidationError as exc:
            self.notice(str(exc),AMBER)
            return
        if self._spacer_form is None:
            self._spacer_form=SpacerDialog(self)
        self.spacers=self._spacer_form
        self.spacers.show()

    def button(self,parent,text,fn,style="Tint"):
        widget=ttk.Button(parent,text=text,style=style+".TButton",command=fn,cursor="hand2")
        self.controls.append(widget)
        return widget

    def enter(self,example=None):
        self.title,self.focus=self.root.title(),self.root.focus_get()
        self.layout=[(w,w.pack_info()) for w in self.root.pack_slaves()]
        for w,_ in self.layout:
            w.pack_forget()
        self.root.title("旧壳换板　·　"+self.title)
        self.page.pack(fill="both",expand=True)
        if example=="guided":
            self.names["board"].set("待导入")
            self.names["shell"].set("待导入")
            self._build_panel(0)
            self.configure_plans(blank=True)
            return
        if example:
            self.example(example)
        elif self.app.project_path:
            self.use_current()
        else:
            self.example("rect")
        self._build_panel(self.left.index("current"))
        self.run_btn.focus_set()

    def _build_panel(self,index):
        pending=self.pending_panels.pop(index,None)
        if pending is not None:
            panel,make=pending
            make(panel)
            self._sync()

    def _show_panel(self,index):
        self.left.select(index)
        self._build_panel(index)

    def close(self,*,exit_app=False):
        if self.plan_form:
            self.plan_form.close(accepted=True)
        if self.spacers:
            self.spacers.close()
        self._spacer_form=None  # The page owns and destroys its child windows.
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
        self.pending_panels.clear()
        self.app.retro_page=None
        self.app.destroy_page(self.page,bulk=True)
        for w,options in self.layout:
            w.pack(**options)
        self.root.title(self.title)
        if self.focus and self.focus.winfo_exists():
            self.focus.focus_set()
        else:
            self.root.focus_set()
        return True

    def shortcut(self,event):
        if self.spacers or self.plan_form:
            return "break"
        if event.keysym in ("Escape","F2"):
            self.close()
        elif event.keysym=="s":
            if self.scenes:
                self.choice_button.invoke()
            else:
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
            "仅裸板，孔径在坐标页筛选" if kind=="blank" else
            "板厚随模型读取，孔径在坐标页填写" if kind=="model" else "尺寸随当前板读取"))
        self.names["shell"].set("示例监控壳 · dome.stl" if self.cover==self.demo_cover() else self.cover.name)
        self.choose_case.set(form.EXAMPLES["tolerance"] if self.tolerance_demo else SHAPES[source] if kind=="demo" else (
            form.EXAMPLES["jlc-b"] if kind=="board" and source==self.b_example() else "自选板"))

    def _text(self,widget,lines):
        widget.configure(state="normal")
        widget.delete("1.0","end")
        widget.insert("1.0","\n".join(lines))
        widget.configure(state="disabled")

    def invalidate(self,*unused):
        if self.setting:
            return
        if (self.inventory and unused and unused[0]==str(self.vars["allow"])
                and not self.vars["allow"].get()):
            self.inventory["max_edits"]="0"
        if (self.vars["frame"].get() or self.vars["contact"].get()) and self.vars["allow"].get():
            self.setting=True
            self.vars["allow"].set(False)
            self.setting=False
        if self._spacer_form is not None:
            if self.spacers:
                self.spacers.close()
            self._spacer_form.window.destroy()
            self._spacer_form=None
        self.spacer_inputs=self.sink_offer=None
        self.token+=1
        queued=self.rerun_token is not None
        self.rerun_token=None
        if self.busy and self.action!="save":
            self.cancel.set()
        # A burst of typing invalidates every job but only needs one
        # redraw. Switching modes still updates the controls immediately.
        if self._cleared:
            if queued or not unused or unused[0] in (str(self.vars["frame"]),str(self.vars["contact"])):
                self.notice("输入已更新，按 Ctrl + Enter 重新计算。")
                self._sync()
            return
        self._cleared=True
        self.stock_origin=None
        if self.stock_panel is not None:
            from .ui_spacer import clear_results
            clear_results(self)
        if self.result:
            self.remember_view()
        self.active_scene=self.original_scene=self.fit_focus=None
        self.fit_tools.pack_forget()
        if not self.view_hint.winfo_manager():
            self.view_hint.pack(side="left",fill="x",expand=True,padx=self.p(10))
        self.last=self.result=None
        self.view=self.drag=None
        self.navigation.clear()
        self.meshes={}
        self.preview.clear()
        self.view_box.configure(state="disabled",values=["原壳俯视"])
        self.view_box.current(0)
        self.view_hint.configure(text="")
        self.views=[None]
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
        self._sync()

    def set_source(self,kind,value):
        self.inventory=None
        self.tolerance_demo=False
        self.source=(kind,value)
        self.profile=self.pcb=self.ident=self.selected=None
        self.setting=True
        for k,val in form.DEFAULTS.items():
            self.vars[k].set(METHODS["register"] if kind in ("project","model","blank") and k=="mode" else val)
        if kind=="blank":
            self.vars["allow"].set(False)
        self.setting=False
        self._label()
        self.invalidate()
        self.cameras.clear()

    def example(self,key):
        if self.busy:
            return
        if key in ("plans","plans-b"):
            self.cover=self.demo_cover()
            if key=="plans":
                self.set_source("demo","cool")
                self._fill(allow=False,drop="3.6",hot="U2",power="8",rise="12",
                           flow="2.4",sw="18",sd="12",sh="16")
                self.inventory=dict(spacers="3.5 4 4.5 5 5.5",floor_z="2.7",max_edits="0")
            else:
                self.set_source("board",self.b_example())
                self._fill(hot="C4",power="8",rise="12",flow="2.4")
                self.inventory=dict(spacers="2 3.5 4 4.5",floor_z="0",max_edits="1")
            self.choose_case.set(form.EXAMPLES[key])
            self._show_panel(1)
            self.analyse()
            return
        if key=="jlc-b":
            self.cover=self.demo_cover()
            self.set_source("board",self.b_example())
            self._fill(hot="C4",power="8",rise="12",flow="2.4")
            self._show_panel(1)
            self.compute()
            return
        if key=="tolerance":
            self.cover=self.demo_cover()
            self.set_source("demo","cool")
            self.tolerance_demo=True
            self._label()
            self._fill(allow=False,drop="3.1",hot="U2",power="8",rise="12",
                       flow="2.4",sw="18",sd="12",sh="16")
            self._show_panel(1)
            self.compute()
            return
        self.set_source("demo",key)
        if key=="cool":
            self._fill(allow=False,drop="3",hot="U2",power="8",rise="12",
                       flow="1",sw="18",sd="12",sh="22")
            self._show_panel(1)
        elif key=="bump":
            self._fill(allow=False,drop="3",frame=True)
            self._show_panel(3)
        elif key=="contact":
            self._fill(allow=False,contact=True,hot="T1")
            self._show_panel(2)
        else:
            self._show_panel(0)
        self.compute()

    def _fill(self,**values):
        self.setting=True
        for key,value in values.items():
            self.vars[key].set(value)
        self.setting=False

    def use_height(self):
        if self.busy or not self.result:
            return
        if self.sink_offer:
            keep=self.spacer_inputs
            self._fill(sh=f'{self.sink_offer["height_mm"]:g}')
            self.compute()
            self.spacer_inputs=keep
            return
        sink=self.result.report["sink"]
        if sink.get("status")=="short" and .1<=sink["height_mm"]<=1000:
            self._fill(sh=f'{sink["height_mm"]:g}')
            self.compute()

    def cooling_demo(self,revised):
        if not self.busy and self.source==("demo","cool"):
            self._fill(sh="14" if revised else "22",flow="2.4" if revised else "1")
            self.compute()

    def pad_demo(self,text):
        if not self.busy and self.source==("demo","contact"):
            self._fill(contact=True,ptol=text)
            self.compute()

    def try_reserve(self,text):
        if not self.busy and self.source==("demo","bump"):
            self._fill(avoid=text,frame=True)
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

    def choose_blank(self):
        path=self._choose("只读裸板形状 · 嘉立创文件夹工程","*.eprj3")
        if path:
            self.set_source("blank",path)
            if self.app.project_path and path==Path(self.app.project_path):
                self.ident=self.app._selected_pcb_id()
            self._show_panel(4)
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
            self._show_panel(4)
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
        self.inventory=None
        self.tolerance_demo=False
        self.cover=path or self.demo_cover()
        self.vars["part"].set("")
        self._label()
        self.compute()

    def _sync(self):
        for button in self.controls:
            button.state(["disabled"] if self.busy else ["!disabled"])
        if self._can_queue() and self.rerun_token is None:
            self.run_btn.state(["!disabled"])
        self.choose_case.configure(state="disabled" if self.busy else "readonly")
        self.run_btn.configure(text=("重新分析" if self.inventory and not (
            self.vars["frame"].get() or self.vars["contact"].get()) else "重新试装")+"    Ctrl + Enter")
        self.auto_btn.configure(text="修改装配条件" if self.inventory else "装配条件与一键分析")
        saving=self.busy and self.action in ("save","compare")
        kind=self.source[0]
        frame=self.vars["frame"].get()
        contact=self.vars["contact"].get()
        blank=(kind=="blank" or (kind=="snapshot" and self.source[1].get("blank")=="native")
               or (self.result and self.result.board.blank=="native"))
        def enable(widget,allowed):
            widget.state(["!disabled"] if allowed else ["disabled"])
        disabled=set(("power","rise","flow","sw","sd","sh") if contact else ("pt","pmin","pmax","ptol"))
        if not frame:
            disabled.add("avoid")
        if blank:
            disabled.update(("hot","power","flow","rise","sw","sd","sh","length","width","height"))
        for k,allowed in (("base",("project","model","blank")),("thick",("project","blank")),
                          ("variant",("board",)),("mount",("model","blank"))):
            if kind not in allowed:
                disabled.add(k)
        for key,widget in self.inputs:
            enable(widget,not saving and key not in disabled)
        if hasattr(self,"allow"):
            enable(self.allow,not (saving or blank or contact or frame))
            enable(self.bind_model,not self.busy and kind=="project")
            enable(self.forget_model,not self.busy and bool(self.profile))
        if hasattr(self,"air_mode"):
            if not contact:
                self.air_mode.pack_forget()
            elif not self.air_mode.winfo_manager():
                parent=self.air_mode.master
                self.air_mode.pack(anchor="w",before=parent.pack_slaves()[0])
            sink=self.result.report["sink"] if self.result and not self.scenes else {}
            cap=sink.get("height_mm")
            valid=sink.get("status")=="short" and cap is not None and .1<=cap<=1000
            title=f"按可用高度 {cap:g} mm 重算" if valid else "按可用高度重算"
            if self.sink_offer:
                title=f'按公差建议试 {self.sink_offer["height_mm"]:g} mm'
                valid=True
            self.fit_height.configure(text=title)
            enable(self.fit_height,not self.busy and valid)
            for button in self.cooling_cases:
                enable(button,not self.busy and not contact and self.source==("demo","cool"))
            for button,key in zip(self.cooling_views,("section","sink-gauge.stl")):
                enable(button,not self.busy and not contact and self.result and key in self.views)
        if hasattr(self,"contact_check"):
            enable(self.contact_check,not saving and not blank)
            for button in self.contact_cases:
                enable(button,not self.busy and self.source==("demo","contact"))
            enable(self.contact_cut,not self.busy and contact and "section" in self.views)
            enable(self.contact_view,not self.busy and "contact-gauge.stl" in self.views)
        if hasattr(self,"frame_check"):
            enable(self.frame_check,not saving and not blank)
            for button in self.frame_cases:
                enable(button,not self.busy and self.source==("demo","bump"))
            enable(self.frame_view,not self.busy and self.result and "frame.stl" in self.views)
        if not self.result:
            self.compare_btn.state(["disabled"])
            self.save_btn.state(["disabled"])
        if self.stock_panel is not None:
            self.save_btn.state(["disabled"])
            from .ui_fit_controls import refresh_access
            refresh_access(self)
        if not self.last:
            self.open_btn.state(["disabled"])

    def _can_queue(self):
        return (self.busy and self.action not in ("save","compare") and self.job_token!=self.token
                and not self.pending_close and not self.pending_exit)

    def compute(self):
        if self.busy:
            if self._can_queue():
                self.rerun_token=self.token
                self.run_btn.state(["disabled"])
                self.notice("重新试装已排队，上一轮结束后按本次输入计算。",AMBER)
            return
        self.invalidate()
        values={k:(v.get() if k in ("allow","frame","contact") else v.get().strip()) for k,v in self.vars.items()}
        self.start("compute",values=values,source=self.source,profile=self.profile,pcb=self.pcb,
                   cli=self.app.exe_var.get(),id=self.ident,selected=self.selected,
                   work=self.app.runtime_dir/"eda")

    def configure_plans(self, *, blank=False):
        if self.busy:
            return
        if self.plan_form:
            self.plan_form.window.lift()
            return
        if not blank and (self.vars["frame"].get() or self.vars["contact"].get()):
            self.notice("支架与贴壳模式请用单次试装。取消相应选项后可以比较等高隔套。",AMBER)
            return
        from .ui_fit_request import PlanDialog
        self.plan_form=PlanDialog(self,blank)

    def recalculate(self):
        if self.inventory and not self.vars["frame"].get() and not self.vars["contact"].get():
            if self._can_queue():
                self.rerun_token=self.token
                self.run_btn.state(["disabled"])
                self.notice("已排队，上一轮结束后按更新的条件计算。",AMBER)
            else:
                self.analyse()
        else:
            self.compute()

    def analyse(self):
        if self.busy:
            return
        self.invalidate()
        values={k:(v.get() if k in ("allow","frame","contact") else v.get().strip())
                for k,v in self.vars.items()}
        self.start("plans",values=values,source=self.source,profile=self.profile,pcb=self.pcb,
                   cli=self.app.exe_var.get(),id=self.ident,selected=self.selected,
                   work=self.app.runtime_dir/"eda",inventory=self.inventory)

    def recheck(self,record=None):
        if self.busy:
            return
        path=record or self._choose("换板复核记录 · retrofit.json","retrofit.json")
        if path:
            self.invalidate()
            self.start("review",record=Path(path))

    def return_to_trial(self):
        if self.busy or self.stock_panel is None:
            return
        from .ui_spacer import clear_results
        clear_results(self)
        title,color,self.last,tab=self.stock_origin
        self.stock_origin=self.sink_offer=None
        self.head.configure(text=title,foreground=color)
        self.tabs.select(tab)
        if self.view in (None,"section"):
            self.repaint()
        self.notice("已返回原板位。当前导出仅对应原方案。")
        self._sync()

    def save(self,place=None):
        if self.busy or not self.result or self.stock_panel is not None:
            return
        if not place:
            folder=filedialog.askdirectory(parent=self.root,title="选择保存位置，将在下面创建新的换板方案文件夹")
            if not folder:
                return
            place=Path(folder)/time.strftime("换板方案_%Y%m%d_%H%M%S")
        self.start("save",result=self.result,dest=place,guard=self.guard)

    def export_choice(self,place=None):
        if self.busy or not self.scenes or not self.active_scene:
            return
        if self.active_scene["blocked"]:
            self.notice("所选档位还受阻，先处理表中的问题。",RED)
            return
        height=self.active_scene["spacer_mm"]
        if not place:
            folder=filedialog.askdirectory(parent=self.root,title=f"另存 {height:g} mm 试件与复测资料")
            if not folder:
                return
            place=Path(folder)/time.strftime(f"合榫_{height:g}mm_%Y%m%d_%H%M%S")
        try:
            from .input_guard import check_destination
            check_destination(place,[self.cover,*self.guard.get("files",{}),
                                     self.guard.get("project",(None,))[0]])
        except (ValidationError,OSError) as exc:
            self.notice(str(exc),RED)
            return
        self.start("save",result=self.result,dest=place,guard=self.guard,
                   stock=self.stock_report,height=height)

    def open_report(self):
        if self.last and self.last.is_file():
            try:
                os.startfile(self.last)
            except OSError as exc:
                self.notice(exc,RED)
        else:
            self.notice("找不到原报告，请重新导出。",AMBER)

    def start(self,action,**args):
        self._cleared=False
        self.cancel=Event()
        self.pending_close=self.pending_exit=False
        self.job_token=self.token
        self.action=action
        self.busy=True
        self.args=dict(args,cover=self.cover)
        self._sync()
        if action=="compare":
            self.previous_title=self.head.cget("text"),str(self.head.cget("foreground"))
            if self.stock_panel is None:
                self.stock_origin=(*self.previous_title,self.last,self.tabs.select())
            self.head.configure(text="正在逐档复核隔套…",foreground=INK)
        elif action!="save":
            self.head.configure(text="正在复查" if action=="review" else "正在试装",foreground=INK)
        self.notice("正在写入并校对试件…" if action=="save" else "正在读取输入…")
        try:
            from .retro_worker import isolated
            arguments=(action,self.args,self.events,self.cancel)
            target=_job if action=="save" and "stock" not in args else isolated
            if target is isolated:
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
            if tag=="write_error":
                # Even if the inputs changed, a failed write needs an explicit
                # outcome. Never restore the previous verdict over newer data.
                self.pending_close=self.pending_exit=False
                self.args={}
                if self.job_token==self.token:
                    label="本次对比未保存"
                    if self.stock_panel is not None:
                        label+=" · 仍显示上次结果"
                    self.head.configure(text=label,foreground=RED)
                self._sync()
                self.notice("隔套对比未保存。"+str(value),RED)
                return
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
                if self.rerun_token==self.token:
                    self.recalculate()
                else:
                    self._sync()
                return
            if tag=="error":
                if self.action=="compare":
                    self.head.configure(text=self.previous_title[0],foreground=self.previous_title[1])
                elif self.action!="save":
                    self.head.configure(text="需要检查输入",foreground=RED)
                self.notice(value,RED)
            elif self.action=="compare":
                from .ui_spacer import show_results
                self.last=value["path"]
                report=value["report"]
                detail=value["detail"]
                height,count=report["selected_mm"],len(report["rows"])
                self.sink_offer=report.get("alternative")
                show_results(self,report,value)
                text=f"建议试装 {height:g} mm" if height is not None else "没有满足全部条件的档位，未生成试件"
                if detail:
                    text+="。"+detail
                if self.sink_offer:
                    text+=f'。在风冷页试 {self.sink_offer["height_mm"]:g} mm 散热片'
                name="公差复核" if "ranges" in report else "隔套对比"
                verdict=f"建议试装 {height:g} mm" if height is not None else f"{count} 档均未通过"
                color=GREEN if height is not None else RED
                self.head.configure(text=f"{name} · {verdict}",foreground=color)
                self.notice(f"已比较 {count} 档，{text}。点“对比报告”看详情。",color)
            elif self.action=="save":
                self.last=value
                if "stock" in self.args:
                    if self.active_scene and self.active_scene["spacer_mm"]==self.args["height"]:
                        self.open_btn.configure(text="试装与复测")
                    else:
                        self.last=self.stock_file
                self.notice("已保存并核对文件。"+str(value.parent),GREEN)
            else:
                result,guard,lines,meshes=value[:4]
                if self.action=="review":
                    self.load_values(result.report)
                    self.last=self.args["record"].parent/REPORT
                if "project" in guard:
                    self.pcb=guard["project"][1]
                self.result,self.guard,self.lines=result,guard,lines
                self.meshes=meshes
                self.populate()
                if self.action=="plans":
                    self.display_plans(value[4])
            self._sync()
            self.args={}
            return

    def display_plans(self,verified):
        if isinstance(verified,list):
            self.head.configure(text="已检查板与壳 · 有待补项",foreground=AMBER)
            self.notice("。".join(verified),AMBER)
            return
        from .ui_spacer import show_results
        report=verified.table.report
        self.stock_origin=self.head.cget("text"),str(self.head.cget("foreground")),self.last,self.tabs.select()
        linked=dict(original=verified.original,scenes=verified.scenes,plans=verified.plans)
        show_results(self,report,linked,automatic=True)
        rows=report["rows"]
        count=sum(not row["blocked"] for row in rows)
        air=report["air"]
        self.head.configure(text=f"装配分析　{count} / {len(rows)} 档可试",foreground=GREEN if count else AMBER)
        required=air["minimum_rounded_up_m3h"]
        flow=air.get("measured_m3h")
        hint="请补装壳有效风量" if flow is None else f"输入 {flow:g} m³/h"
        note=f"每面预留 {report['required_mm']:g} mm　·　需风量 ≥ {required:g} m³/h，{hint}"
        note+="　·　可切换方案查看装配" if count else "　·　请核对下表受阻原因"
        self.notice(note,MUTED if count else AMBER)

    def load_values(self,r):
        self.set_source("snapshot",r["input"])
        self.setting=True
        opt=r["options"]
        for key in ("gap","wall","hot","power","rise","flow","part","allow"):
            self.vars[key].set(opt[key] if opt[key] is not None else "")
        self.vars["drop"].set(opt.get("drop",0))
        self.vars["frame"].set(opt.get("frame",False))
        self.vars["avoid"].set("；".join(",".join(str(v) for v in row) for row in opt.get("avoid",[])))
        for key,value in zip(("sw","sd","sh"),opt.get("sink_size",[])):
            self.vars[key].set(value)
        self.vars["contact"].set(bool(opt.get("pad")))
        for key,value in zip(("pt","pmin","pmax","ptol"),opt.get("pad",[])):
            self.vars[key].set(value)
        self._show_panel(2 if opt.get("pad") else 1 if opt.get("sink_size") else 3 if opt.get("frame") else 0)
        self.vars["mode"].set(METHODS[r["method"]])
        for key,val in zip(("length","width","height"),opt["module"] or ()):
            self.vars[key].set(val)
        self.setting=False

    def populate(self):
        self._cleared=False
        from .retro_report import NAMES
        r=self.result.report
        section=bool(r.get("thermal_section",{}).get("shell"))
        self.views=[None,*(["section"] if section else []),*self.meshes]
        labels=["原壳俯视",*(["热源剖面"] if section else []),*["3D · "+NAMES[k] for k in self.meshes]]
        if self.result.display:
            from .ui_fit_controls import attach_pair
            from .ui_fit_view import VIEWS
            attach_pair(self)
            self.views.extend(VIEWS)
            labels.extend(VIEWS.values())
        self.view_box.configure(state="readonly",values=labels)
        key=(r["before"]["source_sha256"],r["before"]["part"],r["input"],
             r["options"].get("pad") is not None,
             r["options"].get("frame"),r["options"].get("avoid"),r["method"])
        if self.camera_key!=key:
            self.cameras.clear()
        self.camera_key=key
        default="section" if section else None
        view=self.last_view if self.last_view in self.views and self.last_view in self.cameras else default
        self.show_view(view,restoring=True)
        d=r["decision"]
        warning=d not in ("retain","relieve")
        color=RED if d in ("blocked","conflict","noframe") else AMBER if warning else GREEN
        label=DECISIONS[d]
        if d=="blocked" and all(row["state"] in ("clear","tight") and not row["outside_bounds"]
                                for row in r["after"]["rows"]):
            label="预留不足"
        self.head.configure(text=label,foreground=color)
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
        self._text(self.details[1],([*cooling(r)] if r.get("readiness") or r.get("contact") else [*cooling(r),
            "虚线标示板顶候选位置。散热片与风量分别试算，需实测温升和实际风量。"]))
        self.tabs.select(2 if r.get("readiness") or r.get("contact") else 1 if warning else 0)
        m=r["mounts"]
        count=len(r["before"]["rows"])-r["before"]["counts"].get("clear",0)
        summary=(f'原壳 {count} 项需处理   /   调整 {len(r["changes"])} 处   /   '
                 f'孔位对中 {m["matched"]}/{m["holes"]}   /   静态试算，待试装')
        if r["board"]["missing"]:
            summary="缺少尺寸或封装不符，未检查 "+"、".join(r["board"]["missing"])+"。导出后可补尺寸表。"
        elif d=="adapter":
            summary="已生成转接试件，请核对螺钉和支承。" if "adapter.stl" in self.result.files else r["adapter"].get("reason",summary)
        elif d=="blocked" and label!="预留不足":
            summary=next((line for line in notes if "参考位置" in line),summary)
        if d=="frame":
            f=r["frame"]
            dims=" × ".join(f"{v:g}" for v in f["size_mm"])
            summary=f'支架 {dims} mm   /   {len(f["supports"])} 个支座   /   比同外廓整片体积少 {f["saved_pct"]:.1f}%'
        elif d=="noframe":
            summary=r["frame"]["reason"]
        elif d=="blocked" and label=="预留不足":
            row=min((i for i in r["after"]["rows"] if i["state"]=="tight"),key=lambda i:i["margin_mm"])
            summary=(f'{row["ref"]} 最小余量 {row["margin_mm"]:.3f} mm，要求 {r["required_mm"]:g} mm。'
                     '点击位号查看限制位置。')
        if r["options"].get("drop"):
            summary=f'下移 {r["trials"][r["chosen"]-1]["drop_mm"]:g} mm   /   '+summary
        if r["air"]["status"]=="short":
            summary+="   /   风量不足"
            color=RED
            title="风量不足 · 结构可试装" if d in ("retain","relieve") else "风量不足 · "+label
            self.head.configure(text=title,foreground=color)
        if r.get("readiness"):
            from .cooling_section import heading, summary as describe
            stops=r["readiness"]["blockers"]
            color=RED if any(k!="unmeasured" for k in stops) else AMBER if stops else GREEN
            self.head.configure(text=heading(r),foreground=color)
            if "shell" in stops:
                summary=summary+"   /   "+describe(r)
            else:
                chosen=r["trials"][r["chosen"]-1]
                lower=chosen.get("drop_mm",0.)
                shell={"frame":"支架待试装","retain":"保留原壳","relieve":"局部避让"}[d]
                summary=shell+(f" · 下移 {lower:g} mm" if lower else "")+"   /   "+describe(r)
        if r.get("contact"):
            from .contact_report import heading, summary as describe
            color=RED if r["contact"]["status"]=="blocked" or d not in ("retain","frame") else AMBER
            self.head.configure(text=heading(r),foreground=color)
            summary=describe(r)
            if d=="noframe":
                summary=r["frame"]["reason"]+"   /   "+summary
        if r["board"].get("blank")=="model" and not label.startswith("仅裸板"):
            color=RED if d in ("blocked","noframe") else AMBER
            self.head.configure(text="仅裸板 · "+label,foreground=color)
            summary="未核对器件。"+summary
        elif r["board"].get("blank"):
            color=RED if d=="blank_blocked" else AMBER
            self.head.configure(text=DECISIONS[d],foreground=color)
            extra=r["board"]["notes"][1:2]
            summary="".join(extra)+"  器件、支架和散热待核。"
            if d=="blank_blocked":
                summary="板框碰壳、越界或预留不足。"+summary
        from .retro_report import pending_checks, pending_title
        if pending_checks(r) and color==GREEN:
            color=AMBER
        self.head.configure(text=pending_title(r,self.head.cget("text")),foreground=color)
        if self.action=="review":
            summary="复查一致。"+summary
        elif self.tolerance_demo and d=="retain":
            summary="点“隔套对比”，切换只看实高与组合偏差，核对原壳和散热片。"+summary
        elif self.source==("board",self.b_example()) and self.cover==self.demo_cover() and color==GREEN:
            summary=f"当前改动 {len(r['changes'])} 处。点“隔套对比”，核对底盖间隙和风量，再选试件。"
        self.notice(summary,color)
        self.repaint()

    def tab_changed(self,event=None):
        if not self.scenes or self.stock_panel is None:
            return
        if self.tabs.index("current")==0:
            from .ui_fit_controls import sync_margins
            sync_margins(self,self.active_scene)
        if self.view in (None,"section"):
            self.repaint()

    def identify_part(self,event=None):
        if self.active_scene and self.table.selection() and self.tabs.index("current")==0:
            i=int(self.table.selection()[0])
            self.fit_focus=self.result.report["before"]["rows"][i]["ref"]
        self.repaint()

    def select_map(self,event):
        if self.view in self.link_buttons and getattr(event,"num",None)==1:
            for tag in self.canvas.gettags("current"):
                if tag.startswith("fit-ref-"):
                    token=tag.removeprefix("fit-ref-")
                    self.fit_focus=self.result.report["before"]["rows"][int(token)]["ref"]
                    self.table.selection_set(token)
                    self.table.see(token)
                    self.tabs.select(0)
                    self.repaint()
                    break
        if self.view=="section":
            return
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
            self.paint_id=self.root.after(12 if self.view in self.link_buttons else 24,self.render)

    def remember_view(self):
        self.last_view=self.view
        key="assembly" if self.view in self.link_buttons else self.view
        self.cameras[key]=(self.yaw,self.pitch,self.zoom,self.navigation.offset)

    def show_view(self,name,*,restoring=False):
        if name not in self.views:
            return
        key="assembly" if name in self.link_buttons else name
        if not restoring and self.result:
            if name==self.view:
                self.cameras.pop(key,None)
            else:
                self.remember_view()
        if self.view not in self.link_buttons or name not in self.link_buttons:
            self.preview.clear()
            self.canvas.delete("all")
        self.drag=None
        self.yaw,self.pitch,self.zoom=24,(-42 if name=="cover.stl" else 42),1.
        self.view=name
        if name in self.link_buttons:
            self.pitch=22
        for code,button in self.link_buttons.items():
            button.state(["selected"] if name==code else ["!selected"])
        if key in self.cameras:
            self.yaw,self.pitch,zoom,position=self.cameras[key]
            self.navigation.restore(zoom,position)
        else:
            self.navigation.clear()
        self.view_box.current(self.views.index(name))
        hint="滚轮向前放大 · 中键平移 · 双击中键回全图"
        if name=="section":
            hint=("橙色为垫片 · 中键平移 · 滚轮向前放大" if self.result.report.get("contact")
                  else "标称剖面 · 中键平移 · 滚轮向前放大")
        elif name:
            hint="滚轮向后放大 · 中键旋转 · Ctrl+中键平移"
        elif self.result and self.result.report.get("frame"):
            hint="绿为连梁，橙框为禁入区，棕色为壳内筋柱"
        self.view_hint.configure(text=hint)
        self.repaint()

    def drag_move(self,event):
        if self.drag and self.view:
            from .orbit import orbit_angles
            x,y,a,b=self.drag
            self.yaw,self.pitch=orbit_angles(a,b,event.x-x,event.y-y,sense=-1)
            self.repaint()

    def end_drag(self,event):
        self.drag=None

    def render(self):
        self.paint_id=None
        if self.view in self.link_buttons:
            from .ui_fit_view import draw
            draw(self)
            return
        if self.view=="section":
            plot.section(self)
            return
        if not self.view:
            plot.draw(self)
            return
        if self.view not in self.meshes:
            return
        w,h=self.canvas.winfo_width(),self.canvas.winfo_height()
        if w<60 or h<60:
            return
        self.preview.show(self.meshes[self.view],(min(1620,w),min(1080,h)),(w//2,h//2),
                          self.p(8),self.yaw,self.pitch,self.zoom,self.navigation.offset)
