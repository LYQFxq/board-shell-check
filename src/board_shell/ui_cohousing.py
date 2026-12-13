"""One native child of the board-shell workspace. All Tk operations run on its event thread."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

from .cohousing import load_study, capture, analyse, digest
from .core import ValidationError
from .input_guard import read_object
from .shared_export import publish
from .shared_view import interval, number, return_hint
from .window_icons import install_window_icons
from .ui_cohousing_layout import build, display


def open_study(app, *, visible=True):
    previous = getattr(app,"joint_window",None)
    if previous and previous.top.winfo_exists():
        if visible:
            previous.top.deiconify()
            previous.top.lift()
        return previous
    window = JointWindow(app)
    app.joint_window = window
    if visible:
        window.top.transient(app.root)
        window.top.deiconify()
        window.top.grab_set()
        window.read_button.focus_set()
    return window


class JointWindow:
    def __init__(self,app):
        self.app = app
        top = self.top = tk.Toplevel(app.root)
        top.withdraw()
        top.title("两版板共用外壳　·　钣金协同工作台　/　板壳校核")
        top.protocol("WM_DELETE_WINDOW",self.close)
        top.geometry(app.display["geometry"])
        top.minsize(app.display["min_width"],app.display["min_height"])
        try:
            top.iconbitmap(str(app.project_root/"assets"/"workbench.ico"))
        except tk.TclError:
            pass
        self.icons = install_window_icons(top,app.project_root/"assets"/"workbench.ico")
        self.events = queue.Queue()
        self.pair = self.result = self.last = self.study = None
        self.busy = self.updating = False
        self.pending = None
        self.default = app.project_root/"samples/cohousing/study.json"
        self.case = self.default
        self.output_parent = app.project_root/"共壳导出"
        self.workspace = getattr(app,"joint_runtime",app.runtime_dir/"cohousing")
        self.cli = app.exe_var.get()
        self.controls = []
        self.names = {}
        self.lock = tk.StringVar(top,"free")
        self.extra = tk.StringVar(top,"0.20")
        self.cap = tk.StringVar(top,"")
        self.variant = tk.StringVar(top,"offset")
        self.summary = tk.StringVar(top)
        self.reverse = tk.StringVar(top)
        self.detail = tk.StringVar(top)
        self.status = tk.StringVar(top)
        self.diff = tk.StringVar(top)
        self.choices = {}
        build(self)
        for var in (self.lock,self.extra,self.cap):
            var.trace_add("write",self.changed)
        self.variant.trace_add("write",self.select_variant)
        self.select_case(self.default)

    def close(self):
        if self.busy:
            self.status.set("正在完成本次读取或导出，结束后可关闭。")
            return
        if self.pending:
            self.top.after_cancel(self.pending)
        self.top.destroy()
        self.app.joint_window = None

    def select_case(self,path):
        if self.busy:
            return
        self.updating = True
        try:
            self.case = Path(path)
            if self.case.stat().st_size>1024*1024:
                raise ValidationError("请选择小于 1 MB 的共壳案例。")
            variants = read_object(self.case.read_bytes(),"案例").get("variants")
            if not isinstance(variants,dict) or not variants or not all(k.strip() for k in variants):
                raise ValidationError("未提供改版列表 variants。")
            self.variant_box["values"] = tuple(variants)
            self.variant.set(next(iter(variants)))
        except (ValueError,OSError) as exc:
            self.variant_box["values"] = ()
            self.variant.set("")
            self.study = None
            self.reset(str(exc))
            return
        finally:
            self.updating = False
        self.select_variant()

    def select_variant(self,*_):
        if self.updating or self.busy:
            return
        self.updating = True
        try:
            self.study = load_study(self.case,self.variant.get())
            self.lock.set("free")
            self.cap.set("")
            self.extra.set(number(self.study.reserve,8))
            self.reset("切换改版会恢复案例输入。请确认两版文件，保存 EDA 工程后开始读取。")
        except (ValueError,OSError) as exc:
            self.study = None
            self.reset(str(exc))
        finally:
            self.updating = False

    def binding_text(self):
        if not self.study:
            return "请先选择有效案例。"
        study = self.study
        reg = study.registration
        rows = [f"A · PCB {study.ids[0]}     B · PCB {study.ids[1]}",
                f'板原点在壳内 ({number(reg["origin_x"])}, {number(reg["origin_y"])}) mm，板轴与壳轴同向。',
                f'孔心容差 {number(reg["tolerance_mm"],6)} mm，板边数值容差 {number(reg["edge_tolerance_mm"],6)} mm。',
                f'前壁最小留边 {number(study.edge)} mm，前方为 −Y。',""]
        for i,(name,identity) in enumerate(zip(("左前","右前","左后","右后"),study.mounts)):
            target = "对应壳体"+name+"孔"
            if self.pair:
                hole = self.pair.panel["holes"][i]
                target = f'{hole["id"]}  ({number(hole["x"])}, {number(hole["y"])})'
            rows.append(f"{name}　{identity}  →  {target}")
        rows.extend(["","原始输入",*(str(p) for p in study.sources()),"","确认定位孔配对和装配原点后再试装。未做自动拟合。"])
        return "\n".join(rows)

    def bindings(self):
        self.verify_current()
        messagebox.showinfo("共用基准与孔位配对",self.binding_text(),parent=self.top)
        self.verify_current()

    def choose(self,key):
        if self.busy:
            return
        if key=="folder":
            p = filedialog.askdirectory(parent=self.top,title="选择共壳导出位置，自动新建时间目录")
            if not self.verify_current():
                return
            if p:
                self.output_parent = Path(p)
                self.status.set("导出位置　"+str(self.output_parent))
            return
        ext = {"case":"json","A":"eprj3","B":"eprj3","shell":"stl","assembly":"json","cli":"exe"}[key]
        p = filedialog.askopenfilename(parent=self.top,title="选择本地文件 · "+key,
                        filetypes=[(ext.upper(),"*."+ext)],initialdir=str(self.case.parent))
        if not p:
            self.verify_current()
            return
        if key=="case":
            self.select_case(p)
            return
        if key=="cli":
            self.cli = p
        elif not self.study:
            return
        elif key in ("A","B"):
            projects = list(self.study.projects)
            projects[int(key=="B")] = Path(p)
            self.study = replace(self.study,projects=tuple(projects))
        else:
            self.study = replace(self.study,**{key:Path(p)})
        self.reset("输入已更换。沿用案例的板号、孔号与原点，请确认后重新读取。")

    def reset(self,message):
        if self.pending:
            self.top.after_cancel(self.pending)
            self.pending = None
        self.pair = self.result = self.last = None
        self.status.set(message)
        self.summary.set("待比较两版")
        self.reverse.set("读取后显示可用布局区间与最小回调量。")
        self.diff.set("从原生工程读取元件、引脚、板框与安装基准")
        self.detail.set("两版板共用一份壳体和一套装配条件。仅在两版复核通过时生成试件。")
        paths = {"case":self.case,"cli":Path(self.cli) if self.cli else None}
        if self.study:
            paths.update(A=self.study.projects[0],B=self.study.projects[1],
                         shell=self.study.shell,assembly=self.study.assembly)
        for key,var in self.names.items():
            p = paths.get(key)
            var.set((p.parent.name+" / "+p.name) if p else "请选择")
        self.sync()

    def sync(self):
        for button in self.controls:
            button.state(["disabled"] if self.busy else ["!disabled"])
        self.variant_box.state(["readonly"])
        if not self.study:
            for button in self.source_buttons:
                button.state(["disabled"])
        if not self.study or not self.cli:
            self.read_button.state(["disabled"])
        if not self.result or self.busy:
            self.save_button.state(["disabled"])
        if not self.last or self.busy:
            self.open_button.state(["disabled"])
            self.dir_button.state(["disabled"])
        display(self)

    def options(self):
        try:
            reserve = float(self.extra.get())
            cap = float(self.cap.get()) if self.cap.get().strip() else None
        except ValueError:
            raise ValidationError("请用毫米数字填写每侧预留。窗宽上限可留空。") from None
        if not 0<=reserve<1e5 or (cap is not None and not 0<cap<1e5):
            raise ValidationError("附加预留须为非负数，宽度上限须为正数或留空，单位 mm。")
        return {"lock":self.lock.get(),"reserve":reserve,"max_width":cap}

    def changed(self,*_):
        if self.updating or self.busy:
            return
        self.result = self.last = None
        if self.pending:
            self.top.after_cancel(self.pending)
        self.sync()
        self.pending = self.top.after_idle(self.recompute)

    def verify_current(self):
        if self.pair:
            try:
                self.pair.verify()
            except (ValueError,OSError) as exc:
                self.reset(str(exc)+" 请重新读取。")
                return False
        return True

    def recompute(self):
        self.pending = None
        try:
            params = self.options()
        except ValidationError as exc:
            self.invalid(str(exc))
            return
        if self.pair is None:
            self.reset("参数已更新。读取原生工程后比较所有限制。")
            return
        if not self.verify_current():
            return
        try:
            self.result = analyse(self.pair,**params)
        except (ValueError,ArithmeticError,KeyError,TypeError) as exc:
            self.invalid(str(exc))
            return
        self.describe()
        self.sync()

    def invalid(self,message):
        self.result = self.last = None
        self.summary.set("等待修正")
        self.detail.set(message)
        self.reverse.set("当前输入无法计算。")
        self.status.set(message)
        self.sync()

    def accept_pair(self,pair):
        self.pair = pair
        self.last = None
        self.recompute()

    def describe(self):
        result = self.result
        selected = result["selected"]
        ref = result["limits"]["ref"]
        b = result["limits"]["boards"]["B"]
        self.reverse.set(f"原窗允许 X　{interval(b['anchor_x_range'])}　　Y　{interval(b['anchor_y_range'])}　　{return_hint(b)}")
        changes = result["changes"]
        change = next((t for t in changes["changed"] if t["ref"]==ref),None)
        text = "无目标位姿变更" if not change else (
            f'{ref}　ΔX {number(change["dx_mm"],5)}　ΔY {number(change["dy_mm"],5)}　Δ角 {number(change["angle_deg"])}°')
        self.diff.set(text+f'　·　保留孔 {changes["mounts_kept"]}/4　·　引脚 {changes["pin_count"]} 个')
        if result["status"]=="pass":
            w = selected["window"]
            self.summary.set(f'共用窗宽 {number(selected["width_mm"])} mm　·　中心偏移 {number(selected["center_shift_mm"])} mm')
            heights = result["heights"]
            zone = "".join(f'　{z["id"]} 下方 {number(z["max_height_mm"])}' for z in heights["zones"])
            self.detail.set(f'开口 X　{interval([w[0],w[2]])}　　名义限高 {number(heights["nominal_lid_limit_mm"])}{zone} mm')
            self.status.set("A、B 计算通过。导出时重新读取改版网格与图纸，保留前排两个定位孔。")
        else:
            self.summary.set("已拦截　·　"+selected["name"])
            self.detail.set("　".join(result["reasons"][:2]))
            self.status.set("可保存诊断。请检查所选约束，未通过时不生成试件或改版壳体。")

    def run(self):
        if self.busy or not self.study or self.app.busy:
            return
        try:
            self.options()
        except ValidationError as exc:
            self.invalid(str(exc))
            return
        self.reset("准备只读工程副本…")
        s,cli,workspace = self.study,self.cli,self.workspace
        q = self.events
        self.start("read",lambda:capture(s,cli,workspace,lambda line:q.put(("status",line))))

    def save(self):
        if self.busy or not self.result:
            return
        result,pair = self.result,self.pair
        dest = self.output_parent/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.status.set("复核工程与壳体版本，回读本次输出…")
        self.last = None
        def export():
            summary = publish(pair,result,dest)
            files = dict(summary["files"])
            for name in ("review.json","共壳设计评审.html"):
                files[name] = digest(dest/name)
            return summary, dest, files
        self.start("save",export)

    def start(self,action,work):
        self.busy = True
        self.sync()
        self.meter.start(12)
        q = self.events
        def perform():
            try:
                q.put((action,work()))
            except Exception as exc:
                q.put(("error",str(exc) or type(exc).__name__))
        try:
            threading.Thread(target=perform,daemon=False).start()
        except (RuntimeError,OSError) as exc:
            self.busy = False
            self.meter.stop()
            self.reset("后台任务未启动，请重试。"+str(exc))
            return
        self.top.after(45,self.poll)

    def poll(self):
        while True:
            try:
                event,data = self.events.get_nowait()
            except queue.Empty:
                self.top.after(45,self.poll)
                return
            if event=="status":
                self.status.set(str(data))
                continue
            self.busy = False
            self.meter.stop()
            if event=="read":
                self.accept_pair(data)
            elif event=="save":
                summary,self.last,self.report_hashes = data
                self.status.set("已回读并保存试件与两版复核。" if summary["status"]=="pass" else "已保存诊断，未生成模型。")
                self.sync()
            else:
                self.reset(data+" 请核对输入后重新读取。")
            return

    def show(self,folder=False):
        if not self.last or self.busy or not self.verify_current():
            return
        try:
            if any(digest(self.last/name)!=h for name,h in self.report_hashes.items()):
                raise ValidationError("评审文件或试件已改变。")
        except (OSError,ValidationError) as exc:
            self.last = None
            self.status.set(str(exc)+" 请重新导出到新目录。")
            self.sync()
            return
        try:
            os.startfile(self.last if folder else self.last/"共壳设计评审.html")
        except OSError as exc:
            self.status.set(str(exc))
