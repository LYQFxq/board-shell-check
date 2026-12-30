"""Visible, live-native integration acceptance for this application's own UI.

This opt-in driver calls the public App workflow and selects its own Tk widgets.
It never sends operating-system input, replaces a reader, or imports old results.
Mapped widget bounds establish layout only; a recording must separately establish
what was physically visible on the desktop. The window stays open when finished.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import copy
import json
import os
from pathlib import Path
import sys
import time
import traceback

from . import APP_NAME, __version__
from .core import check_geometry


PAIRING = {"H1": "S1", "H2": "S2", "H3": "S4", "H4": "S3"}
STATUS_TEXT = {"pass": "通过", "fail": "超差", "incomplete": "无法判定"}
CASES = (
    ("stl-normal-binary", "01-normal", "pass", (("model", None, 14), ("hole", "H3", 8), ("height", "C4", 6), ("port", "J1", 6))),
    ("stl-h3-plus2", "02-h3", "fail", (("hole", "H3", 7),)),
    ("stl-coarse", "03-coarse", "incomplete", (("hole", "H3", 7),)),
    ("stl-boundary-plus0p3", "07-boundary", "incomplete", (("hole", "H3", 7),)),
    ("stl-low-lid", "04-low", "fail", (("height", "C4", 7),)),
    ("stl-bad-opening", "05-opening", "fail", (("port", "J1", 7),)),
    ("stl-missing-height", "06-missing", "incomplete", (("height", "U1", 7),)),
    ("stl-right-v-notch", "08-notch", "fail", (("notch_overview", None, 14), ("violation_list", None, 16), ("violation_point", None, 14))),
)


class AcceptanceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AcceptanceError(message)


def verify_scope_text(text, result):
    """Verify separate live verdicts, including explicitly unconfigured scope."""
    rows = result["rows"]
    n = sum(r.get("passed") is True for r in rows)
    expected = [f"孔位 {n}/{len(rows)} 通过", "板框 " + ("通过" if result["outline_passed"] else "不通过")]
    assembly = result.get("assembly")
    if assembly:
        def verdict(items):
            if any(r.get("status")=="fail" for r in items):
                return "不通过"
            if not items or any(r.get("status")!="pass" for r in items):
                return "资料不足"
            return "通过"
        height = "不通过" if assembly.get("stack_passed") is False else verdict(assembly["height_rows"])
        local = assembly.get("obstacle_check")
        declared = bool(((result.get("config") or {}).get("assembly") or {}).get("obstacles"))
        expected.extend(["高度 " + height, "接口 " + verdict(assembly["port_rows"]),
                         "局部 " + (verdict(local["rows"]) if local else "资料不足" if declared else "未判断")])
    else:
        expected.append("装配净空 未配置 / 未判断")
    require([s.strip() for s in text.split("·")] == expected, "检查范围摘要与实际结果不一致。")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def write_json(path, value):
    """One complete snapshot per event, including on failure; no partial JSON."""
    path = Path(path)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", "utf-8")
    temporary.replace(path)


def fingerprint_tree(path):
    path = Path(path)
    return {item.relative_to(path).as_posix(): sha256(item) for item in sorted(path.rglob("*"))
            if item.is_file() and "__pycache__" not in item.parts}


@dataclass
class ReadGate:
    """Pure polling boundary: idle alone is never evidence of completion."""
    started: float
    timeout: float = 240
    saw_busy: bool = False

    def observe(self, *, now, busy, ready, error=None):
        if error:
            raise AcceptanceError(str(error))
        self.saw_busy = self.saw_busy or bool(busy)
        if now - self.started > self.timeout:
            raise AcceptanceError("真实 GUI 阶段超时，未将空闲状态当作成功。")
        if not busy and ready:
            require(self.saw_busy, "原生阶段没有实际启动 busy 状态。")
            return True
        if not busy and self.saw_busy:
            raise AcceptanceError("原生阶段已结束，但当前 App 状态不符合本阶段预期。")
        return False


@dataclass
class VisibilityGate:
    """Pause acceptance time while the owned root cannot be viewed.

    This describes Tk mapping only, not screen occlusion or physical visibility.
    It neither restores the window nor changes focus or operating-system input.
    """
    timeout: float = 240
    hidden_since: float | None = None
    total_paused: float = 0

    def observe(self, *, now, state, viewable):
        visible = state not in {"iconic", "withdrawn"} and bool(viewable)
        if self.hidden_since is not None and now - self.hidden_since > self.timeout:
            raise AcceptanceError(f"主窗口最小化或不可见已超过 {self.timeout:g} 秒；未自动恢复窗口，未将未映射状态记为通过。")
        if not visible:
            if self.hidden_since is None:
                self.hidden_since = now
            return False
        if self.hidden_since is not None:
            self.total_paused += now - self.hidden_since
            self.hidden_since = None
        return True

    def active_time(self, now):
        pending = 0 if self.hidden_since is None else now - self.hidden_since
        return now - self.total_paused - pending


def verify_outline_focus(app):
    """A fresh failed check must reveal B1 and select the same live geometry everywhere."""
    require(not app.dirty and bool(app.result) and app.selected_outline_violation==0
            and app.selected_hole is None and not app.table.selection()
            and app.outline_violation_table.selection()==("0",)
            and app.outline_violation_table.focus()=="0"
            and app.canvas.find_withtag("outline-violation-0")
            and app.detail_var.get()==app.outline_detail_var.get()
            and app.detail_var.get().startswith("B1"), "新结果未自动定位到越界列表、叠图和详情中的同一处 B1。")


def verify_native(pcb):
    require(pcb.get("eda_version") == "4.1.126.e878aa07", "原生读取版本与本轮实测版本不一致。")
    require(pcb.get("component_count") == 13 and len(pcb.get("components", [])) == 13,
            "必须实际读取十三个原生元件。")
    require(len(pcb.get("holes", [])) == 24, "必须实际读取二十四个圆孔候选。")
    require(pcb.get("coverage", {}).get("status") == "complete", "原生扫描覆盖不完整。")
    require(bool(pcb.get("source_files")) and bool(pcb.get("source_sha256")), "原生来源指纹缺失。")


def verify_configuration(pcb, panel, config):
    """Check fixed sample datums and explicit identity pairs, without a fit."""
    require(config.get("origin_x") == 20 and config.get("origin_y") == 20
            and config.get("rotation_deg") == 0, "样件安装基准必须固定为 (20,20) / 0°。")
    require(config.get("tolerance_mm") == .3 and config.get("edge_tolerance_mm") == .01,
            "样件容差改变。")
    selected = config.get("selected_hole_ids", [])
    require(len(selected) == len(set(selected)) == 4, "必须明确选取四个独立安装孔。")
    mounts = {hole["id"]: hole for hole in pcb["holes"]}
    targets = {hole["id"]: hole for hole in panel["holes"]}
    actual = {}
    for ident in selected:
        hole = mounts[ident]
        require(hole.get("origin") == "standalone" and hole.get("metallized") is False,
                "不能将电子 PTH 偷换为独立安装孔。")
        actual[hole["name"]] = targets[config["pairs"][ident]]["layer"]
    require(actual == PAIRING and set(config["pairs"]) == set(selected), "四组孔位身份配对与原创样件不符。")
    mechanical = config.get("mechanical_input", {})
    require(all(mechanical.get(key) == value for key, value in
                {"mode": "stl", "units": "mm", "axis": "z", "level_mm": -1.5,
                 "max_chord_error_mm": .02}.items()), "STL 单位或截面参数改变。")


def verify_notch_result(result, panel):
    """Design-level counterexample, independent of cached native reports."""
    require(result.get("status") == "fail" and result.get("outline_passed") is False,
            "凹口反例必须总体失败且实际非凸边界不通过。")
    require(len(result["rows"]) == 4 and all(row["status"] == "pass" and row["quality"] == "fine"
            and row["distance_interval_mm"][1] < .01 for row in result["rows"]), "凹口不应改变四孔精度与通过状态。")
    require(all(value == 0 for value in result["board_overrun"].values()), "凹口反例的四方向包围盒越界量应均为零。")
    violations = result.get("outline_violations", [])
    require(len(violations) == 1 and violations[0]["segment_index"] == 2,
            "凹口反例应定位 PCB 右侧第三条边段。")
    point = violations[0]["sample_point"]
    require(abs(point[0] - 100) < 1e-5 and abs(point[1] - 50) < 1e-5,
            "凹口反例坐标应约为 (100,50) mm。")
    require(result["assembly"]["status"] == "pass" and not result.get("mechanical_issues")
            and not panel.get("unsupported_features"), "凹口反例出现无关装配或支持范围异常。")
    return {"four_fine_holes_pass": True, "bounding_box_overrun_all_zero": True,
            "nonconvex_outline_fails": True, "counterexample_point_mm": list(point),
            "segment_index": 2, "no_invented_penetration_depth": True}


def verify_expected(case_id, expected, pcb, panel, config, result):
    """Independent fixed case expectations plus whole-result recalculation."""
    verify_native(pcb)
    verify_configuration(pcb, panel, config)
    require(result.get("status") == expected and result.get("passed") is (expected == "pass"),
            "实际结论与本例独立预期不符。")
    require(check_geometry(pcb, panel, config) == result, "实际 App.result 不能全对象复算。")
    rows = {row["name"]: row for row in result["rows"]}
    require(set(rows) == set(PAIRING), "实际结果缺少四个选检安装孔。")
    if case_id == "stl-right-v-notch":
        verify_notch_result(result, panel)
    else:
        require(result.get("outline_passed") is True, "本组案例出现无关板框异常。")
    require(not result.get("mechanical_issues"), "本组案例出现未预期的不支持几何。")
    assembly = result["assembly"]
    heights = {row["ref"]: row for row in assembly["height_rows"]}
    ports = assembly["port_rows"]
    require(len(heights) == 13 and len(ports) == 1 and ports[0]["ref"] == "J1", "实际装配表行数或身份改变。")
    if case_id == "stl-h3-plus2":
        require({name for name, row in rows.items() if row["status"] != "pass"} == {"H3"}, "错位例必须仅 H3 超差。")
        row = rows["H3"]
        require(row["status"] == "fail" and -2.02 < row["dx"] < -1.98 and abs(row["dy"]) < .005,
                "H3 实际偏差并非约 -2 mm。")
    elif case_id == "stl-coarse":
        require(all(row["status"] == "incomplete" and row["quality"] == "coarse"
                    and row["error_budget_mm"] > .12 for row in rows.values()), "粗网格不能判为精密通过。")
    elif case_id == "stl-boundary-plus0p3":
        row = rows["H3"]
        require(row["status"] == "incomplete" and row["quality"] == "fine"
                and row["distance_interval_mm"][0] < .3 < row["distance_interval_mm"][1],
                "临界例必须因距离区间跨过容差而无法判定。")
        require(all(row["status"] == "pass" for name, row in rows.items() if name != "H3"), "临界例影响到其他孔。")
    else:
        require(all(row["status"] == "pass" for row in rows.values()), "装配例出现无关孔位失败。")
    if case_id == "stl-low-lid":
        require(assembly["status"] == "fail" and {ref for ref, row in heights.items() if row["status"] != "pass"} == {"C4", "J1"}, "低盖必须仅 C4/J1 高度不通过。")
        require(abs(heights["C4"]["clearance_mm"] + 5.8) < .01, "C4 低盖间隙改变。")
        require(ports[0]["status"] == "pass", "低盖不应影响开口。")
    elif case_id == "stl-bad-opening":
        require(all(row["status"] == "pass" for row in heights.values()), "错口不应影响高度。")
        require(ports[0]["status"] == "fail" and abs(ports[0]["margins_mm"]["left"] + 1) < .01,
                "错口必须呈现约 -1 mm 左余量。")
    elif case_id == "stl-missing-height":
        row = heights["U1"]
        require(assembly["status"] == "incomplete" and row["status"] == "incomplete"
                and "max_height_mm" in row["missing"] and "clearance_mm" not in row,
                "缺少 U1 高度必须保持未知，不能按零计算。")
        require(all(item["status"] == "pass" for ref, item in heights.items() if ref != "U1")
                and ports[0]["status"] == "pass", "缺高例不应影响其他已知装配项。")
    else:
        require(assembly["status"] == "pass", "本例出现无关装配异常。")
    if case_id == "stl-normal-binary":
        require(all(row["quality"] == "fine" and row["distance_interval_mm"][1] < .01 for row in rows.values()), "正常截面精度区间异常。")
        require(abs(heights["C4"]["clearance_mm"] - 4.2) < .01, "正常 C4 间隙改变。")
    return {"fixed_case_expectations": True, "whole_app_result_recomputed_equal": True,
            "explicit_identity_pairs": dict(PAIRING), "fixed_datum_no_automatic_fit": True,
            "native_components": 13, "circular_candidates": 24, "selected_holes": 4,
            "height_rows": 13, "port_rows": 1, "status": result["status"]}


class AcceptanceDriver:
    def __init__(self, app, output):
        self.app, self.root, self.output = app, app.root, Path(output).resolve()
        require(not self.output.exists() or not any(self.output.iterdir()), "验收输出目录必须为空；请换一个新目录保全历史证据。")
        self.output.mkdir(parents=True, exist_ok=True)
        self.started = time.monotonic()
        self.finished = False
        self.current = None
        self.first_pcb = None
        self.visibility = VisibilityGate()
        self._view_context = {}
        self.events, self.completed = [], []
        self.before_inputs = fingerprint_tree(app.project_root / "samples")
        self.source = {"mode": "frozen" if getattr(sys, "frozen", False) else "source-python",
                       "executable_name": Path(sys.executable).name, "executable_sha256": sha256(sys.executable),
                       "software_version": __version__, "pid": os.getpid()}
        if not getattr(sys, "frozen", False):
            self.source["source_files"] = fingerprint_tree(Path(__file__).parent)
        self.summary = {"schema": "board-shell-live-native-gui-integration/1", "status": "running", "passed": False,
                        "started_utc": utc_now(), "method": "live-native automated GUI integration",
                        "manual_pointer_test": False, "os_input_simulation": False,
                        "old_results_loaded_into_app": False, "live_read": False,
                        "desktop_visibility_requires_recording_review": True, "runtime": self.source,
                        "cases": self.completed, "source_inputs_before": self.before_inputs}
        self.original_exception = self.root.report_callback_exception
        self.root.report_callback_exception = self._tk_exception

    def _event(self, event, **fields):
        self.events.append({"event": event, "utc": utc_now(), "elapsed_seconds": round(time.monotonic() - self.started, 4),
                            "case": self.current[1] if self.current else None, **fields})
        write_json(self.output / "gui-live-events.json", {"schema": "board-shell-live-gui-events/1", "runtime": self.source, "events": self.events})
        write_json(self.output / "gui-live-summary.json", self.summary)

    def _safe(self, callback):
        if self.finished:
            return
        try:
            waiting = self.visibility.hidden_since is not None
            state, viewable = self.root.state(), bool(self.root.winfo_viewable())
            if not self.visibility.observe(now=time.monotonic(), state=state, viewable=viewable):
                if not waiting:
                    diagnostic = self._view_diagnostic(**self._view_context)
                    self.summary["window_visibility"] = {"status": "window_not_viewable", "since_utc": utc_now(),
                        "state": state, "viewable": viewable, "automatic_restore": False,
                        "callback": getattr(callback, "__qualname__", type(callback).__name__)}
                    self._event("window_not_viewable", visibility=self.summary["window_visibility"], diagnostic=diagnostic)
                self.root.after(250, lambda: self._safe(callback))
                return
            if waiting:
                self.summary["window_visibility"] = {"status": "viewable", "state": state, "viewable": viewable,
                    "paused_seconds": round(self.visibility.total_paused, 4), "automatic_restore": False}
                self._event("window_viewable_restored", visibility=self.summary["window_visibility"],
                            diagnostic=self._view_diagnostic(**self._view_context))
            callback()
        except Exception as exc:
            self._fail(exc)

    def _later(self, ms, callback):
        deadline = self._active_time() + ms / 1000
        def due():
            remaining = deadline - self._active_time()
            if remaining > .0005:
                self.root.after(max(1, round(remaining * 1000)), lambda: self._safe(due))
            else:
                callback()
        self.root.after(ms, lambda: self._safe(due))

    def _active_time(self):
        return self.visibility.active_time(time.monotonic())

    def _visibility_tick(self):
        # Observe minimization during long phase holds as well as native polls.
        self.root.after(250, lambda: self._safe(self._visibility_tick))

    def _tk_exception(self, kind, value, trace):
        self._fail(AcceptanceError("Tk 回调异常：" + kind.__name__ + ": " + str(value)))
        self.original_exception(kind, value, trace)

    def _fail(self, exc):
        if self.finished:
            return
        self.finished = True
        self.summary.update(status="failed", passed=False, ended_utc=utc_now(), error=str(exc),
                            live_read=False, completed_case_count=len(self.completed))
        self._event("acceptance_failed", error=str(exc), traceback=traceback.format_exc())
        self.root.title(APP_NAME + " · 自动验收失败")
        # Keep the owned window and any in-flight EDA worker alive for diagnosis.
        # No background client or user engineering session is stopped here.

    def start(self):
        self.root.title(APP_NAME + " · 自动验收·原生重读")
        self._event("acceptance_started")
        self._mapped_deadline = self._active_time() + 15
        self.root.after(250, lambda: self._safe(self._visibility_tick))
        self._later(100, self._wait_mapped)

    def _wait_mapped(self):
        binding = getattr(self.root, "_board_shell_native_icons", None)
        record = getattr(binding, "record", {})
        if not self.root.winfo_ismapped() or not record.get("applied"):
            require(self._active_time() < self._mapped_deadline, "窗口或原生图标在 15 秒内未映射。")
            self._later(100, self._wait_mapped)
            return
        self.root.update_idletasks()
        require(record.get("wm_geticon_matches_loaded_handles") is True, "原生图标 WM_GETICON 回读不一致。")
        if self.app.display.get("dpi") == 144:
            require(record.get("small_px") == [24, 24] and record.get("large_px") == [48, 48], "150% DPI 原生图标不是 24/48 像素。")
        self.summary["mapped_window"] = {"display": self.app.display, "icon_binding": dict(record),
                                          "root_hwnd": self.root.winfo_id(), "bounds": self._bounds(self.root)}
        require(self.root.winfo_width() > 500 and self.root.winfo_height() > 400, "不能以未映射的 1px 窗口作布局验收。")
        self._event("window_mapped", **self.summary["mapped_window"])
        require(self.app.input_mode == "empty" and self.app.loaded_sample_id is None
                and self.app.export_button.instate(["disabled"])
                and not self.app.outline_violation_table.get_children(), "启动空态或导出保护不正确。")
        self._event("initial_empty_state_verified", input_mode="empty", export_disabled=True,
                    no_outline_items=True, input_state_text=self.app.input_state_var.get())
        self._case_index = 0
        self._next_case()

    def _bounds(self, widget):
        return {"x": widget.winfo_rootx(), "y": widget.winfo_rooty(), "width": widget.winfo_width(),
                "height": widget.winfo_height(), "mapped": bool(widget.winfo_ismapped())}

    def _widget_diagnostic(self, widget):
        if widget is None:
            return None
        record = {"path": str(widget), "exists": bool(widget.winfo_exists())}
        if not record["exists"]:
            return record
        record.update(bounds=self._bounds(widget), requested_size={"width": widget.winfo_reqwidth(),
            "height": widget.winfo_reqheight()}, manager=widget.winfo_manager(), viewable=bool(widget.winfo_viewable()))
        ancestors = []
        current = widget
        while current is not None:
            ancestors.append({"path": str(current), "mapped": bool(current.winfo_ismapped()),
                              "viewable": bool(current.winfo_viewable()), "bounds": self._bounds(current)})
            current = getattr(current, "master", None)
        record["ancestors"] = ancestors
        return record

    def _view_diagnostic(self, requested_tab=None, label=None, canvas=None, tree=None, phase=None):
        tabs = getattr(self.app, "tabs", None)
        active = tabs.select() if tabs is not None else None
        record = {"phase": phase, "root_state": self.root.state(), "root": self._widget_diagnostic(self.root),
                  "requested_tab": str(requested_tab) if requested_tab is not None else None, "actual_tab": active,
                  "actual_tab_index": tabs.index("current") if active else None,
                  "requested_tab_state": tabs.tab(requested_tab, "state") if requested_tab is not None else None,
                  "target_tab": self._widget_diagnostic(requested_tab), "label": self._widget_diagnostic(label),
                  "canvas": self._widget_diagnostic(canvas), "tree": self._widget_diagnostic(tree)}
        if tree is not None:
            selection = tree.selection()
            record["tree_selection"] = list(selection)
            record["selected_row_bounds"] = [list(tree.bbox(iid)) for iid in selection]
        return record

    def _phase_diagnostic(self, phase, requested_tab, label=None, canvas=None, tree=None):
        self._view_context = {"phase": phase, "requested_tab": requested_tab, "label": label,
                              "canvas": canvas, "tree": tree}
        self._event("phase_view_diagnostic", diagnostic=self._view_diagnostic(**self._view_context))

    def _read_wait(self, ready, then, phase):
        gate = ReadGate(self._active_time(), saw_busy=bool(self.app.busy))
        require(gate.saw_busy, phase + " 没有启动实际工作线程。")
        self._event("native_stage_started", phase=phase, busy=True)
        def poll():
            error = self.app.status_var.get() if self.app.evidence_var.get().startswith("本次操作未完成") else None
            if gate.observe(now=self._active_time(), busy=self.app.busy, ready=ready(), error=error):
                self._event("native_stage_completed", phase=phase, busy=False)
                then()
            else:
                self._later(100, poll)
        self._later(100, poll)

    def _next_case(self):
        require(not self.app.busy, "前一原生阶段仍在运行，不能切换样件。")
        if self._case_index == len(CASES):
            self._finish()
            return
        self.current = CASES[self._case_index]
        self._notch_baseline = self.current[0] == "stl-right-v-notch"
        load_id = "stl-normal-binary" if self._notch_baseline else self.current[0]
        self._sample = next((item for item in self.app.sample_cases if item["id"] == load_id), None)
        require(self._sample is not None, "原创验收样例不在当前样件清单中。")
        self._event("case_started", sample_id=self.current[0], expected_status=self.current[2])
        self.app.load_sample(load_id)
        self._read_wait(lambda: self.app.panel is not None and len(self.app.pcbs) == 1 and self.app.pcb is None
                        and self.app.result is None, self._first_geometry, "load_sample_and_native_pcb_list")

    def _first_geometry(self):
        require(self.app.panel_source_mode == "stl", "样件未真实读取为 STL。")
        require(Path(self.app.panel_path).resolve() == (self.app.project_root / self._sample["stl"]).resolve()
                and self.app.panel.get("source_sha256") == sha256(self.app.panel_path),
                "实际 STL 路径/指纹与本例不一致，不能沿用上例截面。")
        require(Path(self.app.project_path).resolve() == (self.app.project_root / self._sample["project"]).resolve(),
                "当前原生工程不是本例工程。")
        self.app.run_check()
        self._read_wait(lambda: self.app.pcb is not None and bool(self.app.pair_vars) and self.app.result is None
                        and self.app.summary_var.get() == "孔位已读取，请确认配对", self._confirm_pairs, "native_geometry_proposal")

    def _confirm_pairs(self):
        verify_native(self.app.pcb)
        self.first_pcb = self.app.pcb
        # Read the actual visible selection variables. No coordinates or pairing
        # suggestions are changed by this driver, and no geometric fit is called.
        selected = [ident for ident, var in self.app.hole_selected_vars.items() if var.get()]
        actual_config = {"origin_x": float(self.app.origin_x.get()), "origin_y": float(self.app.origin_y.get()),
                         "rotation_deg": float(self.app.rotation.get()), "tolerance_mm": float(self.app.tolerance.get()),
                         "edge_tolerance_mm": float(self.app.edge_tolerance.get()), "selected_hole_ids": selected,
                         "pairs": {ident: self.app.pair_choices.get(self.app.pair_vars[ident].get()) for ident in selected},
                         "mechanical_input": {"mode": "stl", **self.app.stl_options}}
        verify_configuration(self.app.pcb, self.app.panel, actual_config)
        self._event("explicit_sample_pairs_confirmed", native_components=13, candidates=24,
                    explicit_pairs=dict(PAIRING), configuration=actual_config, automatic_fit=False)
        self.app.run_check()
        self._read_wait(lambda: self.app.result is not None and self.app.dirty is False
                        and self.app.pcb is not self.first_pcb, self._result_ready, "native_geometry_recheck_and_judgement")

    def _result_ready(self):
        app = self.app
        if self._notch_baseline:
            self._notch_baseline_ready()
            return
        assertions = verify_expected(self.current[0], self.current[2], app.pcb, app.panel, app.config, app.result)
        if hasattr(app, "viewport"):
            assertions["view_controls_do_not_change_engineering"] = self._verify_view_controls()
        if self.current[0] == "stl-right-v-notch":
            require(app.input_mode == "custom" and app.loaded_sample_id is None,
                    "手动模型必须保持自定义输入，不能冒用正常预设身份。")
            assertions.update(manual_left_stl_workflow=True, stale_results_invalidated=True,
                              custom_input_not_preset=True, real_stl_worker=True,
                              notch=verify_notch_result(app.result, app.panel))
        actual_rows = [list(app.table.item(iid, "values")) for iid in app.table.get_children()]
        require(len(actual_rows) == 4 and len(app.height_table.get_children()) == 13
                and len(app.port_table.get_children()) == 1, "实际 Treeview 行数不符。")
        for values, row in zip(actual_rows, app.result["rows"]):
            require(values[0] == row["name"] and values[-1] == STATUS_TEXT[row["status"]], "实际孔位表未显示当前结果。")
        require(app.summary_var.get() and app.status_var.get() and "原生重读" in app.evidence_var.get(), "当前状态文字缺失。")
        target = self.output / self.current[1]
        require(not target.exists(), "报告目标目录已有旧文件。")
        paths = app.export_current_report(target)
        require(isinstance(paths, dict) and set(paths) >= {"json", "html"}, "当前实际 GUI 报告未导出。")
        exported = json.loads(Path(paths["json"]).read_text("utf-8-sig"))
        require(exported["result"] == app.result and Path(paths["html"]).is_file(), "导出并非当前 App.result 或 HTML 缺失。")
        record = {"case": self.current[1], "sample_id": self.current[0], "passed": True, "live_read": True,
                  "native_stages": 4 if self.current[0] == "stl-right-v-notch" else 3, "result": app.result, "assertions": assertions,
                  "actual_hole_tree_rows": actual_rows, "source_inputs": exported["sources"],
                  "reports": {key: {"path": Path(value).relative_to(self.output).as_posix(), "sha256": sha256(value)}
                              for key, value in paths.items() if key in {"json", "html"}}}
        self.completed.append(record)
        self._event("case_result_verified_and_exported", assertions=assertions, reports=record["reports"], live_read=True)
        self._views = list(self.current[3])
        self._next_view()

    def _verify_view_controls(self):
        """Operate this App's real widgets; no OS pointer or result substitution."""
        app = self.app
        app.tabs.select(app.hole_tab)
        self.root.update_idletasks()
        before_config, before_result = copy.deepcopy(app.config), copy.deepcopy(app.result)
        require(app.detail_label.winfo_height() >= app._px(90) and app.detail_label.winfo_width() >= app._px(180),
                "实际定位详情区域过小，不能以仅一行高度作为布局通过。")
        index = next(i for i, row in enumerate(app.result["rows"]) if row["name"] == "H3")
        app._select_index(index)
        self.root.update_idletasks()
        width, height = app.canvas.winfo_width(), app.canvas.winfo_height()
        previous = app.viewport.scale
        app.canvas.event_generate("<MouseWheel>", delta=120, x=width//2, y=height//2)
        require(app.viewport.scale > previous and not app.viewport.auto_fit, "实际滚轮没有放大视图。")
        app.canvas.event_generate("<ButtonPress-2>", x=width//2, y=height//2)
        app.canvas.event_generate("<B2-Motion>", x=width//2+20, y=height//2+10)
        app.canvas.event_generate("<ButtonRelease-2>", x=width//2+20, y=height//2+10)
        view = vars(app.viewport).copy()
        app._select_index(index)
        require(vars(app.viewport) == view, "切换选择重置了视图。")
        app.locate_view_button.invoke()
        row = app.result["rows"][index]
        require((app.viewport.center_x, app.viewport.center_y) == (row["pcb_x"], row["pcb_y"]), "定位选中没有居中实际孔坐标。")
        app.fit_view_button.invoke()
        require(app.viewport.auto_fit and app.config == before_config and app.result == before_result and not app.dirty,
                "视图操作改变了工程参数、计算结果或有效状态。")
        verify_scope_text(app.scope_var.get(), app.result)
        self._event("view_controls_verified", canvas_bounds=self._bounds(app.canvas),
                    actual_widget_events=True, engineering_config_unchanged=True, entire_result_unchanged=True)
        return True

    def _next_view(self):
        if not self._views:
            self._event("case_display_completed")
            self._case_index += 1
            self._next_case()
            return
        kind, ref, hold = self._views.pop(0)
        app = self.app
        if kind in {"notch_overview", "violation_list", "violation_point"}:
            self._notch_view(kind, hold)
            return
        if kind == "model":
            app.tabs.select(app.model_tab)
            tree, label, canvas = None, app.evidence_label, app.model_canvas
            target_tab = app.model_tab
        elif kind == "hole":
            app.tabs.select(app.hole_tab)
            tree, label, canvas = app.table, app.detail_label, app.canvas
            target_tab = app.hole_tab
            index = next(i for i, row in enumerate(app.result["rows"]) if row["name"] == ref)
        else:
            app.tabs.select(app.assembly_tab)
            tree = app.height_table if kind == "height" else app.port_table
            source_rows = app.result["assembly"]["height_rows" if kind == "height" else "port_rows"]
            index = next(i for i, row in enumerate(source_rows) if row["ref"] == ref)
            label, canvas = app.assembly_detail_label, app.assembly_canvas
            target_tab = app.assembly_tab
        self._view_context = {"phase": kind, "requested_tab": target_tab, "label": label,
                              "canvas": canvas, "tree": tree}
        if tree is not None:
            iid = str(index)
            tree.selection_set(iid)
            tree.focus(iid)
            tree.see(iid)
            tree.event_generate("<<TreeviewSelect>>", when="tail")
        def ready():
            self.root.update_idletasks()
            self._phase_diagnostic(kind, target_tab, label, canvas, tree)
            require(label.winfo_ismapped() and label.winfo_width() > 100 and label.winfo_height() > 10,
                    "详情/状态标签未映射或布局异常。")
            bounds, frame = self._bounds(label), self._bounds(self.root)
            require(bounds["x"] >= frame["x"] and bounds["y"] >= frame["y"]
                    and bounds["x"] + bounds["width"] <= frame["x"] + frame["width"] + 2
                    and bounds["y"] + bounds["height"] <= frame["y"] + frame["height"] + 2,
                    "详情/状态标签布局超出当前窗口。")
            require(canvas.winfo_ismapped() and canvas.winfo_width() > 100 and canvas.winfo_height() > 50
                    and len(canvas.find_all()) > 0, "当前实际画布未绘制。")
            detail = app.evidence_var.get() if kind == "model" else app.detail_var.get() if kind == "hole" else app.assembly_detail.get()
            if tree is not None:
                require(tree.selection() == (str(index),) and bool(tree.bbox(str(index))), "目标 Treeview 行未选中或未滚动可见。")
                require(ref in detail, "实际详情未切换到所选对象。")
                if kind == "hole":
                    require(app.selected_hole == index and "0.30" in detail and "区间" in detail, "孔位详情缺少容差/距离区间。")
                elif kind == "height" and ref == "U1":
                    require("最大安装高度" in detail, "缺高详情未显示应补信息。")
            require(bool(detail.strip()), "当前详情为空。")
            self._event("phase_ready", phase=kind, selected_ref=ref, hold_seconds=hold,
                        detail=detail, summary=app.summary_var.get(), status=app.status_var.get(),
                        evidence=app.evidence_var.get(), bounds={"label": self._bounds(label), "canvas": self._bounds(canvas),
                        **({"tree": self._bounds(tree), "selected_row_bbox": list(tree.bbox(str(index)))} if tree is not None else {})})
            self._later(round(hold * 1000), self._next_view)
        self._later(160, ready)

    def _notch_baseline_ready(self):
        app = self.app
        verify_expected("stl-normal-binary", "pass", app.pcb, app.panel, app.config, app.result)
        require(app.input_mode == "preset" and app.loaded_sample_id == "stl-normal-binary",
                "正常基线必须明确显示为已载入正常预设。")
        require(not app.outline_violation_table.get_children() and app.selected_outline_violation is None
                and "0 项" in app.outline_detail_var.get(), "正常结果的越界空态不清楚。")
        self._notch_baseline = False
        self._notch_dirty_guard_done = False
        app.tabs.select(app.hole_tab)
        self.root.update_idletasks()
        self._phase_diagnostic("baseline_normal", app.hole_tab, app.detail_label, app.canvas, app.table)
        self._event("phase_ready", phase="baseline_normal", hold_seconds=14,
                    input_mode=app.input_mode, loaded_sample_id=app.loaded_sample_id,
                    detail=app.outline_detail_var.get(), summary=app.summary_var.get(),
                    normal_four_holes_and_outline_pass=True)
        self._later(14000, self._notch_entry_button)

    def _notch_entry_button(self):
        app = self.app
        self._phase_diagnostic("stl_entry_button", app.hole_tab, app.stl_input_button, app.canvas)
        require(app.stl_input_button.winfo_ismapped() and not app.stl_input_button.instate(["disabled"]),
                "左侧模型入口未映射或不可用。")
        self._event("phase_ready", phase="stl_entry_button", hold_seconds=8,
                    bounds=self._bounds(app.stl_input_button), detail="从左侧独立模型入口导入真实 STL。")
        self._later(8000, self._notch_open_dialog)

    def _notch_open_dialog(self):
        from .window_icons import _user32
        app = self.app
        app.stl_input_button.invoke()
        dialog = app.stl_dialog
        require(dialog is not None and dialog.winfo_exists(), "左侧入口未打开真实模型参数窗口。")
        self._notch_path = app.project_root / "samples/stl-original/right-v-notch-binary.stl"
        parameters = {"path": str(self._notch_path), "units": "mm", "axis": "z",
                      "level_mm": "-1.5", "max_chord_error_mm": ".02"}
        for key, value in parameters.items():
            app.stl_dialog_vars[key].set(value)
        self.root.update_idletasks()
        self._phase_diagnostic("stl_dialog", app.hole_tab, dialog, app.canvas)
        require(dialog.winfo_ismapped() and self._bounds(dialog)["width"] > 200,
                "真实模型参数窗口尚未映射。")
        api = _user32()
        wrapper = int(api.GetAncestor(dialog.winfo_id(), 2) or dialog.winfo_id())
        self._event("phase_ready", phase="stl_dialog", hold_seconds=22,
                    wrapper_hwnd=wrapper, client_hwnd=dialog.winfo_id(), pid=os.getpid(),
                    dialog_bounds=self._bounds(dialog), title=dialog.title(),
                    dialog={"wrapper_hwnd": wrapper, "client_hwnd": dialog.winfo_id(), "pid": os.getpid(),
                            "bounds": self._bounds(dialog), "title": dialog.title(),
                            "parameters": {**parameters, "path": self._notch_path.name}},
                    parameters={**parameters, "path": self._notch_path.name},
                    detail="真实参数窗：原创凹口STL / mm / Z=-1.5 / 门限0.02。")
        self._later(22000, self._notch_apply_dialog)

    def _notch_apply_dialog(self):
        app = self.app
        self._notch_previous_pcb = app.pcb
        app.stl_apply_button.invoke()
        require(app.busy and app.result is None and app.config is None and app.dirty,
                "新模型导入启动时未立即使旧结果失效。")
        require(app.input_mode == "custom" and app.loaded_sample_id is None
                and app.export_button.instate(["disabled"]), "新模型仍冒用预设身份或允许旧结果导出。")
        require(not app.outline_violation_table.get_children() and app.selected_outline_violation is None,
                "新模型启动时遗留旧越界列表或选中。")
        self._event("manual_import_invalidated_previous_result", stale_export_disabled=True,
                    result_cleared=True, input_mode=app.input_mode, loaded_sample_id=app.loaded_sample_id)
        self._read_wait(lambda: app.panel_path == self._notch_path and app.panel is not None
                        and app.panel.get("source_sha256") == sha256(self._notch_path)
                        and app.result is None, self._notch_custom_loaded, "real_manual_stl_read_and_slice")

    def _notch_custom_loaded(self):
        app = self.app
        require(app.input_mode == "custom" and app.loaded_sample_id is None, "自定义模型被错误标为正常预设。")
        require(app.stl_options == {"units": "mm", "axis": "z", "level_mm": -1.5, "max_chord_error_mm": .02},
                "模型的明确单位或截面参数未应用。")
        require(len(app.panel["holes"]) == 4 and app.assembly_path is not None,
                "真实凹口截面四孔或明确装配输入丢失。")
        require(not app.sample_pair_hints and app.export_button.instate(["disabled"]),
                "手动输入遗留预设暗示或旧导出。")
        app.tabs.select(app.model_tab)
        self.root.update_idletasks()
        self._phase_diagnostic("custom_input", app.model_tab, app.evidence_label, app.model_canvas)
        self._event("phase_ready", phase="custom_input", hold_seconds=16,
                    input_mode=app.input_mode, loaded_sample_id=app.loaded_sample_id,
                    detail=app.model_summary.get(), stl_sha256=sha256(self._notch_path),
                    explicit_stl_parameters=app.stl_options, old_result_unavailable=True,
                    bounds={"model": self._bounds(app.model_canvas)})
        self._later(16000, self._notch_confirm_manual_pairs)

    def _notch_confirm_manual_pairs(self):
        app = self.app
        verify_native(app.pcb)
        targets = {hole["layer"]: hole["id"] for hole in app.panel["holes"]}
        mounts = {hole["name"]: hole for hole in app.pcb["holes"]
                  if hole.get("origin") == "standalone" and hole.get("metallized") is False}
        require(set(mounts) == set(PAIRING), "自定义输入的原生安装孔身份改变。")
        for ident, var in app.hole_selected_vars.items():
            var.set(ident in {hole["id"] for hole in mounts.values()})
        for name, layer in PAIRING.items():
            ident = mounts[name]["id"]
            label = next(key for key, value in app.pair_choices.items() if value == targets[layer])
            app.pair_vars[ident].set(label)
        self.first_pcb = app.pcb
        self._event("manual_identity_pairs_explicitly_selected", explicit_pairs=dict(PAIRING), automatic_fit=False)
        app.run_check()
        self._read_wait(lambda: app.result is not None and not app.dirty and app.pcb is not self.first_pcb,
                        self._result_ready, "manual_model_fresh_native_recheck")

    def _notch_view(self, phase, hold):
        app = self.app
        app.tabs.select(app.hole_tab)
        require(len(app.outline_violation_table.get_children()) == 1, "凹口越界列表必须保留实际一项。")
        if phase == "violation_list":
            tree = app.outline_violation_table
            tree.selection_set("0"); tree.focus("0"); tree.see("0")
            tree.event_generate("<<TreeviewSelect>>", when="tail")
        elif phase == "violation_point":
            # First select H3 through its actual table event, proving the marker
            # event changes selection instead of merely reasserting old B1 state.
            index = next(i for i, row in enumerate(app.result["rows"]) if row["name"] == "H3")
            app.table.selection_set(str(index)); app.table.focus(str(index))
            app.table.event_generate("<<TreeviewSelect>>", when="tail")
            self._later(120, lambda: self._notch_marker_event(hold))
            return
        self._later(160, lambda: self._notch_phase_ready(phase, hold))

    def _notch_marker_event(self, hold):
        app = self.app
        require(app.selected_outline_violation is None and app.selected_hole is not None,
                "选孔事件未先清除越界选中，不能验证红点交互变化。")
        tag = "outline-violation-0"
        ids = app.canvas.find_withtag(tag)
        require(ids and app.canvas.tag_bind(tag, "<Button-1>"), "真实红点未绑定越界选择事件。")
        marker = next(ident for ident in ids if app.canvas.type(ident) == "oval")
        x0, y0, x1, y1 = app.canvas.coords(marker)
        x, y = round((x0+x1)/2), round((y0+y1)/2)
        app.canvas.event_generate("<Motion>", x=x, y=y, when="now")
        self.root.update_idletasks()
        app.canvas.event_generate("<Button-1>", x=x, y=y, when="tail")
        self._later(160, lambda: self._notch_phase_ready("violation_point", hold))

    def _notch_phase_ready(self, phase, hold):
        app = self.app
        self.root.update_idletasks()
        self._phase_diagnostic(phase, app.hole_tab, app.detail_label, app.canvas, app.outline_violation_table)
        details = app.outline_detail_var.get()
        if phase != "notch_overview":
            require(app.selected_outline_violation == 0 and app.selected_hole is None
                    and app.outline_violation_table.selection() == ("0",) and not app.table.selection(),
                    "越界列表、红点与孔位选中不同步。")
            require(app.detail_var.get() == details and all(word in details for word in
                    ("B1", "outside_edge", "segment_index=2", "100.0000", "50.0000", "越界深度未计算")),
                    "越界详情缺少同源边段、坐标或未计算深度说明。")
            self.completed[-1]["assertions"][phase + "_selection_synchronized"] = True
        require(app.canvas.winfo_ismapped() and app.outline_violation_table.winfo_ismapped(),
                "凹口叠图或实际越界列表未映射。")
        require(app.canvas.find_withtag("outline-violation-0"), "越界反例点未绘制。")
        self._event("phase_ready", phase=phase, hold_seconds=hold, detail=details,
                    summary=app.summary_var.get(), evidence=app.evidence_var.get(),
                    selected_outline_violation=app.selected_outline_violation,
                    actual_violation_rows=[list(app.outline_violation_table.item(i, "values"))
                                           for i in app.outline_violation_table.get_children()],
                    bounds={"canvas": self._bounds(app.canvas), "tree": self._bounds(app.outline_violation_table),
                            "detail": self._bounds(app.detail_label)})
        self._later(round(hold*1000), self._next_view)

    def _finish(self):
        if self.current[0] == "stl-right-v-notch" and not self._notch_dirty_guard_done:
            self._notch_dirty_guard_done = True
            app = self.app
            app.origin_x.set("20.1")
            require(app.dirty and app.export_button.instate(["disabled"])
                    and app.selected_outline_violation is None and not app.outline_violation_table.get_children()
                    and not app.canvas.find_withtag("outline-violation-0")
                    and "旧定位" in app.detail_var.get(), "参数变更未使旧越界定位/导出失效。")
            self._event("dirty_outline_invalidated", export_disabled=True, old_violation_list_cleared=True,
                        old_marker_removed=True, old_selection_cleared=True)
            app.origin_x.set("20")
            old_pcb = app.pcb
            app.run_check()
            def restored():
                verify_expected("stl-right-v-notch", "fail", app.pcb, app.panel, app.config, app.result)
                require(app.input_mode=="custom" and app.loaded_sample_id is None,
                        "凹口手动输入重检后不应切换为预设。")
                verify_outline_focus(app)
                require(all(token in app.detail_var.get() for token in ("segment_index=2","100.0000, 50.0000",
                         "越界深度未计算")),"重检后的首个越界定位与凹口几何不符。")
                self.completed[-1]["assertions"]["fresh_auto_location"]=True
                app.detail_expand.invoke()
                self.root.update_idletasks()
                require(app.detail_overlay.winfo_ismapped() and app.detail_full.winfo_ismapped()
                        and app.detail_full.get("1.0","end-1c")==app.detail_var.get(),
                        "展开后的详情没有完整显示当前重检结果。")
                app.detail_return.invoke()
                self.root.update_idletasks()
                require(not app.detail_overlay.winfo_ismapped(),"退出详情后未返回叠图。")
                verify_outline_focus(app)
                self.completed[-1]["assertions"]["expanded_evidence_and_return"]=True
                paths = app.export_current_report(self.output / "08-notch")
                record = self.completed[-1]
                record["result"] = app.result
                record["native_stages"] = 5
                record["assertions"]["dirty_outline_and_export_guard"] = True
                record["reports"] = {key: {"path": Path(value).relative_to(self.output).as_posix(), "sha256": sha256(value)}
                                     for key, value in paths.items() if key in {"json", "html"}}
                self._event("final_actual_notch_report_exported", reports=record["reports"])
                self._finish()
            self._read_wait(lambda: app.result is not None and not app.dirty and app.pcb is not old_pcb,
                            restored, "dirty_parameter_restore_fresh_native_recheck")
            return
        after = fingerprint_tree(self.app.project_root / "samples")
        require(after == self.before_inputs, "GUI 验收期间原始样件输入发生改变。")
        require(len(self.completed) == 8 and all(row["passed"] and row["live_read"] for row in self.completed), "八例尚未全部实测。")
        self.summary.update(source_inputs_after=after, source_inputs_unchanged=True)
        self._phase_diagnostic("export_end", self.app.hole_tab, self.app.detail_label, self.app.canvas,
                               self.app.outline_violation_table)
        self._event("phase_ready", phase="export_end", hold_seconds=16,
                    detail="八例实际 App 报告已导出；凹口边段与坐标可复算，等待录屏检查。", reports_exported=8,
                    reports=self.completed[-1]["reports"])
        self._later(16000, self._complete)

    def _complete(self):
        self.summary.update(status="completed", passed=True, live_read=True, completed_case_count=len(self.completed),
                            ended_utc=utc_now(), total_seconds=round(time.monotonic() - self.started, 4),
                            physical_visibility_acceptance="pending independent recording review")
        self._event("acceptance_completed", passed=True, live_read=True)
        self.finished = True
        # Deliberately leave the actual application visible for the recorder.

