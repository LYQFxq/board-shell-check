"""Report-based registration and revision review on withdrawn or visible Tk roots."""
from tkinter import filedialog, ttk
import tkinter as tk

from .ui_theme import auto_scrollbar, color_rows, WASH, BLUE, GREEN, AMBER, RED
from .core import ValidationError
from .review import DISPLAY_STATUS, compare_results, load_reference, registration


def measured_table(app, parent, columns, height=5):
    box = ttk.Frame(parent, style="Sheet.TFrame")
    box.rowconfigure(0, weight=1)
    box.columnconfigure(0, weight=1)
    table = ttk.Treeview(box, columns=[key for key, *_ in columns], show="headings",
                         selectmode="browse", height=height)
    for key, label, width, anchor in columns:
        table.heading(key, text=label, anchor=anchor)
        table.column(key, anchor=anchor, width=app._px(width), minwidth=app._px(width*.85))
    table.grid(row=0, column=0, sticky="nsew")
    auto_scrollbar(box,table)
    auto_scrollbar(box,table,"horizontal",row=1,column=0)
    color_rows(table)
    return box, table


def _entry(row):
    if row is None:
        return "未检查"
    value = "" if row["value"] is None else f'{row["value"]:.4f}  '
    return value + DISPLAY_STATUS[row["status"]]


class ReviewTab:
    def __init__(self, app):
        self.app = app
        self.reference = None
        self.items = {}
        self.summary, self.note = tk.StringVar(), tk.StringVar()
        self.origin = tk.StringVar(value="尚未选择基准报告")
        self.changes_only = tk.BooleanVar(value=True)
        tab = self.tab = ttk.Frame(app.tabs, style="Sheet.TFrame", padding=(0, 10, 0, 0))
        app.tabs.add(tab, text="改前对比")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(3, weight=1)
        bar = ttk.Frame(tab, style="Sheet.TFrame")
        bar.grid(row=0, column=0, sticky="ew")
        app._button(bar, "选择基准报告", self.choose,style="Action.TButton").pack(side="left")
        self.restore_button = ttk.Button(bar, text="套用基准与配对", command=self.restore,style="Tint.TButton")
        self.restore_button.pack(side="left", padx=(8, 0))
        self.remove_button = ttk.Button(bar, text="移除基准", command=self.remove)
        self.remove_button.pack(side="left", padx=(8, 0))
        ttk.Checkbutton(bar, text="只看变化", style="Sheet.TCheckbutton", variable=self.changes_only,
                        command=self.refresh).pack(side="right")
        origin = ttk.Label(tab, textvariable=self.origin, style="Caption.TLabel", wraplength=app._px(650))
        origin.grid(row=1, column=0, sticky="ew", pady=(10, 5))
        summary = ttk.Label(tab, textvariable=self.summary, style="Strong.TLabel", wraplength=app._px(650))
        summary.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        box, self.table = measured_table(app, tab, [
            ("part","对象 / 指标",190,"w"), ("old","基准 / mm",135,"e"), ("new","本次 / mm",135,"e"),
            ("diff","本次 − 基准",105,"e"), ("state","变化",100,"center")])
        box.grid(row=3, column=0, sticky="nsew")
        self.empty=ttk.Frame(tab,style="Wash.TFrame",padding=14)
        self.empty.grid(row=3,column=0,sticky="nsew")
        self.empty.columnconfigure(0,weight=1)
        self.empty.rowconfigure(0,weight=1)
        self.empty_title=ttk.Label(self.empty,text="从上次检查继续",style="Subhead.TLabel",background=WASH)
        self.empty_title.grid(row=0,column=0,sticky="s")
        self.empty_tip=ttk.Label(self.empty,style="Hint.TLabel",justify="center",wraplength=app._px(550))
        self.empty_tip.grid(row=1,column=0,pady=12)
        self.empty.rowconfigure(2,weight=1)
        self.delta=ttk.Frame(tab,style="Wash.TFrame",padding=(14,8))
        self.delta.grid(row=4,column=0,sticky="ew",pady=(8,0))
        self.delta.columnconfigure(0,weight=1)
        self.delta_title=ttk.Label(self.delta,style="Strong.TLabel",background=WASH)
        self.delta_title.grid(row=0,column=0,sticky="w")
        self.delta_values=[]
        for i in range(1,4):
            value=ttk.Label(self.delta,style="Hint.TLabel")
            value.grid(row=0,column=i,padx=(12,0))
            self.delta_values.append(value)
        self.delta.grid_remove()
        self.table.bind("<<TreeviewSelect>>", self._select)
        self.table.bind("<Double-1>", self._double)
        self.table.bind("<Return>", self.locate)
        footer = ttk.Frame(tab, style="Sheet.TFrame", padding=(0, 10, 0, 0))
        footer.grid(row=5, column=0, sticky="ew")
        self.locate_button = ttk.Button(footer, text="定位本次对象", command=self.locate,style="Tint.TButton")
        self.locate_button.pack(side="right")
        label = ttk.Label(footer, textvariable=self.note, style="Caption.TLabel", justify="left",
                          wraplength=app._px(480))
        label.pack(side="left", expand=True, fill="both", padx=(0, 10))
        tab.bind("<Configure>", lambda e: (
            origin.configure(wraplength=max(100, e.width-10)),
            summary.configure(wraplength=max(100, e.width-10)),
            label.configure(wraplength=max(100, e.width-app._px(165)))))
        self.refresh()

    def choose(self):
        path = filedialog.askopenfilename(parent=self.app.root, title="选择旧报告中的检查结果.json",
                                          filetypes=[("校核报告 JSON", "*.json")])
        if path:
            self.load(path)

    def load(self, path):
        try:
            doc = load_reference(path)
        except (OSError, ValidationError) as exc:
            self.remove()
            self.summary.set(f"基准未载入。{exc}")
            return False
        self.reference = doc
        self.origin.set(f'基准已复算   {doc["created_local"]}    PCB {doc["pcb"]["pcb_id"]}    '
                        f'报告指纹 {doc["sha256"][:12]}')
        # Inputs can change while the file picker or the reference recomputation runs.
        app = self.app
        if app.result and not app.dirty and not app.busy:
            app._sources_current(app.pcb, app.config)  # clears stale state before populating changes
        self.refresh()
        return True

    def remove(self):
        self.reference = None
        self.origin.set("尚未选择基准报告")
        self.refresh()

    def refresh(self):
        app = self.app
        self.table.delete(*self.table.get_children())
        self.delta.grid_remove()
        self.empty.grid()
        self.empty_title.configure(text="核对两次检查的条件")
        self.empty_tip.configure(text="请先确认输入与配对，完成本次检查。基准条件一致时才比较数值。")
        self.items.clear()
        self.locate_button.state(["disabled"])
        self.restore_button.state(["disabled"])
        self.remove_button.state(["!disabled" if self.reference and not app.busy else "disabled"])
        self.note.set("套用只带入原点、旋转、容差、范围与选孔配对。保留本次装配尺寸，重读原生工程后才有新结论。")
        if not self.reference:
            self.empty_title.configure(text="从上次检查继续")
            self.empty_tip.configure(text="先导出一次检查报告，再调整设计并重新检查。\n选取上次报告里的 JSON，就能查看哪些问题仍在、哪些已经消除。")
            self.summary.set("选择上次导出的“检查结果.json”。对比前会复算基准并核对板号、底板、截面与孔身份。")
            return
        if app.busy or not app.pcb or not app.panel:
            self.summary.set("基准已保留，请先读取本次 PCB 与底板孔位。")
            return
        try:
            registration(self.reference, app.pcb, app.panel)
            self.restore_button.state(["!disabled"])
            if app.dirty or not app.result:
                self.summary.set("请确认当前输入与配对，重新检查后再查看变化。")
                return
            view = compare_results(self.reference, app.pcb, app.panel, app.result)
        except ValidationError as exc:
            self.summary.set(str(exc))
            return
        counts = view["counts"]
        self.summary.set(f'变化 {counts["changed"]} 项    新增不通过 {counts["new_failures"]}    '
                         f'已消除 {counts["resolved"]}    范围或要求改变 {counts["changed_scope"]}')
        for i, row in enumerate(view["rows"]):
            if self.changes_only.get() and not row["changed"]:
                continue
            self.items[str(i)] = row
            delta = row["delta_mm"]
            tag = "resolved" if row["change"]=="已消除" else (row["after"] or {}).get("status","")
            if tag=="pass" and len(self.items)%2==0:
                tag="alternate"
            self.table.insert("", "end", iid=str(i), values=(
                row["label"], _entry(row["before"]), _entry(row["after"]),
                "—" if delta is None else f"{delta:+.4f}", row["change"]), tags=(tag,))
        if self.items:
            self.empty.grid_remove()
        else:
            self.empty_title.configure(text="可比指标没有变化")
            self.empty_tip.configure(text="取消右上方的“只看变化”，逐项核对本次与基准的实测值。")
        self.note.set("选择行查看两次测量。双击或按回车可定位本次对象。差值为本次减去基准，单位 mm。"
                      if self.items else "可比指标没有变化。取消“只看变化”可核对每一项。")

    def _select(self, _event=None):
        picked = self.table.selection()
        row = self.items.get(picked[0]) if picked else None
        self.locate_button.state(["!disabled" if row and row["locate"] else "disabled"])
        if row:
            self.delta.grid()
            title=row["label"]
            self.delta_title.configure(text=title if len(title)<=22 else title[:20]+"…")
            for widget,text in zip(self.delta_values[:2],("基准  "+_entry(row["before"]),"本次  "+_entry(row["after"]))):
                widget.configure(text=text)
            ink=GREEN if row["change"]=="已消除" else {"fail":RED,"incomplete":AMBER}.get((row["after"] or {}).get("status"),BLUE)
            self.delta_values[-1].configure(text=row["change"],foreground=ink)
            prefix = "对象或开口身份改变，不据此认定已修复。\n" if row["change"] == "对象变化" else ""
            self.note.set(prefix + "基准  " + (row["before"] or {}).get("note","未检查") +
                          "\n本次  " + (row["after"] or {}).get("note","未检查"))
        else:
            self.delta.grid_remove()

    def _double(self, event):
        key = self.table.identify_row(event.y)
        if key in self.items:
            self.table.selection_set(key)
            self.locate()

    def locate(self, _event=None):
        picked = self.table.selection()
        row = self.items.get(picked[0]) if picked else None
        if row and row["locate"]:
            self.app.locate_result(*row["locate"])

    def restore(self):
        app = self.app
        if not self.reference or app.busy:
            return
        try:
            setup = registration(self.reference, app.pcb, app.panel)
            if not app._sources_current(app.pcb, {"mechanical_input": app.stl_options or {}}):
                return
            areas = {v:k for k,v in app.area_options.items()}
            pairs = {v:k for k,v in app.pair_choices.items()}
            area = areas[setup["area_id"]]
            choices = {ident:pairs[value] for ident,value in setup["pairs"].items()}
            if not set(choices) <= set(app.hole_selected_vars):
                raise ValidationError("请重新读取原生孔位后再套用。")
        except (ValidationError, KeyError) as exc:
            self.summary.set("未套用。请核对当前孔位和安装范围。" + str(exc))
            return
        with app._programmatic_inputs():
            app.area_var.set(area)
            app.origin_x.set(str(setup["origin_x"]))
            app.origin_y.set(str(setup["origin_y"]))
            app.rotation.set(str(int(float(setup["rotation_deg"]))))
            app.tolerance.set(str(setup["tolerance_mm"]))
            app.edge_tolerance.set(str(setup["edge_tolerance_mm"]))
            for ident, variable in app.hole_selected_vars.items():
                variable.set(ident in choices)
                app.pair_vars[ident].set(choices.get(ident, "未配对"))
            app.independent_holes_confirmed.set(False)
        app._hole_selection_changed()
        app.tabs.select(app.hole_tab)
        app.status_var.set("已套用基准配对和坐标，保留本次装配尺寸。请核对选孔，再点击检查重读工程。")
