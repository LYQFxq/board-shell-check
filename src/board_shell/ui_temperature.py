"""Six independent on-site readings. Conditions, readings and arithmetic share a single sheet."""
from __future__ import annotations

from dataclasses import replace
import re
import tkinter as tk
from tkinter import ttk

from .core import ValidationError
from .field_check import demo_case, demo_readings
from .field_cli import new_protocol
from .field_report import RISE_STATUS, VERDICTS, CHANNELS, signed
from .temperature_compare import (FLAGS, KEYS, NUMERIC, TEXT, blank_rows, compare_rises)
from .ui_field import Panel
from .ui_lifetime import watch
from .ui_precheck import access, button, note
from .ui_theme import AMBER, BLUE, GREEN, INK, MUTED, RED, SMALL, UNIT, WHITE, WASH, auto_scrollbar


LABELS = {**TEXT, **FLAGS, **{k: v[0] for k, v in NUMERIC.items()},
          "point": "表面测点", "unit": "样机编号", "condition": "负载工况",
          "spacer": "隔套高 mm", "clearance": "最小净距 mm", "bottom": "底隙 mm"}
TEMP = ("ambient", "surface", "inlet", "outlet", "stable", "point",
        "unit", "condition", "power", "attitude", "minutes")
MECH = ("spacer", "clearance", "bottom", "holes", "aligned", "closed")
SHARED = ("point", "unit", "condition", "power", "attitude", "minutes")


class Chart:
    def __init__(self, parent, p, key, row):
        self.p, self.key, self.data = p, key, None
        self.frame = f = ttk.Frame(parent)
        f.grid(row=row, column=0, sticky="ew", pady=(p(8), 0))
        f.columnconfigure(0, weight=1)
        self.heading = note(f, style="Section.TLabel")
        self.heading.grid(row=0, column=0, sticky="ew")
        self.canvas = tk.Canvas(f, width=1, height=p(100), highlightthickness=0, bg=WHITE)
        self.canvas.grid(row=1, column=0, sticky="ew")
        self.caption = note(f)
        self.caption.grid(row=2, column=0, sticky="ew")
        self.canvas.bind("<Configure>", self.draw)

    def update(self, data):
        self.data = data
        if data is None:
            self.frame.grid_remove()
            self.canvas.delete("all")
            return
        self.frame.grid()
        verdict = data["verdict"]
        color = {"lower": GREEN, "higher": RED}.get(verdict, AMBER)
        self.heading.configure(text=CHANNELS[self.key]+"　平均变化 "+signed(data["mean_delta_k"])+" K",
                               foreground=color)
        self.caption.configure(text=f'均值 {data["mean_a_k"]:.2f} → {data["mean_b_k"]:.2f} K。'
                               +VERDICTS[verdict]+"。")
        self.draw()

    def draw(self, *_):
        p, c, d = self.p, self.canvas, self.data
        if not d or c.winfo_width()<=1:
            return
        c.delete("all")
        w = c.winfo_width()
        size = max(p(18), w-p(212))
        values = d["values_k"]
        cap = max(.001, max(values))
        for i in range(3):
            y = p(16+33*i)
            c.create_text(0, y, anchor="w", fill=MUTED, text=f"第 {i+1} 轮", font=SMALL)
            for j, color in ((0, "#6b8095"), (3, BLUE)):
                v = values[i+j]
                x = p(48)
                y0 = y + (p(4) if j else -p(10))
                if v>0:
                    c.create_rectangle(x,y0,x+v/cap*size,y0+p(6), fill=color, outline="")
                c.create_text(w-p(110), y0+p(3), anchor="e", font=UNIT, fill=color, text=f"{v:.2f}")
            c.create_text(w-p(4), y, anchor="e", font=UNIT, fill=INK, text=signed(d["differences_k"][i])+" K")


class TemperaturePanel(Panel):
    def __init__(self, station):
        super().__init__(station)
        self.muted, self.timer, self.result = True, None, None
        self.expected = station.protocol if station.case else None
        self.protocol = station.protocol
        p = self.p
        self.mode = "temp"
        ttk.Style(self.root).configure("Readings.TEntry", padding=(p(5), p(2)))
        self.cells, self.entries, self.labels = {}, {}, {}
        left = ttk.Frame(self.frame)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, p(14)))
        left.columnconfigure(0, weight=1)
        tools = ttk.Frame(left)
        tools.grid(row=0, column=0, sticky="ew")
        self.pages = {}
        for key, title in (("temp", "温度与工况"), ("mech", "试装记录")):
            b = self.pages[key] = button(tools, title, lambda k=key: self.page(k), "Choice")
            b.pack(side="left", padx=(0, p(4)))
        self.copy_btn = button(tools, "用 A1 补齐相同条件", self.copy, "Tint")
        self.copy_btn.pack(side="right")
        self.instructions = note(left)
        self.instructions.grid(row=1, column=0, sticky="ew", pady=(p(8), p(5)))
        grid = self.grid = ttk.Frame(left)
        grid.grid(row=2, column=0, sticky="ew")
        for i, (title, color) in enumerate((("改造前  A", MUTED), ("改造后  B", BLUE))):
            ttk.Label(grid, text=title, foreground=color, style="Strong.TLabel", anchor="center").grid(
                row=0, column=1+i*3, columnspan=3, sticky="ew", pady=(p(4), 0))
        for idx, key in enumerate(TEMP+MECH, 2):
            label = self.labels[key] = ttk.Label(grid, text=LABELS[key])
            label.grid(row=idx, column=0, sticky="w", padx=(0,p(9)))
        for i, (group, run) in enumerate(KEYS, 1):
            name = group+run
            self.cells[name], self.entries[name] = {}, {}
            grid.columnconfigure(i, weight=1, uniform="rows")
            pad = (p(8) if i==4 else p(2), p(2))
            ttk.Label(grid, text=name, style="Muted.TLabel" if i<4 else "Kicker.TLabel",
                      anchor="center").grid(row=1, column=i, sticky="ew", padx=pad, pady=p(3))
            for idx, key in enumerate(TEMP+MECH, 2):
                var = self.cells[name][key] = tk.StringVar(self.root)
                if key in FLAGS:
                    w = ttk.Combobox(grid, state="readonly", values=["", "是", "否"], width=3,
                                     textvariable=var, style="Pair.TCombobox")
                else:
                    w = ttk.Entry(grid, textvariable=var, width=3, style="Readings.TEntry",
                                  justify="right" if key in NUMERIC else "left")
                self.entries[name][key] = w
                w.grid(row=idx, column=i, sticky="ew", padx=pad, pady=p(1))
                w.bind("<Return>", lambda _, n=name, k=key: self.advance(n, k))
                watch(self.frame, var, self.changed)
        ttk.Separator(left).grid(row=3, column=0, sticky="ew", pady=p(10))
        limits = ttk.Frame(left)
        limits.grid(row=4, column=0, sticky="ew")
        self.settings, self.controls = {}, {}
        for key, label in (("ambient_band","环境允许跨度 ℃"), ("accuracy","读数误差 ±℃"), ("air_limit","空气温升目标 K")):
            v = self.settings[key] = tk.StringVar(self.root)
            ttk.Label(limits, text=label, style="Muted.TLabel").pack(side="left")
            entry = self.controls[key] = ttk.Entry(limits, textvariable=v, width=6, justify="right")
            entry.pack(side="left", padx=(p(4),p(10)))
            watch(self.frame, v, self.changed)
        self.sealed = tk.BooleanVar(self.root)
        self.seal_btn = ttk.Checkbutton(limits, text="密闭盒", variable=self.sealed)
        self.seal_btn.pack(side="right")
        watch(self.frame, self.sealed, self.seal_changed)
        self.confirmed = tk.BooleanVar(self.root, False)
        self.confirm_btn = ttk.Checkbutton(left, text="已确认板壳、负载和测法相同，各轮独立复测",
                                           variable=self.confirmed)
        self.confirm_btn.grid(row=5, column=0, sticky="w", pady=(p(9), 0))
        watch(self.frame, self.confirmed, lambda *_: self.changed(approval=True))
        self.help = note(left)
        self.help.grid(row=6, column=0, sticky="ew", pady=(p(5),0))
        ttk.Separator(self.frame, orient="vertical").grid(row=0, column=1, sticky="ns")
        right = ttk.Frame(self.frame)
        right.grid(row=0, column=2, sticky="nsew", padx=(p(14), 0))
        right.columnconfigure(0, weight=1, minsize=p(332))
        right.rowconfigure(6, weight=1)
        self.head = note(right, "", "Subhead.TLabel")
        self.head.grid(row=0, column=0, sticky="ew")
        self.legend = note(right)
        self.legend.grid(row=1, column=0, sticky="ew", pady=(p(6), 0))
        self.charts = {key: Chart(right, p, key, i) for i, key in enumerate(CHANNELS, 2)}
        self.caution = note(right, "", "Strong.TLabel")
        self.caution.grid(row=4, column=0, sticky="ew", pady=(p(8),0))
        self.prompt = note(right)
        self.prompt.grid(row=5, column=0, sticky="ew", pady=p(7))
        box = ttk.Frame(right)
        box.grid(row=6, column=0, sticky="new")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(0, weight=1)
        self.reasons = tk.Listbox(box, highlightthickness=0, relief="flat", exportselection=False,
                                  font=SMALL, fg=INK, bg=WASH, activestyle="none", width=1, height=3,
                                  selectforeground=WHITE, selectbackground=BLUE)
        self.reasons.grid(row=0, column=0, sticky="nsew")
        auto_scrollbar(box, self.reasons)
        auto_scrollbar(box, self.reasons, "horizontal", row=1, column=0)
        self.reasons.bind("<ButtonRelease-1>", self.locate, add="+")
        self.reasons.bind("<Return>", self.locate)
        self.reasons.bind("<space>", self.locate)
        self.marked = None
        self.jump_error = button(right, "定位错误项", lambda: self.focus_issue(self.marked), "Tint")
        self.jump_error.grid(row=6, column=0, sticky="nw", pady=(p(10), 0))
        self.restore((self.protocol, blank_rows()))

    def label(self):
        p = self.protocol
        title = ("密闭盒" if self.sealed.get() else "通风盒")
        title += "　"+p.design_w+" W" if p.design_w else ""
        label = "本档" if self.expected and self.expected.identity == p.identity else "独立记录"
        return f"{label}　{title}　{p.identity}", p.sample

    def ready(self):
        return bool(self.result)

    def close(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None

    def new(self):
        if self.station.permit("新建独立空表"):
            self.expected = None
            self.restore((new_protocol(self.sealed.get()), blank_rows()))

    def demo(self):
        if self.station.permit("载入温升练习"):
            # Simulated readings cannot be labelled as the operator's project.
            demo = demo_case(sealed=self.sealed.get())[1]
            self.restore(demo_readings(demo))

    def restore(self, data):
        self.close()
        self.muted = True
        self.protocol, rows = data
        self.sealed.set(self.protocol.sealed)
        self.confirmed.set(self.protocol.confirmed)
        for key, var in self.settings.items():
            var.set(getattr(self.protocol, key))
        for r in rows:
            for key, var in self.cells[r.label].items():
                var.set(getattr(r, key))
        self.muted = False
        access(self.seal_btn, not (self.expected or self.protocol.sample or self.protocol.design_w))
        self.page("temp")
        self.result = None
        self.touch(False)
        self.refresh()

    def page(self, mode):
        self.mode = mode
        sealed = self.sealed.get()
        for k, btn in self.pages.items():
            btn.state(["selected" if mode==k else "!selected"])
        for key, label in self.labels.items():
            visible = key in (TEMP if mode=="temp" else MECH)
            if sealed and key in ("inlet", "outlet"):
                visible = False
            for control in (label, *(items[key] for items in self.entries.values())):
                if visible:
                    control.grid()
                else:
                    control.grid_remove()
        if mode == "temp":
            self.instructions.configure(text="填原始温度，未知留空。回车移至下一轮。")
        else:
            self.instructions.configure(text="任一项为「否」，须复查后再比较。")
        access(self.controls["air_limit"], not (sealed or self.expected or self.protocol.sample))
        access(self.copy_btn, mode=="temp")
        tip = "密闭盒仅比表面温升。" if sealed else "空气温升 = 出风 − 进风。"
        formula = "表面温升 = 表面 − 环境。" + tip if mode == "temp" else ""
        self.help.configure(text=formula + "环境跨度 = 最高环境温度 − 最低环境温度。误差未知留空。")

    def copy(self):
        self.muted = True
        filled = 0
        for key in SHARED:
            value = self.cells["A1"][key].get()
            for cells in self.cells.values():
                if not cells[key].get() and value:
                    cells[key].set(value)
                    filled += 1
        self.muted = False
        if filled:
            self.changed()
        else:
            self.tell("无可补项。只用 A1 填空白条件，不复制温度和稳定性。", AMBER)

    def advance(self, name, key):
        order = [k for k in (TEMP if self.mode=="temp" else MECH) if self.labels[k].winfo_manager()]
        i = list(self.entries).index(name)+1
        if i==6:
            key = order[(order.index(key)+1)%len(order)]
            i = 0
        self.focus(list(self.entries)[i], key)
        return "break"

    def focus(self, name, key):
        w = self.entries[name][key]
        if not w.winfo_manager():
            self.page("mech" if key in MECH else "temp")
        w.focus_set()
        w.selection_range(0, "end")

    def seal_changed(self, *_):
        if not self.muted:
            self.page(self.mode)
            self.changed()

    def changed(self, *_, approval=False):
        if self.muted:
            return
        self.close()
        if not approval and self.confirmed.get():
            self.muted = True
            self.confirmed.set(False)
            self.muted = False
        if self.result or self.head.cget("text") != "正在核对…":
            self.clear()
        self.result = None
        self.touch(True)
        self.timer = self.root.after(65, self.refresh)

    def snapshot(self):
        p = replace(self.protocol, sealed=self.sealed.get(), confirmed=self.confirmed.get(),
                    **{k: v.get().strip() for k,v in self.settings.items()})
        rows = tuple(replace(r, **{k: v.get().strip() for k,v in self.cells[r.label].items()})
                     for r in blank_rows())
        return p, rows

    def clear(self):
        self.head.configure(text="正在核对…", foreground=MUTED)
        for label in (self.legend, self.caution, self.prompt):
            label.configure(text="")
            label.grid_remove()
        self.jump_error.grid_remove()
        self.reasons.master.grid_remove()
        self.reasons.delete(0, "end")
        self.reason_keys = []
        for chart in self.charts.values():
            chart.update(None)
        if self.marked:
            self.marked.state(["!invalid"])
            self.marked = None

    def show_issues(self, reasons, empty):
        """Shorten repeated labels without changing validation or navigation."""
        self.reasons.master.grid()
        self.prompt.configure(text="单击或按回车定位")
        if empty:
            self.reason_keys = ["A1 环境温度", "A1 负载工况", "A1 读数稳定"]
            if not self.settings["ambient_band"].get().strip():
                self.reason_keys.append("允许的环境跨度")
            self.reasons.configure(height=len(self.reason_keys))
            self.reasons.insert("end", *self.reason_keys)
            return
        stable = [s[:2] for s in reasons if re.fullmatch(r"[AB][123] 未确认稳定", s)]
        for reason in reasons:
            label = reason
            if reason.endswith(" 未确认稳定") and stable:
                if reason[:2] != stable[0]:
                    continue
                label = "、".join(stable) + " 未确认稳定"
            if label.startswith("确认同一板壳"):
                label = "核对并确认工况"
            label = label.replace("A1、A2、A3、B1、B2、B3 ", "六轮均")
            self.reason_keys.append(reason)
            self.reasons.insert("end", label)
        self.reasons.configure(height=min(10, len(self.reason_keys)))

    def target(self, reason):
        if "确认同一板壳" in reason:
            return self.confirm_btn
        if "跨度" in reason or "允许的" in reason and "目标" not in reason and "进出风" not in reason:
            return self.controls["ambient_band"]
        if "误差" in reason:
            return self.controls["accuracy"]
        if "允许的进出风" in reason:
            return self.controls["air_limit"]
        name = re.search(r"[AB][123]", reason)
        if not name:
            return None
        name = name.group()
        names = (("接口","aligned"), ("孔位","holes"), ("挤压","closed"), ("稳定","stable"),
                 ("净距","clearance"), ("底隙","bottom"), ("隔套","spacer"), ("样机","unit"),
                 ("工况","condition"), ("发热","power"), ("时长","minutes"), ("安装方向","attitude"),
                 ("表面测点","point"), ("表面","surface"), ("环境","ambient"),
                 ("进风","inlet"), ("出风","outlet"), ("空气","outlet"))
        for part, key in names:
            if part in reason:
                if "测点或温度" in reason:
                    key = "point" if not self.cells[name]["point"].get() else "surface"
                if "进风或出风" in reason:
                    key = "inlet" if not self.cells[name]["inlet"].get() else "outlet"
                return self.entries[name][key]
        return None

    def locate(self, event=None):
        # Let the listbox finish mouse selection, including releasing its grab.
        if event and event.type == tk.EventType.ButtonRelease:
            self.reasons.after_idle(self.locate)
            return
        selected = self.reasons.curselection()
        if selected and selected[0] < len(self.reason_keys):
            self.focus_issue(self.target(self.reason_keys[selected[0]]))
        return "break"

    def focus_issue(self, target):
        if target is None:
            return
        if not target.winfo_manager():
            self.page("mech" if self.mode == "temp" else "temp")
        target.focus_set()
        if hasattr(target, "selection_range"):
            target.selection_range(0, "end")

    def refresh(self):
        self.timer = None
        self.clear()
        p, rows = self.snapshot()
        try:
            result = self.result = compare_rises(p, rows)
        except (ValueError, ValidationError) as err:
            self.result = None
            self.head.configure(text="输入有误", foreground=RED)
            message = str(err)
            self.marked = self.target(message)
            if self.sealed.get() and self.marked and (
                self.marked is self.controls["air_limit"] or
                any(self.marked in (row["inlet"], row["outlet"]) for row in self.entries.values())
            ):
                self.marked = self.seal_btn
                message += " 取消「密闭盒」后可修改。"
            self.caution.configure(text=message, foreground=RED)
            self.caution.grid()
            if self.marked:
                self.marked.state(["invalid"])
                self.jump_error.grid()
            row = re.match(r"[AB][123]\b", message)
            self.tell(f"修正 {row.group()} 后可保存或导出。" if row else "修正后可保存或导出。", RED)
            self.station.sync()
            return
        status, warnings = result["status"], result["warnings"]
        color = {"recheck": RED, "compared": INK}.get(status, AMBER)
        empty = status == "pending" and rows == blank_rows()
        self.head.configure(text="待录入" if empty else ("待补录" if status == "pending" else RISE_STATUS[status]), foreground=color)
        if empty:
            self.legend.configure(text="从 A1 开始，改前、改后各测 3 轮。")
        elif result["surface"] or result["air"]:
            self.legend.configure(text="灰色为改前，蓝色为改后。负值表示温升下降。")
        else:
            complete = sum(bool(r.ambient and (r.surface or (not p.sealed and r.inlet and r.outlet))) for r in rows)
            self.legend.configure(text=f"温度填齐 {complete} / 6 轮")
        for key, chart in self.charts.items():
            chart.update(result[key])
        self.legend.grid()
        self.prompt.grid()
        if result["reasons"]:
            self.show_issues(result["reasons"], empty)
        else:
            error = 4*float(p.accuracy) if p.accuracy else None
            self.prompt.configure(text=(f"四次读数的误差界限为 ±{error:g} K。未计测点偏移和负载波动。" if error else
                                        "仪表误差未知，无法判断变化是否超出误差。"))
        if warnings:
            self.caution.configure(text="\n".join(w.rstrip("。") for w in warnings), foreground=AMBER)
        elif not result["reasons"] and result["ambient_span_c"] is not None:
            self.caution.configure(text=f'环境跨度 {result["ambient_span_c"]:g} ℃　允许 {p.ambient_band} ℃',
                                   foreground=INK)
        if self.caution.cget("text"):
            self.caution.grid()
        if p.sample:
            self.tell("实测请用「新建空表」。", AMBER)
        else:
            self.tell("修改或导入后须确认工况。温升对照不能验证结温或整机可靠性。")
        self.station.sync()
