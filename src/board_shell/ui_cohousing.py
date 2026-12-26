"""Single-window joint design page. All Tk operations run on its event thread."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path
import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, ttk

from .ui_lifetime import finish_exit
from .cohousing import load_study, capture, analyse, digest
from .core import ValidationError
from .ui_navigation import choice
from .input_guard import read_object
from .shared_export import publish
from .shared_view import interval, number, return_hint
from .ui_cohousing_layout import build, display
from .ui_cohousing_split import layout, resize
from .joint_clearance import critical, measure_text, limit_text


def open_study(app, *, visible=True):
    if app.busy:
        return None
    window = getattr(app,"joint_window",None)
    if window is None:
        window = app.joint_window = JointWindow(app)
    window.enter(visible)
    return window


class JointWindow:
    def __init__(self,app):
        self.app = app
        top = self.top = app.root
        self.page = ttk.Frame(top,style="Ground.TFrame")
        self.active = False
        self.print_after_save = False
        self.layout_after_save = False
        self.service_after_save = False
        self.bench_after_save = False
        self.pinned = False
        self.main_cli = app.exe_var.get()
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
        self.variant_name = tk.StringVar(top,"")
        self.view = "B"
        self.selection = None
        self.previous_view = "B"
        self.action = ""
        self.adjusted = False
        self.variants = []
        self.selector_names = []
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

    def enter(self,visible):
        if self.active:
            return
        self.main_title = self.top.title()
        self.saved_layout = [(p,p.pack_info()) for p in self.top.pack_slaves()]
        self.old_focus = self.top.focus_get()
        for panel,_ in self.saved_layout:
            panel.pack_forget()
        self.page.pack(fill="both",expand=True)
        self.top.title("共壳设计　·　"+self.main_title)
        self.active = True
        if self.main_cli != self.app.exe_var.get():
            self.cli = self.main_cli = self.app.exe_var.get()
            self.reset("EDA 位置已变更，请重新读取两版工程。")
        elif not self.busy and self.verify_current() and self.last:
            self.report_current()
        if visible:
            self.read_button.focus_set()

    def toggle_size(self):
        if self.active:
            resize(self)

    def switch_panel(self):
        if not self.narrow or not self.active:
            return
        if self.editing and not self.verify_current():
            return
        self.editing = not self.editing
        layout(self)
        if self.editing:
            self.read_button.focus_set()

    def reveal_result(self):
        if self.narrow and self.editing:
            self.editing = False
            layout(self)

    def toggle_pin(self):
        if not self.active:
            return
        try:
            self.top.attributes("-topmost",not self.pinned)
        except tk.TclError:
            self.status.set("当前窗口无法切换置顶状态。")
            return
        self.pinned = not self.pinned
        self.pin_button.configure(text="取消置顶" if self.pinned else "临时置顶")
        choice(self.pin_button, self.pinned, "Nav.TButton")

    def close(self):
        if self.busy:
            self.status.set("正在处理工程，任务结束后可返回。")
            return
        if not self.active:
            return
        if self.pending:
            self.top.after_cancel(self.pending)
            self.recompute()
        if self.pinned:
            self.toggle_pin()
        if self.narrow:
            resize(self)
        self.page.pack_forget()
        for panel,opts in self.saved_layout:
            panel.pack(**opts)
        self.top.title(self.main_title)
        self.active = False
        if self.old_focus and self.old_focus.winfo_exists():
            self.old_focus.focus_set()
        else:
            self.top.focus_set()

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
            self.variants = list(variants)
            self.selector_names = []
            for index,(key,config) in enumerate(variants.items(),1):
                title = config.get("title",key) if isinstance(config,dict) else key
                if not isinstance(title,str) or not title.strip() or len(title)>100:
                    raise ValidationError("请使用简短且可识别的改版名称。")
                self.selector_names.append(f"{index:02}　"+" ".join(title.split()))
            self.variant_box["values"] = tuple(self.selector_names)
            self.variant.set(self.variants[0])
        except (ValueError,OSError) as exc:
            self.variants = []
            self.variant_box["values"] = ()
            self.variant_name.set("")
            self.variant.set("")
            self.study = None
            self.reset(str(exc))
            return
        finally:
            self.updating = False
        self.select_variant()

    def next_variant(self):
        if self.busy or not self.variants:
            return
        index = self.variants.index(self.variant.get())
        self.variant.set(self.variants[(index+1)%len(self.variants)])

    def pick_variant(self,_event=None):
        index = self.variant_box.current()
        if self.busy or index<0:
            return
        key = self.variants[index]
        if key!=self.variant.get() or self.adjusted:
            self.variant.set(key)

    def select_variant(self,*_):
        if self.updating or self.busy:
            return
        self.updating = True
        try:
            self.variant_name.set(self.selector_names[self.variants.index(self.variant.get())])
            self.study = load_study(self.case,self.variant.get())
            self.adjusted = False
            self.view = "B"
            self.lock.set("free")
            self.cap.set("")
            self.extra.set(number(self.study.reserve,8))
            self.reset("请先保存 EDA 工程，再点击左下角读取两版。")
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
        if self.busy or not self.verify_current():
            return
        if self.view=="bindings":
            self.view = self.previous_view
        else:
            self.previous_view = self.view
            self.view = "bindings"
        self.reveal_result()
        display(self)

    def select_view(self,mode):
        if self.busy:
            return
        if mode=="local" and self.result:
            index = self.selection
            if index is None:
                key = "A" if self.view=="A" else "B"
                index = (2 if key in self.result["after"] else 0)+int(key=="B")
            self.inspect_row(index,4)
            return
        if mode not in ("A","B","ranges","bindings"):
            raise ValueError("未知的检查视图。")
        if not self.verify_current():
            return
        self.reveal_result()
        self.view = mode
        self.selection = None
        if self.result:
            saved = self.status.get()
            self.describe()
            self.status.set(saved)
        display(self)

    def focused_local(self):
        if not self.result or self.selection is None:
            return None
        phase = "before" if self.selection<2 else "after"
        return critical(self.result[phase],"AB"[self.selection%2],self.result["local_basis"])

    def describe_local(self,prefix):
        scene = self.focused_local()
        if not scene:
            message = {"missing":"缺少局部障碍资料，请补充筋位与高度或核实后明确声明无障碍。",
                       "conflict":"局部障碍清单与无障碍声明冲突，请修订装配文件。",
                       "confirmed-none":"已声明无局部障碍，未计算局部间距。"}
            self.detail.set(prefix+message.get(self.result["local_basis"],"没有可检查的局部包络。"))
            self.reverse.set("缺少成对的包络尺寸，无法反算局部限高。")
            return
        metric = scene["metric"]
        title = metric["obstacle_id"]+" × "+metric["ref"]
        origin = ""
        if metric["same_class_both"] and metric["status"]=="fail":
            origin = "　两版均有此风险"
        self.reverse.set(limit_text(metric,number))
        self.detail.set(prefix+title+"　"+measure_text(metric,number)+origin)

    def inspect_row(self,index,column=None):
        if self.busy or not self.result or not self.verify_current():
            return
        phase = "before" if index<2 else "after"
        key = "AB"[index%2]
        detail = self.result[phase].get(key)
        if not detail:
            return
        self.reveal_result()
        self.selection = index
        self.view = key
        self.reverse_hint()
        assembly = detail["assembly"]
        port = assembly["port_rows"][0]
        prefix = ("原窗" if index<2 else "候选窗")+" · "+key+" 版　"
        margins = port["margins_mm"]
        local = assembly.get("obstacle_check",{}).get("status")
        needs_local = local in ("fail","incomplete") or self.result["local_basis"] in ("missing","conflict")
        if column==4 or (column in (0,6,None) and needs_local):
            self.view = "local"
            self.describe_local(prefix)
            display(self)
            return
        issues = []
        for h in detail["rows"]:
            if not h["passed"]:
                issues.append(h["name"]+" 孔心偏差 "+number(h["distance"],5)+" mm")
        if not detail["outline_passed"]:
            issues.append("板框越界")
        for row in assembly.get("obstacle_check",{}).get("rows",[]):
            if not row["passed"]:
                msg = row["obstacle_id"]+" × "+row["ref"]+" "+row["message"]
                if row.get("z_overlap_mm") and row.get("xy_overlap"):
                    msg += "　Z 重叠 "+number(row["z_overlap_mm"],5)+" mm"
                issues.append(msg)
        if self.result["local_basis"] in ("missing","conflict"):
            issues.append("局部障碍资料不充分")
        for h in assembly["height_rows"]:
            if not h["passed"]:
                issues.append(h["ref"]+" "+h["message"])
        if not port["passed"] or not issues:
            issues.append(f'{port["ref"]}　左余量 {number(margins["left"],5)}　右余量 {number(margins["right"],5)} mm')
        if not port["orientation_passed"] or not port["recess_passed"]:
            issues.append("检查朝向与凹入")
        self.detail.set(prefix+"　".join(issues[:2]))
        display(self)

    def next_problem(self):
        if self.busy or not self.result:
            return
        indices = []
        for index in (3,2,1,0):
            row = self.result["before" if index<2 else "after"].get("AB"[index%2])
            if row and (not row["passed"] or self.result["local_basis"] in ("missing","conflict")):
                indices.append(index)
        if indices:
            at = indices.index(self.selection)+1 if self.selection in indices else 0
            self.inspect_row(indices[at % len(indices)])
        else:
            self.status.set("所列阶段未发现新的异常。")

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
        if key!="cli":
            self.adjusted = True
            self.variant_name.set("自选文件　"+self.selector_names[self.variants.index(self.variant.get())])
        self.reset("输入已更换。沿用案例的板号、孔号与原点，请确认后重新读取。")

    def reset(self,message):
        if self.pending:
            self.top.after_cancel(self.pending)
            self.pending = None
        self.pair = self.result = self.last = None
        self.selection = None
        self.status.set(message)
        self.summary.set("待比较两版" if self.study else "请更正案例")
        self.reverse.set("读取后显示可用布局区间与最小回调量。")
        self.diff.set("从原生工程读取元件、引脚、板框与安装基准")
        self.detail.set("两版板共用一份壳体和一套装配条件。仅在两版复核通过时生成试件。")
        paths = {"case":self.case,"cli":Path(self.cli) if self.cli else None}
        if self.study:
            paths.update(A=self.study.projects[0],B=self.study.projects[1],
                         shell=self.study.shell,assembly=self.study.assembly)
        for key,var in self.names.items():
            p = paths.get(key)
            if not p:
                var.set("请选择")
            elif key in ("A","B"):
                var.set(p.parent.name+" / "+p.name)
            else:
                var.set(p.name)
        self.sync()

    def sync(self):
        for button in self.controls:
            button.state(["disabled"] if self.busy else ["!disabled"])
        self.variant_box.state(["readonly"])
        if len(self.variants)<2:
            self.next_variant_button.state(["disabled"])
        if not self.study:
            for button in self.source_buttons:
                button.state(["disabled"])
        if not self.study or not self.cli:
            self.read_button.state(["disabled"])
        if not self.result or self.busy:
            self.save_button.state(["disabled"])
        if self.busy or not self.result or self.result["status"]!="pass":
            self.print_button.state(["disabled"])
            self.layout_button.state(["disabled"])
            self.service_button.state(["disabled"])
            self.bench_button.state(["disabled"])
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
        if self.view=="local":
            self.view = "A" if self.selection in (0,2) else "B"
        if self.view=="bindings" and self.previous_view=="local":
            self.previous_view = "B"
        self.selection = None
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
        self.diff.set("请核对输入参数和单位")
        self.detail.set(message)
        self.reverse.set("当前输入无法计算。")
        self.status.set(message)
        self.sync()

    def accept_pair(self,pair):
        self.reveal_result()
        self.view = "B"
        self.selection = None
        self.pair = pair
        self.last = None
        self.recompute()

    def reverse_hint(self):
        key = self.previous_view if self.view=="bindings" else self.view
        key = "A" if key=="A" else "B"
        b = self.result["limits"]["boards"][key]
        self.reverse.set(f"{key} 版原窗允许 X　{interval(b['anchor_x_range'])}　Y　{interval(b['anchor_y_range'])}　　{return_hint(b,key)}")

    def shortage(self,choice):
        cap = self.result["limits"]["max_width_mm"]
        width = choice["width_mm"]
        if cap is not None and width is not None and width>cap+1e-8:
            return width-cap
        return 0

    def describe(self):
        result = self.result
        selected = result["selected"]
        ref = result["limits"]["ref"]
        self.reverse_hint()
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
            reason = "　".join(result["reasons"][:2])
            extra = self.shortage(selected)
            if extra:
                possible = [p["name"] for p in result["limits"]["solutions"].values() if p["feasible"]]
                reason += " 超 "+number(extra,6)+" mm。"
                if possible:
                    reason += " 可试"+"、".join(possible)+"，再复核装配。"
                self.summary.set(selected["name"]+"　·　超上限 "+number(extra,6)+" mm")
            elif result["local_basis"] in ("missing","conflict"):
                self.summary.set("已拦截　·　局部障碍资料待核")
            elif result["after"]:
                self.summary.set("装配未通过　·　仅保留试算")
            self.detail.set(reason)
            self.status.set("可保存诊断。请检查所选约束，未通过时不生成试件或改版壳体。")

    def run(self):
        if self.busy or not self.study or self.app.busy:
            return
        try:
            self.options()
        except ValidationError as exc:
            self.invalid(str(exc))
            return
        self.view = "B"
        self.reveal_result()
        self.reset("准备只读工程副本…")
        s,cli,workspace = self.study,self.cli,self.workspace
        q = self.events
        self.start("read",lambda:capture(s,cli,workspace,lambda line:q.put(("status",line))))

    def bench_study(self):
        if self.busy or not self.result or self.result["status"]!="pass" or not self.verify_current():
            return
        if self.narrow:
            self.toggle_size()
        if not self.last:
            self.bench_after_save=True
            self.save()
            if not self.busy:
                self.bench_after_save=False
        elif self.report_current():
            from .ui_bench import open_bench
            open_bench(self.app, review=self.last, guard=self.pair.verify)

    def service_study(self):
        if self.busy or not self.result or self.result["status"]!="pass" or not self.verify_current():
            return
        if self.narrow:
            self.toggle_size()
        if not self.last:
            self.service_after_save=True
            self.save()
        elif self.report_current():
            from .ui_service import open_service
            open_service(self.app,path=self.last/"revised-tray.stl",review=self.last,guard=self.pair.verify)

    def layout_study(self):
        if self.busy or not self.result or self.result["status"]!="pass" or not self.verify_current():
            return
        if self.narrow:
            self.toggle_size()
        if not self.last:
            self.layout_after_save=True
            self.save()
        elif self.report_current():
            from .ui_layout import open_layout
            open_layout(self.app,self)

    def print_study(self):
        if self.busy or not self.result or self.result["status"] != "pass" or not self.verify_current():
            return
        if self.narrow:
            self.toggle_size()
        if not self.last:
            self.print_after_save = True
            self.save()
        elif self.report_current():
            from .ui_print import open_print
            open_print(self.app,self)

    def save(self):
        if self.busy or not self.result:
            return
        result,pair = self.result,self.pair
        label = "通过" if result["status"]=="pass" else "诊断"
        dest = self.output_parent/(datetime.now().strftime("%Y%m%d-%H%M%S-%f")+"-"+result["lock"]+"-"+label)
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
        self.action = action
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
            self.print_after_save = False
            self.service_after_save = False
            self.bench_after_save = False
            self.layout_after_save = False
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
                display(self)
                continue
            self.busy = False
            self.meter.stop()
            if finish_exit(self, event in ("read","save")):
                return
            if event=="read":
                self.accept_pair(data)
            elif event=="save":
                summary,self.last,self.report_hashes = data
                self.status.set("已回读并保存试件与两版复核。" if summary["status"]=="pass" else "已保存诊断，未生成模型。")
                self.sync()
                if self.bench_after_save:
                    self.bench_after_save = False
                    self.bench_study()
                elif self.service_after_save:
                    self.service_after_save = False
                    self.service_study()
                elif self.layout_after_save:
                    self.layout_after_save = False
                    self.layout_study()
                elif self.print_after_save:
                    self.print_after_save = False
                    self.print_study()
            else:
                self.service_after_save = False
                self.bench_after_save = False
                self.layout_after_save = False
                self.print_after_save = False
                self.reset(data+" 请核对输入后重新读取。")
            return

    def report_current(self):
        if not self.last:
            return False
        try:
            if any(digest(self.last/name)!=h for name,h in self.report_hashes.items()):
                raise ValidationError("评审文件或试件已改变。")
        except (OSError,ValidationError) as exc:
            self.last = None
            self.status.set(str(exc)+" 请重新导出到新目录。")
            self.sync()
            return False
        return True

    def show(self,folder=False):
        if self.busy or not self.verify_current() or not self.report_current():
            return
        try:
            os.startfile(self.last if folder else self.last/"共壳设计评审.html")
        except OSError as exc:
            self.status.set(str(exc))
