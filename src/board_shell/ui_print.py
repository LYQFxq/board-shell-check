"""Standalone or linked local print workspace. Computation never touches Tk."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import math
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from .ui_lifetime import finish_exit, watch
from .core import ValidationError, _number
from .cohousing import digest
from .trial import inspect_part, inspect_dxf
from .trial_export import save
from .trial_link import design, from_review, from_single
from .trial_report import title, seq, STATES, SIDES as CRITICAL
from .trial_wall import discover_wall, SIDE_NAMES
from .ui_print_actions import CanvasActions
from .ui_navigation import choice
from .ui_print_canvas import contours
from .ui_print_layout import build, TEAL, PALE
from .ui_theme import INK, MUTED, RED, AMBER, AMBER_BG, RED_BG, WASH

DEFAULTS = dict(rim="3.4",web="4.0",thickness="2.4",compensation="0.00",post_height="0",post_diameter="0")


def open_print(app, joint=None, *, source=None, mm_path=None):
    if app.busy or (joint and joint.busy):
        return None
    if getattr(app, "print_page", None):
        return app.print_page
    if joint and (not joint.result or joint.result["status"] != "pass" or
                  not joint.last or not joint.verify_current() or not joint.report_current()):
        return None
    page = app.print_page = PrintPage(app,joint)
    page.handoff=source
    page.mm_path=mm_path
    page.enter()
    return page


def _prepare(part):
    if part.mesh["format"]=="dxf":
        return part,None,"",[]
    try:
        wall = discover_wall(part)
        reason = ""
    except ValidationError as exc:
        wall = None
        reason = str(exc)
    return part,wall,reason,contours(part.mesh)


def _short(x):
    return f"{x:.6f}".rstrip("0").rstrip(".") or "0"


class PrintPage(CanvasActions):
    def __init__(self,app,joint):
        self.app,self.joint,self.top,self.px = app,joint,app.root,app._px
        self.output_parent = joint.output_parent if joint else app.project_root/"局部试打导出"
        self.default = app.project_root/"samples"/"cohousing"/"front-tray.stl"
        self.page = ttk.Frame(self.top,style="Ground.TFrame")
        self.part = self.trial = self.paths = self.proof = self.retry_stl = None
        self.walls,self.lines,self.manual,self.selected = {},[],[],set()
        self.controls = []
        self.upper,self.wall_selected=False,set()
        self.events = queue.Queue()
        self.busy = self.pending_scan = self.active = False
        self.updating = True
        self.yaw,self.pitch,self.zoom_scale = 205,38,1.
        self.mesh_zoom=1.
        self.center = self.paint_id = self.drag2 = self.drag3 = self.transform = None
        self.mode,self.view,self.layout = "frame","XY","both"
        def s(text=""):
            return tk.StringVar(self.top,text)
        self.status,self.filename,self.hint,self.count = s(),s("载入 STL"),s(),s("待选孔")
        self.title,self.detail,self.checks,self.box_size = s(),s(),s(),s()
        self.units,self.axis,self.level = s("mm"),s("Z"),s()
        self.wall_name,self.span = s("不带立板"),[s(),s()]
        self.lighten = tk.BooleanVar(self.top, True)
        self.allow_split = tk.BooleanVar(self.top, False)
        self.border = s("5")
        self.limits = [s("0") for _ in range(6)]
        self.dims = {key:s(val) for key,val in DEFAULTS.items()}
        build(self)
        for var in (*self.span,self.lighten,*self.dims.values()):
            watch(self.page, var, self.dirty_frame)
        for var in (*self.limits,self.allow_split):
            watch(self.page, var, self.dirty_crop)
        for var in (self.units,self.axis,self.level):
            watch(self.page, var, self.source_change)
        watch(self.page, self.wall_name, self.wall_change)
        self.updating = False

    def fit_height(self,height):
        compact=height<self.px(840)
        if compact==self.compact:
            return
        self.compact=compact
        p=self.px
        for row,x,y,small in ((self.sidebar,14,12,6),(self.body,12,12,6),
                              (self.source_line,17,7,4),(self.footer,16,9,4)):
            row.configure(padding=(p(x),p(small if compact else y)))
        for widget,spacing in self.air:
            widget.pack_configure(pady=(1 if p(100)<95 else p(2)) if compact else spacing)
        self.table.configure(style="Compact.Print.Treeview" if compact else "Print.Treeview")

    def enter(self):
        self.main_title = self.top.title()
        self.old_focus = self.top.focus_get()
        self.saved_layout = [(p,p.pack_info()) for p in self.top.pack_slaves()]
        for p,_ in self.saved_layout:
            p.pack_forget()
        self.page.pack(fill="both",expand=True)
        self.top.title("局部试打　·　"+self.main_title)
        self.active = True
        self.clear("正在读取模型…")
        if getattr(self,"handoff",None):
            incoming,self.handoff=self.handoff,None
            self.load_stl(*incoming[:2],handoff=incoming)
        elif getattr(self,"mm_path",None):
            self.load_stl(self.mm_path,"mm")
        elif self.joint:
            self.output_parent = self.joint.output_parent/"局部试打"
            self.load_review(self.joint.last)
        elif self.app.panel_path and self.app.panel and self.app.result and not self.app.dirty:
            self.load_current()
        elif self.app.panel_path and self.app.panel and self.app.panel_source_mode=="dxf":
            self.load_dxf(self.app.panel_path)
        elif self.app.stl_model and self.app.panel_path:
            opts = self.app.stl_options or {}
            self.load_stl(self.app.panel_path, opts.get("units","mm"), opts.get("axis","z"), opts.get("level_mm"))
        else:
            self.demo()

    def close(self):
        if self.busy or not self.active:
            return
        self.active = False
        if self.paint_id:
            self.top.after_cancel(self.paint_id)
        self.app.destroy_page(self.page)
        self.app.print_page=None
        for p,opts in self.saved_layout:
            p.pack(**opts)
        self.top.title(self.main_title)
        if self.joint:
            if self.joint.verify_current() and self.joint.last:
                self.joint.report_current()
        if self.old_focus and self.old_focus.winfo_exists():
            self.old_focus.focus_set()
        else:
            self.top.focus_set()

    def work(self,worker,done,text):
        if self.busy:
            return
        self.busy=True
        self.status.set(text)
        self.status_label.configure(foreground=MUTED)
        self.sync()
        self.bar.pack(side="top",fill="x",before=self.body)
        self.bar.start(12)
        events = self.events
        def run():
            try:
                events.put((True,worker()))
            except Exception as exc:
                events.put((False,str(exc) or type(exc).__name__))
        def poll():
            if not self.active:
                return
            try:
                success,value = events.get_nowait()
            except queue.Empty:
                self.top.after(35,poll)
                return
            self.bar.stop()
            self.bar.pack_forget()
            self.busy=False
            if finish_exit(self, success):
                return
            if success:
                done(value)
            else:
                self.warn(value)
            self.sync()
        try:
            threading.Thread(target=run,daemon=False).start()
        except (OSError,RuntimeError) as exc:
            events.put((False,str(exc)))
        self.top.after(35,poll)

    def demo(self):
        self.load_stl(self.default,"mm","z",None)

    def wall_sample(self):
        self.load_stl(self.app.project_root/"samples/trial/wall-openings.stl","mm","z",None)

    def choose_stl(self):
        path=filedialog.askopenfilename(parent=self.top,title="读取原件 STL（请核对源单位）",
            initialdir=(self.part.path.parent if self.part else self.default.parent),
            filetypes=[("机械输入","*.stl *.dxf"),("三角网格","*.stl"),("毫米图纸","*.dxf")])
        if path:
            if Path(path).suffix.lower()==".dxf":
                self.load_dxf(Path(path))
            else:
                self.load_stl(Path(path),self.units.get(),self.axis.get().lower(),None)

    def load_current(self):
        panel,path = self.app.panel,self.app.panel_path
        pcb,project,config=self.app.pcb,self.app.project_path,self.app.config
        mode=self.app.panel_source_mode
        opt=self.app.stl_options or {}
        def read():
            part=(inspect_dxf(path) if mode=="dxf" else
                  inspect_part(path,opt["units"],opt["axis"],opt["level_mm"]))
            return from_single(part,pcb,panel,config,project)
        self._load(read,path.name)

    def load_dxf(self,path):
        self._load(lambda:inspect_dxf(path),Path(path).name)

    def choose_review(self):
        path=filedialog.askopenfilename(parent=self.top,title="关联共壳导出的 review.json",
              initialdir=self.output_parent if self.output_parent.exists() else self.app.project_root,
              filetypes=[("共壳评审","review.json")])
        if path:
            if Path(path).name != "review.json":
                self.warn("请选择目录中的 review.json。")
                return
            self.load_review(Path(path).parent)

    def choose_output(self):
        path=filedialog.askdirectory(parent=self.top,title="输出父目录（程序会新建子目录）",
               initialdir=self.output_parent if self.output_parent.exists() else self.app.project_root)
        if path:
            self.output_parent=Path(path)
            self.status.set("导出到 "+self.output_parent.name+" 下的新目录。")

    def load_review(self,folder):
        root=Path(folder)
        self._load(lambda:from_review(root),root.name)

    def load_stl(self,path,unit="mm",axis="z",level=None,*,handoff=None):
        path = Path(path)
        def read():
            part=inspect_part(path,unit,axis,level)
            if handoff and part.mesh["source_sha256"]!=handoff[3]:
                raise ValidationError("模型在切换页面时发生变化，请返回曲面试装复核。")
            return part
        self._load(read,path.name,(path,unit,axis,level),handoff)

    def _load(self,read,name,stl=None,initial=None):
        if self.busy:
            return
        self.part = self.proof = self.transform = None
        self.retry_stl = stl[0] if stl else None
        if stl:
            self.updating=True
            self.units.set(stl[1])
            self.axis.set(stl[2].upper())
            self.level.set(_short(stl[3]) if stl[3] is not None else "")
            self.updating=False
        self.badge.configure(text="正在读取")
        self.walls,self.manual,self.selected = {},[],set()
        self.upper,self.wall_selected=False,set()
        self.pending_scan=False
        self.filename.set(name)
        self.table.delete(*self.table.get_children())
        self.count.set("正在识别")
        self.clear("读取网格和定位孔…")
        self.paint_plan()
        def finish(data):
            part,wall,reason,self.lines = data
            self.part = part
            linked=bool(part.reference)
            self.filename.set(part.path.name+"    ·    "+str(len(part.holes))+" 个圆孔")
            self.badge.configure(text="当前 PCB 已关联" if linked and part.reference.project else
                "两版 PCB 已关联" if linked else
                "二维 DXF" if part.mesh["format"]=="dxf" else "示例外壳" if part.path==self.default else "独立 STL")
            self.updating=True
            self.units.set(part.mesh["declared_units"])
            self.axis.set(part.axis.upper())
            self.level.set(_short(part.level))
            if wall:
                self.walls["front"]=wall
                self.wall_selected={h.label for h in wall.bores}
            self.wall_name.set(SIDE_NAMES["front"] if wall else "不带立板")
            self.auto_span()
            self.set_box_values(part.bounds)
            self.allow_split.set(False)
            self.lighten.set(True)
            self.reset_dims()
            self.updating=False
            self.selected = set(part.suggested)
            self.center=None
            self.plan_nav.clear()
            self.set_layout("both")
            self.change_mode("frame")
            self.refresh_table()
            if initial and initial[2] is not None:
                self.change_mode("crop")
                self.use_box(initial[2])
                self.clear("已定位到曲面校核点，保留全深度。请核对三轴范围，确认后再裁切。")
                self.sync()
            elif self.selected and len(self.selected)<len(part.holes):
                self.clear(part.selection_hint)
            elif self.selected:
                self.generate()
            else:
                message = (part.selection_hint if part.holes else
                          " ".join(part.notes) or reason or "可直接框选原件。")
                self.clear(message)
                self.detail.set(message)
        self.work(lambda:_prepare(read()),finish,"正在检查网格、截面圆孔与立板…")

    def rescan(self):
        if self.busy:
            return
        if self.retry_stl:
            height = self.level.get().strip()
            try:
                level = _number(height,"截面") if height else None
            except ValueError as exc:
                self.warn(str(exc))
                return
            self.load_stl(self.retry_stl,self.units.get(),self.axis.get().lower(),level)
        elif self.part and self.part.reference and self.part.reference.project:
            self.load_current()
        elif self.part and self.part.reference:
            self.load_review(self.part.path.parent)
        elif self.part and self.part.mesh["format"]=="dxf":
            self.load_dxf(self.part.path)

    def source_change(self,*_):
        if self.updating or self.busy or not self.part:
            return
        self.pending_scan=True
        self.clear("截面或单位已改变，请重新识别。截面留空时自动选择。")
        self.sync()

    @property
    def points(self):
        return list(self.part.holes if self.part else ())+self.manual

    @property
    def visible_points(self):
        return self.current_wall().bores if self.upper and self.current_wall() else self.points

    @property
    def active_set(self):
        return self.wall_selected if self.upper else self.selected

    def switch_face(self):
        if not self.current_wall() or self.busy:
            return
        self.upper=not self.upper
        self.center=None
        self.plan_nav.clear()
        if self.layout=="mesh":
            self.set_layout("both")
        self.hint.set("只切换立板圆孔，其他开口保留　·　高度相对底板上表面　·　从外侧看" if self.upper else
                      "点孔切换选取　·　拖框选一组　·　Shift + 单击加孔　·　滚轮缩放")
        self.refresh_table()
        self.orient(0 if self.upper else None)
        self.sync()

    def refresh_table(self):
        if not self.part:
            return
        visible,chosen=self.visible_points,self.active_set
        self.count.set(("立孔" if self.upper else "选孔")+f"   {len(chosen)} / {len(visible)}")
        for col,k in zip(("u","v"),self.part.axes[:2]):
            self.table.heading(col,text=("沿壁 U" if col=="u" else "高度") if self.upper else "XYZ"[k])
        keep = {h.label for h in visible}
        for iid in self.table.get_children():
            if iid not in keep:
                self.table.delete(iid)
        for h in visible:
            yes=h.label in chosen
            height=h.v-self.current_wall().floor if self.upper else h.v
            vals=(("已选 " if yes else "     ")+h.label,f"{h.u:.3f}",f"{height:.3f}",f"{h.diameter:.3f}")
            if not self.table.exists(h.label):
                self.table.insert("","end",iid=h.label)
            self.table.item(h.label,values=vals,tags=("on" if yes else "off",))
        self.paint_plan()

    def selection_changed(self):
        self.refresh_table()
        count=len(self.selected)
        self.clear("选择 1 至 4 孔后生成。" if not 1 <= count <= 4 else "孔组已更新，按 Ctrl + Enter 生成并核验。")
        self.sync()

    def toggle(self,key):
        if not self.busy and self.part and not self.pending_scan:
            self.active_set.symmetric_difference_update([key])
            self.selection_changed()
            if self.table.exists(key):
                self.table.see(key)

    def select_all(self):
        if not self.busy:
            self.active_set.clear()
            self.active_set.update(h.label for h in self.visible_points)
            self.selection_changed()

    def select_none(self):
        if not self.busy:
            self.active_set.clear()
            self.selection_changed()

    def change_mode(self,which):
        if self.busy:
            return
        self.mode=which
        self.upper=False
        self.refresh_table()
        self.frame_fields.pack_forget()
        self.crop_fields.pack_forget()
        if which=="frame":
            self.frame_fields.pack(fill="both",expand=True)
            self.hint.set("点孔切换选取　·　拖框选一组　·　Shift + 单击加孔　·　滚轮缩放")
        else:
            self.crop_fields.pack(fill="both",expand=True)
            self.hint.set("拖框确定范围　·　换视图调整深度　·　滚轮缩放　·　右图拖动旋转")
            self.update_size()
        if self.layout=="mesh":
            self.set_layout("both")
        self.center=None
        self.plan_nav.clear()
        self.paint_plan()
        self.clear("选择孔位后生成，手工孔不会替换识别结果。" if which=="frame" else "框选或输入范围，再生成原件局部试件。")
        self.sync()

    def change_view(self,key):
        self.view=key
        self.center=None
        self.plan_nav.clear()
        self.paint_plan()
        self.sync()

    def set_layout(self,key):
        self.layout=key
        for i,(name,canvas) in enumerate((("plan",self.plan),("mesh",self.model))):
            visible=key in (name,"both")
            self.canvas_wrap.columnconfigure(i,weight=int(visible),uniform="views" if visible else "")
            if visible:
                canvas.grid()
            else:
                canvas.grid_remove()
        self.sync()

    def current_side(self):
        return next((k for k,val in SIDE_NAMES.items() if val==self.wall_name.get()),None)

    def current_wall(self):
        return self.walls.get(self.current_side())

    def wall_change(self,*_):
        if self.updating or self.busy or not self.part:
            return
        side,part=self.current_side(),self.part
        self.upper=False
        self.wall_selected={h.label for h in self.current_wall().bores} if self.current_wall() else set()
        self.refresh_table()
        self.hint.set("点孔切换选取　·　拖框选一组　·　Shift + 单击加孔　·　滚轮缩放")
        self.clear("立板已改变，请重新生成。")
        self.auto_span()
        if side and side not in self.walls:
            def accept(wall):
                self.walls[side]=wall
                self.wall_selected={h.label for h in wall.bores}
                self.auto_span()
                self.clear(f"识别到 {len(wall.openings)} 处开口。请核对立板范围与方向。")
                self.paint_plan()
            self.work(lambda:discover_wall(part,side),accept,"正在提取立板轮廓并复查厚度…")
        self.paint_plan()
        self.sync()

    def auto_span(self):
        prior=self.updating
        self.updating=True
        wall=self.current_wall()
        self.span_label.configure(text="Y 范围" if self.current_side() in ("left","right") else "X 范围")
        for i,var in enumerate(self.span):
            var.set(_short(wall.span[i]) if wall else "")
        self.updating=prior
        if not prior:
            self.dirty_frame()

    def reset_dims(self):
        for k,value in DEFAULTS.items():
            self.dims[k].set(value)
        if self.part and self.part.reference and self.part.reference.standoff:
            self.dims["post_height"].set(_short(self.part.reference.standoff))

    def dirty_frame(self,*_):
        if not self.updating and self.mode=="frame" and not self.busy:
            self.clear("尺寸已改变，请重新生成。")
            self.paint_plan()
            self.sync()

    def dirty_crop(self,*_):
        if not self.updating and self.mode=="crop" and not self.busy:
            self.clear("范围已改变，请重新生成。")
            self.paint_plan()
            self.update_size()
            self.sync()

    def get_box(self):
        vals=[_number(v.get(),"坐标") for v in self.limits]
        if any(abs(v)>1.e7 for v in vals) or any(vals[k]>=vals[k+3] for k in range(3)):
            raise ValidationError("请核对三轴范围，起点需小于终点。")
        return vals

    def set_box_values(self,values):
        old=self.updating
        self.updating=True
        for v,n in zip(self.limits,values):
            v.set(_short(n))
        self.updating=old

    def use_box(self,values):
        if not self.busy:
            self.set_box_values(values)
            self.dirty_crop()

    def update_size(self):
        try:
            vals=self.get_box()
            self.box_size.set("选区　"+seq([b-a for a,b in zip(vals,vals[3:])],digits=2)+" mm")
        except ValueError:
            self.box_size.set("请核对起止范围")

    def full_box(self):
        if self.part:
            self.use_box(self.part.bounds)

    def by_holes(self):
        if not self.part:
            return
        try:
            margin = _number(self.border.get(),"外扩")
            if margin < 0:
                raise ValidationError("外扩需为非负数。")
            points = [h for h in self.part.holes if h.label in self.selected]
            if not points:
                raise ValidationError("请先在骨架页选择模型上的孔。")
            b=list(self.part.bounds)
            for axis,k in enumerate(self.part.axes[:2]):
                b[k]=max(b[k],min(h.xy[axis]-h.diameter/2-margin for h in points))
                b[k+3]=min(b[k+3],max(h.xy[axis]+h.diameter/2+margin for h in points))
            self.use_box(b)
        except ValidationError as exc:
            self.warn(str(exc))

    def front_box(self):
        if not self.part:
            return
        if self.part.reference and self.part.reference.preset:
            self.use_box(self.part.reference.preset)
        elif "front" in self.walls and not self.part.holes:
            self.warn("前排未识别到底孔，请手工框选立板或调整截面重新识别。")
        elif "front" in self.walls:
            wall = self.walls["front"]
            first = min(p.v for p in self.part.holes)
            row=[p for p in self.part.holes if p.v-first < 1.]
            pad=max(5.,max(p.diameter/2+2 for p in row))
            points=[p.u for p in row]+[u for opening in wall.openings for u,z in opening]
            self.use_box([max(wall.lo,min(points)-pad),wall.outer,self.part.bounds[2],
                          min(wall.hi,max(points)+pad),min(first+max(6.,pad),self.part.bounds[4]),wall.top])
        else:
            self.warn("未识别到前立板，请手工框选。")

    def sync(self):
        ready=bool(self.part and not self.pending_scan and not self.busy)
        for widget in self.controls:
            widget.state(["disabled"] if self.busy else ["!disabled"])
            if isinstance(widget,ttk.Combobox):
                widget.state(["readonly"])
        def enable(widget,ok):
            widget.state(["!disabled"] if ok and not self.busy else ["disabled"])
        flat = self.part and self.part.mesh["format"]=="dxf"
        enable(self.wall_box,ready and not flat and self.part.axis=="z")
        enable(self.modes["crop"],ready and not flat)
        for widget in self.source_inputs:
            enable(widget,not (self.part and self.part.reference) and not flat)
        for widget in (*self.range_entries,*self.post_fields,self.auto_button,self.relief_box):
            enable(widget,ready and self.current_wall())
        for group,state in ((self.modes,self.mode),(self.views,self.view),(self.layouts,self.layout)):
            for key,button in group.items():
                choice(button, key==state)
        enable(self.scan_button,self.part or self.retry_stl)
        enable(self.remove_button,self.manual and ready and not self.upper)
        enable(self.add_button,ready and not self.upper)
        enable(self.face_button,ready and self.current_wall())
        total=len(self.current_wall().bores) if self.current_wall() else 0
        self.face_button.configure(text="返回底孔" if self.upper else
                                   f"立孔 {len(self.wall_selected)}/{total}" if total else "查看立板")
        eligible = self.mode=="crop" or (1<=len(self.selected)<=4 and (not self.current_side() or self.current_wall()))
        enable(self.generate_button,ready and eligible)
        enable(self.export_button,ready and self.trial)
        enable(self.open_button,ready and self.paths)
        enable(self.dir_button,ready and self.paths)
        self.generate_button.configure(text=("生成骨架并核验" if self.mode=="frame" else "裁切原件并核验")+"    Ctrl+Enter")

    def clear(self,text):
        self.trial=self.paths=self.proof=None
        if hasattr(self, "trial_preview"):
            self.trial_preview.clear()
        if self.upper or self.pending_scan:
            self.paint_plan()
        self.title.set("按孔生成骨架" if self.mode=="frame" else "按范围裁切原件")
        self.measures.configure(foreground=TEAL)
        self.state_badge.configure(text="待生成",bg=AMBER_BG,fg=AMBER)
        self.status_label.configure(foreground=MUTED)
        self.status.set(text)
        if self.mode=="frame":
            self.detail.set("底孔　"+("、".join(h.label for h in self.points if h.label in self.selected) or "暂无")+
                            (("　　立孔　"+("、".join(sorted(self.wall_selected)) or "未选")) if self.current_wall() and self.current_wall().bores else ""))
            self.checks.set("单孔环　·　双孔试条　·　三孔 Y 形　·　四孔 X 形")
        else:
            self.detail.set("选区仅保留原件材料，切口会自动封闭。")
            self.checks.set("只核验选区内的完整孔和有效参考截面。")
        self.request_mesh()
        self.export_button.state(["disabled"])

    def warn(self,message):
        self.clear(str(message))
        if not self.part:
            self.count.set("待识别")
            self.badge.configure(text="待重试" if self.retry_stl else "未关联")
        self.state_badge.configure(text="需调整",fg=RED,bg=RED_BG)
        self.status_label.configure(foreground=RED)
        self.detail.set(str(message))
        self.sync()

    def _guard(self):
        if self.joint and self.part and self.part.reference and self.part.path.parent==self.joint.last:
            pair=self.joint.pair
            source=self.joint.last
            files=dict(self.joint.report_hashes)
            def check():
                pair.verify()
                if any(digest(source/name)!=h for name,h in files.items()):
                    raise ValidationError("共壳复核资料已改变，请返回共壳页重新读取。")
            return check
        return None

    def generate(self):
        if not self.part or self.busy or self.pending_scan:
            return
        part,guard=self.part,self._guard()
        try:
            if self.mode=="crop":
                kwargs=dict(mode="crop",box=self.get_box(),allow_split=self.allow_split.get())
            else:
                names=[h.label for h in self.points if h.label in self.selected]
                kwargs=dict(mode="frame",selected=names,manual=tuple(self.manual),
                            **{k:_number(v.get(),"骨架尺寸") for k,v in self.dims.items()
                               if self.current_side() or not k.startswith("post_")})
                if self.current_side():
                    if not self.current_wall():
                        raise ValidationError("此侧没有可用的直壁，请选择其他立板或不带立板。")
                    kwargs.update(mode="upright",side=self.current_side(),lighten=self.lighten.get(),
                                  wall_holes=sorted(self.wall_selected),
                                  span=[_number(n.get(),"立板范围") for n in self.span])
        except ValueError as exc:
            self.warn(str(exc))
            return
        self.clear("正在生成试件并回读…")
        def compute():
            if guard:
                guard()
            value=design(part,**kwargs)
            if guard:
                guard()
            return value
        self.work(compute,self.ready,"正在从最终 STL 重算尺寸、开口与孔距…")

    def ready(self,trial):
        self.trial=trial
        self.mesh_nav.clear()
        self.drag3=None
        self.paths=self.proof=None
        r=trial.report
        caution=bool(r["unverified"] or any(b["status"]!="within" for b in r["boards"].values())
                     or any(not b["within"] for b in r.get("front",{}).get("boards",{}).values()))
        outside=any(b["status"]=="outside" for b in r["boards"].values()) or any(
            not b["within"] for b in r.get("front",{}).get("boards",{}).values())
        self.title.set(title(r)+"　·　"+f'{r["volume_mm3"]/1000:.2f} cm³')
        self.state_badge.configure(text="有未核项" if caution else "单件闭合 · 已回读",
                                  fg=AMBER if caution else TEAL,bg=AMBER_BG if caution else PALE)
        if outside:
            self.state_badge.configure(text="超限 · 需复核",fg=RED,bg=RED_BG)
        vals=[f'{len(r["holes"])} 孔']
        if r["holes"]:
            diam=sorted({round(h["measured_diameter_mm"],3) for h in r["holes"]})
            vals.append("Ø "+" / ".join(f"{x:.3f}" for x in diam))
        if r["pairs"]:
            diagonals=[p for p in r["pairs"] if p["diagonal"]]
            vals.append(f'{len(r["pairs"])} 组孔距')
            if diagonals:
                vals.append("对角 "+" / ".join(f'{p["measured_mm"]:.3f}' for p in diagonals))
            else:
                vals.append(" / ".join(f'{p["measured_mm"]:.3f}' for p in r["pairs"]))
        if "upright" in r:
            vals.append(f'立板高 {r["upright"]["height_mm"]:.2f}')
            if r["upright"]["post_count"]:
                vals.append(f'柱高 {r["upright"]["post_height_mm"]:.2f}')
            if r["upright"]["measured_bores"]:
                vals.append("立孔 "+" / ".join(h["label"] for h in r["upright"]["measured_bores"]))
        self.detail.set("尺寸 mm　　"+"　·　".join(vals))
        if r["boards"]:
            links=[f'{k} · {len(b["rows"])} 孔 · {STATES[b["status"]]}' for k,b in r["boards"].items()]
            for board in r["boards"].values():
                if board["status"]=="outside":
                    worst=max(board["rows"],key=lambda h:h["distance_mm"])
                    links.append(f'{worst["label"]} 偏差 {worst["distance_mm"]:.3f} mm')
            if "front" in r:
                front=r["front"]["boards"]
                links.append("窗边余量 "+" / ".join(f'{k} {CRITICAL[b["critical"]]} {b["gap_mm"]:.2f}' for k,b in front.items())+" mm")
            self.checks.set("　".join(links))
        elif r["unverified"]:
            self.checks.set("　".join(r["unverified"]))
        else:
            info="未关联 PCB　·　只核验所选数字几何"
            if "upright" in r:
                info+=f'　·　保留 {r["upright"]["opening_count"]} 处原开口'
            self.checks.set(info)
        self.measures.configure(foreground=RED if outside else AMBER if caution else TEAL)
        self.paint_plan()
        note="　".join(r["unverified"] or self.part.notes)
        if outside:
            self.status_label.configure(foreground=RED)
            note="已发现超限。请查看孔位或前窗净距，试件仅供定位问题。"
        self.status.set(note or "STL 已回读。未核定实际打印尺寸、强度或整机干涉。")
        if self.layout=="plan":
            self.set_layout("both")
        self.orient(0 if self.upper else None)
        self.sync()

    def export(self):
        if self.busy or not self.trial or self.pending_scan:
            return
        part,trial,guard = self.part,self.trial,self._guard()
        destination = self.output_parent/(datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+trial.report["shape"])
        def write():
            paths=save(part,trial,destination,guard)
            return paths,{k:digest(path) for k,path in paths.items()}
        def done(result):
            self.paths,self.proof=result
            self.status.set("已导出 "+self.paths["stl"].name+" 和核验单　·　"+destination.name)
            self.status_label.configure(foreground=TEAL)
        self.work(write,done,"核对源文件，重算并回读落盘 STL…")

    def show(self,folder=False):
        if not self.paths or self.busy:
            return
        try:
            if any(digest(path)!=self.proof[k] for k,path in self.paths.items()):
                raise ValidationError("导出内容发生变化，未打开。请重新生成。")
            os.startfile(self.paths["stl"].parent if folder else self.paths["html"])
        except (ValueError,OSError) as exc:
            self.warn(str(exc))
