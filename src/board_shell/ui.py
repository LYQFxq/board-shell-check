"""Native single-window checker. All native EDA reads use background workers.

Public integration surface: App(root, project_root), load_sample(case),
read_project_list(), run_check(), export_current_report(target_dir=None).
No result snapshots are substituted for reads of the selected native inputs.
"""
from __future__ import annotations

import gc
import json
import hashlib
import math
import os
import queue
import sys
import threading
from time import monotonic
import tkinter as tk
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk
from .ui_lifetime import bind_marker, defer_exit, finish_exit, watch
from . import APP_NAME, DESKTOP_BUILD

from .core import ValidationError, check_geometry, read_dxf, transform_point
from .eda import read_project
from .input_guard import check_destination
from .report import export_report
from .assembly import load_assembly_file, assembly_matches_snapshot
from .display import configure_tk_display, enable_system_dpi_awareness, scale_widget_spacing
from .window_icons import install_window_icons, set_app_user_model_id
from .ui_outline import outline_items, outline_row, outline_detail
from .ui_obstacles import ObstacleView
from .ui_review import ReviewTab
from .ui_variant import edit_variant
from .ui_diagrams import draw_magnifier, draw_section, segment_part
from .ui_mesh import draw_mesh
from .ui_async_preview import LatestPreviewRenderer
from .ui_mesh import prepare_preview
from .review import candidate_scope, issues, scope_summary, stack_metric
from .viewport import Viewport
try:
    from .stl import read_stl, slice_stl
except ImportError:
    read_stl = slice_stl = None

from .ui_theme import (GROUND, WHITE, INK, MUTED, BORDER, BLUE, RED, GREEN, AMBER,
                       WASH, FACE, DIGITS, INSET, GUTTER, install_theme, color_rows, auto_scrollbar, fitted_label)
from .ui_icons import decorate
from .ui_workspace import (command_bar, scope_strip, update_action, start_panel,
                           section, advance)


def stl_settings(units, axis, level_mm, max_chord_error_mm):
    """Validate explicit section settings without guessing an STL unit."""
    if units not in ("mm", "cm", "m", "inch"):
        raise ValidationError("请选择 STL 原始坐标的单位：mm、cm、m 或 inch；不能自动猜测。")
    if axis not in ("x", "y", "z"):
        raise ValidationError("请选择截面轴 x、y 或 z。")
    try:
        level, error = float(level_mm), float(max_chord_error_mm)
    except (TypeError, ValueError, OverflowError):
        raise ValidationError("截面位置与近似门限必须填写毫米数值。")
    if not math.isfinite(level) or not math.isfinite(error) or error <= 0:
        raise ValidationError("截面位置必须有限；最大弦高 / 近似门限必须是大于零的有限毫米数值。")
    return {"units": units, "axis": axis, "level_mm": level, "max_chord_error_mm": error}


def row_status(row):
    return row.get("status", "pass" if row.get("passed") else "fail")


class App:
    def __init__(self, root: tk.Tk, project_root, *, eda_cli=None):
        # Dispose unreachable variables from a previous Tk session on its
        # owner thread, before a file/preview worker can trigger cyclic GC.
        gc.collect()
        self._page_cleanup = None
        self.root, self.project_root = root, Path(project_root)
        from .windows_update import home_for
        self.runtime_dir = home_for(self.project_root) / ".runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        from .ui_mouse import read_steps
        self.mouse_dialog = None
        self.root._wheel_steps = read_steps(self.runtime_dir)
        self.root.bind("<F1>", self._mouse_settings)
        self.sample_cases, self.sample_manifest_error = self._load_sample_cases()
        self.project_path = self.panel_path = self.assembly_path = None
        self.panel_source_mode, self.stl_options, self.stl_model = "dxf", None, None
        self.sample_pair_hints = {}
        self.assembly_data = None
        self._assembly_invalidated = False
        self.pcb = self.panel = self.result = self.config = None
        self.pcbs, self.area_options, self.pair_vars, self.pair_choices = [], {}, {}, {}
        self.hole_selected_vars, self.pair_combos = {}, {}
        self.only_selected = tk.BooleanVar(value=False)
        self.pair_checks = {}
        self.active_pair = None
        self._pair_scope = None
        self.assembly_view = None
        self.selected_hole = None
        self.selected_outline_violation = None
        self.outline_violations = []
        self.problems, self.problem_cursor = [], -1
        self.viewport = Viewport()
        self._viewport_source = None
        self._pan_start = None
        self._plot_split_fraction = .60
        self._manual_plot_split = False
        self._result_split_fraction = .66
        self._last_report_paths = None
        self.input_mode, self.loaded_sample_id = "empty", None
        self._programmatic_input_depth, self._pending_sample = 0, None
        self._input_revision = 0
        self._needs_pcb_choice = False
        self._native_source_files = None
        self.settings_dialog = None
        self.stl_dialog = None
        self.stl_dialog_vars = {}
        self.busy, self.dirty, self._closing = False, True, False
        self._mesh_preview_worker = None
        self._solid_buffer=self._mesh_motion=self._next_motion=self._mesh_timer=None
        self._mesh_preview_requested_key = None
        self._mesh_preview_current_key = None
        self._mesh_preview_error = None
        self.events, self.action_controls = queue.Queue(), []
        local_eda = Path("E:/电脑软件/lceda-pro/lceda-pro.exe")
        self.exe_var = tk.StringVar(value=local_eda.as_posix() if local_eda.is_file() else "")
        self.pcb_var, self.area_var = tk.StringVar(), tk.StringVar()
        self.origin_x, self.origin_y = tk.StringVar(value="0.00"), tk.StringVar(value="0.00")
        self.rotation, self.tolerance = tk.StringVar(value="0"), tk.StringVar(value="0.30")
        self.edge_tolerance, self.sample_var = tk.StringVar(value="0.01"), tk.StringVar(value="正常配合")
        self.input_state_var = tk.StringVar(value="尚未载入")
        self.independent_holes_confirmed = tk.BooleanVar(value=False)
        self.source_label = tk.StringVar(value="未选工程")
        self.panel_label = tk.StringVar(value="选择毫米 DXF 或指定 STL 截面")
        self.assembly_label = tk.StringVar(value="未选装配尺寸 JSON，未查高度与接口")
        self.hole_count_var = tk.StringVar(value="仅校核勾选的安装孔。")
        self.assembly_summary = tk.StringVar(value="用装配尺寸 JSON 设置安装高度、堆叠和侧板开口。")
        self.assembly_detail = tk.StringVar(value="选中元件或接口，查看剖面和投影。")
        self.status_var = tk.StringVar(value="读取原生 PCB 需安装嘉立创 EDA 专业版。")
        self.summary_var = tk.StringVar(value="等待检查")
        self.evidence_var = tk.StringVar(value="检查高度、接口和局部干涉需装配尺寸。")
        self.edge_var = tk.StringVar(value="板框越界：—")
        self.scope_var = tk.StringVar(value="孔位 —    板框 —    装配净空 未配置")
        self.detail_var = tk.StringVar(value="选孔可定位 PCB 和底板的孔中心。")
        self.outline_detail_var = tk.StringVar(value="板框尚未检查。")
        self._style()
        self._build()
        self.joint_window = None
        self.print_page = None
        self.layout_page = None
        self.curve_page = None
        self.service_page = None
        self.bench_page = None
        self.shell_page = self.retro_page = None
        self.root.bind("<F2>",self._page_shortcut)
        self.root.bind("<F3>",self._page_shortcut)
        self.root.bind("<F4>",self._page_shortcut)
        self.root.bind("<F5>",self._page_shortcut)
        self.root.bind("<F6>",self._page_shortcut)
        self.root.bind("<F7>",self._page_shortcut)
        self.root.bind("<F8>",self._page_shortcut)
        self.root.bind("<Control-Return>",self._page_shortcut)
        self.root.bind("<F9>",self._page_shortcut)
        self.root.bind("<Control-s>",self._page_shortcut)
        self.root.bind("<Escape>",self._cancel_preview,add="+")
        self.summary_var.trace_add("write", self._refresh_scope_summary)
        scale_widget_spacing(self.root, self.display["scale"])
        self._load_preferences()
        # Startup options belong to the initial state. Later reader edits still invalidate results.
        if eda_cli:
            self.exe_var.set(str(eda_cli))
        if self.sample_manifest_error:
            self.status_var.set(self.sample_manifest_error)
        self.pcb_var.trace_add("write", self._pcb_changed)
        for var in (self.origin_x, self.origin_y, self.rotation, self.tolerance, self.edge_tolerance,
                    self.area_var, self.exe_var, self.independent_holes_confirmed):
            var.trace_add("write", self._setting_changed)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.native_icons = install_window_icons(self.root, self.project_root / "assets" / "workbench.ico")
        self.ui_trace = None
        if os.environ.get("BOARD_SHELL_UI_TRACE") == "1":
            from .ui_trace import LocalTrace
            try:
                self.ui_trace = LocalTrace(self)
                self.root.title(self.root.title() + "    ·    本地记录中    F12 标记")
            except OSError:
                self.status_var.set("无法创建交互记录，请检查运行目录权限。其他功能仍可使用。")
        self._poll_id = self.root.after(80, self._poll_events)

    def _cancel_preview(self,event):
        if getattr(self,"quick_page",None):
            return self.quick_page.shortcut(event)
        if getattr(self,"retro_page",None):
            return self.retro_page.shortcut(event)
        if getattr(self,"shell_page",None):
            return self.shell_page.shortcut(event)
        if getattr(self,"bench_page",None):
            return "break"
        page=getattr(self,"layout_page",None)
        if page and not (self.print_page or self.service_page or page.busy or page.editor) and page.proposal:
            return self._page_shortcut(event)

    def _page_shortcut(self,event):
        if getattr(self,"quick_page",None):
            return self.quick_page.shortcut(event)
        if getattr(self,"retro_page",None):
            return self.retro_page.shortcut(event)
        if event.keysym=="F2":
            self.start_retro.invoke()
            return "break"
        if getattr(self,"shell_page",None):
            return self.shell_page.shortcut(event)
        if event.keysym=="F3":
            self.shell_button.invoke()
            return "break"
        if getattr(self,"bench_page",None):
            return self.bench_page.shortcut(event)
        link=getattr(self,"service_page",None)
        if link and not self.print_page:
            if not link.busy:
                if event.keysym=="F4":
                    link.close()
                elif event.keysym=="Return" and link.tab=="check":
                    link.check_btn.invoke()
                elif event.keysym=="s":
                    (link.note_save if link.tab=="notes" else link.export_btn).invoke()
            return "break"
        if event.keysym=="F4":
            if not self.layout_page and not self.curve_page and not self.print_page and not (self.joint_window and self.joint_window.active):
                self.service_button.invoke()
            return "break"
        layout=getattr(self,"layout_page",None)
        if layout and not self.print_page:
            if layout.busy:
                return "break"
            if layout.editor:
                if event.keysym=="s":
                    layout.editor.save_button.invoke()
                return "break"
            if event.keysym=="F6":
                layout.close()
            elif event.keysym=="Escape":
                layout.cancel_preview()
            elif event.keysym=="s":
                layout.save_dialog()
            elif event.keysym=="Return":
                if layout.notebook.select()==str(layout.moves):
                    (layout.accept_move if layout.proposal else layout.start_moves).invoke()
                else:
                    layout.solve_button.invoke()
            return "break"
        test = getattr(self,"print_page",None)
        if test:
            if event.keysym=="Return":
                test.generate_button.invoke()
            elif event.keysym=="s":
                test.export_button.invoke()
            elif event.keysym=="F7":
                test.close()
            return "break"
        curve=getattr(self,"curve_page",None)
        if curve:
            if not curve.busy:
                if event.keysym=="F5":
                    curve.close()
                elif event.keysym=="s":
                    curve.export_btn.invoke()
                elif event.keysym=="Return":
                    curve.run_btn.invoke()
                elif event.keysym=="F7":
                    curve.frame_btn.invoke()
            return "break"
        page = self.joint_window
        if event.keysym=="F5":
            if not page or not page.active:
                self.curve_button.invoke()
            return "break"
        if event.keysym=="F6":
            if page and page.active:
                page.layout_button.invoke()
            else:
                self.layout_button.invoke()
            return "break"
        if event.keysym=="F7":
            if page and page.active:
                page.print_button.invoke()
            else:
                from .ui_print import open_print
                open_print(self)
            return "break"
        if page is not None and page.active:
            if event.keysym=="F8":
                page.next_problem()
            elif event.keysym=="F9":
                page.toggle_size()
            elif event.keysym=="s":
                page.save_button.invoke()
            elif not page.busy:
                page.read_button.invoke()
        elif event.keysym=="F9":
            from .ui_cohousing import open_study
            page = open_study(self)
            if page and not page.narrow:
                page.toggle_size()
        elif event.keysym=="F8":
            self.next_issue(event)
        elif event.keysym=="Return":
            if self.launch_panel and self.launch_panel.winfo_manager():
                self.begin_fit.invoke()
            else:
                advance(self)
        else:
            return None
        return "break"

    def _style(self):
        self.root.title(APP_NAME + " " + DESKTOP_BUILD)
        self.display = configure_tk_display(self.root)
        self.root.configure(bg=GROUND)
        try:
            self.root.iconbitmap(str(self.project_root / "assets" / "workbench.ico"))
        except tk.TclError:
            pass
        install_theme(self)

    def _px(self, value):
        return max(1, round(value*self.display["scale"]))

    def _button(self, parent, text, command, **kwargs):
        button = ttk.Button(parent, text=text, command=command, **kwargs)
        self.action_controls.append(button)
        return button

    @staticmethod
    def _horizontal_scroll(parent, table):
        return auto_scrollbar(parent,table,"horizontal",row=1,column=0)

    def _build(self):
        command_bar(self)
        body = ttk.Frame(self.root, style="Ground.TFrame", padding=(12, 12, 12, 0))
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        left = ttk.Frame(body, width=self._px(326), padding=INSET)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.grid_propagate(False)
        left.columnconfigure(0, weight=1)
        self._build_controls(left)
        sheet = ttk.Frame(body, style="Sheet.TFrame", borderwidth=0, padding=(16,12,16,12))
        sheet.grid(row=0, column=1, sticky="nsew")
        sheet.columnconfigure(0, weight=1)
        sheet.rowconfigure(3, weight=1)
        result_head = ttk.Frame(sheet, style="Sheet.TFrame")
        result_head.grid(row=0, column=0, sticky="ew")
        self.result_label = ttk.Label(result_head, textvariable=self.summary_var, style="Result.TLabel")
        self.export_button = self._button(result_head, "导出检查报告", self.export_current_report, style="Action.TButton")
        decorate(self.export_button,"export",self._px,WHITE).pack(side="right")
        self.export_button.state(["disabled"])
        self.open_report_button = ttk.Button(result_head, text="打开报告", command=self.open_last_report)
        self.open_report_button.pack(side="right", padx=(0, GUTTER))
        self.open_report_button.state(["disabled"])
        self.next_issue_button = ttk.Button(result_head, text="下一个问题  F8", command=self.next_issue, style="Tint.TButton")
        decorate(self.next_issue_button,"target",self._px,BLUE).pack(side="right", padx=(0, GUTTER))
        self.next_issue_button.state(["disabled"])
        self.result_label.pack(side="left", fill="x", expand=True)
        self.result_label.bind("<Configure>", lambda e: self.result_label.configure(wraplength=max(80,e.width-4)))
        self.evidence_label = ttk.Label(sheet, textvariable=self.evidence_var, style="Caption.TLabel", wraplength=self._px(850))
        self.evidence_label.grid(row=1, column=0, sticky="ew", pady=(4, 8))
        self.evidence_label.bind("<Configure>",lambda e:self.evidence_label.configure(wraplength=max(120,e.width-self._px(8))))
        scope_strip(self, sheet)
        self.tabs = ttk.Notebook(sheet)
        self.tabs.grid(row=3, column=0, sticky="nsew")
        self.hole_tab = ttk.Frame(self.tabs, style="Sheet.TFrame", padding=(0, 8, 0, 0))
        self.hole_tab.columnconfigure(0, weight=1)
        self.hole_tab.rowconfigure(0, weight=1)
        self.tabs.add(self.hole_tab, text="孔位与板框")
        self.assembly_tab = ttk.Frame(self.tabs, style="Sheet.TFrame", padding=(0, 8, 0, 0))
        self.tabs.add(self.assembly_tab, text="装配净空与接口")
        self.plot_panes = ttk.Panedwindow(self.hole_tab, orient="vertical")
        self.plot_panes.grid(row=0, column=0, sticky="nsew")
        figure = ttk.Frame(self.plot_panes, style="Sheet.TFrame")
        figure.columnconfigure(0, weight=1)
        figure.rowconfigure(0, weight=1)
        result_area = ttk.Frame(self.plot_panes, style="Sheet.TFrame", padding=(0, 8, 0, 0))
        result_area.columnconfigure(0, weight=1)
        result_area.rowconfigure(1, weight=1)
        self.plot_panes.add(figure, weight=3)
        self.plot_panes.add(result_area, weight=2)
        self.plot_panes.bind("<Configure>", self._resize_plot_split)
        self.plot_panes.bind("<ButtonRelease-1>", self._remember_plot_split)
        self.canvas = tk.Canvas(figure, bg=WASH, highlightthickness=0)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.canvas.bind("<Configure>", lambda e: self._draw())
        self.canvas.bind("<MouseWheel>", self._wheel_zoom)
        from .view_controls import MiddleClicks
        self._middle_clicks = MiddleClicks(self.canvas)
        self.canvas.bind("<Double-Button-2>", lambda e: self._begin_pan(e, second=True))
        for gesture in ("<KeyPress-f>","<KeyPress-F>"):
            self.canvas.bind(gesture,self._fit_view)
        for button in (2, 3):
            self.canvas.bind(f"<ButtonPress-{button}>", self._begin_pan)
            self.canvas.bind(f"<B{button}-Motion>", self._move_pan)
            self.canvas.bind(f"<ButtonRelease-{button}>", self._end_pan)
        canvas_foot = ttk.Frame(figure, style="Sheet.TFrame")
        canvas_foot.grid(row=1, column=0, sticky="ew", pady=(5, 5))
        self.fit_view_button = self._button(canvas_foot, "适合视图", self._fit_view, style="Compact.TButton")
        self.fit_view_button.pack(side="right")
        self.locate_view_button = self._button(canvas_foot, "定位选中", self._locate_selected, style="Compact.TButton")
        self.locate_view_button.pack(side="right", padx=(0, 5))
        self._button(canvas_foot, "−", lambda: self._zoom_view(1/1.25), width=2, style="Compact.TButton").pack(side="right", padx=(0, 5))
        self._button(canvas_foot, "+", lambda: self._zoom_view(1.25), width=2, style="Compact.TButton").pack(side="right", padx=(0, 5))
        for caption, tone in (("PCB",BLUE),("底板 / 截面","#667b8e"),("未通过",RED),("选中",INK)):
            key=tk.Canvas(canvas_foot,width=self._px(14),height=self._px(14),highlightthickness=0,bg=WHITE)
            key.pack(side="left",padx=(1,4))
            if caption=="选中":
                key.create_oval(self._px(1),self._px(1),self._px(13),self._px(13),outline=tone,dash=(2,2))
            else:
                key.create_line(0,self._px(7),self._px(14),self._px(7),fill=tone,width=self._px(3))
            ttk.Label(canvas_foot,text=caption,style="Caption.TLabel").pack(side="left",padx=(0,12))
        self.edge_label=ttk.Label(result_area, textvariable=self.edge_var, style="Strong.TLabel", wraplength=self._px(685))
        self.edge_label.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        result_panes = ttk.Panedwindow(result_area, orient="horizontal")
        result_panes.grid(row=1, column=0, sticky="nsew")
        result_tables = ttk.Frame(result_panes, style="Sheet.TFrame")
        result_tables.columnconfigure(0, weight=1)
        result_tables.rowconfigure(0, weight=1)
        detail_side = ttk.Frame(result_panes, style="Sheet.TFrame", padding=(10, 0, 0, 0))
        detail_side.columnconfigure(0, weight=1)
        detail_side.rowconfigure(1, weight=1)
        result_panes.add(result_tables, weight=7)
        result_panes.add(detail_side, weight=4)
        self.result_panes = result_panes
        result_panes.bind("<Configure>", self._resize_result_split)
        result_panes.bind("<ButtonRelease-1>", self._remember_result_split)
        table_box = ttk.Frame(result_tables, style="Sheet.TFrame")
        table_box.grid(row=0, column=0, sticky="nsew")
        table_box.columnconfigure(0, weight=1)
        table_box.rowconfigure(0, weight=1)
        self.table = ttk.Treeview(table_box, style="Measured.Treeview", columns=("hole", "pair", "dx", "dy", "distance", "tolerance", "result"), show="headings", height=3, selectmode="browse")
        columns = [("hole","PCB 孔",54,"w"),("pair","底板孔",54,"w"),("dx","ΔX",71,"e"),
                   ("dy","ΔY",71,"e"),("distance","中心距",66,"e"),
                   ("tolerance","容差",53,"e"),("result","判定",69,"center")]
        for key, title, width, anchor in columns:
            self.table.heading(key, text=title, anchor=anchor)
            self.table.column(key, width=self._px(width), minwidth=self._px(width-5), anchor=anchor, stretch=True)
        self.table.grid(row=0, column=0, sticky="nsew")
        auto_scrollbar(table_box, self.table)
        self._horizontal_scroll(table_box, self.table)
        color_rows(self.table)
        self.table.bind("<<TreeviewSelect>>", self._table_selected)
        self.outline_box = ttk.Frame(result_tables)
        self.outline_box.columnconfigure(0, weight=1)
        self.outline_box.grid(row=1,column=0,sticky="ew",pady=(4,0))
        self.outline_box.grid_remove()
        self.outline_violation_table = ttk.Treeview(self.outline_box, columns=("item", "kind", "edge", "point"), show="headings", height=1, selectmode="browse")
        for key, title, width in (("item", "越界项", 64), ("kind", "类型", 104), ("edge", "板框位置", 90), ("point", "定位坐标 / mm", 166)):
            self.outline_violation_table.heading(key, text=title, anchor="w")
            self.outline_violation_table.column(key, width=self._px(width), minwidth=self._px(55), anchor="w", stretch=True)
        self.outline_violation_table.grid(row=0, column=0, sticky="ew")
        auto_scrollbar(self.outline_box,self.outline_violation_table)
        self._horizontal_scroll(self.outline_box,self.outline_violation_table)
        color_rows(self.outline_violation_table)
        self.outline_violation_table.grid_remove()
        self.outline_violation_table.bind("<<TreeviewSelect>>", self._outline_table_selected)
        self.outline_violation_table.bind("<Return>", self._outline_table_selected)
        self.outline_violation_table.bind("<space>", self._outline_table_selected)
        detail_head = ttk.Frame(detail_side, style="Sheet.TFrame")
        detail_head.grid(row=0, column=0, sticky="ew", pady=(0, 5))
        ttk.Label(detail_head, text="定位依据", style="Strong.TLabel").pack(side="left")
        self.detail_expand=ttk.Button(detail_head,text="展开",command=self._show_detail,style="Compact.TButton")
        self.detail_expand.pack(side="right")
        ttk.Button(detail_head, text="复制详情", command=self._copy_detail,style="Compact.TButton").pack(side="right")
        detail_box = ttk.Frame(detail_side, style="Sheet.TFrame")
        detail_box.grid(row=1, column=0, sticky="nsew")
        detail_box.columnconfigure(0, weight=1)
        detail_box.rowconfigure(0, weight=1)
        self.detail_label = tk.Text(detail_box, width=28, height=4, wrap="word", background=WASH, foreground=INK,
                                    relief="flat", borderwidth=0, highlightthickness=0,
                                    font=("Microsoft YaHei UI", 10), padx=self._px(9), pady=self._px(6), state="disabled")
        self.detail_label.grid(row=0, column=0, sticky="nsew")
        auto_scrollbar(detail_box,self.detail_label)
        self._build_detail_sheet()
        self.detail_var.trace_add("write", self._sync_detail_text)
        self._sync_detail_text()
        self.outline_detail_label = self.detail_label
        ttk.Label(result_area, text="单位 mm     ·     滚轮向前放大，中键平移    ·    F1 调速度", style="Caption.TLabel").grid(row=2, column=0, sticky="w", pady=(4, 0))
        sheet.bind("<Configure>", lambda e: [w.configure(wraplength=max(self._px(300), e.width-self._px(42))) for w in (self.evidence_label, self.edge_label)])
        start_panel(self)
        self._build_assembly_tab()
        self._build_model_tab()
        self.obstacle_view = ObstacleView(self)
        self.review_tab = ReviewTab(self)
        bottom = ttk.Frame(self.root, style="Ground.TFrame",padding=(14,5,14,6))
        bottom.pack(side="bottom", fill="x", before=body)
        self.progress = ttk.Progressbar(bottom, mode="indeterminate", length=self._px(130))
        from .ui_retrofit import open_retro
        self.start_retro=self._button(bottom,"旧壳换板  F2",lambda:open_retro(self),style="Compact.TButton",takefocus=False)
        self.start_retro.pack(side="right",padx=(6,0))
        ttk.Label(bottom,text="Ctrl + Enter  检查    /    F8  定位    /    F9  并排共壳",style="Status.TLabel").pack(side="right",padx=(12,0))
        self.status_label = ttk.Label(bottom,textvariable=self.status_var,style="Status.TLabel",wraplength=self._px(850))
        self.status_label.pack(side="left",fill="x",expand=True)
        self.status_label.bind("<Configure>", lambda e:self.status_label.configure(wraplength=max(self._px(100),e.width-4)))
        update_action(self)

    def _choose_reference(self):
        self.tabs.select(self.review_tab.tab)
        self.review_tab.choose()

    def _refresh_review(self):
        current = self.result if not self.busy and not self.dirty else None
        self.problems, self.problem_cursor = issues(current), -1
        self.next_issue_button.configure(text=f"定位问题 {len(self.problems)}  F8" if self.problems else "定位问题  F8")
        self.next_issue_button.state(["!disabled" if self.problems else "disabled"])
        self.obstacle_view.refresh(current)
        self.review_tab.refresh()

    def _reveal_check(self):
        """Show the first finding once. Keep the check's status and warnings intact."""
        if not self.result or self.busy or self.dirty:
            return
        if not self.problems:
            self.tabs.select(self.hole_tab)
            return
        self.problem_cursor = 0
        self.locate_result(*self.problems[0]["locate"])
        self.next_issue_button.configure(text=(
            f"下一项 1/{len(self.problems)}  F8" if len(self.problems)>1 else "定位问题  F8"))

    def next_issue(self, _event=None):
        if self.busy or self.dirty or not self.problems:
            return
        self.problem_cursor = (self.problem_cursor + 1) % len(self.problems)
        item = self.problems[self.problem_cursor]
        self.locate_result(*item["locate"])
        self.next_issue_button.configure(text=f'下一项 {self.problem_cursor + 1}/{len(self.problems)}  F8')
        self.status_var.set(f'问题 {self.problem_cursor+1}/{len(self.problems)}    {item["label"]}    {item["note"]}')

    def locate_result(self, kind, index):
        if self.busy or self.dirty or not self.result:
            return
        if kind in ("hole", "outline"):
            self.tabs.select(self.hole_tab)
            if kind == "hole":
                self._select_index(index)
            elif not self.select_outline_violation(index):
                self._fit_view()
                self.detail_var.set("本次板框通过，未检出越界。")
                return
            if not self.viewport.auto_fit:
                self._locate_selected()
        elif kind == "model":
            if self.stl_model:
                self.model_mode.set("section")
            self.tabs.select(self.model_tab)
        elif kind == "obstacle":
            self.tabs.select(self.obstacle_view.tab)
            self.obstacle_view.select(index)
        elif kind in ("height", "port", "stack"):
            self.tabs.select(self.assembly_tab)
            if kind == "stack":
                layer = self.result["assembly"]
                self.assembly_view = ("stack", layer) if layer.get("stack") else None
                for current in (self.height_table, self.port_table):
                    current.selection_remove(*current.selection())
                self.assembly_canvas_title.set("板厚层与盖板 · mm")
                if layer.get("stack"):
                    self.assembly_detail.set(stack_metric(layer)[2])
                else:
                    self._populate_assembly()
                self._draw_assembly()
                return
            table = self.height_table if kind=="height" else self.port_table
            key = str(index)
            if table.exists(key):
                table.selection_set(key)
                table.focus(key)
                table.see(key)
                (self._height_selected if kind=="height" else self._port_selected)()

    def _build_detail_sheet(self):
        page=self.detail_overlay=ttk.Frame(self.hole_tab,style="Sheet.TFrame",padding=12)
        page.columnconfigure(0,weight=1)
        page.rowconfigure(1,weight=1)
        head=ttk.Frame(page,style="Sheet.TFrame")
        head.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,10))
        self.detail_return=ttk.Button(head,text="返回叠图",command=self._hide_detail,style="Tint.TButton")
        decorate(self.detail_return,"back",self._px,BLUE)
        self.detail_return.pack(side="left")
        ttk.Label(head,text="定位与计算依据　·　mm",style="Strong.TLabel").pack(side="left",padx=16)
        ttk.Button(head,text="复制详情",command=self._copy_detail,style="Compact.TButton").pack(side="right")
        self.detail_full=tk.Text(page,wrap="word",height=1,width=1,background=WASH,foreground=INK,
                                  font=("Microsoft YaHei UI",11),spacing3=self._px(7),bd=0,relief="flat",
                                  padx=self._px(16),pady=self._px(15),highlightthickness=0,state="disabled")
        self.detail_full.grid(row=1,column=0,sticky="nsew")
        auto_scrollbar(page,self.detail_full,row=1)
        for w in (self.detail_return,self.detail_full):
            w.bind("<Escape>",lambda _e:self._hide_detail())

    def _show_detail(self):
        if self.dirty or self.busy or not self.result:
            return
        self.detail_full.configure(state="normal")
        self.detail_full.delete("1.0","end")
        self.detail_full.insert("1.0",self.detail_var.get())
        self.detail_full.yview_moveto(0)
        self.detail_full.configure(state="disabled")
        self.detail_overlay.place(x=0,y=0,relwidth=1,relheight=1)
        self.detail_overlay.lift()
        self.detail_return.focus_set()

    def _hide_detail(self,*,restore=True):
        if self.detail_overlay.winfo_manager():
            self.detail_overlay.place_forget()
            self.detail_full.configure(state="normal")
            self.detail_full.delete("1.0","end")
            self.detail_full.configure(state="disabled")
            if restore:
                self.detail_expand.focus_set()

    def _sync_detail_text(self, *_):
        self._hide_detail(restore=False)
        self.detail_expand.state(["!disabled" if self.result and not self.dirty and not self.busy else "disabled"])
        self.detail_label.configure(state="normal")
        self.detail_label.delete("1.0", "end")
        self.detail_label.insert("1.0", self.detail_var.get())
        self.detail_label.yview_moveto(0)
        self.detail_label.configure(state="disabled")

    def _copy_detail(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.detail_var.get())
        self.status_var.set("已复制当前定位与计算依据。")

    def _resize_plot_split(self, event=None):
        if event is None and (self._manual_plot_split or not self.plot_panes.winfo_ismapped()):
            return
        height=self.plot_panes.winfo_height() if event is None else event.height
        if height > self._px(240):
            target=round(height*self._plot_split_fraction)
            if not self._manual_plot_split:
                # Include the separate boundary heading and row when present.
                need=288 if self.outline_violations else 228
                target=min(target,max(self._px(210),height-self._px(need)))
            if abs(self.plot_panes.sashpos(0)-target)>1:
                self.plot_panes.sashpos(0,target)

    def _remember_plot_split(self, _event=None):
        height = self.plot_panes.winfo_height()
        if height > 1:
            self._manual_plot_split=True
            # Keep both sections usable, while allowing more room for either.
            self._plot_split_fraction = max(.35, min(.72, self.plot_panes.sashpos(0)/height))
            self.plot_panes.sashpos(0, round(height*self._plot_split_fraction))

    def _refresh_scope_summary(self, *_):
        result = self.result if not self.dirty and not self.busy else None
        if not result:
            label = "待检查" if self.assembly_data else "文件未就绪" if self.assembly_path else "未配置 / 未判断"
            self.scope_var.set("孔位 待检查    ·    板框 待检查    ·    装配净空 " + label)
            return
        self.scope_var.set(scope_summary(result))

    def _resize_result_split(self, event):
        if event.width > self._px(400):
            self.result_panes.sashpos(0, round(event.width*self._result_split_fraction))

    def _remember_result_split(self, _event=None):
        width = self.result_panes.winfo_width()
        if width > 1:
            self._result_split_fraction = max(.50, min(.78, self.result_panes.sashpos(0)/width))
            self.result_panes.sashpos(0, round(width*self._result_split_fraction))

    def _fit_view(self, event=None):
        self._end_pan()
        self.viewport.auto_fit = True
        self._draw()
        return "break"

    def _zoom_view(self, factor, x=None, y=None):
        self._middle_clicks.cancel()
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        self.viewport.zoom_at(factor, width/2 if x is None else x, height/2 if y is None else y, width, height)
        self._draw()

    def _wheel_zoom(self, event):
        if event.delta:
            from .view_controls import wheel_factor
            self.canvas.focus_set()
            factor = wheel_factor(event.delta, step=self.root._wheel_steps[0], fine=bool(getattr(event,"state",0) & 1))
            self._zoom_view(factor, event.x, event.y)
        return "break"

    def _begin_pan(self, event, *, second=False):
        self._middle_clicks.press(event, second)
        self.canvas.focus_set()
        self._pan_start = (event.x, event.y)
        self.canvas.configure(cursor="fleur")
        return "break"

    def _move_pan(self, event):
        self._middle_clicks.move(event)
        if self._pan_start:
            self.viewport.pan(event.x-self._pan_start[0], event.y-self._pan_start[1])
            self._pan_start = (event.x, event.y)
            self._draw()
        return "break"

    def _end_pan(self, _event=None):
        self._pan_start = None
        self.canvas.configure(cursor="")
        if self._middle_clicks.release(_event):
            self.viewport.auto_fit = True
            self._draw()
        return "break"

    def _locate_selected(self):
        if self.dirty or not self.result:
            self.status_var.set("请先检查，再选择孔位或 B 编号越界项。")
            return
        point = None
        if self.selected_hole is not None:
            row = self.result["rows"][self.selected_hole]
            point = (row["pcb_x"], row["pcb_y"])
        elif self.selected_outline_violation is not None:
            item = self.outline_violations[self.selected_outline_violation]
            point = item.get("point", item.get("sample_point"))
        if point is None:
            self.status_var.set("先选择孔位行或 B 编号越界项，再点击定位选中。")
            return
        self.viewport.center_x, self.viewport.center_y = point
        self.viewport.auto_fit = False
        self._draw()

    def _build_controls(self, left):
        samples=ttk.Frame(left)
        samples.grid(row=0,column=0,sticky="ew",pady=(0,4))
        samples.columnconfigure(1,weight=1)
        ttk.Label(samples,text="样例",style="Strong.TLabel").grid(row=0,column=0,padx=(0,8))
        self.sample_combo=ttk.Combobox(samples,textvariable=self.sample_var,
            values=[case["name"] for case in self.sample_cases],state="readonly",width=8,height=14)
        self.sample_combo.grid(row=0,column=1,sticky="ew")
        self._button(samples,"载入",lambda:self.load_sample(self.sample_var.get()),
                     style="Tint.TButton").grid(row=0,column=2,padx=(6,0))
        self.action_controls.append(self.sample_combo)
        self.input_state_label=fitted_label(self,left,self.input_state_var,style="Muted.TLabel")
        self.input_state_label.grid(row=1,column=0,sticky="ew",pady=(0,8))
        ttk.Frame(left,height=self._px(1),style="Rule.TFrame").grid(row=2,column=0,sticky="ew")
        row=section(left,"01","嘉立创 EDA 工程")
        row.grid(row=3,column=0,sticky="ew",pady=(8,0))
        self._button(row,"选择 .eprj3",self.choose_project,style="Compact.TButton").pack(side="right")
        self.source_caption=fitted_label(self,left,self.source_label)
        self.source_caption.grid(row=4,column=0,sticky="ew",pady=(0,4))
        pcb_row=ttk.Frame(left)
        pcb_row.grid(row=5,column=0,sticky="ew")
        self._button(pcb_row,"读 PCB",self.read_project_list,style="Compact.TButton").pack(side="right",padx=(5,0))
        self.pcb_combo=ttk.Combobox(pcb_row,textvariable=self.pcb_var,state="readonly",width=10)
        self.pcb_combo.pack(side="left",fill="x",expand=True)
        self.action_controls.append(self.pcb_combo)
        from .ui_u_shell import open_shell
        row=section(left,"02","机械输入")
        row.grid(row=6,column=0,sticky="ew",pady=(8,0))
        self.stl_input_button=self._button(row,"导入 STL",self.choose_stl,style="Compact.TButton")
        self.stl_input_button.pack(side="right")
        self.dxf_input_button=self._button(row,"选择 DXF",self.choose_panel,style="Compact.TButton")
        self.dxf_input_button.pack(side="right",padx=(0,5))
        self.shell_button=self._button(row,"生成底壳",lambda:open_shell(self),style="Compact.TButton")
        # Keep all three labels visible when Windows rounds font sizes up.
        for action in (self.shell_button, self.dxf_input_button, self.stl_input_button):
            action.configure(padding=(self._px(4), self._px(4)))
        self.shell_button.pack(side="right")
        self.panel_caption=fitted_label(self,left,self.panel_label)
        self.panel_caption.grid(row=7,column=0,sticky="ew",pady=(0,4))
        area=ttk.Frame(left)
        area.grid(row=8,column=0,sticky="ew")
        ttk.Label(area,text="允许范围",style="Muted.TLabel").pack(side="left",padx=(0,7))
        self.area_combo=ttk.Combobox(area,textvariable=self.area_var,state="readonly",width=12)
        self.area_combo.pack(side="left",fill="x",expand=True)
        self.action_controls.append(self.area_combo)
        row=section(left,"03","装配基准")
        row.grid(row=9,column=0,sticky="ew",pady=(12,4))
        ttk.Label(row,text="先旋转，再平移",style="Caption.TLabel").pack(side="right")
        coords=ttk.Frame(left)
        coords.grid(row=10,column=0,sticky="ew")
        self.registration_labels=[]
        for col, (label,var) in enumerate((("原点 X / mm",self.origin_x),("原点 Y / mm",self.origin_y),("逆时针 / °",self.rotation))):
            coords.columnconfigure(col,weight=1,uniform="axis")
            caption=ttk.Label(coords,text=label,style="Muted.TLabel")
            caption.grid(row=0,column=col,sticky="w",pady=(0,2))
            self.registration_labels.append(caption)
            widget=(ttk.Combobox(coords,textvariable=var,values=("0","90","180","270"),state="readonly",width=4)
                    if col==2 else ttk.Entry(coords,textvariable=var,width=5,font=DIGITS,justify="right"))
            widget.grid(row=1,column=col,sticky="ew",padx=(0,6 if col<2 else 0))
            self.action_controls.append(widget)
        tol=ttk.Frame(left)
        tol.grid(row=11,column=0,sticky="ew",pady=(7,0))
        ttk.Label(tol,text="孔中心容差 / mm",style="File.TLabel").pack(side="left")
        ttk.Label(tol,text="按图纸设定",style="Muted.TLabel").pack(side="left",padx=(10,0))
        entry=ttk.Entry(tol,textvariable=self.tolerance,width=9,font=DIGITS,justify="right")
        entry.pack(side="right")
        self.action_controls.append(entry)
        ttk.Frame(left,height=self._px(1),style="Rule.TFrame").grid(row=12,column=0,sticky="ew",pady=(8,8))
        pair_head=section(left,"04","安装孔配对")
        pair_head.grid(row=14,column=0,sticky="ew")
        self.selected_only_button=ttk.Checkbutton(pair_head,text="只看选检孔",variable=self.only_selected,
                                                   command=self._filter_pairs)
        self.selected_only_button.pack(side="right")
        self.action_controls.append(self.selected_only_button)
        ttk.Label(left,textvariable=self.hole_count_var,style="Muted.TLabel",wraplength=self._px(296)).grid(row=15,column=0,sticky="w",pady=(3,5))
        self.pair_container = ttk.Frame(left)
        self.pair_container.grid(row=16, column=0, sticky="nsew")
        self.pair_container.columnconfigure(0,weight=1)
        self.pair_container.rowconfigure(0,weight=1)
        self.pair_canvas = tk.Canvas(self.pair_container, width=self._px(240), height=self._px(132),
                                     bg=WHITE, highlightthickness=0)
        self.pair_canvas.grid(row=0,column=0,sticky="nsew")
        self.pair_scroll=auto_scrollbar(self.pair_container,self.pair_canvas)
        self.pair_frame = ttk.Frame(self.pair_canvas)
        self._pair_window = self.pair_canvas.create_window((0, 0), window=self.pair_frame, anchor="nw")
        self.pair_frame.bind("<Configure>", lambda e: self.pair_canvas.configure(scrollregion=self.pair_canvas.bbox("all")))
        self.pair_canvas.bind("<Configure>", lambda e: self.pair_canvas.itemconfigure(self._pair_window, width=e.width))
        self._pair_wheel_tag = f"BoardShellPairScroll:{self.pair_canvas}"
        self.pair_canvas.bind_class(self._pair_wheel_tag, "<MouseWheel>", self._scroll_pairs)
        self._bind_pair_scroll(self.pair_canvas)
        left.rowconfigure(16, weight=1)
        ttk.Label(self.pair_frame,text="读板后核对孔号与基准，再计算偏差。",style="Muted.TLabel",
                  justify="left",wraplength=self._px(270)).pack(anchor="w",pady=(2,0))
        self._bind_pair_scroll(self.pair_frame)
        self.scope_check = ttk.Checkbutton(left, text="安装孔已独立建为 NPTH\n本次不含封装内孔", variable=self.independent_holes_confirmed)
        self.scope_check.grid(row=17, column=0, sticky="w", pady=(8, 0))
        self.scope_check.grid_remove()
        self.action_controls.append(self.scope_check)
        self.check_button=self._button(left,"选择原生工程",lambda:advance(self),style="Primary.TButton")
        decorate(self.check_button,"inspect",self._px,WHITE,size=18)
        self.check_button.grid(row=18,column=0,sticky="ew",pady=(8,0))

    def _mouse_settings(self, event=None):
        from .ui_mouse import MouseDialog
        if self.mouse_dialog:
            self.mouse_dialog.window.lift()
        elif not self._closing and self.root.grab_current() is None:
            self.mouse_dialog = MouseDialog(self)
        return "break"

    def _settings(self):
        if self.busy:
            return
        if self.settings_dialog is not None and self.settings_dialog.winfo_exists():
            self.settings_dialog.lift()
            return
        win = tk.Toplevel(self.root)
        self.settings_dialog=win
        win.title("EDA 路径与板框容差")
        win.transient(self.root)
        win.resizable(False, False)
        frame = ttk.Frame(win, padding=20)
        frame.pack(fill="both", expand=True)
        # Edits are a draft until the validated pair is written successfully.
        draft_exe = tk.StringVar(value=self.exe_var.get())
        draft_edge = tk.StringVar(value=self.edge_tolerance.get())
        ttk.Label(frame,text="路径与容差",style="Subhead.TLabel").grid(row=0,column=0,sticky="w")
        ttk.Label(frame,text="01   嘉立创 EDA 专业版",style="Blue.TLabel").grid(row=1,column=0,sticky="w",pady=(16,6))
        ttk.Entry(frame,textvariable=draft_exe,width=47).grid(row=2,column=0,sticky="ew")
        ttk.Button(frame,text="浏览",command=lambda:self._browse_exe(win,draft_exe),style="Tint.TButton").grid(
            row=2,column=1,padx=(8,0),sticky="e")
        ttk.Label(frame,text="选择本机 lceda-pro.exe，读取工程时会核对 CLI 版本。",
                  style="Caption.TLabel").grid(row=3,column=0,columnspan=2,sticky="w",pady=(6,0))
        ttk.Label(frame,text="02   板框边界计算容差",style="Blue.TLabel").grid(
            row=4,column=0,columnspan=2,sticky="w",pady=(19,7))
        line=ttk.Frame(frame)
        line.grid(row=5,column=0,columnspan=2,sticky="ew")
        ttk.Entry(line,textvariable=draft_edge,width=13).pack(side="left")
        ttk.Label(line,text="mm",style="Sheet.TLabel").pack(side="left",padx=(6,0))
        ttk.Label(line,text="仅用于边界数值判定",style="Caption.TLabel").pack(side="left",padx=(12,0))
        ttk.Label(frame,text="安装孔的中心容差在主窗口设置。实体装配还需单独核对净距。",
                  style="Caption.TLabel").grid(row=6,column=0,columnspan=2,sticky="w",pady=(6,0))
        settings_message=tk.StringVar(value="保存修改后需重新检查。取消会保留当前参数。")
        message=ttk.Label(frame,textvariable=settings_message,style="Hint.TLabel",padding=self._px(9),
                          wraplength=self._px(425),justify="left")
        message.grid(row=7,column=0,columnspan=2,sticky="ew",pady=(16,14))

        def save_settings():
            if self._save_preferences(exe=draft_exe.get(), edge=draft_edge.get()):
                if (draft_exe.get(), draft_edge.get()) != (self.exe_var.get(), self.edge_tolerance.get()):
                    with self._programmatic_inputs():
                        self.exe_var.set(draft_exe.get())
                        self.edge_tolerance.set(draft_edge.get())
                    self._setting_changed()
                win.destroy()
            else:
                message.configure(foreground=RED)
                settings_message.set(self.status_var.get())

        actions=ttk.Frame(frame)
        actions.grid(row=8,column=0,columnspan=2,sticky="e")
        ttk.Button(actions,text="取消",command=win.destroy).pack(side="left",padx=(0,8))
        ttk.Button(actions,text="保存设置",command=save_settings,style="Action.TButton").pack(side="left")
        win.bind("<Escape>",lambda _e:win.destroy())
        win.bind("<Return>",lambda _e:save_settings())
        scale_widget_spacing(win,self.display["scale"])
        win.grab_set()

    def _build_model_tab(self):
        tab = ttk.Frame(self.tabs, style="Sheet.TFrame", padding=(0, 8, 0, 0))
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)
        self.tabs.add(tab, text="模型与截面")
        self.model_tab = tab
        self.model_summary = tk.StringVar(value="尚未导入机械模型；可继续使用毫米 DXF。")
        self.model_detail = tk.StringVar(value="STL 只提供三角网格几何。单位和截面位置须明确；导入成功不等于装配通过。")
        toolbar=ttk.Frame(tab)
        toolbar.grid(row=0,column=0,sticky="ew")
        toolbar.columnconfigure(0,weight=1)
        self.model_turn=0
        self.mesh_cache=None
        self.model_mode=tk.StringVar(value="mesh")
        self.wireframe=tk.BooleanVar(value=False)
        self.model_mode.trace_add("write",lambda *_: self._draw_model())
        self.mesh_button=ttk.Button(toolbar,text="等轴测",style="Tint.TButton",command=lambda:self.model_mode.set("mesh"))
        self.section_button=ttk.Button(toolbar,text="截面正视",command=lambda:self.model_mode.set("section"))
        self.mesh_button.grid(row=0,column=1,padx=(8,5))
        self.section_button.grid(row=0,column=2)
        self.model_import_button=self._button(toolbar,"导入 STL",self.choose_stl,style="Action.TButton")
        self.model_import_button.grid(row=0,column=3,padx=(10,0))
        summary=ttk.Label(toolbar,textvariable=self.model_summary,style="Strong.TLabel",wraplength=self._px(410))
        summary.grid(row=0,column=0,sticky="ew")
        scope=ttk.Label(tab, text="三维滚轮向后放大，中键旋转，Ctrl + 中键平移。截面滚轮向前放大。F1 调速度。",
                        style="Caption.TLabel",wraplength=self._px(680))
        scope.grid(row=1,column=0,sticky="w",pady=(6,10))
        actions=ttk.Frame(tab)
        actions.grid(row=1,column=0,sticky="e",pady=(4,6))
        self.mesh_check=ttk.Checkbutton(actions,text="显示网格线",variable=self.wireframe,command=self._draw_model)
        self.mesh_check.pack(side="left",padx=(0,8))
        self.rotate_model_button=ttk.Button(actions,text="视角转 90°",command=self._rotate_model,style="Compact.TButton")
        self.rotate_model_button.pack(side="left")
        self.model_canvas = tk.Canvas(tab, bg="#f8fbff", highlightthickness=1, highlightbackground=BORDER)
        self.model_canvas.grid(row=2, column=0, sticky="nsew")
        self.model_canvas.bind("<Configure>", lambda _event: self._draw_model())
        from .view_controls import Navigation
        self.model_zoom=1.
        self.model_orbit=self.model_grab=self.model_fit=self._view_identity=None
        self.model_nav=Navigation(self.model_canvas,self,"model_zoom",self._model_camera_moved,
                                  spatial=lambda:self.model_mode.get()=="mesh",
                                  enabled=lambda:bool(self.stl_model),reset=self._fit_model,
                                  rotate=(self._start_model_orbit,self._move_model_orbit,self._end_model_orbit))
        detail = ttk.Label(tab, textvariable=self.model_detail, style="Caption.TLabel", wraplength=self._px(680), justify="left")
        detail.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        def size(e):
            fixed=sum(b.winfo_reqwidth() for b in (self.mesh_button,self.section_button,self.model_import_button))
            summary.configure(wraplength=max(self._px(240),e.width-fixed-self._px(40)))
            scope.configure(wraplength=max(200,e.width-actions.winfo_reqwidth()-self._px(20)))
            detail.configure(wraplength=max(200,e.width-self._px(14)))
        tab.bind("<Configure>",size)
        self._draw_model()

    def choose_mechanical(self):
        path=filedialog.askopenfilename(parent=self.root,title="选择毫米 DXF 或 STL 模型",
            filetypes=[("机械输入","*.dxf *.stl"),("DXF 图纸","*.dxf"),("STL 三角网格","*.stl")])
        if path:
            if Path(path).suffix.lower()==".stl":
                self.choose_stl(path)
            else:
                self._set_panel(Path(path))

    def choose_stl(self, initial_path=None):
        if self.busy:
            return
        if self.stl_dialog is not None and self.stl_dialog.winfo_exists():
            self.stl_dialog.lift()
            return
        if not callable(read_stl) or not callable(slice_stl):
            self._show_error("STL 读取模块不可用", "请使用包含 STL 读取模块的完整软件目录，或选择毫米 DXF。")
            return
        win = tk.Toplevel(self.root)
        self.stl_dialog = win
        win.title("机械模型与孔位截面")
        win.transient(self.root)
        win.resizable(False, False)
        frame = ttk.Frame(win, padding=18)
        frame.pack(fill="both", expand=True)
        options = {} if initial_path else self.stl_options or {}
        path_var = tk.StringVar(value=str(initial_path or (self.panel_path if self.panel_source_mode == "stl" and self.panel_path else "")))
        filename = tk.StringVar(value=Path(path_var.get()).name if path_var.get() else "尚未选择 STL")
        units = tk.StringVar(value=options.get("units", ""))
        axis = tk.StringVar(value=options.get("axis", "z"))
        level = tk.StringVar(value=str(options.get("level_mm", "2.00")))
        error = tk.StringVar(value=str(options.get("max_chord_error_mm", ".02")))
        feedback = tk.StringVar(value="必须声明原始单位；截面位置为换算后的毫米坐标。")
        self.stl_dialog_vars = {"path": path_var, "units": units, "axis": axis, "level_mm": level, "max_chord_error_mm": error}
        watch(frame, path_var, lambda *_: filename.set(Path(path_var.get()).name if path_var.get() else "尚未选择 STL"))
        def browse():
            path = filedialog.askopenfilename(parent=win, title="选择 STL 机械模型", filetypes=[("STL 三角网格", "*.stl")])
            if path:
                path_var.set(path)
                units.set("")
        ttk.Label(frame,text="STL 模型与孔位截面",style="Subhead.TLabel").grid(row=0,column=0,sticky="w",pady=(0,14))
        ttk.Button(frame,text="选择 STL",command=browse,style="Tint.TButton").grid(row=1, column=1, sticky="e")
        ttk.Label(frame,textvariable=filename,style="Strong.TLabel",wraplength=self._px(315)).grid(row=1,column=0,sticky="w",padx=(0,12))
        for row, label, variable, values in ((2, "原始坐标单位（必选）", units, ("mm", "cm", "m", "inch")),
                                            (3, "截面轴", axis, ("x", "y", "z"))):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=(12, 0))
            ttk.Combobox(frame, textvariable=variable, values=values, state="readonly", width=14).grid(row=row, column=1, sticky="e", pady=(12, 0))
        for row, label, variable in ((4, "截面位置 / mm（换算后）", level), (5, "最大弦高 / 近似门限 / mm", error)):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=(12, 0))
            ttk.Entry(frame, textvariable=variable, width=17).grid(row=row, column=1, sticky="e", pady=(12, 0))
        axes=tk.StringVar()
        def render_axis(*_):
            u,v={"x":"YZ","y":"ZX","z":"XY"}.get(axis.get(),"——")
            axes.set(f"当前投影    U = {u}    V = {v}\n截面只用于提取轮廓与圆孔，安装高度需另行设置。")
        watch(frame, axis, render_axis)
        render_axis()
        ttk.Label(frame,textvariable=axes,style="Hint.TLabel",padding=self._px(10),wraplength=self._px(430),
                  justify="left").grid(row=6,column=0,columnspan=2,sticky="ew",pady=(15,0))
        notice=ttk.Label(frame,textvariable=feedback,style="Caption.TLabel",wraplength=self._px(420))
        notice.grid(row=7,column=0,columnspan=2,sticky="w",pady=(10,0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=8, column=0, columnspan=2, sticky="e", pady=(18, 0))
        def apply():
            try:
                settings = stl_settings(units.get(), axis.get(), level.get(), error.get())
                if not path_var.get():
                    raise ValidationError("请先选择一个实际 STL 文件。")
                path = Path(path_var.get())
                if not path.is_file():
                    raise ValidationError("STL 文件不存在，请重新选择实际文件。")
            except ValidationError as exc:
                notice.configure(foreground=RED)
                feedback.set(str(exc))
                return
            win.destroy()
            self.begin_stl_import(path, settings)
        ttk.Button(buttons, text="取消", command=win.destroy).pack(side="left", padx=(0, 8))
        self.stl_apply_button = ttk.Button(buttons, text="读取模型与截面", command=apply,style="Action.TButton")
        self.stl_apply_button.pack(side="left")
        win.bind("<Escape>", lambda _event: win.destroy())
        scale_widget_spacing(win,self.display["scale"])
        win.grab_set()

    def begin_stl_import(self, path, options):
        """Use the same validated worker path as the visible import dialog."""
        if self.busy:
            return False
        settings = stl_settings(options.get("units"), options.get("axis"), options.get("level_mm"), options.get("max_chord_error_mm", .02))
        path = Path(path)
        if not path.is_file():
            raise ValidationError("STL 文件不存在，请重新选择实际文件。")
        self._pending_sample = None
        self._mark_custom_input()
        self._discard_panel()
        self._start_worker("stl", lambda _progress: self._read_stl_input(path, settings))
        return True

    @staticmethod
    def _read_stl_input(path, options):
        if not callable(read_stl) or not callable(slice_stl):
            raise ValidationError("STL 读取模块不可用，请使用完整软件目录。")
        settings = stl_settings(options.get("units"), options.get("axis"), options.get("level_mm"), options.get("max_chord_error_mm", .02))
        model = read_stl(path, settings["units"])
        panel = slice_stl(model, settings["axis"], settings["level_mm"], settings["max_chord_error_mm"])
        panel.setdefault("source_name", model["source_name"])
        panel.setdefault("source_sha256", model["source_sha256"])
        panel["source_mode"], panel["stl_options"] = "stl", settings
        return {"path": Path(path), "options": settings, "model": model, "panel": panel}

    def _on_stl(self, payload):
        self._install_panel(payload["path"], payload["panel"], "stl", payload["model"], payload["options"])
        if self._pending_sample is not None:
            self._set_input_preset(self._pending_sample)
        self.tabs.select(self.model_tab)
        self.summary_var.set("截面已读取，尚未检查")
        self.status_var.set("已读取实际 STL 与孔位截面。请确认轮廓、单位、截面位置和配对；检查仍会重新读取原生 PCB。")

    def _model_camera_moved(self):
        # Keep a finished image and its matching cut together during movement.
        # One frame can finish while newer inputs replace only the queued pose.
        cv=self.model_canvas
        if (self.model_mode.get()!="mesh" or not self.mesh_cache
                or not self.mesh_cache[2].get("native") or self._mesh_preview_error
                or not cv.find_withtag("mesh-solid")):
            self._draw_model()
            return
        from .ui_mesh import preview_request
        self._next_motion=preview_request(self,cv.winfo_width(),cv.winfo_height())
        self._send_motion()

    def _send_motion(self):
        if self._mesh_motion is not None or self._next_motion is None:
            return
        request,self._next_motion=self._next_motion,None
        key=request["key"]
        if self.mesh_cache and key==self.mesh_cache[0]:
            return
        self._mesh_motion=request
        self._mesh_preview_requested_key=self._mesh_preview_current_key=key
        self._mesh_preview_worker.submit(key,request)
        if self._mesh_timer is None:
            self._mesh_timer=self.root.after(8,self._watch_motion)

    def _watch_motion(self):
        self._mesh_timer=None
        if self._closing:
            return
        self._poll_mesh_preview()
        if self._mesh_motion is not None and self._mesh_timer is None:
            self._mesh_timer=self.root.after(8,self._watch_motion)

    def _start_model_orbit(self,event):
        self.model_grab=(event.x,event.y,*(self.model_orbit or (45.,35.264389682754654)))

    def _move_model_orbit(self,event):
        if self.model_grab:
            from .orbit import orbit_angles
            x,y,yaw,pitch=self.model_grab
            if (event.x,event.y)!=(x,y) or self.model_orbit is not None:
                self.model_orbit=orbit_angles(yaw,pitch,event.x-x,event.y-y,sense=-1)
                self._model_camera_moved()

    def _end_model_orbit(self,event):
        self._move_model_orbit(event)
        self.model_grab=None

    def _fit_model(self):
        self.model_fit=self.model_orbit
        self.model_grab=None

    def _rotate_model(self):
        if self.stl_model and self.model_mode.get()=="mesh":
            self.model_turn=(self.model_turn+1)%4
            self._draw_model()

    def _draw_model(self):
        if not hasattr(self, "model_canvas"):
            return
        canvas = self.model_canvas
        self._mesh_motion=self._next_motion=None
        canvas.delete("all")
        width, height = max(200, canvas.winfo_width()), max(180, canvas.winfo_height())
        mode=self.model_mode.get()
        identity=(id(self.stl_model),mode)
        if identity!=self._view_identity:
            self._view_identity=identity
            self.model_orbit=self.model_grab=self.model_fit=None
            self.model_nav.clear()
        for b in (self.mesh_check,self.rotate_model_button):
            b.state(["!disabled" if self.stl_model and mode=="mesh" else "disabled"])
        if not self.model_nav.drag:
            canvas.configure(cursor="")
        for button,key in ((self.mesh_button,"mesh"),(self.section_button,"section")):
            button.state(["!disabled" if self.stl_model else "disabled"])
            from .ui_navigation import choice
            choice(button, mode==key, "TButton")
        self.model_import_button.configure(text="调整截面" if self.stl_model else "导入 STL")
        if not self.stl_model:
            canvas.create_text(width/2,height/2-self._px(24),text="从模型提取孔位截面",font=(FACE,15,"bold"),fill=INK)
            canvas.create_text(width/2,height/2+self._px(22),text="选择带孔的 STL，声明建模单位与切面位置。\n查看轮廓后，回到孔位与板框页确认配对。",
                               width=width-40,fill=MUTED,justify="center",font=(FACE,10))
            return
        if mode=="section":
            self._invalidate_mesh_preview(clear_cache=False)
            draw_section(self,canvas,width,height)
            return
        if canvas.winfo_width()>1 and canvas.winfo_height()>1:
            draw_mesh(self,canvas,width,height)

    def _invalidate_mesh_preview(self, *, clear_cache=False):
        worker = getattr(self, "_mesh_preview_worker", None)
        if worker is not None:
            worker.invalidate()
        self._mesh_preview_requested_key = None
        self._mesh_preview_current_key = None
        self._mesh_preview_error = None
        self._mesh_motion=self._next_motion=None
        if clear_cache:
            self._solid_buffer=None
            self.mesh_cache = None

    def _poll_mesh_preview(self):
        """Accept the newest worker frame and create its Tk image on the UI thread."""
        worker = getattr(self, "_mesh_preview_worker", None)
        if worker is None or self._closing:
            return
        result = worker.poll()
        if result is None or result.key != self._mesh_preview_current_key:
            return
        if result.error is not None:
            self._mesh_preview_error = (result.key, result.error)
            self._draw_model()
            return
        frame = result.value
        if frame.get("key") != result.key or not self.stl_model or result.key[0] != id(self.stl_model):
            return
        # Keep the displayed raster, zoom label and cutting plane on one pose.
        # Only Tk touches the image. Let the worker start the next pose while
        # the UI copies this one, instead of adding a full image copy per turn.
        pose, self._mesh_motion = self._mesh_motion, None
        if pose and self._next_motion:
            key = self._next_motion["key"]
            if self.mesh_cache and key == self.mesh_cache[0]:
                # The wheel reversed before the previous request finished.
                # The requested pose is already visible. Do not flash another.
                self._next_motion = None
                self._mesh_preview_requested_key = self._mesh_preview_current_key = key
                return
            if key == result.key:
                pose, self._next_motion = self._next_motion, None
            else:
                self._send_motion()
        try:
            image = tk.PhotoImage(master=self.model_canvas,data=frame.pop("ppm"),format="PPM")
        except tk.TclError as exc:
            self._mesh_preview_error = (result.key, exc)
            self._draw_model()
            return
        self.mesh_cache = (result.key, image, frame)
        self._mesh_preview_error = None
        if self.model_mode.get() == "mesh":
            if pose:
                from .ui_mesh import display_mesh
                self.model_canvas.delete("all")
                display_mesh(self,self.model_canvas,pose,True)
            else:
                self._draw_model()

    def _build_assembly_tab(self):
        tab = self.assembly_tab
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)
        source = ttk.Frame(tab, style="Sheet.TFrame")
        source.grid(row=0, column=0, sticky="ew")
        clear = self._button(source, "仅检查二维", self._clear_assembly)
        edit = self._button(source, "调整尺寸", lambda: edit_variant(self), style="Action.TButton")
        clear.pack(side="right")
        edit.pack(side="right", padx=(0, 8))
        name=fitted_label(self,source,self.assembly_label,style="Strong.TLabel",width=440)
        name.pack(side="left",fill="x",expand=True,padx=(0,8))
        source.bind("<Configure>",lambda e:name.configure(width=max(1,round((e.width-clear.winfo_reqwidth()-edit.winfo_reqwidth()-self._px(22))/self._px(14)))))
        summary=ttk.Label(tab,textvariable=self.assembly_summary,style="Hint.TLabel",padding=(self._px(9),self._px(5)),wraplength=self._px(660))
        summary.grid(row=1,column=0,sticky="ew",pady=(6,9))
        panes = ttk.Panedwindow(tab, orient="horizontal")
        panes.grid(row=2, column=0, sticky="nsew")
        tables = ttk.Frame(panes, style="Sheet.TFrame")
        tables.columnconfigure(0, weight=1)
        tables.rowconfigure(1, weight=1)
        tables.rowconfigure(3, weight=1)
        panes.add(tables, weight=6)
        drawings = ttk.Frame(panes, style="Sheet.TFrame", padding=(12, 0, 0, 0))
        drawings.columnconfigure(0, weight=1)
        drawings.rowconfigure(1, weight=1)
        panes.add(drawings, weight=5)
        ttk.Label(tables, text="元件高度与间隙   /   mm", style="Strong.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 5))
        height_box = ttk.Frame(tables, style="Sheet.TFrame")
        height_box.grid(row=1, column=0, sticky="nsew")
        height_box.columnconfigure(0, weight=1)
        height_box.rowconfigure(0, weight=1)
        self.height_table = ttk.Treeview(height_box, columns=("ref", "height", "clearance", "required", "state"), show="headings", height=7, selectmode="browse")
        for key, label, width, anchor in (("ref","位号",50,"w"),("height","最大高",69,"e"),
                ("clearance","间隙",74,"e"),("required","需留",69,"e"),("state","判定",65,"center")):
            self.height_table.heading(key, text=label, anchor=anchor)
            self.height_table.column(key, width=self._px(width), minwidth=self._px(55), anchor=anchor)
        self.height_table.grid(row=0, column=0, sticky="nsew")
        auto_scrollbar(height_box,self.height_table)
        self._horizontal_scroll(height_box, self.height_table)
        self.height_table.bind("<<TreeviewSelect>>", self._height_selected)
        ttk.Label(tables, text="接口与侧板开口   /   mm", style="Strong.TLabel").grid(row=2, column=0, sticky="w", pady=(14, 5))
        port_box = ttk.Frame(tables, style="Sheet.TFrame")
        port_box.grid(row=3, column=0, sticky="nsew")
        port_box.columnconfigure(0, weight=1)
        port_box.rowconfigure(0, weight=1)
        self.port_table = ttk.Treeview(port_box, columns=("ref", "state", "margin", "recess", "pose"), show="headings", height=3, selectmode="browse")
        for key, label, width, anchor in (("ref","接口",52,"w"),("state","判定",64,"center"),
                ("margin","最小余量",82,"e"),("recess","凹入",72,"e"),("pose","朝向",52,"center")):
            self.port_table.heading(key, text=label, anchor=anchor)
            self.port_table.column(key, width=self._px(width), minwidth=self._px(55), anchor=anchor)
        self.port_table.grid(row=0, column=0, sticky="nsew")
        auto_scrollbar(port_box,self.port_table)
        self._horizontal_scroll(port_box, self.port_table)
        self.port_table.bind("<<TreeviewSelect>>", self._port_selected)
        for table in (self.height_table, self.port_table):
            color_rows(table)
            table.tag_configure("pending", foreground=MUTED)
        self.assembly_canvas_title = tk.StringVar(value="实际计算的高度剖面 / 接口 U-Z 投影")
        assembly_title=ttk.Label(drawings,textvariable=self.assembly_canvas_title,style="Strong.TLabel",wraplength=self._px(284))
        assembly_title.grid(row=0,column=0,sticky="w",pady=(0,6))
        self.assembly_canvas = tk.Canvas(drawings, bg="#fbfcfd", highlightthickness=1, highlightbackground=BORDER, width=self._px(350), height=self._px(340))
        self.assembly_canvas.grid(row=1, column=0, sticky="nsew")
        self.assembly_canvas.bind("<Configure>", lambda e: self._draw_assembly())
        limit=ttk.Label(drawings,text="仅校核所示包络与投影，未检查插拔路径。",style="Caption.TLabel",wraplength=self._px(280))
        limit.grid(row=2,column=0,sticky="w",pady=(6,0))
        drawings.bind("<Configure>",lambda e:[item.configure(wraplength=max(100,e.width-self._px(20))) for item in (assembly_title,limit)])
        self.assembly_detail_label = ttk.Label(tab, textvariable=self.assembly_detail, style="Sheet.TLabel", wraplength=self._px(850), justify="left")
        self.assembly_detail_label.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        tab.bind("<Configure>", lambda e: (
            self.assembly_detail_label.configure(wraplength=max(120, e.width - 15)),
            summary.configure(wraplength=max(120,e.width-self._px(26)))))
        self._height_rows, self._port_rows = [], []

    @staticmethod
    def _number_text(value, decimals=2):
        """Keep the usual display width unless finer precision is meaningful."""
        if value is None:
            return "—"
        number = float(value)
        for places in range(decimals, 9):
            text = f"{number:.{places}f}"
            if math.isclose(float(text), number, rel_tol=1e-12):
                return text
        return f"{number:.8g}"

    @classmethod
    def _compact_mm(cls,value):
        """Mark display rounding. The engine and report keep the precise result."""
        if value is None:
            return "—"
        exact=cls._number_text(value)
        if len(exact)<=7:
            return exact
        value=float(value)
        if abs(value)<.0001:
            return f"{value:.2g}"
        rounded=round(value,4)
        return "≈"+cls._number_text(rounded)

    @staticmethod
    def _status_text(status):
        return {"pass": "通过", "fail": "不通过", "incomplete": "缺失", "pending": "待检查"}.get(status, "—")

    def _populate_assembly(self):
        if not hasattr(self, "height_table"):
            return
        self.height_table.delete(*self.height_table.get_children())
        self.port_table.delete(*self.port_table.get_children())
        self.assembly_view = None
        self.assembly_canvas_title.set("实际计算的高度剖面 / 接口 U-Z 投影")
        if self.dirty and self.assembly_data is not None and self._assembly_invalidated:
            self._height_rows, self._port_rows = [], []
            self.assembly_summary.set("上次装配结果已失效，待重检。")
            self.assembly_detail.set("请确认当前输入并重新检查，再查看高度和接口。")
            self._draw_assembly()
            return
        assembly = (self.result or {}).get("assembly") if self.assembly_data is not None else None
        if assembly:
            self._height_rows = assembly.get("height_rows", [])
            self._port_rows = assembly.get("port_rows", [])
            missing = sum(row.get("status") == "incomplete" for row in self._height_rows + self._port_rows) + len(assembly.get("missing", []))
            failures = sum(row.get("status") == "fail" for row in self._height_rows + self._port_rows)
            plate_status = self._status_text(stack_metric(assembly)[0])
            self.assembly_summary.set(f"板厚层 {plate_status}     高度 {len(self._height_rows)} 项    接口 {len(self._port_rows)} 项     不通过 {failures}    缺失 {missing}    ·    ≈ 表示显示值已取近似")
        else:
            self._height_rows = [{"ref": component["ref"], "status": "pending", "message": "已读取原生元件；装配检查尚未执行。"}
                                 for component in (self.pcb or {}).get("components", [])]
            self._port_rows = []
            self.assembly_summary.set("已读取原生元件，尚未执行高度与接口检查。" if self._height_rows else "请选择装配尺寸文件（JSON），并从原生工程读取真实元件后检查。")
        for index, row in enumerate(self._height_rows):
            self.height_table.insert("", "end", iid=str(index), values=(row.get("ref", "—"),
                self._compact_mm(row.get("max_height_mm")), self._compact_mm(row.get("clearance_mm")),
                self._compact_mm(row.get("required_clearance_mm")), self._status_text(row.get("status"))), tags=(("alternate",) if index%2 and row.get("status")=="pass" else (row.get("status","pending"),)))
        for index, row in enumerate(self._port_rows):
            margins = row.get("margins_mm") or {}
            least = min(margins.values()) if margins else None
            pose = "通过" if row.get("orientation_passed") is True else "不符" if row.get("orientation_passed") is False else "—"
            self.port_table.insert("", "end", iid=str(index), values=(row.get("id", row.get("ref", "—")),
                self._status_text(row.get("status")), self._compact_mm(least), self._compact_mm(row.get("recess_mm")), pose), tags=(("alternate",) if index%2 and row.get("status")=="pass" else (row.get("status","pending"),)))
        if assembly and assembly.get("missing"):
            labels = {"base_z_mm": "底板基准Z", "standoff_mm": "铜柱高度", "pcb_thickness_mm": "PCB厚度",
                      "lid_inner_z_mm": "上盖内表面Z", "required_top_clearance_mm": "顶面要求间隙", "required_bottom_clearance_mm": "底面要求间隙"}
            self.assembly_detail.set("堆叠尺寸缺失：" + "、".join(labels.get(key, key) for key in assembly["missing"]) + "。请补齐装配依据后重新检查。")
        else:
            self.assembly_detail.set("选中高度行查看间隙与依据，选中接口行查看包络、开口、朝向与凹入。缺失值不按零处理。")
        self._draw_assembly()

    def _height_selected(self, _event=None):
        if self.dirty or self.busy:
            return
        selected = self.height_table.selection()
        if not selected:
            return
        self.port_table.selection_remove(*self.port_table.selection())
        row = self._height_rows[int(selected[0])]
        self.assembly_view = ("height", row)
        ref = row.get("ref", "—")
        source = row.get("source") or {}
        if row.get("status") in ("pending", "incomplete"):
            names = {"max_height_mm": "最大安装高度", "component_profile": "元件高度配置", "source": "尺寸依据",
                     "native_component": "原生元件", "footprint_profile_mismatch": "封装与尺寸依据一致性",
                     "port_height_mismatch": "接口包络与元件最大高度不一致"}
            missing = "、".join(names.get(item, item) for item in row.get("missing", []))
            self.assembly_detail.set(f'{ref} · {row.get("message", "信息不全，不能判定通过。")}' + (f"\n缺少或不匹配：{missing}" if missing else ""))
        else:
            self.assembly_detail.set(f'{ref} · 最大安装高度 {self._number_text(row["max_height_mm"])} mm · 剩余间隙 {self._number_text(row["clearance_mm"])} mm / 要求 {self._number_text(row["required_clearance_mm"])} mm\n'
                f'要求余量差额 {self._number_text(row["shortfall_mm"])} mm · 实际包络干涉 {self._number_text(row["actual_collision_mm"])} mm · 依据：{source.get("title", "—")}')
        self._draw_assembly()

    def _port_selected(self, _event=None):
        if self.dirty or self.busy:
            return
        selected = self.port_table.selection()
        if not selected:
            return
        self.height_table.selection_remove(*self.height_table.selection())
        row = self._port_rows[int(selected[0])]
        self.assembly_view = ("port", row)
        if row.get("status") == "incomplete":
            labels = {"native_component": "原生元件", "wall": "侧板基准", "envelope_source": "包络依据",
                      "footprint_profile_mismatch": "封装与机械参数不匹配",
                      "opening_is_outline": "实际开口图层", "opening_outside_wall": "完整的板内开口",
                      "port_height_mismatch": "与元件高度一致的接口范围",
                      "datum_local_xy_mm": "接口局部基准", "outward_local_xy": "接口朝向", "u_axis_local_xy": "接口宽度轴",
                      "u_limits_mm": "接口宽度范围", "z_limits_mm": "接口高度范围", "opening_layer": "开口图层",
                      "required_clearance_mm": "要求净余量", "recess_limits_mm": "允许凹入范围",
                      "unique_opening_layer": "唯一矩形开口", "native_rotation": "原生元件姿态", "supported_top_side": "受支持的顶面姿态"}
            self.assembly_detail.set(f'{row.get("id", "接口")} · {row.get("message", "信息不全")}\n缺少：' + "、".join(labels.get(key, key) for key in row.get("missing", [])))
        else:
            cn = {"left": "左", "right": "右", "bottom": "下", "top": "上"}
            margins = " / ".join(f"{cn[key]} {self._number_text(value)}" for key, value in (row.get("margins_mm") or {}).items())
            self.assembly_detail.set(f'{row.get("id", "接口")} · 开口净余量 {margins} mm / 要求 {self._number_text(row.get("required_clearance_mm"))} mm\n'
                f'凹入 {self._number_text(row.get("recess_mm"))} mm · 朝向 {"通过" if row.get("orientation_passed") else "不符"} · {row.get("message", "")}')
        self._draw_assembly()

    def _draw_stack(self, assembly, width, height):
        c, px = self.assembly_canvas, self._px
        s = assembly["stack"]
        base, lid, top, bottom = (s[key] for key in
            ("base_z_mm","lid_inner_z_mm","pcb_top_z_mm","pcb_bottom_z_mm"))
        state, gap, _ = stack_metric(assembly)
        color = GREEN if state=="pass" else RED
        y0, y1 = px(53), max(px(65), height-px(44))
        def y(z):
            return y1 - (z-base)/(max(top,lid)-base)*(y1-y0)
        left, right = px(16), width-px(16)
        c.create_text(width/2, px(17), text=f"板顶余量   {gap:+.3f} mm", fill=color,
                      font=("Microsoft YaHei UI",10,"bold"),width=width-px(12))
        c.create_rectangle(left+px(10),y(top),right-px(10),y(bottom),fill="#dcecf5",outline=BLUE,tags="stack-board")
        if top>lid:
            c.create_rectangle(left+px(10),y(top),right-px(10),y(max(bottom,lid)),
                               fill="#f7ccd0",outline=RED,tags="stack-violation")
        c.create_line(left,y(lid),right,y(lid),fill=color,width=px(2),dash=(px(7),px(3)),tags="stack-lid")
        c.create_line(left,y(base),right,y(base),fill=MUTED,width=px(2))
        c.create_text(left, y(lid)-px(4), text=f"盖内 {lid:g}", anchor="sw", fill=color)
        c.create_text(right,y(top)-px(4),text=f"板顶 {top:g}",anchor="se",fill=BLUE)
        c.create_text(left,y(base)+px(3),text=f"底板 {base:g}",anchor="nw",fill=MUTED)
        c.create_text(right,y(base)+px(3),text=f"板底 {bottom:g}",anchor="ne",fill=BLUE)

    def _draw_assembly(self):
        if not hasattr(self, "assembly_canvas"):
            return
        canvas = self.assembly_canvas
        canvas.delete("all")
        width, height = max(200, canvas.winfo_width()), max(200, canvas.winfo_height())
        if not self.assembly_view:
            if self.dirty and (self.result or {}).get("assembly"):
                canvas.create_text(width / 2, height / 2, text="装配结果待重检", fill=MUTED)
                return
            incomplete_stack = ((self.result or {}).get("assembly") or {}).get("missing")
            text = "堆叠尺寸缺失\n不能计算有效高度或开口结论" if incomplete_stack else "选择元件高度或接口行\n显示本次实际计算的剖面 / 投影"
            canvas.create_text(width / 2, height / 2, text=text, width=width - 40,
                font=("Microsoft YaHei UI", 11), fill=MUTED, justify="center")
            return
        kind, row = self.assembly_view
        if kind == "stack":
            self._draw_stack(row, width, height)
            return
        if kind == "port":
            self.assembly_canvas_title.set(f'{row.get("id", "接口")} · U-Z 包络与开口投影 / mm')
            envelope, opening = row.get("envelope_uz_mm"), row.get("opening_uz_mm")
            if not envelope or not opening:
                canvas.create_text(width / 2, height / 2, text="接口尺寸或依据缺失\n不能绘制有效通过图", width=width - 40, fill=MUTED, justify="center")
                return
            u0, z0, u1, z1 = min(envelope[0], opening[0]), min(envelope[1], opening[1]), max(envelope[2], opening[2]), max(envelope[3], opening[3])
            px=self._px
            scale = max(1e-6,min((width-px(100))/max(u1-u0,1),(height-px(122))/max(z1-z0,1)))
            left, bottom = (width - (u1-u0)*scale)/2, (height - (z1-z0)*scale)/2
            def xy(u, z):
                return left + (u-u0)*scale, height - bottom - (z-z0)*scale
            def rect(box):
                return (*xy(box[0], box[3]), *xy(box[2], box[1]))
            canvas.create_rectangle(rect(opening),fill="#e9f1f8",outline="#71869b",width=px(2))
            tone=BLUE if row.get("passed") else RED
            canvas.create_rectangle(rect(envelope),fill="",outline=tone,width=px(3))
            for u in (u0,u1):
                x,y=xy(u,z0)
                canvas.create_text(x,y+px(19),text=f"{u:.2f}",font=("Consolas",9),fill=MUTED)
            for z in (z0,z1):
                x,y=xy(u0,z)
                canvas.create_text(x-px(8),y,text=f"{z:.2f}",font=("Consolas",9),fill=MUTED,anchor="e")
            canvas.create_text(px(9),px(9),text="Z / mm",anchor="nw",fill=MUTED)
            canvas.create_text(width-px(10),height-px(8),text="U / mm",anchor="se",fill=MUTED)
            answer=row.get("margins_mm") or {}
            if answer:
                smallest=min(answer,key=answer.get)
                direction={"left":"左","right":"右","top":"上","bottom":"下"}.get(smallest,smallest)
                canvas.create_text(width/2,px(36),text=f"最小余量   {direction} {self._compact_mm(answer[smallest])} mm",
                                   fill=tone,font=(FACE,10,"bold"))
            canvas.create_text(width/2,height-px(15),text="灰色为开口，彩色为接口",fill=MUTED,font=(FACE,9))
        else:
            self.assembly_canvas_title.set(f'{row.get("ref", "元件")} · X-Z 高度包络（元件以高度线表示）')
            assembly = (self.result or {}).get("assembly") or {}
            stack = assembly.get("stack") or {}
            if row.get("status") == "incomplete" or row.get("z_min_mm") is None or not stack:
                canvas.create_text(width/2,height/2,text="安装高度或依据缺失\n不按零高度绘制",width=width-40,fill=MUTED,justify="center")
                return
            outline = (self.result or {}).get("outline") or []
            xs = [point[0] for point in outline] or [0,60]
            minx,maxx=min(xs),max(xs)
            component = next((item for item in (self.pcb or {}).get("components", []) if item.get("ref")==row.get("ref")), None)
            if component is None:
                return
            point = transform_point([component["x"],component["y"]],self.config)
            minx,maxx=min(minx,point[0]),max(maxx,point[0])
            minz=min(stack["base_z_mm"],row["z_min_mm"])-2
            maxz=max(stack["lid_inner_z_mm"],row["z_max_mm"])+4
            left_pad, right_pad = self._px(46), self._px(35)
            top_pad, bottom_pad = self._px(55), self._px(46)
            sx=max(1,width-left_pad-right_pad)/max(maxx-minx,1)
            sz=max(1,height-top_pad-bottom_pad)/max(maxz-minz,1)
            def xy(x,z):
                return left_pad+(x-minx)*sx,height-bottom_pad-(z-minz)*sz
            for key,label,color in (("base_z_mm","底板",MUTED),("lid_inner_z_mm","上盖内面",MUTED)):
                x0,y=xy(minx,stack[key]); x1,_=xy(maxx,stack[key])
                canvas.create_line(x0,y,x1,y,fill=color,width=self._px(2))
                canvas.create_text(x0,y-self._px(6),text=f'{label} Z={stack[key]:.2f}',anchor="sw",fill=color,font=("Microsoft YaHei UI",9))
            canvas.create_rectangle(*xy(minx,stack["pcb_top_z_mm"]),*xy(maxx,stack["pcb_bottom_z_mm"]),fill="#dfe9ef",outline=BLUE)
            x,y0=xy(point[0],row["z_min_mm"]); _,y1=xy(point[0],row["z_max_mm"])
            color=BLUE if row.get("passed") else RED
            canvas.create_line(x,y0,x,y1,fill=color,width=self._px(10))
            label_left = x > width * .65
            canvas.create_text(x-self._px(13) if label_left else x+self._px(13),(y0+y1)/2,text=f'{self._number_text(row["max_height_mm"])} mm',anchor="e" if label_left else "w",fill=color,font=("Consolas",10))
            canvas.create_text(width/2,self._px(33),text=f'间隙 {self._number_text(row["clearance_mm"])} / 要求 {self._number_text(row["required_clearance_mm"])} mm',fill=color,font=("Microsoft YaHei UI",10))
            canvas.create_text(self._px(10),self._px(10),text="Z / mm",anchor="nw",fill=MUTED)
            canvas.create_text(width-self._px(10),height-self._px(7),text="X / mm",anchor="se",fill=MUTED)
            for xval in (minx,maxx):
                px,py=xy(xval,minz)
                canvas.create_text(px,py+self._px(12),text=f"{xval:.1f}",fill=MUTED,font=("Consolas",9))
        if self.dirty:
            canvas.create_text(width-10,height-30,text="上次结果 · 待重检",anchor="se",fill=MUTED,font=("Microsoft YaHei UI",9))

    def _browse_exe(self, parent, draft_exe):
        path = filedialog.askopenfilename(parent=parent, title="选择嘉立创 EDA 专业版", filetypes=[("Windows 程序", "*.exe")])
        if path:
            draft_exe.set(path)

    def _load_preferences(self):
        self.edge_tolerance.set("0.01")
        try:
            prefs = json.loads((self.runtime_dir / "preferences.json").read_text("utf-8"))
            if not isinstance(prefs, dict):
                return
            if isinstance(prefs.get("eda_exe"), str) and prefs["eda_exe"]:
                self.exe_var.set(prefs["eda_exe"])
            value = self._validated_edge_tolerance(prefs.get("edge_tolerance_mm", 0.01))
            self.edge_tolerance.set(str(value))
        except (OSError, ValueError, TypeError):
            pass

    @staticmethod
    def _validated_edge_tolerance(value):
        if isinstance(value, bool):
            raise ValueError("板框边界计算容差须为有限、非负数值。")
        try:
            number = float(value)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError("板框边界计算容差须为有限、非负数值。") from exc
        if not math.isfinite(number) or number < 0:
            raise ValueError("板框边界计算容差须为有限、非负数值。")
        return number

    def _save_preferences(self, *, exe=None, edge=None):
        try:
            edge_tolerance = self._validated_edge_tolerance(self.edge_tolerance.get() if edge is None else edge)
            preferences = {"eda_exe": self.exe_var.get() if exe is None else exe, "edge_tolerance_mm": edge_tolerance}
            pending = self.runtime_dir / ".preferences.tmp"
            pending.write_text(json.dumps(preferences, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")
            pending.replace(self.runtime_dir / "preferences.json")
        except (OSError, ValueError) as exc:
            self.status_var.set(f"设置未保存：{exc}")
            return False
        return True

    def choose_project(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择嘉立创 EDA 专业版原生工程", filetypes=[("EDA 原生工程", "*.eprj3")])
        if path:
            self._set_project(Path(path))

    @contextmanager
    def _programmatic_inputs(self):
        """Native reads and preset loading may fill controls without a user edit."""
        self._programmatic_input_depth += 1
        try:
            yield
        finally:
            self._programmatic_input_depth -= 1

    def _mark_custom_input(self):
        if self._programmatic_input_depth:
            return
        self._input_revision += 1
        previous = self.loaded_sample_id
        self.input_mode, self.loaded_sample_id = "custom", None
        self._pending_sample = None
        self.input_state_var.set("当前输入：自定义 / 已修改" + ("（已偏离载入预设）" if previous else ""))

    def _set_input_preset(self, entry):
        self.input_mode, self.loaded_sample_id = "preset", entry["id"]
        self._pending_sample = None
        self.input_state_var.set(f'当前输入：预设「{entry["name"]}」')

    def _set_project(self, path):
        self._mark_custom_input()
        self.sample_pair_hints = {}
        self.project_path = Path(path)
        self.source_label.set(self.project_path.name)
        self.pcbs, self.pcb = [], None
        self._needs_pcb_choice = False
        self._native_source_files = None
        with self._programmatic_inputs():
            self.independent_holes_confirmed.set(False)
            self.pcb_var.set("")
        self.scope_check.grid_remove()
        self.pcb_combo.configure(values=())
        self._clear_result()
        self._build_pairs()
        self.status_var.set("已选择原生工程。请先读取 PCB 清单并确认目标。")

    def choose_panel(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择毫米 DXF 底板", filetypes=[("DXF 图纸", "*.dxf")])
        if path:
            self._set_panel(Path(path))

    def choose_assembly(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择装配尺寸文件（JSON）", filetypes=[("装配尺寸 JSON", "*.json")])
        if path:
            self._set_assembly(Path(path))

    def _set_assembly(self, path):
        try:
            data = load_assembly_file(path)
        except Exception as exc:
            # Retain the attempted path to distinguish a failed import from
            # an explicit request for a two-dimensional check.
            self._mark_custom_input()
            self.assembly_path, self.assembly_data = Path(path), None
            self.assembly_label.set(f"{self.assembly_path.name} · 读取失败，请重新选择")
            self._show_error("装配参数读取失败", f"{exc} 请重新选择装配尺寸，或明确选择“仅检查二维”。")
            return False
        self.assembly_path, self.assembly_data = Path(path), data
        self.assembly_label.set(self.assembly_path.name)
        self._setting_changed()
        self._populate_assembly()
        self.status_var.set("已读取装配尺寸及侧板 DXF；重新检查后计算高度间隙和接口包络。")
        return True

    def _clear_assembly(self):
        self.assembly_path = self.assembly_data = None
        self._assembly_invalidated = False
        self.assembly_label.set("未选装配尺寸 JSON，未查高度与接口")
        self._setting_changed()
        self._populate_assembly()

    def _set_panel(self, path, panel=None):
        if panel is None:
            try:
                panel = read_dxf(path)
            except Exception as exc:
                self._mark_custom_input()
                self._discard_panel()
                self._show_error("DXF 读取失败", exc)
                return False
        self._mark_custom_input()
        self.sample_pair_hints = {}
        self._install_panel(path, panel)
        self.status_var.set("已读取 DXF。请核对安装范围、原点及孔配对后检查。")
        return True

    def _discard_panel(self):
        """Never fall back to the previous mechanical source after a failed import."""
        self._invalidate_mesh_preview(clear_cache=True)
        self.panel_path = self.panel = self.stl_model = self.stl_options = None
        self.model_turn=0
        self.mesh_cache=None
        self.model_mode.set("mesh")
        self.wireframe.set(False)
        self.panel_source_mode = "dxf"
        self.sample_pair_hints = {}
        self.area_options = {}
        self.area_combo.configure(values=())
        with self._programmatic_inputs():
            self.area_var.set("")
        self.panel_label.set("尚未选择机械输入")
        self.model_summary.set("尚未导入机械模型。")
        self.model_detail.set("请选择毫米 DXF 或重新导入 STL。")
        self._sync_panel_axes()
        self._build_pairs()
        self._clear_result()
        self._draw_model()

    def _sync_panel_axes(self):
        axes = ("U", "V") if self.panel_source_mode == "stl" else ("X", "Y")
        for caption, axis, column in zip(self.registration_labels, axes, ("dx", "dy")):
            caption.configure(text=f"原点 {axis} / mm")
            self.table.heading(column,text=f"Δ{axis}")
        self.table.heading("pair", text="截面孔" if self.panel_source_mode=="stl" else "底板孔")

    def _install_panel(self, path, panel, mode="dxf", model=None, options=None):
        self._invalidate_mesh_preview(clear_cache=True)
        self.model_turn=0
        self.panel_path, self.panel = Path(path), panel
        self.panel_source_mode, self.stl_model, self.stl_options = mode, model, options
        self.panel_label.set(self.panel_path.name + (" · STL截面" if mode == "stl" else ""))
        if mode == "stl":
            lower, upper = model["bounds_mm"]["min"], model["bounds_mm"]["max"]
            dims=" × ".join(f"{upper[index]-lower[index]:.2f}" for index in range(3))
            axes={"x":"Y / Z", "y":"Z / X", "z":"X / Y"}
            self.model_summary.set(f'{self.panel_path.name} · 声明单位 {options["units"]} · 外包尺寸 {dims} mm\n'
                f'截面 {options["axis"].upper()}={options["level_mm"]:g} mm → 二维 {axes[options["axis"]]} · 最大弦高门限 {options["max_chord_error_mm"]:g} mm')
            coarse=sum(hole.get("quality")=="coarse" for hole in panel.get("holes",[]))
            self.model_detail.set(f'实际截面：轮廓 {len(panel.get("areas",[]))} · 圆孔 {len(panel.get("holes",[]))} · 粗网格孔 {coarse}。'
                'STL不携带安装孔名称；S编号按截面坐标排序，须明确配对。未验证贯穿孔；原CAD及实物误差未知。')
            issues=panel.get("unsupported_features",[])
            if issues:
                self.model_detail.set(self.model_detail.get()+"\n未支持截面特征："+"；".join(str(item.get("id",""))+" · "+str(item.get("reason","")) for item in issues[:5]))
        else:
            self.model_summary.set("当前机械输入为毫米 DXF；未使用 STL 模型。")
            self.model_detail.set("选择机械模型入口可改用真实 STL 孔位截面；不会自动拟合孔位或推断安装面。")
        self._sync_panel_axes()
        self.area_options = {f'{area["layer"]} · {area["id"]}': area["id"] for area in panel.get("areas", [])}
        self.area_combo.configure(values=list(self.area_options))
        with self._programmatic_inputs():
            self.area_var.set(next(iter(self.area_options), ""))
        self._clear_result()
        self._build_pairs(reuse_pairs=False)
        self._draw()
        self._draw_model()

    def _load_sample_cases(self):
        defaults = [
            {"id": "baseline", "name": "正常配合", "project": "samples/baseline/四孔测试.eprj3", "dxf": "samples/panels/normal.dxf"},
            {"id": "h3-offset", "name": "H3 右移 2 mm", "project": "samples/h3-offset/四孔测试.eprj3", "dxf": "samples/panels/normal.dxf"},
            {"id": "overrun", "name": "右边界越界", "project": "samples/baseline/四孔测试.eprj3", "dxf": "samples/panels/narrow.dxf"},
        ]
        manifest = self.project_root / "samples" / "cases.json"
        if not manifest.is_file():
            return defaults, None
        try:
            data = json.loads(manifest.read_text("utf-8-sig"))
            if not isinstance(data, dict) or data.get("schema") != "board-shell-cases/1" or not isinstance(data.get("cases"), list):
                raise ValueError("样例清单格式不受支持")
            entries = {item["id"]: item for item in defaults}
            for item in data["cases"]:
                if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key] for key in ("id", "name", "project")):
                    raise ValueError("样例缺少名称或输入文件")
                if bool(item.get("dxf")) == bool(item.get("stl")):
                    raise ValueError("样例须指定一种机械输入：DXF 或 STL")
                if item.get("stl"):
                    options=item.get("stl_options") or {}
                    if not isinstance(options, dict):
                        raise ValueError("STL 截面参数须为对象")
                    stl_settings(options.get("units"),options.get("axis"),options.get("level_mm",options.get("position_mm")),
                                 options.get("max_chord_error_mm",options.get("max_circle_error_mm",.02)))
                if not isinstance(item.get("pair_hints",{}),dict) or any(not isinstance(key,str) or not isinstance(value,str) for key,value in item.get("pair_hints",{}).items()):
                    raise ValueError("样例孔配对提示须为名称对照表")
                for key in ("project", "dxf", "stl", "assembly"):
                    if item.get(key):
                        path = (self.project_root / item[key]).resolve()
                        path.relative_to((self.project_root / "samples").resolve())
                entries[item["id"]] = item
            values = list(entries.values())
            if len({item["name"] for item in values}) != len(values):
                raise ValueError("样例显示名称重复")
            return values, None
        except (OSError, ValueError, TypeError, KeyError) as exc:
            return defaults, f"新增样例清单未载入：{exc}；仍可手动选择真实输入文件。"

    def load_sample(self, case="正常配合"):
        """Choose actual native/DXF/assembly input files; never inject a result."""
        if self.busy:
            return
        entry = next((item for item in self.sample_cases if case in (item["id"], item["name"])), None)
        if entry is None:
            self._show_error("样例名称不存在", "请从当前样例清单选择，或手动指定真实原生工程、DXF 与装配 JSON。")
            return
        self.sample_var.set(entry["name"])
        project = self.project_root / entry["project"]
        mechanical = self.project_root / (entry.get("stl") or entry["dxf"])
        self.input_mode, self.loaded_sample_id = "empty", None
        self.input_state_var.set(f'正在载入预设「{entry["name"]}」')
        with self._programmatic_inputs():
            self._set_project(project)
            self._clear_assembly()
            self._discard_panel()
            if not project.is_file() or not mechanical.is_file():
                self._mark_incomplete_preset()
                self._show_error("样例文件缺失", "请确认 samples 目录与程序放在一起，然后重新选择样例。")
                return
            if entry.get("assembly") and not self._set_assembly(self.project_root / entry["assembly"]):
                self._mark_incomplete_preset()
                return
            self.origin_x.set(str(entry.get("origin_x", "0.00")))
            self.origin_y.set(str(entry.get("origin_y", "0.00")))
            self.rotation.set(str(entry.get("rotation_deg", "0")))
            self.tolerance.set(str(entry.get("tolerance_mm", "0.30")))
            self.edge_tolerance.set(str(entry.get("edge_tolerance_mm", "0.01")))
            self.sample_pair_hints = dict(entry.get("pair_hints",{}))
            if entry.get("stl"):
                source=entry["stl_options"]
                options=stl_settings(source.get("units"),source.get("axis"),source.get("level_mm",source.get("position_mm")),
                                     source.get("max_chord_error_mm",source.get("max_circle_error_mm",.02)))
                self._pending_sample = entry
                self._start_worker("stl",lambda _progress:self._read_stl_input(mechanical,options),{"list_after":True})
                return
            if not self._set_panel(mechanical):
                self._mark_incomplete_preset()
                return
        self.sample_pair_hints = dict(entry.get("pair_hints",{}))
        self._set_input_preset(entry)
        self.status_var.set("已选择原创样例；正在通过 EDA 读取可选 PCB 清单。")
        self.read_project_list()

    def _mark_incomplete_preset(self):
        self.input_mode, self.loaded_sample_id = "custom", None
        self._pending_sample = None
        self.sample_pair_hints = {}
        self.input_state_var.set("当前输入：自定义（预设载入未完成）")

    def read_project_list(self):
        if self.busy:
            return
        if not self.project_path:
            self._show_error("尚未选择工程", "请选择 .eprj3 原生工程，再读取 PCB 清单。")
            return
        project, exe = self.project_path, self.exe_var.get()
        self._start_worker("list", lambda progress: read_project(exe, project, work_dir=self.runtime_dir / "eda", progress=progress))

    def _pcb_changed(self, *_):
        if self._programmatic_input_depth:
            return
        self._mark_custom_input()
        self._needs_pcb_choice = self._selected_pcb_id() is None
        self.sample_pair_hints = {}
        self.pcb = None
        with self._programmatic_inputs():
            self.independent_holes_confirmed.set(False)
        self.scope_check.grid_remove()
        self._clear_result()
        self._build_pairs()
        if self._needs_pcb_choice:
            self.status_var.set("未能唯一确定 PCB，请核对工程编号并重新选择。")
        else:
            self.status_var.set("PCB 已选定。点击检查会从原生工程重新读取几何。")

    @staticmethod
    def _pcb_title(pcb):
        return f'{pcb.get("name") or "未命名 PCB"} · {pcb["id"]}'

    def _selected_pcb_id(self):
        title = self.pcb_var.get()
        matches = [p["id"] for p in self.pcbs if self._pcb_title(p) == title]
        if len(matches) == 1 and sum(p["id"] == matches[0] for p in self.pcbs) == 1:
            return matches[0]
        return None

    def _bind_pair_scroll(self, widget):
        """Route wheel events only inside this pairing panel, before class bindings."""
        tags = widget.bindtags()
        if self._pair_wheel_tag not in tags:
            widget.bindtags((self._pair_wheel_tag,) + tags)
        for child in widget.winfo_children():
            self._bind_pair_scroll(child)

    def _scroll_pairs(self, event):
        delta = event.delta
        if delta:
            units = -int(delta / 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1)
            self.pair_canvas.yview_scroll(units, "units")
        return "break"

    def _build_pairs(self, *, reuse_pairs=True):
        # The controls belong to the previous candidate list. Preserve only
        # choices whose identity, type and default inclusion are unchanged.
        old_scope = self._pair_scope
        self._pair_scope = self._hole_candidate_scope(self.pcb) if self.pcb and self.panel else None
        reset_holes = set()
        if old_scope and self._pair_scope:
            old_holes, old_defaults, _ = old_scope
            new_holes, new_defaults, _ = self._pair_scope
            reset_holes = {key for key in new_holes if new_holes[key] != old_holes.get(key)}
            reset_holes.update(old_defaults ^ new_defaults)
        previous = {k: v.get() for k, v in self.pair_vars.items() if reuse_pairs and k not in reset_holes}
        previous_selected = {key: var.get() for key, var in self.hole_selected_vars.items() if key not in reset_holes}
        for child in self.pair_frame.winfo_children():
            child.destroy()
        self.pair_vars, self.pair_choices, self.hole_selected_vars, self.pair_combos = {}, {}, {}, {}
        self.pair_checks = {}
        self.active_pair=None
        self.pair_canvas.yview_moveto(0)
        if not self.pcb or not self.panel:
            self.only_selected.set(False)
            text = "首次检查读取孔位并建立配对建议。\n检查前请确认安装范围与原点。" if self.pcbs and self.panel else "读取 PCB 并选择 DXF 或 STL 后配对。\n同名配对是建议值，可逐孔修改。"
            ttk.Label(self.pair_frame, text=text, style="Muted.TLabel", wraplength=self._px(276), justify="left").pack(anchor="w")
            self._bind_pair_scroll(self.pair_frame)
            self.hole_count_var.set("仅校核勾选的安装孔。")
            return
        panel_holes = self.panel.get("holes", [])
        labels_by_layer = {}
        for hole in panel_holes:
            label = f'{hole["layer"]} · {hole["id"]}'
            self.pair_choices[label] = hole["id"]
            labels_by_layer.setdefault(hole["layer"], []).append(label)
        self.pair_frame.columnconfigure(1, weight=1)
        defaults = set(self.pcb.get("default_selected_hole_ids", [hole["id"] for hole in self.pcb.get("holes", [])]))
        for idx, hole in enumerate(self.pcb.get("holes", [])):
            selected = tk.BooleanVar(value=previous_selected.get(hole["id"], hole["id"] in defaults))
            label = (hole.get("name") or hole["id"]) + (" PTH" if hole.get("metallized") else " NPTH")
            check = ttk.Checkbutton(self.pair_frame, text=label, variable=selected)
            check.grid(row=idx, column=0, sticky="w", padx=(0, self._px(8)), pady=self._px(2))
            self.pair_checks[hole["id"]] = check
            self.hole_selected_vars[hole["id"]] = selected
            value = previous.get(hole["id"], "")
            if value != "未配对" and value not in self.pair_choices:
                name = hole.get("name") or ""
                target = self.sample_pair_hints.get(name)
                # S1, S2, ... are synthetic section ordinals, even when a PCB
                # happens to contain a pad with the very same name.
                ordinal = self.panel_source_mode == "stl" and name.startswith("S") and name[1:].isdecimal()
                if target is None and not ordinal:
                    target = name
                matches = labels_by_layer.get(target, [])
                value = matches[0] if len(matches) == 1 else ""
            var = tk.StringVar(value=value)
            combo = ttk.Combobox(self.pair_frame, style="Pair.TCombobox", textvariable=var, values=["未配对"] + list(self.pair_choices), state="readonly" if selected.get() else "disabled", width=8)
            combo.grid(row=idx, column=1, sticky="ew", pady=self._px(2))
            var.trace_add("write", self._setting_changed)
            self.pair_vars[hole["id"]] = var
            self.pair_combos[hole["id"]] = combo
            selected.trace_add("write", self._hole_selection_changed)
        self._bind_pair_scroll(self.pair_frame)
        self._update_hole_count()
        self._filter_pairs()

    def _filter_pairs(self):
        """Viewing fewer rows must not deselect, re-pair or invalidate a check."""
        if self.only_selected.get() and not any(v.get() for v in self.hole_selected_vars.values()):
            self.only_selected.set(False)
        show_selected = self.only_selected.get()
        for ident, check in self.pair_checks.items():
            show = not show_selected or self.hole_selected_vars[ident].get()
            for widget in (check, self.pair_combos[ident]):
                widget.grid() if show else widget.grid_remove()
        self.pair_canvas.yview_moveto(0)

    def _pair_problems(self):
        targets={}
        missing=[]
        for key,check in self.hole_selected_vars.items():
            if check.get():
                target=self.pair_choices.get(self.pair_vars[key].get())
                if target is None:
                    missing.append(key)
                else:
                    targets.setdefault(target,[]).append(key)
        duplicates=[k for group in targets.values() if len(group)>1 for k in group]
        return missing,duplicates

    def _update_hole_count(self):
        total=len(self.hole_selected_vars)
        selected=sum(var.get() for var in self.hole_selected_vars.values())
        missing,duplicates=self._pair_problems()
        errors=set(missing+duplicates)
        for key,combo in self.pair_combos.items():
            combo.state(["invalid" if key in errors else "!invalid"])
        notes=[]
        if missing:
            notes.append(f"待配对 {len(missing)}")
        if duplicates:
            notes.append(f"重复 {len(duplicates)}")
        extra=" · ".join(notes) if notes else "其余不判定" if selected else "请勾选安装孔"
        self.hole_count_var.set(f"圆孔候选 {total} · 选检 {selected} · {extra}")

    def _highlight_pair(self, ident=None):
        if self.active_pair in self.pair_checks:
            self.pair_checks[self.active_pair].configure(style="TCheckbutton")
        self.active_pair=ident if ident in self.pair_checks else None
        if self.active_pair is not None:
            check=self.pair_checks[ident]
            check.configure(style="Focus.TCheckbutton")
            combo=self.pair_combos[ident]
            height=self.pair_frame.winfo_height()
            if height>1 and combo.winfo_manager():
                y=self.pair_canvas.canvasy(0)
                if combo.winfo_y()<y or combo.winfo_y()+combo.winfo_height()>y+self.pair_canvas.winfo_height():
                    self.pair_canvas.yview_moveto(max(0,combo.winfo_y()-self._px(5))/height)

    def _section_picked(self,ident):
        if self.busy:
            return
        if self.result and not self.dirty:
            for i,row in enumerate(self.result.get("rows",())):
                if row["panel_id"]==ident:
                    self.locate_result("hole",i)
                    return
        name=self._panel_hole_name(ident)
        matches=[k for k,v in self.pair_vars.items() if self.hole_selected_vars[k].get()
                 and self.pair_choices.get(v.get())==ident]
        if len(matches)==1:
            self._highlight_pair(matches[0])
            self.status_var.set(f"{name} 对应左侧高亮的安装孔。配对待确认，未生成新结论。")
        elif matches:
            self.status_var.set(f"{name} 被重复选用，请核对左侧标红的配对。")
        else:
            self.status_var.set(f"{name} 尚未配对。请在左侧选择对应安装孔，确认后检查。")

    def _hole_selection_changed(self, *_):
        if self._programmatic_input_depth:
            return
        self._update_hole_count()
        for ident, combo in self.pair_combos.items():
            combo.configure(state="readonly" if self.hole_selected_vars[ident].get() else "disabled")
        if self.only_selected.get():
            self._filter_pairs()
        self._setting_changed()

    def _placement(self):
        """Read the same placement for both previews and confirmed checks."""
        try:
            ox, oy = float(self.origin_x.get()), float(self.origin_y.get())
            rotation = int(self.rotation.get())
        except (ValueError, tk.TclError):
            raise ValidationError("原点需要填写数字；角度请选择 0、90、180 或 270。") from None
        if not all(math.isfinite(v) for v in (ox, oy)) or rotation not in (0, 90, 180, 270):
            raise ValidationError("原点必须是有限数字；角度请选择 0、90、180 或 270。")
        config={"origin_x":ox,"origin_y":oy,"rotation_deg":rotation}
        transform_point((0,0),config)
        return config

    def _make_config(self):
        if self.assembly_path is not None and self.assembly_data is None:
            raise ValidationError("装配尺寸未成功读取。请重新选择装配尺寸，或明确选择“仅检查二维”。")
        if not self.panel:
            raise ValidationError("请选择毫米 DXF 或明确单位与位置的 STL 孔位截面。")
        area_id = self.area_options.get(self.area_var.get())
        if not area_id:
            raise ValidationError("请选择机械输入中明确允许安装的闭合轮廓。")
        placement = self._placement()
        try:
            tol, edge = float(self.tolerance.get()), float(self.edge_tolerance.get())
        except ValueError:
            raise ValidationError("原点和容差需要填写数字；角度请选择 0、90、180 或 270。")
        if not all(math.isfinite(v) for v in (tol, edge)) or tol < 0 or edge < 0:
            raise ValidationError("原点必须是有限数字，容差必须是非负有限数字。")
        selected = [ident for ident, var in self.hole_selected_vars.items() if var.get()]
        if self.pcb and not selected:
            raise ValidationError("请勾选至少一个需要与底板校核的安装孔候选；普通电子 PTH 不会自动纳入。")
        pairs = {pid: self.pair_choices.get(self.pair_vars[pid].get()) for pid in selected}
        missing,duplicates=self._pair_problems()
        if missing or duplicates:
            names={h["id"]:h.get("name") or h["id"] for h in (self.pcb or {}).get("holes",[])}
            keys=missing or duplicates
            label="、".join(str(names.get(k,k)) for k in keys[:6])+(" 等" if len(keys)>6 else "")
            if missing:
                raise ValidationError(f"{label} 未配对，请在左侧选择对应的底板孔。")
            raise ValidationError(f"{label} 重复使用同一个底板孔，请修正标红的孔位配对。")
        config = {"area_id": area_id, "pairs": pairs, **placement,
                "tolerance_mm": tol, "edge_tolerance_mm": edge,
                "selected_hole_ids": selected,
                "independent_holes_confirmed": self.independent_holes_confirmed.get()}
        if self.assembly_data is not None:
            config["assembly"] = self.assembly_data
        if self.panel_source_mode == "stl":
            config["mechanical_input"]={"mode":"stl",**self.stl_options,
                "source_sha256":self.panel.get("source_sha256"),"scope":"selected-hole-section-not-full-3d"}
        return config

    def run_check(self):
        if self.busy:
            return
        if not self.project_path:
            self._show_error("尚未选择工程", "请选择 .eprj3 原生工程。")
            return
        pcb_id = self._selected_pcb_id()
        if not pcb_id:
            self._show_error("尚未选定 PCB", "请先读取 PCB 清单并选择编号唯一的 PCB。编号重复时请在原工程中核对后重读。")
            return
        if not self.panel:
            self._show_error("尚未选择机械输入", "请选择毫米 DXF 或 STL 孔位截面，并确认允许安装的轮廓。")
            return
        if self.assembly_path is not None and self.assembly_data is None:
            self._show_error("装配尺寸未就绪", "请重新选择装配尺寸，或在“装配净空与接口”中明确选择“仅检查二维”。")
            return
        try:
            self._placement()
        except ValidationError as exc:
            self._show_error("检查参数未就绪",exc)
            return
        if self.panel_source_mode == "stl":
            path,options=self.panel_path,dict(self.stl_options)
            self._start_worker("stl-refresh",lambda _progress:self._read_stl_input(path,options),{"pcb_id":pcb_id})
            return
        try:
            fresh_panel = read_dxf(self.panel_path)
        except Exception as exc:
            self._show_error("DXF 重新读取失败", exc)
            return
        if fresh_panel["source_sha256"] != self.panel["source_sha256"]:
            self._set_panel(self.panel_path, fresh_panel)
            self.summary_var.set("DXF 已更新，请确认范围与配对")
            self.status_var.set("磁盘上的 DXF 已改变，已重新读取。请确认安装范围和孔位配对，再点击检查。")
            return
        self.panel = fresh_panel
        self._continue_check(pcb_id)

    def _on_stl_refresh(self,payload,context):
        if payload["panel"]["source_sha256"] != self.panel.get("source_sha256"):
            self._mark_custom_input()
            self.sample_pair_hints = {}
            self._install_panel(payload["path"],payload["panel"],"stl",payload["model"],payload["options"])
            self.summary_var.set("STL 已更新，请确认截面与配对")
            self.status_var.set("磁盘上的 STL 已改变，已重新读取完整网格与截面；请确认轮廓、截面和配对，再次检查。")
            return
        self.panel,self.stl_model=payload["panel"],payload["model"]
        self._continue_check(context["pcb_id"])

    def _continue_check(self,pcb_id):
        if self.assembly_path is not None:
            try:
                fresh_assembly = load_assembly_file(self.assembly_path)
            except Exception as exc:
                self._show_error("装配参数重新读取失败", exc)
                return
            if fresh_assembly["source_files"] != self.assembly_data.get("source_files"):
                self.assembly_data = fresh_assembly
                self._setting_changed()
                self.summary_var.set("装配输入已更新，请确认后重检")
                self.status_var.set("装配 JSON 或侧板 DXF 已改变；已重新读取，请确认版本后再次检查。")
                return
            self.assembly_data = fresh_assembly
        try:
            config = self._make_config()
        except Exception as exc:
            self._show_error("检查参数未就绪", exc)
            missing,duplicates=self._pair_problems()
            if missing or duplicates:
                self._highlight_pair((missing or duplicates)[0])
            return
        project, exe = self.project_path, self.exe_var.get()
        self._start_worker("geometry", lambda progress: read_project(exe, project, pcb_id=pcb_id,
            work_dir=self.runtime_dir / "eda", progress=progress), config)

    def _start_worker(self, operation, func, context=None):
        self.busy = True
        self._read_started = monotonic()
        self._read_display = None
        self._read_revision = self._input_revision
        revision = self._input_revision
        def worker():
            try:
                value = func(lambda message: self.events.put(("progress", str(message))))
                self.events.put(("done", operation, value, context, revision))
            except Exception as exc:
                self.events.put(("error", operation, exc))
        try:
            self._clear_result()
            self.summary_var.set("正在读取模型与孔位截面…" if operation.startswith("stl") else "正在读取原生工程…")
            self._read_stage = self.summary_var.get()
            self.evidence_var.set("正在后台读取，完成后自动更新。")
            self.status_var.set(self.summary_var.get())
            self.result_label.configure(foreground=INK)
            self.progress.pack(side="right",padx=self._px(12),before=self.status_label)
            self.progress.start(12)
            self.export_button.state(["disabled"])
            for widget in self.action_controls:
                widget.state(["disabled"])
            for child in self.pair_frame.winfo_children():
                if isinstance(child, (ttk.Combobox, ttk.Checkbutton)):
                    child.state(["disabled"])
            threading.Thread(target=worker, name="EDA-local-read", daemon=True).start()
        except (RuntimeError,tk.TclError,ValidationError,ArithmeticError) as exc:
            self._finish_worker()
            if self._pending_sample is not None:
                self._mark_incomplete_preset()
            self._show_error("未能启动读取任务", exc)

    def _poll_events(self):
        if self._closing:
            return
        if self.ui_trace:
            self.ui_trace.tick()
        self._poll_mesh_preview()
        try:
            while True:
                event = self.events.get_nowait()
                if event[0] == "progress":
                    self._read_stage = event[1]
                    self.status_var.set(event[1])
                elif event[0] == "error":
                    self._finish_worker()
                    finish_exit(self, False)
                    if self._pending_sample is not None:
                        self._mark_incomplete_preset()
                    self._show_error("STL 截面读取失败" if event[1].startswith("stl") else "原生工程读取失败", event[2])
                elif event[0] == "done":
                    self._finish_worker()
                    if finish_exit(self, True):
                        return
                    if event[4] != self._input_revision:
                        self._show_error("读取期间输入已改变", "已丢弃之前参数的读取结果。请确认当前工程、配对和设置后重新读取。")
                    elif event[1] == "list":
                        self._on_project_list(event[2])
                    elif event[1] == "stl":
                        self._on_stl(event[2])
                        if event[3] and event[3].get("list_after"):
                            self.read_project_list()
                    elif event[1] == "stl-refresh":
                        self._on_stl_refresh(event[2],event[3])
                    elif self._sources_current(event[2], event[3]):
                        self._on_geometry(event[2], event[3])
                        self._reveal_check()
        except queue.Empty:
            pass
        finally:
            if self.busy and self._input_revision == getattr(self, "_read_revision", None):
                elapsed = int(monotonic() - self._read_started)
                if elapsed and (elapsed, self._read_stage) != self._read_display:
                    self._read_display = elapsed, self._read_stage
                    self.evidence_var.set(f"已用 {elapsed} 秒    ·    {self._read_stage}")
            if not self._closing:
                self._poll_id = self.root.after(80, self._poll_events)

    def _finish_worker(self):
        self.busy = False
        self.progress.stop()
        self.progress.pack_forget()
        for widget in self.action_controls:
            widget.state(["!disabled"])
        for child in self.pair_frame.winfo_children():
            if isinstance(child, ttk.Combobox):
                ident = next((key for key, value in self.pair_combos.items() if value is child), None)
                child.configure(state="readonly" if ident and self.hole_selected_vars[ident].get() else "disabled")
            elif isinstance(child, ttk.Checkbutton):
                child.state(["!disabled"])
        self.export_button.state(["disabled"])
        self._refresh_scope_summary()

    def _observe_native_source(self, data):
        files = data.get("source_files")
        if self._native_source_files and files != self._native_source_files:
            self._mark_custom_input()
            self.sample_pair_hints = {}
        self._native_source_files = files

    def _on_project_list(self, data):
        self._observe_native_source(data)
        previous_id = self._selected_pcb_id()
        had_previous_choice = bool(self.pcb_var.get())
        self.pcb = None
        with self._programmatic_inputs():
            self.independent_holes_confirmed.set(False)
        self.scope_check.grid_remove()
        self._clear_result()
        self.pcbs = data.get("pcbs", [])
        self.pcb_combo.configure(values=[self._pcb_title(pcb) for pcb in self.pcbs])
        retained = [pcb for pcb in self.pcbs if pcb["id"] == previous_id] if previous_id is not None else []
        selected = retained[0] if len(retained) == 1 else None
        if had_previous_choice and selected is None:
            self._needs_pcb_choice = True
            self._mark_custom_input()
            self.sample_pair_hints = {}
        if not self._needs_pcb_choice and not had_previous_choice and len(self.pcbs) == 1:
            selected = self.pcbs[0]
        with self._programmatic_inputs():
            self.pcb_var.set(self._pcb_title(selected) if selected is not None else "")
        self.summary_var.set("PCB 清单已读取")
        self.evidence_var.set(f"发现 {len(self.pcbs)} 个 PCB · 选择后将读取实际原生几何")
        self.status_var.set("已读取 PCB 清单。确认 PCB、范围与坐标后，点击检查。")
        if self._needs_pcb_choice and selected is None:
            self.status_var.set("原选 PCB 已删除或无法唯一匹配；请从新清单重新选择要检查的 PCB。")
        self._build_pairs()
        self._draw()
        update_action(self)
        if not self.pcbs:
            self._show_error("没有可选 PCB", "原生工程中没有 PCB 文档，请在 EDA 中保存并确认关联 PCB 文件完整。")

    @staticmethod
    def _hole_candidate_scope(pcb):
        """Identity and selection rules, excluding geometry that must be rechecked."""
        return candidate_scope(pcb)

    def _on_geometry(self, pcb, config):
        if "pcb_id" in pcb:
            matching = [board for board in pcb.get("pcbs", ()) if board["id"] == pcb["pcb_id"]]
            if pcb["pcb_id"] != self._selected_pcb_id() or len(matching) != 1:
                self._on_project_list(pcb)
                self._show_error("PCB 身份不一致", "未能在最新工程中唯一确认选定 PCB。请重新读取 PCB 清单并确认后再检查。")
                return
            self.pcbs = pcb["pcbs"]
            self.pcb_combo.configure(values=[self._pcb_title(board) for board in self.pcbs])
            with self._programmatic_inputs():
                self.pcb_var.set(self._pcb_title(matching[0]))
        self._observe_native_source(pcb)
        previous_pcb = self.pcb
        previous_scope = self._pair_scope
        self.pcb = pcb
        if pcb.get("component_count", 0) > 0 and pcb.get("coverage", {}).get("status") != "complete":
            self.scope_check.grid()
        else:
            self.scope_check.grid_remove()
        self._build_pairs()
        if previous_pcb and config.get("pairs") and previous_scope != self._pair_scope:
            # The captured config predates this fresh candidate list. Never show
            # newly default-selected holes beside an old, exportable result.
            self._mark_custom_input()
            self._clear_result()
            with self._programmatic_inputs():
                self.independent_holes_confirmed.set(False)
            self.summary_var.set("孔位候选已更新，请确认后重检")
            self.evidence_var.set(f'原生圆孔候选 {len(previous_pcb.get("holes", []))} → {len(pcb.get("holes", []))} · 当前勾选和配对尚未检查')
            self.status_var.set("原生安装孔候选、默认选检或读取范围已改变；旧结论已清除。请核对当前安装孔的勾选及配对，再次点击检查。")
            return
        self._populate_assembly()
        self.review_tab.refresh()
        warnings = pcb.get("warnings", [])
        if warnings:
            self.status_var.set("；".join(map(str, warnings)))
        # A first geometry read proposes unique same-name pairs without silently
        # approving them. The operator sees the proposal and explicitly reruns.
        if not config.get("pairs"):
            self.tabs.select(self.hole_tab)
            self.summary_var.set("孔位已读取，请确认配对")
            self.evidence_var.set(f'原生元件 {len(pcb.get("components", []))} · 圆孔候选 {len(pcb.get("holes", []))} · 请勾选安装对象并确认配对')
            self.status_var.set("已读取原生几何；请勾选需要校核的安装孔并确认配对，再点击检查。" + ("；" + "；".join(map(str, warnings)) if warnings else ""))
            self._draw()
            return
        try:
            result = check_geometry(pcb, self.panel, config)
        except Exception as exc:
            self._show_error("几何检查未完成", exc)
            self._draw()
            return
        self.config, self.result, self.dirty = config, result, False
        self._assembly_invalidated = False
        failed = sum(row_status(row)=="fail" for row in result["rows"])
        assembly = result.get("assembly")
        local = (assembly or {}).get("obstacle_check", {})
        if result.get("status") == "incomplete":
            has_fail = (failed or not result["outline_passed"] or local.get("failed_count")
                        or (assembly or {}).get("stack_passed") is False
                        or any(r["status"]=="fail" for r in (assembly or {}).get("height_rows", []) + (assembly or {}).get("port_rows", [])))
            self.summary_var.set("有不通过项，另有资料不足" if has_fail else "精度或信息不足，不能判定通过")
            self.result_label.configure(foreground="#8b5b19")
        elif result["passed"]:
            self.summary_var.set("STL截面预检通过" if self.panel_source_mode == "stl" else "装配预检通过" if assembly else "二维孔位与板框通过")
            self.result_label.configure(foreground=GREEN)
        else:
            if failed:
                self.summary_var.set(f"发现 {failed} 个孔位超差")
            elif result.get("outline_passed") is False or max(result.get("board_overrun", {}).values(), default=0) > config.get("edge_tolerance_mm", .01):
                self.summary_var.set("发现板框越界")
            elif local.get("failed_count"):
                kinds = {x["kind"] for x in local["rows"] if not x["passed"]}
                self.summary_var.set("局部包络干涉" if "interference" in kinds else
                                     "侵入局部禁区" if "keepout" in kinds else "局部净距不足")
            else:
                heights=[r for r in (assembly or {}).get("height_rows",[]) if r["status"]=="fail"]
                ports=[r for r in (assembly or {}).get("port_rows",[]) if r["status"]=="fail"]
                if (assembly or {}).get("stack_passed") is False:
                    self.summary_var.set("板厚层超出装配范围")
                elif heights and not ports:
                    self.summary_var.set(f"{len(heights)} 个元件高度净距不足")
                elif ports and not heights:
                    self.summary_var.set(f"{len(ports)} 个接口未通过")
                else:
                    self.summary_var.set("高度与接口检查未通过")
            self.result_label.configure(foreground=RED)
        self.evidence_var.set(f'{datetime.now():%H:%M:%S} 原生重读 · EDA {pcb.get("eda_version", "—")} · 元件 {len(pcb.get("components", []))} · 选检孔 {len(result["rows"])}/{len(pcb.get("holes", []))}')
        if self.panel_source_mode == "stl":
            options=self.stl_options
            self.evidence_var.set(self.evidence_var.get()+f' · STL {options["units"]} / {options["axis"].upper()}={options["level_mm"]:g} mm / 近似门限 {options["max_chord_error_mm"]:g} mm')
        edges, cn = result.get("board_overrun", {}), {"left": "左", "right": "右", "top": "上", "bottom": "下"}
        self.edge_var.set("板框越界：" + "    ".join(f'{cn[k]} {self._number_text(edges.get(k, 0))} mm' for k in ("left", "right", "bottom", "top")))
        if result.get("outline_passed") is False and not any(float(value)>config.get("edge_tolerance_mm",.01) for value in edges.values()):
            self.edge_var.set("板框超出允许轮廓，请查看凹口或边角处最近距离。")
        self.table.delete(*self.table.get_children())
        for idx, row in enumerate(result["rows"]):
            self.table.insert("", "end", iid=str(idx), values=(row["name"], self._panel_hole_name(row["panel_id"]),
                f'{row["dx"]:+.4f}', f'{row["dy"]:+.4f}', f'{row["distance"]:.4f}', self._number_text(config["tolerance_mm"]),
                {"pass":"通过","fail":"超差","incomplete":"无法判定"}.get(row_status(row),"无法判定")),
                tags=(("alternate",) if idx%2 else ()) if row_status(row)=="pass" else (row_status(row),))
        self.selected_hole = None
        self._populate_outline_violations()
        # Mapped panes already have a size. Hidden panes get a Configure
        # event on display, so no idle callback can outlive their window.
        self._resize_plot_split()
        self.edge_label.configure(foreground=RED if result.get("outline_passed") is False else INK)
        self.detail_var.set("选择孔位行或 B 编号越界项查看计算依据；坐标与数值均为毫米。")
        self.status_var.set("本地检查完成；原始工程未写入。可点选孔位 / B 编号越界项，或导出可复算报告。" + ("；" + "；".join(map(str, warnings)) if warnings else ""))
        if self.panel_source_mode == "stl":
            self.status_var.set("本次仅检查所选 STL 网格截面，不是全三维干涉；原CAD及实物误差未知。"+
                ("；存在未支持截面特征，不能整件判定通过。" if result.get("mechanical_issues") else ""))
        self.export_button.state(["!disabled"])
        self._draw()
        self._populate_assembly()
        self._refresh_review()

    def _panel_hole_name(self, hole_id):
        return next((h["layer"] for h in (self.panel or {}).get("holes", []) if h["id"] == hole_id), hole_id)

    def _table_selected(self, _event=None):
        selection = self.table.selection()
        if not selection or not self.result or self.dirty or self.busy:
            return
        idx = int(selection[0])
        row = self.result["rows"][idx]
        self.selected_hole = idx
        self._highlight_pair(row["pcb_id"])
        if self.model_mode.get()=="section":
            self._draw_model()
        self.selected_outline_violation = None
        self.outline_violation_table.selection_remove(*self.outline_violation_table.selection())
        self.detail_var.set(f'{row["name"]}  ·  PCB ({row["pcb_x"]:.4f}, {row["pcb_y"]:.4f})  /  底板 ({row["panel_x"]:.4f}, {row["panel_y"]:.4f}) mm\n'
            f'ΔX {row["dx"]:+.4f}   ΔY {row["dy"]:+.4f}   中心距 {row["distance"]:.4f} mm   /   容差 {self._number_text(self.config["tolerance_mm"])} mm')
        if self.panel_source_mode == "stl":
            self.detail_var.set(self.detail_var.get().replace("底板 (","截面U/V (").replace("ΔX ","ΔU ").replace("ΔY ","ΔV "))
        if "distance_interval_mm" in row:
            interval=row["distance_interval_mm"]
            self.detail_var.set(self.detail_var.get()+f'\n截面近似 ±{row.get("error_budget_mm",0):.5f} mm · 距离区间 [{interval[0]:.5f}, {interval[1]:.5f}] mm · {row.get("message","")}')
        self._draw()

    def _clear_outline_violations(self, message="板框尚未检查。"):
        self.outline_violations = []
        self.selected_outline_violation = None
        self.outline_detail_var.set(message)
        if hasattr(self, "outline_violation_table"):
            self.outline_violation_table.delete(*self.outline_violation_table.get_children())
            self.outline_violation_table.grid_remove()
            self.outline_box.grid_remove()

    def _populate_outline_violations(self):
        self._clear_outline_violations()
        self.outline_violations = outline_items(self.result)
        for index, item in enumerate(self.outline_violations):
            self.outline_violation_table.insert("", "end", iid=str(index), values=outline_row(index, item),tags=("fail",))
        if self.outline_violations:
            self.outline_violation_table.configure(height=1)
            self.outline_box.grid()
            self.outline_violation_table.grid()
            self.edge_var.set(self.edge_var.get() + f" · 越界 {len(self.outline_violations)} 项（B 编号可点选）")
            self.outline_detail_var.set("选择 B 编号越界项，查看边段、坐标与判定依据。")
        else:
            self.edge_var.set("板框越界：0 项 · " + self.edge_var.get().removeprefix("板框越界："))
            self.outline_detail_var.set("板框越界：0 项；当前检查没有可定位的越界条目。")

    def _outline_table_selected(self, _event=None):
        selected = self.outline_violation_table.selection()
        if selected:
            self.select_outline_violation(int(selected[0]), focus=False)

    def select_outline_violation(self, index, *, focus=True):
        """Select the same evidence from keyboard, result row, or canvas marker."""
        if self.dirty or self.busy or not self.result or not 0 <= index < len(self.outline_violations):
            return False
        item = self.outline_violations[index]
        self.selected_hole, self.selected_outline_violation = None, index
        self._highlight_pair()
        if self.model_mode.get()=="section":
            self._draw_model()
        self.table.selection_remove(*self.table.selection())
        ident = str(index)
        if self.outline_violation_table.selection() != (ident,):
            self.outline_violation_table.selection_set(ident)
        self.outline_violation_table.focus(ident)
        self.outline_violation_table.see(ident)
        if focus:
            self.outline_violation_table.focus_set()
        self.tabs.select(self.hole_tab)
        area = self.result.get("area", {})
        source = self.panel_path.name if self.panel_path else "机械输入"
        if self.panel_source_mode == "stl":
            options = self.stl_options or {}
            source += f' · {options.get("axis", "?").upper()}={options.get("level_mm", "?")} mm / 声明 {options.get("units", "?")}'
        basis = source + f' · 允许轮廓 {area.get("layer", "")} / {area.get("id", "—")} · 边界容差 {self.config.get("edge_tolerance_mm", .01):g} mm'
        self.outline_detail_var.set(outline_detail(index, item, basis))
        self.detail_var.set(self.outline_detail_var.get())
        self._draw()
        return True

    def _setting_changed(self, *_):
        if self._programmatic_input_depth:
            return
        self._mark_custom_input()
        if self.pair_vars:
            self._update_hole_count()
        self._clear_result()
        self._clear_outline_violations("输入已修改，越界条目待重新检查。")
        self.detail_var.set("输入已修改；旧定位详情已清除，请重新读取并检查。")
        self.summary_var.set("参数已更改，需重新检查")
        self.status_var.set("输入已变更。叠图仅作预览，请确认当前设置后重新检查。")

    def _clear_result(self):
        self._assembly_invalidated = self.assembly_data is not None and (
            self._assembly_invalidated or bool((self.result or {}).get("assembly")))
        self.result = self.config = self.selected_hole = None
        self.dirty = True
        self._highlight_pair()
        if self.model_mode.get()=="section":
            self._draw_model()
        self._invalidate_report_link()
        self._clear_outline_violations()
        self.summary_var.set("等待检查")
        self.result_label.configure(foreground=INK)
        self.edge_var.set("板框越界：—")
        self.edge_label.configure(foreground=INK)
        self.evidence_var.set("选择范围、坐标和配对，检查会重新读取原生工程")
        self.detail_var.set("选孔可定位 PCB 和底板的孔中心。")
        self.table.delete(*self.table.get_children())
        self.export_button.state(["disabled"])
        self._draw()
        self._populate_assembly()
        self._refresh_review()

    def _show_error(self, title, error):
        self._clear_result()
        self.summary_var.set(title)
        self.result_label.configure(foreground=RED)
        self.status_var.set(str(error))
        self.evidence_var.set("本次操作未完成；修正输入后可重试。")
        self._clear_outline_violations("本次检查未完成，尚无可用的越界定位。")
        self.detail_var.set("本次操作未完成；修正输入后重新检查，旧定位不可用。")

    def _invalidate_report_link(self):
        self._last_report_paths = None
        if hasattr(self, "open_report_button"):
            self.open_report_button.state(["disabled"])

    def _draw(self):
        if not hasattr(self, "canvas"):
            return
        if hasattr(self,"start_panel"):
            if not (self.project_path or self.panel or self.pcb or self.pcbs or self.assembly_path or self.busy):
                self.plot_panes.grid_remove()
                self.start_panel.grid()
                self.canvas.delete("all")
                return
            self.start_panel.grid_remove()
            self.plot_panes.grid()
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
                cfg = self._placement()
                outline=[transform_point(p,cfg) for p in self.pcb.get("outline",[])]
                preview=[(hole,transform_point((hole["x"],hole["y"]),cfg)) for hole in self.pcb.get("holes",[])]
            except ValidationError as exc:
                c.create_text(width/2,height/2,text=str(exc),width=width-self._px(24),fill=AMBER,justify="center")
                return
        points = list((area or {}).get("points", [])) + list(outline)
        points.extend((h["x"], h["y"]) for h in (self.panel or {}).get("holes", []))
        if not points:
            if self.busy:
                title,help_text="读取输入中","原始工程保持只读，完成后将在这里更新。"
            elif not self.project_path:
                title,help_text="选择原生工程","从左侧选择嘉立创 EDA 专业版的 .eprj3 文件。"
            elif not self.pcbs:
                title,help_text="工程已选，下一步读取 PCB","点击左下方“读取 PCB 清单”，选择本次要检查的板。"
            elif not self._selected_pcb_id():
                title,help_text="请选择目标 PCB","核对板名和编号。程序只检查选定的一块板。"
            else:
                title,help_text="选择底板或外壳","载入 1∶1 毫米 DXF，或指定 STL 模型的单位与截面。"
            c.create_text(width/2,height/2-self._px(20),text=title,font=(FACE,16,"bold"),fill=INK)
            c.create_text(width/2,height/2+self._px(18),text=help_text,font=(FACE,10),fill=MUTED)

            return
        minx, maxx = min(p[0] for p in points), max(p[0] for p in points)
        miny, maxy = min(p[1] for p in points), max(p[1] for p in points)
        spanx, spany = max(maxx - minx, 1), max(maxy - miny, 1)
        source_key = (str(self.project_path), str(self.panel_path), self.pcb_var.get(), area_id)
        if source_key != self._viewport_source:
            self.viewport.auto_fit = True
            self._viewport_source = source_key
        if self.viewport.auto_fit:
            self.viewport.fit((minx, miny, maxx, maxy), width, height, self._px(40))
        scale = self.viewport.scale
        def xy(x, y):
            return self.viewport.screen(x, y, width, height)
        def path(coords):
            return [number for point in coords for number in xy(*point)]
        if area:
            c.create_polygon(path(area["points"]), outline="", fill="#eaf3fc", tags="allowed-fill")
        # Grid is above the allowed-area fill and below all engineering edges.
        desired = self._px(75)/scale
        base = 10**math.floor(math.log10(max(desired, .00001)))
        step = next((n*base for n in (1, 2, 5, 10) if n*base >= desired), 10*base)
        vx0, vy1 = self.viewport.world(self._px(40), self._px(34), width, height)
        vx1, vy0 = self.viewport.world(width-self._px(18), height-self._px(38), width, height)
        for index in range(math.ceil(vx0/step), math.floor(vx1/step)+1):
            value = index*step
            a, b = xy(value, vy0), xy(value, vy1)
            c.create_line(*a, *b, fill="#dde4e9", dash=(2, 5), tags="grid")
            c.create_text(a[0], height-self._px(28), text=f"{value:g}", fill=MUTED, font=("Consolas", 9))
        for index in range(math.ceil(vy0/step), math.floor(vy1/step)+1):
            value = index*step
            a, b = xy(vx0, value), xy(vx1, value)
            c.create_line(*a, *b, fill="#dde4e9", dash=(2, 5), tags="grid")
            c.create_text(self._px(32), a[1], text=f"{value:g}", anchor="e", fill=MUTED, font=("Consolas", 9))
        axes={"x":("Y","Z"),"y":("Z","X"),"z":("X","Y")}.get((self.stl_options or {}).get("axis"))
        horizontal,vertical=(f"U={axes[0]} / mm",f"V={axes[1]} / mm") if self.panel_source_mode=="stl" and axes else ("X / mm","Y / mm")
        c.create_text(width-self._px(10), height-self._px(7), text=horizontal, fill=MUTED, anchor="se", font=("Microsoft YaHei UI", 9))
        c.create_text(self._px(10), self._px(9), text=vertical, fill=MUTED, anchor="nw", font=("Microsoft YaHei UI", 9))
        if area:
            c.create_polygon(path(area["points"]), outline="#7b8993", fill="", width=2, tags="allowed-edge")
        if outline:
            c.create_polygon(path(outline), outline=RED if self.result and self.result.get("outline_passed") is False else BLUE, fill="", width=2.5)
        for feature in (self.panel or {}).get("unsupported_features",[]):
            if feature.get("points"):
                c.create_polygon(path(feature["points"]),outline=AMBER,fill="",width=2,dash=(4,3))
        for hole in (self.panel or {}).get("holes", []):
            x, y = xy(hole["x"], hole["y"])
            r = max(3, hole["diameter"] * scale / 2)
            c.create_oval(x - r, y - r, x + r, y + r, outline="#7b8993", fill=WHITE, width=1.5)
            c.create_line(x - 4, y, x + 4, y, fill="#7b8993")
            c.create_line(x, y - 4, x, y + 4, fill="#7b8993")
        # Corner names point inward, away from the frame and the registration rings.
        def label_hole(x, y, radius, name, color, tags=()):
            inset = radius + self._px(7)
            right, below = x > width/2, y > height/2
            anchor = ("s" if below else "n") + ("e" if right else "w")
            c.create_text(x + (-inset if right else inset), y + (-inset if below else inset),
                          text=name, anchor=anchor, fill=color,
                          font=("Microsoft YaHei UI", 10, "bold"), tags=tags)
        if self.result:
            for idx, row in enumerate(self.result.get("rows", [])):
                x, y = xy(row["pcb_x"], row["pcb_y"])
                px, py = xy(row["panel_x"], row["panel_y"])
                color = {"pass":BLUE,"fail":RED,"incomplete":AMBER}.get(row_status(row),AMBER)
                r = max(3, row.get("pcb_diameter", 3.2) * scale / 2)
                tag = f"hole-{idx}"
                c.create_oval(x - r, y - r, x + r, y + r, outline=color, width=2, tags=tag)
                c.create_line(px, py, x, y, fill=color, width=2.5, tags=tag)
                if row_status(row)!="pass" or self.selected_hole == idx:
                    c.create_oval(x - 4, y - 4, x + 4, y + 4, fill=color, outline=WHITE, tags=tag)
                    c.create_oval(px - 3, py - 3, px + 3, py + 3, fill=WHITE, outline=color, width=2, tags=tag)
                label_hole(x, y, r, row["name"], color, (tag, "hole-label", f"hole-name-{idx}"))
                c.create_oval(x - r - 9, y - r - 9, x + r + 9, y + r + 9, outline="", fill="", tags=tag)
                bind_marker(c, tag, lambda index=idx: self._select_index(index))
                if self.selected_hole == idx:
                    c.create_oval(x-r-self._px(5), y-r-self._px(5), x+r+self._px(5), y+r+self._px(5), outline=INK, width=1.5, dash=(4, 3), tags="selection-ring")
            bad = [k for k, value in self.result.get("board_overrun", {}).items() if value > (self.config or {}).get("edge_tolerance_mm", .01)]
            if bad:
                label = "板框越界：" + " / ".join({"left": "左", "right": "右", "bottom": "下", "top": "上"}[k] + f' {self._number_text(self.result["board_overrun"][k])} mm' for k in bad)
                c.create_text(width / 2, 18, text=label, fill=RED, font=("Microsoft YaHei UI", 11, "bold"), anchor="n")
            elif self.result.get("outline_passed") is False:
                c.create_text(width/2,18,text="板框超出实际允许轮廓",fill=RED,font=("Microsoft YaHei UI",11,"bold"),anchor="n")
            for index, violation in enumerate(self.outline_violations if not self.dirty else []):
                point=violation.get("point",violation.get("sample_point"))
                if point:
                    x,y=xy(*point)
                    tag = f"outline-violation-{index}"
                    selected = self.selected_outline_violation == index
                    if selected and violation.get("segment"):
                        c.create_line(path(segment_part(violation)), fill=RED, width=self._px(5), tags="outside-segment")
                    radius = self._px(6)
                    c.create_oval(x-radius,y-radius,x+radius,y+radius,fill=RED,outline=WHITE,width=2,tags=tag)
                    c.create_text(x+radius+5,y-radius-3,text=f'B{index+1}' + (" 已选" if selected else ""),anchor="sw",fill=RED,font=("Microsoft YaHei UI",10,"bold"),tags=tag)
                    if selected:
                        ring = radius + self._px(4)
                        c.create_oval(x-ring,y-ring,x+ring,y+ring,outline=INK,width=1.5,dash=(3,2),tags=tag)
                    bind_marker(c, tag, lambda idx=index: self.select_outline_violation(idx))
            draw_magnifier(self,c,width,height,xy(minx,0)[0],xy(maxx,0)[0])
        elif self.pcb:
            for hole,location in preview:
                x, y = xy(*location)
                r = max(3, hole["diameter"] * scale / 2)
                selected = self.hole_selected_vars.get(hole["id"])
                color = BLUE if selected and selected.get() else "#919da6"
                c.create_oval(x - r, y - r, x + r, y + r, outline=color, width=2 if color == BLUE else 1)
                if color == BLUE:
                    label_hole(x, y, r, hole.get("name", hole["id"]), BLUE, ("preview-label",))

    def _select_index(self, idx):
        if self.dirty or self.busy:
            return
        self.table.selection_set(str(idx))
        self.table.focus(str(idx))
        self.table.see(str(idx))
        self._table_selected()

    def open_last_report(self):
        """Open the last exported HTML only after an explicit user action."""
        paths = getattr(self, "_last_report_paths", None)
        if not paths or self.dirty or not self.result:
            self._invalidate_report_link()
            self.status_var.set("报告入口已失效，请检查当前输入并重新导出。")
            return False
        report_path = Path(paths["html"])
        if not report_path.is_file():
            self._invalidate_report_link()
            self.status_var.set("检查报告已移动或删除，请重新导出。")
            return False
        if not self._sources_current(self.pcb, self.config):
            return False
        try:
            os.startfile(str(report_path))
        except OSError as exc:
            self.status_var.set(f"无法打开报告：{exc}。可从导出文件夹打开 HTML 文件。")
            return False
        return True

    def _sources_current(self, pcb, config):
        """Recheck source bytes after a slow native read or a modal folder picker."""
        try:
            from .eda import project_matches_snapshot
            with self.panel_path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != self.panel.get("source_sha256") or not project_matches_snapshot(self.project_path, pcb):
                self._mark_custom_input()
                self._show_error("源文件已改变，请重新检查", "原生工程或机械输入与本次读取的版本不一致。请重新读取并检查。")
                return False
            if self.panel_source_mode == "stl":
                recorded = config.get("mechanical_input", {})
                options = ("units", "axis", "level_mm", "max_chord_error_mm")
                if self.stl_options != {key: recorded.get(key) for key in options}:
                    self._mark_custom_input()
                    self._show_error("截面参数已改变，请重新检查", "STL 单位、截面或近似门限已改变，请重新导入并检查。")
                    return False
            if self.assembly_path is not None and not assembly_matches_snapshot(self.assembly_path, self.assembly_data):
                self._mark_custom_input()
                self._show_error("装配输入已改变，请重新检查", "装配 JSON 或侧板 DXF 已变化；请重新读取并检查，不能将旧几何与新版本材料混用。")
                return False
        except Exception as exc:
            self._show_error("无法确认源文件版本", f"请确认输入文件仍存在，重新读取并检查。{exc}")
            return False
        return True

    def export_current_report(self, target_dir=None):
        if getattr(self, "busy", False):
            self.status_var.set("正在重新读取输入。请等待读取和检查完成后导出。")
            return None
        if not self.result or self.dirty:
            self._show_error("报告尚未就绪", "请先完成当前输入与参数的检查，再导出报告。")
            return None
        checked = self.result
        interactive_export = target_dir is None
        if interactive_export:
            target_dir = filedialog.askdirectory(parent=self.root, title="选择报告保存位置（每次生成独立子文件夹）")
        if not target_dir:
            return None
        if self.result is not checked or self.dirty or not self._sources_current(self.pcb, self.config):
            return None
        try:
            sources = {"eda_project": self.project_path, "mechanical_stl" if self.panel_source_mode == "stl" else "plate_dxf": self.panel_path}
            if self.assembly_path is not None:
                sources["assembly_json"] = self.assembly_path
            if interactive_export:
                from .report_delivery import export_report_batch
                check_destination(target_dir, sources.values())
                paths = export_report_batch(target_dir, lambda batch: export_report(
                    batch, self.pcb, self.panel, self.config, self.result, source_info=sources))
            else:
                paths = export_report(target_dir, self.pcb, self.panel, self.config, self.result, source_info=sources)
        except Exception as exc:
            self._show_error("报告导出失败", exc)
            return None
        self._last_report_paths = paths
        self.open_report_button.state(["!disabled"])
        self.status_var.set(f"已导出 HTML 和 JSON 检查报告至文件夹“{Path(paths['html']).parent.name}”。点击“打开报告”查看。")
        return paths

    def destroy_page(self, page, *, bulk=False):
        # Unmap the whole panel before removing the individual native widgets.
        if page.winfo_manager()=="pack":
            page.pack_forget()
        if bulk:
            # Let Tk tear down the native tree in one pass, avoiding a resize
            # and a redraw for each control. The normal Python destroy pass
            # still releases callbacks, menu commands and child references.
            page.tk.call("destroy", str(page))
        page.destroy()
        # After the close handler returns the page can be a Python cycle.
        # Tk variable/image finalizers must run on the Tk thread.
        if self._page_cleanup is None:
            self._page_cleanup = self.root.after_idle(self._collect_closed_pages)

    def _collect_closed_pages(self):
        self._page_cleanup = None
        gc.collect()

    def mainloop(self):
        # Tk releases the GIL for each widget call. During mesh analysis a
        # CPU-bound Python worker can otherwise keep taking it for several
        # milliseconds per call, delaying even a small paint by hundreds.
        original = sys.getswitchinterval()
        if original <= .001:
            return self.root.mainloop()
        try:
            sys.setswitchinterval(.001)
            return self.root.mainloop()
        finally:
            sys.setswitchinterval(original)

    def close(self):
        if getattr(self,"quick_page",None) and not self.quick_page.close(exit_app=True):
            return
        if getattr(self,"retro_page",None) and not self.retro_page.close(exit_app=True):
            return
        if defer_exit(self):
            return
        if getattr(self,"shell_page",None) and not self.shell_page.close():
            return
        if getattr(self,"bench_page",None) and not self.bench_page.close():
            return
        if getattr(self,"print_page",None):
            self.print_page.close()
        if getattr(self,"service_page",None) and not self.service_page.close():
            return
        if getattr(self,"layout_page",None) and not self.layout_page.close():
            return
        if getattr(self,"curve_page",None) and not self.curve_page.close():
            return
        # Only the explicit settings action writes preferences. A preset's
        # demonstration tolerance applies to this check, never to the next run.
        self._closing = True
        if getattr(self,"precheck_session",None):
            self.precheck_session.shutdown()
        if getattr(self,"updates",None):
            self.updates.shutdown()
        if self.ui_trace:
            self.ui_trace.close()
        if self._page_cleanup is not None:
            self.root.after_cancel(self._page_cleanup)
            self._page_cleanup = None
        if self._mesh_timer is not None:
            self.root.after_cancel(self._mesh_timer)
            self._mesh_timer=None
        if getattr(self, "_mesh_preview_worker", None):
            self._mesh_preview_worker.close()
        if getattr(self,"_poll_id",None):
            self.root.after_cancel(self._poll_id)
            self._poll_id = None
        if getattr(self,"joint_window",None):
            self.joint_window.close()
        self.root.destroy()


def main(project_root=None):
    set_app_user_model_id()
    enable_system_dpi_awareness()
    root = tk.Tk()
    app = App(root, project_root or Path(__file__).resolve().parents[2])
    from .ui_landing import show_home
    show_home(app)
    app.mainloop()
    return app
