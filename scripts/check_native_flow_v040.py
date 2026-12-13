"""Withdrawn Tk to real, headless EDA. No desktop control, no GUI acceptance.

Use a new output folder. Only the sample tree is copied. Temporary EDA
sessions, variants and reports stay in private-runtime there. Only the
summary is suitable for project evidence after a successful full run.
"""
import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
import time
import tkinter as tk
from tkinter import ttk
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell import __version__
from board_shell.eda import read_project
from board_shell.review import load_reference
from board_shell.ui import App
from board_shell.ui_acceptance import verify_scope_text
from board_shell.ui_variant import VariantForm
from write_build_info_v040 import source_fingerprints

PASS = ("baseline", "control-normal", "control-rotated90", "stl-normal-binary",
        "stl-normal-ascii", "local-rib-clear")
PENDING = ("control-missing-height", "stl-coarse", "stl-h3-nonround-manual",
           "stl-boundary-plus0p3", "stl-missing-height", "local-rib-unknown")
FAIL = ("h3-offset", "overrun", "control-low-lid", "control-bad-opening",
        "control-overrun", "native-j1-rotation", "native-j1-offset", "stl-h3-plus2",
        "stl-narrow-right", "stl-low-lid", "stl-bad-opening", "stl-right-v-notch",
        "local-pillar", "local-rib", "local-rib-tight")
EXPECTED = {key: verdict for verdict, seq in
            (("pass", PASS), ("fail", FAIL), ("incomplete", PENDING)) for key in seq}
FIRST = ("baseline", "h3-offset", "stl-right-v-notch", "local-rib", "stl-h3-nonround-manual")


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def snapshot(folder):
    paths = sorted(folder.rglob("*"))
    require(not any(p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in paths),
            "Only ordinary sample trees are supported")
    return {p.relative_to(folder).as_posix(): sha256(p.read_bytes()).hexdigest()
            for p in paths if p.is_file()}


def settle(app):
    deadline = time.monotonic() + 420
    while True:
        app.root.update()
        require(not app.root.winfo_ismapped(), "Window visibility changed")
        require(not app.test_errors, str(app.test_errors))
        if not app.busy:
            return
        require(time.monotonic() < deadline, "Timeout waiting for native worker")
        require(app.dirty and not app.result and app.export_button.instate(["disabled"]),
                "Result or report is available while a new read is pending")
        time.sleep(.04)


def explain(app, key):
    return f"{key} / {app.summary_var.get()} / {app.status_var.get()}"


def check(app, key):
    require(app.check_button.instate(["!disabled"]), explain(app, key))
    app.check_button.invoke()
    require(app.busy, explain(app, key))
    settle(app)


def report(app, folder, key, expected):
    require(not app.dirty and app.result and app.result["status"] == expected,
            explain(app, key) + " expected " + expected)
    require(app._sources_current(app.pcb, app.config), explain(app, key))
    verify_scope_text(app.scope_var.get(), app.result)
    require(app.export_button.instate(["!disabled"]), "Report not available")
    paths = app.export_current_report(folder / "reports" / key)
    require(paths and Path(paths["html"]).is_file(), explain(app, key))
    archived = Path(paths["json"])
    doc = load_reference(archived)
    require(doc["result"] == app.result, "Full report recomputation mismatch")
    return archived


def compare(app, previous, change, target):
    require(app.review_tab.load(previous), "Previous report unavailable")
    row = app.review_tab.items["0"]
    require(row["change"] == change and target in row["label"], str(row))
    app.review_tab.table.selection_set("0")
    settle(app)
    app.review_tab.locate_button.invoke()
    settle(app)
    if target == "C4":
        require(app.obstacle_view.active[2]["ref"] == target, "Lost C4 focus")
    else:
        require(app.result["rows"][app.selected_hole]["name"] == target, "Lost H3 focus")
    app.review_tab.remove()
    return {"target":target, "change":change, "delta_mm":row["delta_mm"]}


def try_rib(app, folder, before):
    records = []
    for z, expected, gap, verdict in (("28.3", "fail", .5, "仍缺净距"), ("29", "pass", 1.2, "已消除")):
        key = "variant-" + z
        prior = deepcopy(app.result)
        old_path = app.assembly_path
        parent = ttk.Frame(app.root)
        closed = []
        form = VariantForm(app, parent, lambda: closed.append(True), "RIB1")
        form.values["z0"].set(z)
        form.preview_button.invoke()
        require(form.trial and form.trial["status"] == expected, form.preview_text.get())
        trial = deepcopy(form.trial)
        require(app.result == prior and app.assembly_path == old_path, "Trial overwrote current check")
        with patch("board_shell.ui_variant.filedialog.askdirectory",
                   return_value=str(folder / "variants")) as choose:
            form.save()
            choose.assert_called_once()
        require(closed and app.assembly_path != old_path and
                app.assembly_path.is_relative_to(folder / "variants"), form.note.get())
        parent.destroy()
        require(app.result is None and app.dirty and app.export_button.instate(["disabled"]),
                "Copied assembly did not retract previous result")
        check(app, key)
        current = report(app, folder, key, expected)
        for field in ("obstacle_check", "stack", "height_rows", "port_rows"):
            require(app.result["assembly"][field] == trial["assembly"][field], field)
        row = next(r for r in app.result["assembly"]["obstacle_check"]["rows"]
                   if r["ref"] == "C4" and r["obstacle_id"] == "RIB1")
        require(abs(row["clearance_mm"] - gap) < 1e-8, str(row))
        records.append({"case":key, "status":expected, "gap_mm":row["clearance_mm"],
                        "preview_matches_native_recheck":True, "report_recomputed":True,
                        "comparison":compare(app, before, verdict, "C4")})
        before = current
        print(now(), key, expected, round(row["clearance_mm"], 4), verdict, flush=True)
    return records

def run_case(app, folder, key, reports):
    print(now(), "start", key, flush=True)
    app.load_sample(key)
    settle(app)
    require(app.loaded_sample_id == key and app.pcbs and app._selected_pcb_id() and
            not app.pcb and not app.result, explain(app, key))
    check(app, key)
    require(app.dirty and not app.result and app.pcb and
            app.summary_var.get() == "孔位已读取，请确认配对", explain(app, key))
    if key == "stl-h3-nonround-manual":
        ident = next(h["id"] for h in app.pcb["holes"] if h.get("name") == "H3")
        require(app.hole_selected_vars[ident].get(), "Manual case needs the H3 selection first")
        app.pair_checks[ident].invoke()
    check(app, key)
    reports[key] = report(app, folder, key, EXPECTED[key])
    require(len(app.result["rows"]) == (3 if key == "stl-h3-nonround-manual" else 4),
            "Unexpected pair count " + key)
    if app.problems:
        require(app.problem_cursor == 0, "First focus missing")
    record = {"case":key, "status":app.result["status"], "pairs":len(app.result["rows"]),
              "problems":len(app.problems), "report_recomputed":True,
              "first_target":app.problems[0]["locate"][0] if app.problems else None}
    if key == "h3-offset":
        row = app.result["rows"][app.selected_hole]
        require(row["name"] == "H3" and abs(row["dx"] - 2) < .001, "H3 not located")
        record["x_mm"] = row["dx"]
        if "baseline" in reports:
            record["comparison"] = compare(app, reports["baseline"], "新增不通过", "H3")
    if key == "stl-right-v-notch":
        require(app.selected_outline_violation == 0 and app.canvas.find_withtag("outside-segment")
                and all(r["passed"] for r in app.result["rows"]), "V-notch highlight")
    if key == "stl-h3-nonround-manual":
        require(app.scope_buttons["model"].winfo_manager(), "Missing section indicator")
        app.scope_buttons["model"].invoke()
        settle(app)
        require(app.tabs.select() == str(app.model_tab) and app.model_mode.get() == "section",
                "Unresolved mechanical feature not linked")
    if key == "local-pillar":
        require(app.obstacle_view.active[2]["ref"] == "PCB", "Pillar first focus")
        app.next_issue_button.invoke()
        settle(app)
        require(app.obstacle_view.active[2]["ref"] == "C4", "Pillar F8 second focus")
    if key == "local-rib":
        row = app.obstacle_view.active[2]
        require(row["ref"] == "C4" and abs(row["z_overlap_mm"] - 1.8) < 1e-8, "Rib focus")
        record["overlap_mm"] = row["z_overlap_mm"]
    print(now(), key, record["status"], record["pairs"], record["first_target"], flush=True)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--only", nargs="+", choices=sorted(EXPECTED))
    args = parser.parse_args()
    folder = args.output.resolve()
    require(args.cli.is_file() and not folder.is_relative_to(ROOT / "samples"), "Check input paths")
    before = snapshot(ROOT / "samples")
    fingerprint = source_fingerprints()
    folder.mkdir(parents=True, exist_ok=False)
    scratch = folder / "private-runtime"
    home = scratch / "app"
    (scratch / "variants").mkdir(parents=True)
    shutil.copytree(ROOT / "samples", home / "samples")
    shutil.copytree(ROOT / "assets", home / "assets")
    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda *exc: errors.append("".join(traceback.format_exception(*exc)))
    result = {"schema":"board-shell-native-controls/1", "version":__version__, "start":now(),
              "mode":"withdrawn-native-controls", "visible_window_acceptance":False,
              "input":"isolated sample copies", "passed":False, "cases":[], "variants":[],
              "application_source_files":fingerprint["application_source_files"],
              "test_sha256":sha256(Path(__file__).read_bytes()).hexdigest()}
    reports = {}
    calls = []
    def audited(*pos, **kw):
        stage = "geometry" if kw.get("pcb_id") else "list"
        doc = read_project(*pos, **kw)
        require(Path(pos[1]).is_relative_to(home / "samples"), "Input not from isolated tree")
        if stage == "geometry":
            require(doc["pcb_id"] == kw["pcb_id"], "PCB ID changed during extraction")
        calls.append(stage)
        return doc
    try:
        app = App(root, home)
        app.test_errors = errors
        app.exe_var.set(str(args.cli.resolve()))
        ids = [r["id"] for r in app.sample_cases]
        require(set(ids) == set(EXPECTED) and len(ids) == 27, str(ids))
        order = args.only or [*FIRST, *(key for key in ids if key not in FIRST)]
        with patch("board_shell.ui.read_project", new=audited):
            for key in order:
                start = len(calls)
                entry = run_case(app, scratch, key, reports)
                require(calls[start:] == ["list", "geometry", "geometry"], "Incorrect read sequence")
                result["cases"].append(entry)
                if key == "local-rib":
                    result["variants"] = try_rib(app, scratch, reports[key])
                    require(calls[start+3:] == ["geometry", "geometry"], "Missing variant read")
        settle(app)
        require(source_fingerprints() == fingerprint, "Application changed during test")
        result["completed"] = True
    finally:
        root.destroy()
        result.update(end=now(), native_reads=dict(Counter(calls)), callback_errors=len(errors),
                      samples_unchanged=before == snapshot(ROOT / "samples") == snapshot(home / "samples"),
                      sample_files=len(before), counts=dict(Counter(x["status"] for x in result["cases"])))
        result["passed"] = bool(result.get("completed") and result["samples_unchanged"] and
                                not errors and not args.only and len(result["cases"]) == 27 and
                                len(result["variants"]) == 2 and len(calls) == 83)
        (folder / "summary.json").write_text(json.dumps(result, ensure_ascii=False,
                                            allow_nan=False, indent=2) + "\n", encoding="utf-8")
        print(result["counts"], result["native_reads"], "full pass", result["passed"], flush=True)
    require(result["samples_unchanged"] and (args.only or result["passed"]), "Incomplete evidence")


if __name__ == "__main__":
    main()
