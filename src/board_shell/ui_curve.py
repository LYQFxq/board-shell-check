"""Explicit STL selection, context-safe comparison and hand-off to local print."""
from datetime import datetime
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog

from .ui_lifetime import finish_exit, watch
from .core import ValidationError
from .curve_fit import STATES
from .curve_study import analyse, read_boxes, save, manual_items
from .parts import PartIndex, export_part
from .ui_curve_form import build
from .ui_curve_preview import prepare,sync_preview
from .ui_curve_plot import paint, PAINT, center
from .ui_navigation import choice
from .ui_theme import RED,MUTED,GREEN


def open_curve(app,path=None,units="mm",*,example=None):
    if app.busy or app.print_page or app.layout_page or getattr(app,"service_page",None):
        return
    if getattr(app,"curve_page",None):
        return app.curve_page
    w=app.curve_page=CurvePage(app)
    w.enter(path,units,example)
    return w


def format_value(n):
    return "—" if n is None else f"{n:.3f}"


def number(value):
    return str(int(value)) if value.is_integer() else repr(value)


def text_boxes(items):
    def coords(seq):
        return " ".join(number(float(v)) for v in seq)
    def line(s):
        base = f'{s.get("board") or "-"} | {s["ref"]} | '+coords(s["box"])
        if s.get("outline_mm"):
            base += " | "+" / ".join(coords(p) for p in s["outline_mm"])
        return base
    return "\n".join(line(s) for s in items)


def parse(text):
    result=[]
    for i,line in enumerate(text.splitlines(),1):
        if not line.strip():
            continue
        cells=[x.strip() for x in line.split("|")]
        if len(cells) not in (3,4) or cells[0].upper() not in ("","-","A","B"):
            raise ValidationError(f"第 {i} 行请填写 版次 | 位号 | 六个坐标。PCB 可追加 | X Y / X Y / … 。")
        result.append(dict(ref=cells[1],board=cells[0].upper().strip("-"),
                           box=cells[2].replace(","," ").replace("，"," ").split()))
        if len(cells)==4:
            result[-1]["outline_mm"]=[p.replace(","," ").replace("，"," ").split() for p in cells[3].split("/")]
    return result


class CurvePage:
    paint=paint
    examples={"ergo":"右手鼠标", "pad":"双握把手柄", "visor":"斜肩壳 · 让位",
              "visor-tight":"斜肩壳 · 过紧", "visor-hit":"斜肩壳 · 干涉"}

    def __init__(self,app):
        from tkinter import ttk
        self.app,self.top,self.px=app,app.root,app._px
        self.page=ttk.Frame(self.top,style="Ground.TFrame")
        self.samples=app.project_root/"samples"
        self.output_parent=app.project_root/"曲面试装导出"
        self.active=self.busy=self.programmatic=False
        self.review=self.study=self.row=self.index=self.path=self.paths=self.seg_id=None
        self.rows,self.controls=[],[]
        self.preview=None
        self.magnification,self.plane=1.,"XZ"
        def s(v=""):
            return tk.StringVar(self.top,v)
        self.status,self.file_label,self.part_label=s(),s("尚未选择壳体"),s()
        self.extent,self.basis=s(),s("手动尺寸")
        self.focus_title,self.details,self.summary=s("等待检查"),s(),s()
        self.units,self.gap,self.shift=s("mm"),s("0.30"),[s("0") for _ in range(3)]
        self.problems=tk.BooleanVar(self.top,False)
        build(self)
        for var in (self.units,self.gap,*self.shift):
            watch(self.page, var, self.changed)
        self.set_plane("XZ")

    def enter(self,path=None,units="mm",example=None):
        self.old_title=self.top.title()
        self.old_focus=self.top.focus_get()
        self.saved=[(widget,widget.pack_info()) for widget in self.top.pack_slaves()]
        for widget,_ in self.saved:
            widget.pack_forget()
        self.page.pack(fill="both",expand=True)
        self.top.title("曲面试装   ·   "+self.old_title)
        self.active=True
        if path is not None:
            self.import_stl(path,units)
        else:
            self.load_demo(example or "palm")

    def close(self):
        if self.busy or self.app.print_page:
            self.status.set("请先完成当前操作。")
            return False
        self.active=False
        self.app.destroy_page(self.page)
        self.app.curve_page=None
        for widget,opts in self.saved:
            widget.pack(**opts)
        self.top.title(self.old_title)
        if self.old_focus and self.old_focus.winfo_exists():
            self.old_focus.focus_set()
        else:
            self.top.focus_set()
        return True

    def note(self,msg,color=MUTED):
        self.status.set(str(msg))
        self.status_label.configure(foreground=color)

    def sync(self):
        enabled=not self.busy
        good=bool(self.index and self.units.get()==self.index.units and self.picker.current()>=0)
        for c in self.controls:
            c.state(["!disabled"] if enabled else ["disabled"])
        for c,ok in ((self.export_btn,self.study),(self.open_btn,self.paths),(self.service_btn,self.row),
                     (self.run_btn,good),(self.extract_btn,good),(self.crop_btn,self.row),(self.frame_btn,good)):
            if not (ok and enabled):
                c.state(["disabled"])
        self.unit_box.configure(state="readonly" if enabled else "disabled")
        self.picker.configure(state="readonly" if enabled and self.index else "disabled")
        self.text.configure(state="normal" if enabled else "disabled")
        self.filter_button.state(["!disabled"] if enabled and self.study else ["disabled"])
        sync_preview(self)

    def work(self,task,done,desc):
        if self.busy:
            return
        self.busy=True
        self.note(desc)
        self.sync()
        self.progress.pack(fill="x",before=self.body)
        self.progress.start(14)
        results=queue.Queue()
        def run():
            try:
                results.put((True,task()))
            except Exception as err:
                results.put((False,str(err) or type(err).__name__))
        def poll():
            if not self.active:
                return
            try:
                ok,out=results.get_nowait()
            except queue.Empty:
                self.top.after(45,poll)
                return
            self.busy=False
            self.progress.stop()
            self.progress.pack_forget()
            if finish_exit(self, ok):
                return
            self.sync()
            if ok:
                try:
                    done(out)
                except (ValueError,OSError,tk.TclError) as exc:
                    self.note(exc,RED)
            else:
                self.note(out,RED)
            self.sync()
        try:
            threading.Thread(target=run,daemon=False).start()
        except (OSError,RuntimeError) as exc:
            results.put((False,str(exc)))
        self.top.after(35,poll)

    def reset_result(self):
        self.study=self.row=self.paths=self.seg_id=None
        self.preview_panel.place_forget()
        self.rows=[]
        self.table.delete(*self.table.get_children())
        self.focus_title.set("等待检查")
        self.details.set("")
        self.summary.set("")
        self.paint()
        self.sync()

    def editor_hint(self,event=None):
        if not self.active:
            return
        if self.top.focus_get() is self.text or self.text.get("1.0","end-1c").strip():
            self.hint.place_forget()
            return
        first="已关联两版，可在此追加包络" if self.review else "点击输入包络，或读入清单"
        self.hint.configure(text=first+"\n例   - | 电池 | 0 0 5 18 32 10")
        self.hint.place(x=2,y=2,relwidth=.97)

    def text_change(self,event=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self.editor_hint()
            self.changed()

    def changed(self,*_):
        if self.programmatic or self.busy or not self.active:
            return
        if self.study or self.paths:
            self.reset_result()
        self.sync()
        if self.index and self.index.units!=self.units.get():
            self.note("源单位改变，请重新分件。",RED)
        else:
            self.note("输入已改变，请重新检查。")

    def set_items(self,items):
        text=text_boxes(manual_items(items))
        self.text.delete("1.0","end")
        self.text.insert("1.0",text)
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.editor_hint()
        self.changed()

    def pick_part(self,event=None,prepared=None):
        i=self.picker.current()
        if not self.index or i<0:
            return
        r=self.index.rows[i]
        size=[b-a for a,b in zip(r["bounds_mm"]["min"],r["bounds_mm"]["max"])]
        self.extent.set(" × ".join(f"{x:.2f}" for x in size)+" mm")
        self.preview=None
        self.navigation.clear()
        self.focus_row=False
        self.reset_result()
        def display(data):
            self.preview=data
            self.sync()
            if "error" in data:
                self.paint()
                self.note(data["error"],RED)
            else:
                self.note("已载入外形。查避让请关联两版或输入包络，查孔位可直接点「选孔骨架」。")
        if prepared is not None:
            display(prepared)
        else:
            index=self.index
            self.work(lambda:prepare(index,i+1),display,"复核所选件并提取三个中心剖面…")

    def import_stl(self,path,units="mm",demo=None,keep=False):
        if self.busy:
            return
        self.programmatic=True
        for key,b in self.demo_buttons.items():
            choice(b,demo==key or (keep and Path(path)==self.samples/"curved"/(key+".stl")),"Nav.TButton")
        if demo in self.examples:
            self.samples_picker.set(self.examples[demo])
            self.set_plane("XY" if demo.startswith("visor") else "XZ")
        elif not keep:
            self.samples_picker.set("异形板案例")
        self.path=Path(path).absolute()
        self.preview=self.index=None
        self.file_label.set(self.path.name)
        self.units.set(units)
        self.part_label.set("")
        self.picker.configure(values=())
        self.extent.set("")
        self.problems.set(False)
        if not keep:
            self.review=None
            self.basis.set("手动输入，或读取毫米包络清单")
            self.set_items([])
            for a in self.shift:
                a.set("0")
            self.gap.set("0.30")
        self.programmatic=False
        self.reset_result()
        def load():
            idx=PartIndex(path,units)
            source=None
            items=[]
            if demo:
                if demo in self.examples:
                    items=read_boxes(self.samples/"curved"/"irregular"/(demo+".json"))
                elif demo=="palm":
                    items=read_boxes(self.samples/"curved"/"palm.json")
                else:
                    source=self.samples/"layout"/"dual"
            return idx,source,items,prepare(idx,1) if len(idx.rows)==1 else None
        def done(values):
            self.index,source,items,prepared=values
            rows=self.index.rows
            self.picker.configure(values=[f'{r["id"]:02}   /   {r["triangles"]:,} 面   ·   共 {len(rows)} 件' for r in rows])
            if len(rows)==1:
                self.picker.current(0)
                self.pick_part(prepared=prepared)
            else:
                self.part_label.set(f"共 {len(rows)} 个曲面壳，请选择")
                self.paint()
                self.note("按严格共边分件。多壳可能是嵌套内腔，请确认目标件，未自动合并。")
            if demo:
                self.review=source
                self.set_items(items)
                self.basis.set("两版复核快照  ·  PCB + 13 个器件" if source else "侧键 A / B  ·  下方尺寸可修改")
                if demo in self.examples:
                    self.basis.set(self.examples[demo]+"  ·  可编辑直线板框")
                self.gap.set("1.00" if source or demo in self.examples else "0.30")
                self.run()
        self.work(load,done,"读取曲面分件，保留原坐标…")

    def service(self):
        if self.busy or not self.row or not self.study:
            return
        from .ui_service import open_service
        demo_key=(self.path==self.samples/"curved/palm.stl" and self.row["ref"]=="侧键 SW1")
        open_service(self.app,study=self.study,ref=self.row["ref"],review=self.review,
                     board=self.row["board"],initial={"direction":"+X"} if demo_key else {})

    def load_demo(self,name):
        models=self.samples/"curved"
        if name in self.examples:
            models=models/"irregular"
        self.import_stl(models/(name+".stl"),"mm",name)

    def pick_example(self,event=None):
        i=self.samples_picker.current()
        if not self.busy and i>=0:
            self.load_demo(tuple(self.examples)[i])

    def rescan(self):
        if self.path:
            self.import_stl(self.path,self.units.get(),keep=True)

    def browse(self):
        path=filedialog.askopenfilename(parent=self.top,title="选择 STL，换源时清除旧配对",filetypes=[("STL","*.stl")])
        if path:
            self.import_stl(path,self.units.get())

    def choose_review(self):
        path=filedialog.askopenfilename(parent=self.top,title="关联两版复核",filetypes=[("共壳复核","review.json")])
        if path:
            self.review=Path(path).parent
            self.basis.set("关联两版  ·  "+self.review.name)
            self.editor_hint()
            self.changed()

    def choose_boxes(self):
        path=filedialog.askopenfilename(parent=self.top,title="读取毫米包络清单",filetypes=[("JSON","*.json")])
        if not path:
            return
        try:
            items=read_boxes(path)
            self.set_items(items)
            self.changed()
        except (ValueError,OSError,KeyError,TypeError) as exc:
            self.note(f"清单读取失败。{exc}",RED)

    def unbind(self):
        self.review=None
        self.basis.set("手动尺寸，例  - | 电池 | 0 0 5 15 20 10")
        self.set_items([])
        self.changed()

    def run(self):
        if self.busy or self.index is None or self.picker.current()<0:
            return
        self.reset_result()
        try:
            items=parse(self.text.get("1.0","end"))
        except ValueError as exc:
            self.note(exc,RED)
            return
        options=dict(part=self.picker.current()+1,index=self.index,expected_sha=self.index.sha,
                     items=items,review=self.review,gap=self.gap.get(),shift=[v.get() for v in self.shift])
        path,unit=self.path,self.units.get()
        self.work(lambda:analyse(path,unit,**options),self.done,"复查壳体拓扑并逐件检查实际三角面…")

    def done(self,study):
        self.study=study
        d=study.report
        order=("hit","inside","unknown","tight","touch","outside","clear")
        self.rows=sorted(d["rows"],key=lambda r:(order.index(r["state"]),r["margin_mm"] or 0))
        problems=len(self.rows)-d["counts"].get("clear",0)
        self.summary.set(f'共 {len(self.rows)} 项    /    待处理 {problems}    /    每面预留 {d["required_mm"]:.2f} mm')
        self.problems.set(False)
        self.navigation.clear()
        self.focus_row=False
        self.filter_rows()
        info=("异形板按外轮廓与板厚检查，内孔未扣除。"
              if any(r.get("outline_mm") for r in self.rows) else "仅校核给定包络与所选单壳。")
        self.note(info+"导出 3D 报告含壳体网格。"+
                  ("  原复核要求更高，已保留其最低预留。" if d["required_mm"]>d["requested_mm"] else ""))
        self.sync()

    def filter_rows(self):
        prior=self.row
        compact=len(self.rows)<=4
        self.table.master.pack_configure(expand=not compact)
        self.table.configure(height=min(4,max(2,len(self.rows))))
        self.table.delete(*self.table.get_children())
        selection=None
        for i,r in enumerate(self.rows):
            if self.problems.get() and r["state"]=="clear":
                continue
            values=[r["board"] or "共用", r["ref"],STATES[r["state"]]]
            values.extend(format_value(r[x]) for x in ("margin_mm","roof_z_mm","roof_delta_mm"))
            item=self.table.insert("","end",iid=str(i),values=values,tags=(r["state"],))
            if selection is None or r is prior:
                selection=item
        if selection is not None:
            self.table.selection_set(selection)
            self.table.see(selection)
            self.select()
        else:
            self.row=None
            self.details.set("")
            self.focus_title.set("当前没有需处理的包络。" if self.study else "等待检查")
            self.paint()
        self.sync()

    def select(self,event=None):
        sel=self.table.selection()
        if sel and self.study:
            self.row=r=self.rows[int(sel[0])]
            heading=(r["board"]+" 版    /    " if r["board"] else "")+r["ref"]+"    ·    "+STATES[r["state"]]
            self.focus_title.set(heading)
            self.focus_label.configure(foreground=PAINT[r["state"]])
            xyz="   ".join(f"{k} {v:.3f}" for k,v in zip("XYZ",center(r)))
            self.details.set(f'定位 {xyz} mm    ·    单面余量 {format_value(r["margin_mm"])} mm    ·    顶面差值 {format_value(r["roof_delta_mm"])} mm')
            self.paint()

    def set_plane(self,key):
        self.navigation.clear()
        self.focus_row=False
        self.plane=key
        for name,b in self.plane_buttons.items():
            choice(b,name==key)
        self.paint()

    def set_zoom(self,value):
        self.navigation.clear()
        self.magnification=min(32.,max(1.,value))
        self.focus_row=value>1
        self.paint()

    def folder(self):
        path=filedialog.askdirectory(parent=self.top,title="选择输出父目录",initialdir=str(self.output_parent.parent))
        if path:
            self.output_parent=Path(path)
            self.note("下次导出至 "+str(self.output_parent))

    def _destination(self,caption):
        return self.output_parent/(caption+"_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f"))

    def export(self):
        if self.study and not self.busy:
            target=self._destination("曲面试装")
            def saved(files):
                self.paths=files
                self.note("已导出 curve.json 和离线 3D 报告。点「查看报告」可转动、剖开和定位。",GREEN)
            study=self.study
            self.work(lambda:save(study,target),saved,"写入本地报告与几何数据…")

    def show(self):
        try:
            self.study.verify()
            os.startfile(self.paths["html"])
        except (ValueError,OSError) as exc:
            self.note(exc,RED)

    def extract(self):
        i=self.picker.current()
        if self.busy or i<0:
            return
        name=filedialog.asksaveasfilename(parent=self.top,defaultextension=".stl",filetypes=[("毫米 STL","*.stl")],
                                         title="新建毫米 STL，保留装配坐标",initialfile=f"part-{i+1:02}.stl")
        if name:
            self.work(lambda:export_part(self._fresh_part(i),name),
                      lambda _:self.note("已保存分件，坐标保留在原装配基准中，单位 mm。",GREEN),"复核拓扑、坐标和分件写回…")

    def _fresh_part(self,index):
        from .cohousing import digest
        if digest(self.path)!=self.index.sha:
            raise ValidationError("源模型已变化，请重新分件。")
        return self.index.choose(index+1)

    def frame(self):
        self.transfer(False)

    def crop(self):
        self.transfer(True)

    def transfer(self,crop):
        if self.busy or self.picker.current()<0 or (crop and not self.row):
            return
        i=self.picker.current()
        study=self.study
        row=self.row
        def make():
            if study:
                study.verify()
                mesh=study.mesh
            else:
                mesh=self._fresh_part(i)
            path,units,sha=self.path,self.index.units,self.index.sha
            if len(self.index.rows)>1:
                dest=self._destination("毫米分件")
                dest.mkdir(parents=True,exist_ok=False)
                path=dest/f"part-{i+1:02}.stl"
                sha=export_part(mesh,path)["sha256"]
                units="mm"
            box=None
            if crop:
                bounds=mesh["bounds_mm"]
                loc=center(row)
                size=[min(16.,max(8.,.6*(v-u)+3)) for u,v in zip(row["box"],row["box"][3:])]
                box=[max(bounds["min"][k]-.2,loc[k]-size[k]) for k in range(2)]
                box+=[bounds["min"][2]-.2]
                box+=[min(bounds["max"][k]+.2,loc[k]+size[k]) for k in range(2)]
                box+=[bounds["max"][2]+.2]
            return path,units,box,sha
        def show(data):
            from .ui_print import open_print
            page=open_print(self.app,source=data)
            if page:
                page.output_parent=self.output_parent/"局部试打"
        self.work(make,show,"复查源文件。多壳会在输出目录新建保留装配坐标的单件。")
