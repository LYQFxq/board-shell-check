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
import json
import os
from pathlib import Path
import sys
import time
import traceback

from . import __version__
from .core import check_geometry


PAIRING = {"H1": "S1", "H2": "S2", "H3": "S4", "H4": "S3"}
STATUS_TEXT = {"pass": "通过", "fail": "超差", "incomplete": "无法判定"}
CASES = (
    ("stl-normal-binary", "01-normal", "pass", (("model", None, 26), ("hole", "H3", 6), ("height", "C4", 6), ("port", "J1", 6))),
    ("stl-h3-plus2", "02-h3", "fail", (("hole", "H3", 15),)),
    ("stl-coarse", "03-coarse", "incomplete", (("hole", "H3", 7),)),
    ("stl-boundary-plus0p3", "07-boundary", "incomplete", (("hole", "H3", 11),)),
    ("stl-low-lid", "04-low", "fail", (("height", "C4", 9),)),
    ("stl-bad-opening", "05-opening", "fail", (("port", "J1", 9),)),
    ("stl-missing-height", "06-missing", "incomplete", (("height", "U1", 13),)),
)


class AcceptanceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise AcceptanceError(message)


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


def verify_expected(case_id, expected, pcb, panel, config, result):
    """Independent fixed case expectations plus whole-result recalculation."""
    verify_native(pcb)
    verify_configuration(pcb, panel, config)
    require(result.get("status") == expected and result.get("passed") is (expected == "pass"),
            "实际结论与本例独立预期不符。")
    require(check_geometry(pcb, panel, config) == result, "实际 App.result 不能全对象复算。")
    rows = {row["name"]: row for row in result["rows"]}
    require(set(rows) == set(PAIRING), "实际结果缺少四个选检安装孔。")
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
            callback()
        except Exception as exc:
            self._fail(exc)

    def _later(self, ms, callback):
        self.root.after(ms, lambda: self._safe(callback))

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
        self.root.title("钣金协同工作台 · 板壳校核 · 自动验收失败")
        # Keep the owned window and any in-flight EDA worker alive for diagnosis.
        # No background client or user engineering session is stopped here.

    def start(self):
        self.root.title("钣金协同工作台 · 板壳校核 · 自动验收·原生重读")
        self._event("acceptance_started")
        self._mapped_deadline = time.monotonic() + 15
        self._later(100, self._wait_mapped)

    def _wait_mapped(self):
        binding = getattr(self.root, "_board_shell_native_icons", None)
        record = getattr(binding, "record", {})
        if not self.root.winfo_ismapped() or not record.get("applied"):
            require(time.monotonic() < self._mapped_deadline, "窗口或原生图标在 15 秒内未映射。")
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
        self._case_index = 0
        self._next_case()

    def _bounds(self, widget):
        return {"x": widget.winfo_rootx(), "y": widget.winfo_rooty(), "width": widget.winfo_width(),
                "height": widget.winfo_height(), "mapped": bool(widget.winfo_ismapped())}

    def _read_wait(self, ready, then, phase):
        gate = ReadGate(time.monotonic(), saw_busy=bool(self.app.busy))
        require(gate.saw_busy, phase + " 没有启动实际工作线程。")
        self._event("native_stage_started", phase=phase, busy=True)
        def poll():
            error = self.app.status_var.get() if self.app.evidence_var.get().startswith("本次操作未完成") else None
            if gate.observe(now=time.monotonic(), busy=self.app.busy, ready=ready(), error=error):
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
        self._sample = next((item for item in self.app.sample_cases if item["id"] == self.current[0]), None)
        require(self._sample is not None, "原创验收样例不在当前样件清单中。")
        self._event("case_started", sample_id=self.current[0], expected_status=self.current[2])
        self.app.load_sample(self.current[0])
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
        assertions = verify_expected(self.current[0], self.current[2], app.pcb, app.panel, app.config, app.result)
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
                  "native_stages": 3, "result": app.result, "assertions": assertions,
                  "actual_hole_tree_rows": actual_rows, "source_inputs": exported["sources"],
                  "reports": {key: {"path": Path(value).relative_to(self.output).as_posix(), "sha256": sha256(value)}
                              for key, value in paths.items() if key in {"json", "html"}}}
        self.completed.append(record)
        self._event("case_result_verified_and_exported", assertions=assertions, reports=record["reports"], live_read=True)
        self._views = list(self.current[3])
        self._next_view()

    def _next_view(self):
        if not self._views:
            self._event("case_display_completed")
            self._case_index += 1
            self._next_case()
            return
        kind, ref, hold = self._views.pop(0)
        app = self.app
        if kind == "model":
            app.tabs.select(app.model_tab)
            tree, label, canvas = None, app.evidence_label, app.model_canvas
        elif kind == "hole":
            app.tabs.select(app.hole_tab)
            tree, label, canvas = app.table, app.detail_label, app.canvas
            index = next(i for i, row in enumerate(app.result["rows"]) if row["name"] == ref)
        else:
            app.tabs.select(app.assembly_tab)
            tree = app.height_table if kind == "height" else app.port_table
            source_rows = app.result["assembly"]["height_rows" if kind == "height" else "port_rows"]
            index = next(i for i, row in enumerate(source_rows) if row["ref"] == ref)
            label, canvas = app.assembly_detail_label, app.assembly_canvas
        if tree is not None:
            iid = str(index)
            tree.selection_set(iid)
            tree.focus(iid)
            tree.see(iid)
            tree.event_generate("<<TreeviewSelect>>", when="tail")
        def ready():
            self.root.update_idletasks()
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

    def _finish(self):
        after = fingerprint_tree(self.app.project_root / "samples")
        require(after == self.before_inputs, "GUI 验收期间原始样件输入发生改变。")
        require(len(self.completed) == 7 and all(row["passed"] and row["live_read"] for row in self.completed), "七例尚未全部实测。")
        self.summary.update(source_inputs_after=after, source_inputs_unchanged=True)
        self._event("phase_ready", phase="export_end", hold_seconds=15.4,
                    detail="七例实际 App 报告已导出；等待录屏检查。", reports_exported=7)
        self._later(15400, self._complete)

    def _complete(self):
        self.summary.update(status="completed", passed=True, live_read=True, completed_case_count=len(self.completed),
                            ended_utc=utc_now(), total_seconds=round(time.monotonic() - self.started, 4),
                            physical_visibility_acceptance="pending independent recording review")
        self._event("acceptance_completed", passed=True, live_read=True)
        self.finished = True
        # Deliberately leave the actual application visible for the recorder.

