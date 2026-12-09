"""Native single-window checker. All native EDA reads use background workers.

Public integration surface: App(root, project_root), load_sample(case),
read_project_list(), run_check(), export_current_report(target_dir=None).
No result snapshots are substituted for reads of the selected native inputs.
"""
from __future__ import annotations

import json
import hashlib
import math
import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk

from .core import ValidationError, check_geometry, read_dxf, transform_point
from .eda import read_project
from .report import export_report

GROUND, WHITE, INK, MUTED = "#f4f6f7", "#ffffff", "#20272d", "#59636c"
BORDER, BLUE, RED, GREEN = "#e0e5e8", "#176aa3", "#bd3038", "#267549"


class App:
    def __init__(self, root: tk.Tk, project_root):
        self.root, self.project_root = root, Path(project_root)
        self.runtime_dir = self.project_root / ".runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.project_path = self.panel_path = None
        self.pcb = self.panel = self.result = self.config = None
        self.pcbs, self.area_options, self.pair_vars, self.pair_choices = [], {}, {}, {}
        self.selected_hole = None
        self.busy, self.dirty, self._closing = False, True, False
        self.events, self.action_controls = queue.Queue(), []
        self.exe_var = tk.StringVar(value="E:/电脑软件/lceda-pro/lceda-pro.exe")
        self.pcb_var, self.area_var = tk.StringVar(), tk.StringVar()
        self.origin_x, self.origin_y = tk.StringVar(value="0.00"), tk.StringVar(value="0.00")
        self.rotation, self.tolerance = tk.StringVar(value="0"), tk.StringVar(value="0.30")
        self.edge_tolerance, self.sample_var = tk.StringVar(value="0.01"), tk.StringVar(value="正常配合")
        self.independent_holes_confirmed = tk.BooleanVar(value=False)
        self.source_label = tk.StringVar(value="尚未选择原生工程")
        self.panel_label = tk.StringVar(value="尚未选择底板 DXF")
        self.status_var = tk.StringVar(value="选择原生工程和毫米 DXF，读取 PCB 清单，再检查。")
        self.summary_var = tk.StringVar(value="等待检查")
        self.evidence_var = tk.StringVar(value="嘉立创 EDA 原生工程 → DXF 明确安装范围 → 二维装配校核")
        self.edge_var = tk.StringVar(value="板框越界：—")
        self.detail_var = tk.StringVar(value="选择结果表中的安装孔，定位 PCB 与底板的两个孔中心。")
        self._style()
        self._build()
        self._load_preferences()
        for var in (self.origin_x, self.origin_y, self.rotation, self.tolerance, self.edge_tolerance, self.area_var):
            var.trace_add("write", self._setting_changed)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(80, self._poll_events)

    def _style(self):
        self.root.title("钣金协同工作台 · 板壳校核")
        self.root.geometry("1360x860")
        self.root.minsize(1120, 760)
        self.root.configure(bg=GROUND)
        try:
            self.root.iconbitmap(str(self.project_root / "assets" / "workbench.ico"))
        except tk.TclError:
            pass
        self.root.option_add("*Font", ("Microsoft YaHei UI", 10))
        s = ttk.Style(self.root)
        s.theme_use("clam")
        s.configure("TFrame", background=GROUND)
        s.configure("Sheet.TFrame", background=WHITE)
        s.configure("TLabel", background=GROUND, foreground=INK, font=("Microsoft YaHei UI", 10))
        s.configure("Muted.TLabel", foreground=MUTED, background=GROUND, font=("Microsoft YaHei UI", 9))
        s.configure("Sheet.TLabel", background=WHITE, foreground=INK)
        s.configure("Caption.TLabel", background=WHITE, foreground=MUTED, font=("Microsoft YaHei UI", 9))
        s.configure("Section.TLabel", background=GROUND, foreground=INK, font=("Microsoft YaHei UI", 11, "bold"))
        s.configure("Title.TLabel", background=GROUND, foreground=INK, font=("Microsoft YaHei UI", 18, "bold"))
        s.configure("Result.TLabel", background=WHITE, foreground=INK, font=("Microsoft YaHei UI", 16, "bold"))
        s.configure("TButton", padding=(9, 4), background=WHITE, foreground=INK, bordercolor="#cbd2d7", relief="flat")
        s.map("TButton", background=[("active", "#e9eef1"), ("disabled", "#f0f2f3")], foreground=[("disabled", "#8a939a")])
        s.configure("Primary.TButton", background=INK, foreground=WHITE, bordercolor=INK, padding=(16, 9))
        s.map("Primary.TButton", background=[("active", "#38434c"), ("disabled", "#bbc2c7")], foreground=[("disabled", WHITE)])
        s.configure("TEntry", padding=3, fieldbackground=WHITE, bordercolor="#cbd2d7")
        s.configure("TCombobox", padding=3, fieldbackground=WHITE, background=WHITE, bordercolor="#cbd2d7", arrowsize=13)
        s.map("TCombobox", fieldbackground=[("readonly", WHITE)], foreground=[("readonly", INK)])
        s.configure("Treeview", background=WHITE, fieldbackground=WHITE, foreground=INK, rowheight=34, borderwidth=0, font=("Consolas", 11))
        s.configure("Treeview.Heading", background=WHITE, foreground=MUTED, font=("Microsoft YaHei UI", 9), padding=(4, 8), relief="flat")
        s.map("Treeview", background=[("selected", "#e6eef3")], foreground=[("selected", INK)])
        s.map("Treeview.Heading", background=[("active", "#f2f4f5")])
        s.configure("Horizontal.TProgressbar", background=BLUE, troughcolor=GROUND, bordercolor=GROUND)

    def _button(self, parent, text, command, **kwargs):
        button = ttk.Button(parent, text=text, command=command, **kwargs)
        self.action_controls.append(button)
        return button

    def _build(self):
        # 1360 = 16 left + 316 controls + 16 gap + 996 sheet + 16 right.
        header = ttk.Frame(self.root, padding=(18, 12, 18, 8))
        header.pack(fill="x")
        ttk.Label(header, text="钣金协同工作台", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="板壳校核", font=("Microsoft YaHei UI", 13), foreground=MUTED).pack(side="left", padx=(18, 0))
        self._button(header, "EDA 路径设置", self._settings).pack(side="right")
        ttk.Label(header, text="0.1.0 · 本地预览版", style="Muted.TLabel").pack(side="right", padx=18)
        body = ttk.Frame(self.root, padding=(16, 4, 16, 8))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body, width=316)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        left.grid_propagate(False)
        left.columnconfigure(0, weight=1)
        self._build_controls(left)
        sheet = ttk.Frame(body, style="Sheet.TFrame", borderwidth=1, relief="solid", padding=16)
        sheet.grid(row=0, column=1, sticky="nsew")
        sheet.columnconfigure(0, weight=1)
        sheet.rowconfigure(2, weight=1)
        result_head = ttk.Frame(sheet, style="Sheet.TFrame")
        result_head.grid(row=0, column=0, sticky="ew")
        self.result_label = ttk.Label(result_head, textvariable=self.summary_var, style="Result.TLabel")
        self.result_label.pack(side="left")
        self.export_button = self._button(result_head, "导出检查报告", self.export_current_report)
        self.export_button.pack(side="right")
        self.export_button.state(["disabled"])
        ttk.Label(sheet, textvariable=self.evidence_var, style="Caption.TLabel").grid(row=1, column=0, sticky="w", pady=(5, 10))
        self.canvas = tk.Canvas(sheet, bg="#fbfcfd", highlightthickness=1, highlightbackground=BORDER)
        self.canvas.grid(row=2, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda e: self._draw())
        canvas_foot = ttk.Frame(sheet, style="Sheet.TFrame")
        canvas_foot.grid(row=3, column=0, sticky="ew", pady=(7, 10))
        ttk.Label(canvas_foot, text="蓝色 PCB    灰色 DXF    红色 超差 / 选中孔", style="Caption.TLabel").pack(side="left")
        self._button(canvas_foot, "适合视图", self._draw).pack(side="right")
        ttk.Label(sheet, textvariable=self.edge_var, style="Sheet.TLabel").grid(row=4, column=0, sticky="w", pady=(0, 8))
        self.table = ttk.Treeview(sheet, columns=("hole", "pair", "dx", "dy", "distance", "tolerance", "result"), show="headings", height=4, selectmode="browse")
        columns = [("hole", "PCB 孔", 85, "w"), ("pair", "底板孔", 110, "w"), ("dx", "ΔX / mm", 95, "e"), ("dy", "ΔY / mm", 95, "e"), ("distance", "中心距 / mm", 110, "e"), ("tolerance", "容差 / mm", 95, "e"), ("result", "判定", 70, "center")]
        for key, title, width, anchor in columns:
            self.table.heading(key, text=title, anchor=anchor)
            self.table.column(key, width=width, minwidth=60, anchor=anchor, stretch=True)
        self.table.grid(row=5, column=0, sticky="ew")
        self.table.tag_configure("fail", foreground=RED)
        self.table.bind("<<TreeviewSelect>>", self._table_selected)
        ttk.Separator(sheet).grid(row=6, column=0, sticky="ew", pady=(10, 10))
        self.detail_label = ttk.Label(sheet, textvariable=self.detail_var, style="Sheet.TLabel", wraplength=780, justify="left")
        self.detail_label.grid(row=7, column=0, sticky="ew")
        sheet.bind("<Configure>", lambda e: self.detail_label.configure(wraplength=max(300, e.width - 42)))
        bottom = ttk.Frame(self.root, padding=(18, 4, 18, 9))
        bottom.pack(fill="x")
        self.progress = ttk.Progressbar(bottom, mode="indeterminate", length=85)
        self.progress.pack(side="right", padx=(12, 0))
        ttk.Label(bottom, textvariable=self.status_var, style="Muted.TLabel", wraplength=1100).pack(side="left", fill="x", expand=True)

    def _build_controls(self, left):
        ttk.Label(left, text="检查来源", style="Section.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 8))
        samples = ttk.Frame(left)
        samples.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        sample = ttk.Combobox(samples, textvariable=self.sample_var, values=("正常配合", "H3 右移 2 mm", "右边界越界"), state="readonly", width=17)
        sample.pack(side="left", fill="x", expand=True)
        self._button(samples, "载入样例", lambda: self.load_sample(self.sample_var.get())).pack(side="right", padx=(8, 0))
        self.action_controls.append(sample)
        row = ttk.Frame(left)
        row.grid(row=2, column=0, sticky="ew")
        ttk.Label(row, text="嘉立创 EDA 原生工程", style="Muted.TLabel").pack(side="left")
        self._button(row, "选择 .eprj3", self.choose_project).pack(side="right")
        ttk.Label(left, textvariable=self.source_label, wraplength=308).grid(row=3, column=0, sticky="w", pady=(4, 6))
        pcb_row = ttk.Frame(left)
        pcb_row.grid(row=4, column=0, sticky="ew")
        self._button(pcb_row, "读 PCB", self.read_project_list).pack(side="right", padx=(6, 0))
        self.pcb_combo = ttk.Combobox(pcb_row, textvariable=self.pcb_var, state="readonly", width=17)
        self.pcb_combo.pack(side="left", fill="x", expand=True)
        self.pcb_combo.bind("<<ComboboxSelected>>", self._pcb_changed)
        self.action_controls.append(self.pcb_combo)
        row = ttk.Frame(left)
        row.grid(row=6, column=0, sticky="ew", pady=(10, 0))
        ttk.Label(row, text="底板 · 毫米 / 1:1", style="Muted.TLabel").pack(side="left")
        self._button(row, "选择 DXF", self.choose_panel).pack(side="right")
        ttk.Label(left, textvariable=self.panel_label, wraplength=308).grid(row=7, column=0, sticky="w", pady=(4, 6))
        self.area_combo = ttk.Combobox(left, textvariable=self.area_var, state="readonly")
        self.area_combo.grid(row=8, column=0, sticky="ew")
        self.action_controls.append(self.area_combo)
        ttk.Label(left, text="装配坐标与容差", style="Section.TLabel").grid(row=9, column=0, sticky="w", pady=(12, 6))
        coords = ttk.Frame(left)
        coords.grid(row=10, column=0, sticky="ew")
        for col in range(3):
            coords.columnconfigure(col, weight=1)
        for col, (label, var) in enumerate((("原点 X / mm", self.origin_x), ("原点 Y / mm", self.origin_y), ("逆时针 / °", self.rotation))):
            ttk.Label(coords, text=label, style="Muted.TLabel").grid(row=0, column=col, sticky="w")
            widget = ttk.Combobox(coords, textvariable=var, values=("0", "90", "180", "270"), state="readonly", width=7) if col == 2 else ttk.Entry(coords, textvariable=var, width=8)
            widget.grid(row=1, column=col, sticky="ew", padx=(0, 6 if col < 2 else 0))
            self.action_controls.append(widget)
        tol = ttk.Frame(left)
        tol.grid(row=11, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(tol, text="孔中心容差 / mm", style="Muted.TLabel").pack(side="left")
        entry = ttk.Entry(tol, textvariable=self.tolerance, width=9)
        entry.pack(side="right")
        self.action_controls.append(entry)
        ttk.Label(left, text="示例值 0.30 mm；请按实际图纸设定。", style="Muted.TLabel").grid(row=12, column=0, sticky="w", pady=(4, 0))
        ttk.Label(left, text="PCB (0,0) 先旋转，再平移到所填底板原点。", style="Muted.TLabel", wraplength=310).grid(row=13, column=0, sticky="w", pady=(3, 0))
        ttk.Label(left, text="安装孔配对", style="Section.TLabel").grid(row=14, column=0, sticky="w", pady=(12, 5))
        self.pair_container = ttk.Frame(left)
        self.pair_container.grid(row=15, column=0, sticky="nsew")
        self.pair_canvas = tk.Canvas(self.pair_container, width=284, height=132, bg=GROUND, highlightthickness=0)
        self.pair_canvas.pack(side="left", fill="both", expand=True)
        self.pair_scroll = ttk.Scrollbar(self.pair_container, orient="vertical", command=self.pair_canvas.yview)
        self.pair_scroll.pack(side="right", fill="y")
        self.pair_canvas.configure(yscrollcommand=self.pair_scroll.set)
        self.pair_frame = ttk.Frame(self.pair_canvas)
        self._pair_window = self.pair_canvas.create_window((0, 0), window=self.pair_frame, anchor="nw")
        self.pair_frame.bind("<Configure>", lambda e: self.pair_canvas.configure(scrollregion=self.pair_canvas.bbox("all")))
        self.pair_canvas.bind("<Configure>", lambda e: self.pair_canvas.itemconfigure(self._pair_window, width=e.width))
        self.pair_canvas.bind("<MouseWheel>", lambda e: self.pair_canvas.yview_scroll(-int(e.delta / 120), "units"))
        left.rowconfigure(15, weight=1)
        ttk.Label(self.pair_frame, text="读取 PCB 并选择 DXF 后设置配对。\n同名配对是建议值，可逐孔修改。", style="Muted.TLabel", justify="left", wraplength=308).pack(anchor="w")
        self.scope_check = ttk.Checkbutton(left, text="安装孔已独立建为 NPTH\n本次不含封装内孔", variable=self.independent_holes_confirmed, command=self._setting_changed)
        self.scope_check.grid(row=16, column=0, sticky="w", pady=(8, 0))
        self.scope_check.grid_remove()
        self.action_controls.append(self.scope_check)
        self.check_button = self._button(left, "读取原生工程并检查", self.run_check, style="Primary.TButton")
        self.check_button.grid(row=17, column=0, sticky="ew", pady=(12, 0))
        ttk.Label(left, text="本版：2D 直线板框 / 独立 NPTH 圆孔", style="Muted.TLabel").grid(row=18, column=0, sticky="w", pady=(7, 0))

    def _settings(self):
        win = tk.Toplevel(self.root)
        win.title("EDA 路径与板框容差")
        win.transient(self.root)
        win.resizable(False, False)
        frame = ttk.Frame(win, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="嘉立创 EDA 专业版可执行文件").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 7))
        ttk.Entry(frame, textvariable=self.exe_var, width=65).grid(row=1, column=0, sticky="ew")
        ttk.Button(frame, text="浏览", command=self._browse_exe).grid(row=1, column=1, padx=(8, 0))
        ttk.Label(frame, text="板框边界计算容差 / mm").grid(row=2, column=0, sticky="w", pady=(16, 5))
        ttk.Entry(frame, textvariable=self.edge_tolerance, width=15).grid(row=3, column=0, sticky="w")
        ttk.Label(frame, text="仅计算数值判定；不代表实体装配安全间距。", style="Muted.TLabel").grid(row=4, column=0, columnspan=2, sticky="w", pady=10)
        ttk.Button(frame, text="保存设置", command=lambda: (self._save_preferences(), win.destroy())).grid(row=5, column=1, sticky="e")

    def _browse_exe(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择嘉立创 EDA 专业版", filetypes=[("Windows 程序", "*.exe")])
        if path:
            self.exe_var.set(path)

    def _load_preferences(self):
        try:
            prefs = json.loads((self.runtime_dir / "preferences.json").read_text("utf-8"))
            if prefs.get("eda_exe"):
                self.exe_var.set(prefs["eda_exe"])
        except (OSError, ValueError):
            pass

    def _save_preferences(self):
        try:
            (self.runtime_dir / "preferences.json").write_text(json.dumps({"eda_exe": self.exe_var.get()}, ensure_ascii=False, indent=2), "utf-8")
        except OSError as exc:
            self.status_var.set(f"设置未保存：{exc}")

    def choose_project(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择嘉立创 EDA 专业版原生工程", filetypes=[("EDA 原生工程", "*.eprj3")])
        if path:
            self._set_project(Path(path))

    def _set_project(self, path):
        self.project_path = Path(path)
        self.source_label.set(self.project_path.name)
        self.pcbs, self.pcb = [], None
        self.independent_holes_confirmed.set(False)
        self.scope_check.grid_remove()
        self.pcb_var.set("")
        self.pcb_combo.configure(values=())
        self._clear_result()
        self._build_pairs()

    def choose_panel(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择毫米 DXF 底板", filetypes=[("DXF 图纸", "*.dxf")])
        if path:
            self._set_panel(Path(path))

    def _set_panel(self, path):
        try:
            panel = read_dxf(path)
        except Exception as exc:
            self._show_error("DXF 读取失败", exc)
            return
        self.panel_path, self.panel = Path(path), panel
        self.panel_label.set(self.panel_path.name)
        self.area_options = {f'{area["layer"]} · {area["id"]}': area["id"] for area in panel.get("areas", [])}
        self.area_combo.configure(values=list(self.area_options))
        self.area_var.set(next(iter(self.area_options), ""))
        self._clear_result()
        self._build_pairs()
        self._draw()

    def load_sample(self, case="正常配合"):
        """Select real local inputs, then list native PCBs; never inject a result."""
        names = {"正常配合": ("baseline", "normal.dxf"), "baseline": ("baseline", "normal.dxf"), "H3 右移 2 mm": ("h3-offset", "normal.dxf"), "h3-offset": ("h3-offset", "normal.dxf"), "右边界越界": ("baseline", "narrow.dxf"), "overrun": ("baseline", "narrow.dxf")}
        folder, panel_name = names.get(case, names["正常配合"])
        project = self.project_root / "samples" / folder / "四孔测试.eprj3"
        dxf = self.project_root / "samples" / "panels" / panel_name
        if not project.is_file() or not dxf.is_file():
            self._show_error("样例文件缺失", "请确认 samples 目录与程序放在一起，然后重新选择样例。")
            return
        self._set_project(project)
        self._set_panel(dxf)
        self.origin_x.set("0.00")
        self.origin_y.set("0.00")
        self.rotation.set("0")
        self.tolerance.set("0.30")
        self.status_var.set("已选择原创样例；正在通过 EDA 读取可选 PCB 清单。")
        self.read_project_list()

    def read_project_list(self):
        if self.busy:
            return
        if not self.project_path:
            self._show_error("尚未选择工程", "请选择 .eprj3 原生工程，再读取 PCB 清单。")
            return
        project, exe = self.project_path, self.exe_var.get()
        self._start_worker("list", lambda progress: read_project(exe, project, work_dir=self.runtime_dir / "eda", progress=progress))

    def _pcb_changed(self, _event=None):
        self.pcb = None
        self._clear_result()
        self._build_pairs()
        self.status_var.set("PCB 已选定。点击检查会从原生工程重新读取几何。")

    @staticmethod
    def _pcb_title(pcb):
        return f'{pcb.get("name") or "未命名 PCB"} · {pcb["id"]}'

    def _selected_pcb_id(self):
        return next((p["id"] for p in self.pcbs if self._pcb_title(p) == self.pcb_var.get()), None)

    def _build_pairs(self):
        previous = {k: v.get() for k, v in self.pair_vars.items()}
        for child in self.pair_frame.winfo_children():
            child.destroy()
        self.pair_vars, self.pair_choices = {}, {}
        self.pair_canvas.yview_moveto(0)
        if not self.pcb or not self.panel:
            text = "首次检查将读取孔位，建立配对建议。\n检查前需确认安装范围与原点。" if self.pcbs and self.panel else "读取 PCB 并选择 DXF 后设置配对。\n同名配对是建议值，可逐孔修改。"
            ttk.Label(self.pair_frame, text=text, style="Muted.TLabel", wraplength=308, justify="left").pack(anchor="w")
            return
        panel_holes = self.panel.get("holes", [])
        self.pair_choices = {f'{h["layer"]} · {h["id"]}': h["id"] for h in panel_holes}
        self.pair_frame.columnconfigure(1, weight=1)
        for idx, hole in enumerate(self.pcb.get("holes", [])):
            ttk.Label(self.pair_frame, text=hole.get("name") or hole["id"]).grid(row=idx, column=0, sticky="w", padx=(0, 10), pady=2)
            value = previous.get(hole["id"], "")
            if value not in self.pair_choices:
                matches = [label for label, ident in self.pair_choices.items() if next(h for h in panel_holes if h["id"] == ident)["layer"] == hole.get("name")]
                value = matches[0] if len(matches) == 1 else ""
            var = tk.StringVar(value=value)
            combo = ttk.Combobox(self.pair_frame, textvariable=var, values=["未配对"] + list(self.pair_choices), state="readonly", width=18)
            combo.grid(row=idx, column=1, sticky="ew", pady=2)
            var.trace_add("write", self._setting_changed)
            self.pair_vars[hole["id"]] = var

    def _make_config(self):
        if not self.panel:
            raise ValidationError("请选择毫米 DXF 底板。")
        area_id = self.area_options.get(self.area_var.get())
        if not area_id:
            raise ValidationError("请选择 DXF 中允许安装的闭合矩形范围。")
        try:
            ox, oy = float(self.origin_x.get()), float(self.origin_y.get())
            tol, edge, rotation = float(self.tolerance.get()), float(self.edge_tolerance.get()), int(self.rotation.get())
        except ValueError:
            raise ValidationError("原点和容差需要填写数字；角度请选择 0、90、180 或 270。")
        if not all(math.isfinite(v) for v in (ox, oy, tol, edge)) or tol < 0 or edge < 0:
            raise ValidationError("原点必须是有限数字，容差必须是非负有限数字。")
        pairs = {pid: self.pair_choices.get(var.get()) for pid, var in self.pair_vars.items()}
        if any(v is None for v in pairs.values()):
            raise ValidationError("存在未配对的 PCB 安装孔，请在左侧逐孔选择对应的底板孔。")
        return {"area_id": area_id, "pairs": pairs, "origin_x": ox, "origin_y": oy,
                "rotation_deg": rotation, "tolerance_mm": tol, "edge_tolerance_mm": edge,
                "independent_holes_confirmed": self.independent_holes_confirmed.get()}

    def run_check(self):
        if self.busy:
            return
        if not self.project_path:
            self._show_error("尚未选择工程", "请选择 .eprj3 原生工程。")
            return
        pcb_id = self._selected_pcb_id()
        if not pcb_id:
            self._show_error("尚未选定 PCB", "先读取 PCB 清单，再从下拉框明确选择要检查的 PCB。")
            return
        if not self.panel:
            self._show_error("尚未选择底板", "请选择毫米 DXF，并确认允许安装的范围。")
            return
        try:
            fresh_panel = read_dxf(self.panel_path)
        except Exception as exc:
            self._show_error("DXF 重新读取失败", exc)
            return
        if fresh_panel["source_sha256"] != self.panel["source_sha256"]:
            self._set_panel(self.panel_path)
            self.summary_var.set("DXF 已更新，请确认范围与配对")
            self.status_var.set("磁盘上的 DXF 已改变，已重新读取。请确认安装范围和孔位配对，再点击检查。")
            return
        self.panel = fresh_panel
        try:
            config = self._make_config()
        except Exception as exc:
            self._show_error("检查参数未就绪", exc)
            return
        project, exe = self.project_path, self.exe_var.get()
        self._start_worker("geometry", lambda progress: read_project(exe, project, pcb_id=pcb_id,
            work_dir=self.runtime_dir / "eda", progress=progress), config)

    def _start_worker(self, operation, func, context=None):
        self.busy = True
        self.summary_var.set("正在读取原生工程…")
        self.result_label.configure(foreground=INK)
        self.progress.start(12)
        self.export_button.state(["disabled"])
        for widget in self.action_controls:
            widget.state(["disabled"])
        for child in self.pair_frame.winfo_children():
            if isinstance(child, ttk.Combobox):
                child.state(["disabled"])
        def worker():
            try:
                value = func(lambda message: self.events.put(("progress", str(message))))
                self.events.put(("done", operation, value, context))
            except Exception as exc:
                self.events.put(("error", operation, exc))
        threading.Thread(target=worker, name="EDA-local-read", daemon=True).start()

    def _poll_events(self):
        if self._closing:
            return
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "progress":
                    self.status_var.set(event[1])
                elif event[0] == "error":
                    self._finish_worker()
                    self._show_error("原生工程读取失败", event[2])
                elif event[0] == "done":
                    self._finish_worker()
                    if event[1] == "list":
                        self._on_project_list(event[2])
                    else:
                        self._on_geometry(event[2], event[3])
        except queue.Empty:
            pass
        self.root.after(80, self._poll_events)

    def _finish_worker(self):
        self.busy = False
        self.progress.stop()
        for widget in self.action_controls:
            widget.state(["!disabled"])
        for child in self.pair_frame.winfo_children():
            if isinstance(child, ttk.Combobox):
                child.state(["!disabled", "readonly"])
        self.export_button.state(["disabled"])

    def _on_project_list(self, data):
        self.pcb = None
        self.independent_holes_confirmed.set(False)
        self.scope_check.grid_remove()
        self._clear_result()
        self.pcbs = data.get("pcbs", [])
        self.pcb_combo.configure(values=[self._pcb_title(pcb) for pcb in self.pcbs])
        self.pcb_var.set(self._pcb_title(self.pcbs[0]) if len(self.pcbs) == 1 else "")
        self.summary_var.set("PCB 清单已读取")
        self.evidence_var.set(f"发现 {len(self.pcbs)} 个 PCB · 选择后将读取实际原生几何")
        self.status_var.set("已读取 PCB 清单。确认 PCB、范围与坐标后，点击检查。")
        self._build_pairs()
        if not self.pcbs:
            self._show_error("没有可选 PCB", "原生工程中没有 PCB 文档，请在 EDA 中保存并确认关联 PCB 文件完整。")

    def _on_geometry(self, pcb, config):
        self.pcb = pcb
        if pcb.get("component_count", 0) > 0:
            self.scope_check.grid()
        else:
            self.scope_check.grid_remove()
        self._build_pairs()
        warnings = pcb.get("warnings", [])
        if warnings:
            self.status_var.set("；".join(map(str, warnings)))
        # A first geometry read proposes unique same-name pairs without silently
        # approving them. The operator sees the proposal and explicitly reruns.
        if not config.get("pairs"):
            self.summary_var.set("孔位已读取，请确认配对")
            self.evidence_var.set(f'PCB {pcb.get("pcb_id", "")} · {len(pcb.get("holes", []))} 个支持的圆形安装孔')
            self.status_var.set("已读取原生几何；请确认左侧安装孔配对，再点击检查。" + ("；" + "；".join(map(str, warnings)) if warnings else ""))
            self._draw()
            return
        try:
            result = check_geometry(pcb, self.panel, config)
        except Exception as exc:
            self._show_error("几何检查未完成", exc)
            self._draw()
            return
        self.config, self.result, self.dirty = config, result, False
        failed = sum(not row["passed"] for row in result["rows"])
        self.summary_var.set("检查通过" if result["passed"] else (f"发现 {failed} 个孔位超差" if failed else "发现板框越界"))
        self.result_label.configure(foreground=GREEN if result["passed"] else RED)
        self.evidence_var.set(f'{datetime.now():%H:%M:%S} 重新读取原生工程 · EDA {pcb.get("eda_version", "—")} · {len(result["rows"])} 个配对安装孔')
        edges, cn = result.get("board_overrun", {}), {"left": "左", "right": "右", "top": "上", "bottom": "下"}
        self.edge_var.set("板框越界：" + "    ".join(f'{cn[k]} {float(edges.get(k, 0)):.2f} mm' for k in ("left", "right", "bottom", "top")))
        self.table.delete(*self.table.get_children())
        for idx, row in enumerate(result["rows"]):
            self.table.insert("", "end", iid=str(idx), values=(row["name"], self._panel_hole_name(row["panel_id"]),
                f'{row["dx"]:+.4f}', f'{row["dy"]:+.4f}', f'{row["distance"]:.4f}', f'{config["tolerance_mm"]:.2f}',
                "通过" if row["passed"] else "超差"), tags=() if row["passed"] else ("fail",))
        self.selected_hole = None
        self.detail_var.set("选择孔位行查看 PCB / 底板坐标及偏差；坐标与数值均为毫米。")
        self.status_var.set("本地检查完成；原始工程未写入。可选择孔位定位，或导出可复算报告。" + ("；" + "；".join(map(str, warnings)) if warnings else ""))
        self.export_button.state(["!disabled"])
        self._draw()

    def _panel_hole_name(self, hole_id):
        return next((h["layer"] for h in (self.panel or {}).get("holes", []) if h["id"] == hole_id), hole_id)

    def _table_selected(self, _event=None):
        selection = self.table.selection()
        if not selection or not self.result:
            return
        idx = int(selection[0])
        row = self.result["rows"][idx]
        self.selected_hole = idx
        self.detail_var.set(f'{row["name"]}  ·  PCB ({row["pcb_x"]:.4f}, {row["pcb_y"]:.4f})  /  底板 ({row["panel_x"]:.4f}, {row["panel_y"]:.4f}) mm\n'
            f'ΔX {row["dx"]:+.4f}   ΔY {row["dy"]:+.4f}   中心距 {row["distance"]:.4f} mm   /   容差 {self.config["tolerance_mm"]:.2f} mm')
        self._draw()

    def _setting_changed(self, *_):
        self.dirty = True
        if self.result:
            self.summary_var.set("参数已更改，需重新检查")
            self.result_label.configure(foreground=INK)
            self.export_button.state(["disabled"])
            self.status_var.set("当前叠图与结果属于上次参数；请重新读取并检查以更新。")

    def _clear_result(self):
        self.result = self.config = self.selected_hole = None
        self.dirty = True
        self.summary_var.set("等待检查")
        self.result_label.configure(foreground=INK)
        self.edge_var.set("板框越界：—")
        self.evidence_var.set("选择范围、坐标和配对，检查会重新读取原生工程")
        self.detail_var.set("选择结果表中的安装孔，定位 PCB 与底板的两个孔中心。")
        self.table.delete(*self.table.get_children())
        self.export_button.state(["disabled"])
        self._draw()

    def _show_error(self, title, error):
        self.summary_var.set(title)
        self.result_label.configure(foreground=RED)
        self.status_var.set(str(error))
        self.evidence_var.set("本次操作未完成；修正输入后可重试。")
        self.export_button.state(["disabled"])
        self.dirty = True

    def _draw(self):
        if not hasattr(self, "canvas"):
            return
        c = self.canvas
        c.delete("all")
        width, height = max(200, c.winfo_width()), max(160, c.winfo_height())
        area_id = self.area_options.get(self.area_var.get())
        area = next((a for a in (self.panel or {}).get("areas", []) if a["id"] == area_id), None)
        outline = []
        if self.result:
            outline = self.result.get("outline", [])
        elif self.pcb:
            try:
                cfg = self._make_config()
                outline = [transform_point(p, cfg) for p in self.pcb.get("outline", [])]
            except Exception:
                outline = self.pcb.get("outline", [])
        points = list((area or {}).get("points", [])) + list(outline)
        points.extend((h["x"], h["y"]) for h in (self.panel or {}).get("holes", []))
        if not points:
            c.create_text(width / 2, height / 2 - 18, text="PCB 与底板叠图", font=("Microsoft YaHei UI", 17), fill=INK)
            c.create_text(width / 2, height / 2 + 18, text="选择真实原生工程与 DXF 后读取几何", font=("Microsoft YaHei UI", 11), fill=MUTED)
            return
        minx, maxx = min(p[0] for p in points), max(p[0] for p in points)
        miny, maxy = min(p[1] for p in points), max(p[1] for p in points)
        spanx, spany = max(maxx - minx, 1), max(maxy - miny, 1)
        scale = max(.01, min((width - 110) / spanx, (height - 110) / spany))
        ox, oy = (width - spanx * scale) / 2, (height - spany * scale) / 2
        def xy(x, y):
            return ox + (x - minx) * scale, height - oy - (y - miny) * scale
        def path(coords):
            return [number for point in coords for number in xy(*point)]
        # Millimetre grid belongs to this actual measuring canvas.
        step = 10 if max(spanx, spany) <= 150 else 50
        for x in range(int(math.ceil(minx / step) * step), int(maxx) + 1, step):
            a, b = xy(x, miny), xy(x, maxy)
            c.create_line(*a, *b, fill="#e8edf0", dash=(2, 5))
            c.create_text(a[0], height - oy + 20, text=str(x), fill=MUTED, font=("Consolas", 9))
        for y in range(int(math.ceil(miny / step) * step), int(maxy) + 1, step):
            a, b = xy(minx, y), xy(maxx, y)
            c.create_line(*a, *b, fill="#e8edf0", dash=(2, 5))
            c.create_text(ox - 20, a[1], text=str(y), fill=MUTED, font=("Consolas", 9))
        c.create_text(width - 14, height - 14, text="X / mm", fill=MUTED, anchor="se", font=("Microsoft YaHei UI", 9))
        c.create_text(14, 14, text="Y / mm", fill=MUTED, anchor="nw", font=("Microsoft YaHei UI", 9))
        if area:
            c.create_polygon(path(area["points"]), outline="#7b8993", fill="#f0f3f5", width=2)
        if outline:
            c.create_polygon(path(outline), outline=BLUE, fill="", width=2.5)
        for hole in (self.panel or {}).get("holes", []):
            x, y = xy(hole["x"], hole["y"])
            r = max(3, hole["diameter"] * scale / 2)
            c.create_oval(x - r, y - r, x + r, y + r, outline="#7b8993", fill=WHITE, width=1.5)
            c.create_line(x - 4, y, x + 4, y, fill="#7b8993")
            c.create_line(x, y - 4, x, y + 4, fill="#7b8993")
        if self.result:
            for idx, row in enumerate(self.result.get("rows", [])):
                x, y = xy(row["pcb_x"], row["pcb_y"])
                px, py = xy(row["panel_x"], row["panel_y"])
                color = RED if not row["passed"] else BLUE
                r = max(3, row.get("pcb_diameter", 3.2) * scale / 2)
                c.create_oval(x - r, y - r, x + r, y + r, outline=color, width=2)
                c.create_line(px, py, x, y, fill=color, width=2.5)
                if not row["passed"] or self.selected_hole == idx:
                    c.create_oval(x - 4, y - 4, x + 4, y + 4, fill=RED, outline=WHITE)
                    c.create_oval(px - 3, py - 3, px + 3, py + 3, fill=WHITE, outline=RED, width=2)
                c.create_text(x + r + 7, y - r - 5, text=row["name"], anchor="sw", fill=color, font=("Microsoft YaHei UI", 10, "bold"))
                tag = f"hole-{idx}"
                c.create_oval(x - r - 9, y - r - 9, x + r + 9, y + r + 9, outline="", fill="", tags=tag)
                c.tag_bind(tag, "<Button-1>", lambda e, index=idx: self._select_index(index))
                if self.selected_hole == idx:
                    c.create_oval(x - r - 7, y - r - 7, x + r + 7, y + r + 7, outline=RED, width=1, dash=(4, 3))
            bad = [k for k, value in self.result.get("board_overrun", {}).items() if value > (self.config or {}).get("edge_tolerance_mm", .01)]
            if bad:
                label = "板框越界：" + " / ".join({"left": "左", "right": "右", "bottom": "下", "top": "上"}[k] + f' {self.result["board_overrun"][k]:.2f} mm' for k in bad)
                c.create_text(width / 2, 18, text=label, fill=RED, font=("Microsoft YaHei UI", 11, "bold"), anchor="n")
        elif self.pcb:
            for hole in self.pcb.get("holes", []):
                try:
                    x, y = xy(*transform_point((hole["x"], hole["y"]), self._make_config()))
                except Exception:
                    x, y = xy(hole["x"], hole["y"])
                r = max(3, hole["diameter"] * scale / 2)
                c.create_oval(x - r, y - r, x + r, y + r, outline=BLUE, width=2)
                c.create_text(x + r + 6, y - r - 4, text=hole.get("name", hole["id"]), fill=BLUE, anchor="sw", font=("Microsoft YaHei UI", 10))
        if self.dirty and self.result:
            c.create_text(width - 14, 14, text="上次检查结果 · 待更新", fill=MUTED, anchor="ne", font=("Microsoft YaHei UI", 9))

    def _select_index(self, idx):
        self.table.selection_set(str(idx))
        self.table.focus(str(idx))
        self.table.see(str(idx))
        self._table_selected()

    def export_current_report(self, target_dir=None):
        if not self.result or self.dirty:
            self._show_error("报告尚未就绪", "请先完成当前输入与参数的检查，再导出报告。")
            return None
        try:
            from .eda import project_matches_snapshot
            dxf_digest = hashlib.sha256(self.panel_path.read_bytes()).hexdigest()
            if dxf_digest != self.panel.get("source_sha256") or not project_matches_snapshot(self.project_path, self.pcb):
                self._show_error("源文件已改变，请重新检查", "检查完成后原生工程或 DXF 已在磁盘上变化；请重新读取并检查，再导出与该版本一致的报告。")
                return None
        except Exception as exc:
            self._show_error("无法确认源文件版本", f"请确认输入文件仍存在，重新检查后导出。{exc}")
            return None
        if target_dir is None:
            target_dir = filedialog.askdirectory(parent=self.root, title="选择本地检查报告文件夹")
        if not target_dir:
            return None
        try:
            paths = export_report(target_dir, self.pcb, self.panel, self.config, self.result,
                source_info={"eda_project": self.project_path, "plate_dxf": self.panel_path})
        except Exception as exc:
            self._show_error("报告导出失败", exc)
            return None
        self.status_var.set("已导出本地 HTML 和 JSON 检查报告；可查看几何、配对、参数和源文件摘要。")
        return paths

    def close(self):
        if self.busy:
            self.status_var.set("正在读取原生工程，请等待读取会话结束后关闭窗口。")
            return
        self._save_preferences()
        self._closing = True
        self.root.destroy()


def main(project_root=None):
    root = tk.Tk()
    app = App(root, project_root or Path(__file__).resolve().parents[2])
    root.mainloop()
    return app

