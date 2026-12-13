"""Bind completed tests and native checks to a local 0.4.0 build. No UI."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re

from write_build_info_v040 import ROOT, VERSION, sha, source_fingerprints
from validate_flow_v040 import preset_ids, validate_flow


def need(condition, cause):
    if not condition:
        raise ValueError(cause)


def load(name):
    return json.loads((ROOT/"evidence"/("v"+VERSION+"-"+name)).read_text("utf-8-sig"))


def write(name, record):
    with (ROOT/"evidence"/("v"+VERSION+"-"+name)).open("x",encoding="utf-8",newline="\n") as f:
        json.dump(record, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def test_counts(py, node):
    python_text = py.read_text("utf-8-sig").strip()
    node_text = node.read_text("utf-8-sig").strip()
    ok = re.findall(r"^test_[^\n]+ \.\.\. ok$", python_text, re.M)
    need(python_text.endswith("\nOK") and f"\nRan {len(ok)} tests in " in python_text and len(ok)>=386,
         "Python suite incomplete, failed, duplicated log or skipped a test")
    tap = re.findall(r"^ok \d+ - [^\n]+$", node_text, re.M)
    need(len(tap)>=34 and all(f"\n# {key} {n}\n" in node_text for key,n in {
        "tests":len(tap), "pass":len(tap), "fail":0, "skipped":0, "cancelled":0, "todo":0}.items()),
        "Node suite incomplete or report not in TAP format")
    return len(ok),len(tap)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python-log",required=True,type=Path)
    parser.add_argument("--node-log",required=True,type=Path)
    args=parser.parse_args()
    py,node=test_counts(args.python_log,args.node_log)
    build=load("build-info.json")
    native=load("native-regression/regression-summary.json")
    proof=load("native-report-verification.json")
    icon=load("exe-icon-resources.json")
    widgets=load("offline-controls.json")
    flow=load("native-controls.json")
    validate_flow(flow, build["application_source_files"], sha(ROOT/"scripts/check_native_flow_v040.py"),
                  preset_ids(json.loads((ROOT/"samples/cases.json").read_text("utf-8-sig"))))
    need(widgets["passed"] is True and widgets["live_gui_acceptance"] is False
         and widgets["all_cases_in_one_withdrawn_app"] and widgets["tk_callback_errors"]==0
         and len(widgets["cases"])==19, "Missing offline control tests")
    need(all(build[k]==v for k,v in source_fingerprints().items()),"Application changed since build")
    need(icon["passed"] and icon["executable_sha256"]==build["executables"]["板壳校核.exe"],"Icon evidence mismatch")
    need(native["passed"] and native["status"]=="completed" and native["mode"]=="source"
         and native["input_files_unchanged"] and len(native["cases"])==19
         and all(sha(ROOT/k)==v for k,v in native["engine_files"].items()),"Native checks incomplete or stale")
    need(proof["passed"] and len(proof["reports"])==19 and proof["reports_unchanged"], "Report checks incomplete")
    now=datetime.now().astimezone().isoformat(timespec="seconds")
    base={"version":VERSION, "recorded_local":now, "implementation_commit":build["implementation_commit"]}
    tests={p.relative_to(ROOT).as_posix():sha(p) for p in sorted((ROOT/"tests").rglob("*"))
           if p.is_file() and "__pycache__" not in p.parts}
    write("单元验证.json",{**base,"schema":"board-shell-unit-validation/2","passed":True,
        "python_tests":py,"node_tests":node,"skipped":0,"failed":0,
        "application_source_files":build["application_source_files"],"entry_sha256":build["entry_sha256"],
        "tests":tests, "logs_sha256":{"python":sha(args.python_log),"node":sha(args.node_log)},
        "scope":"Full unittest discovery including withdrawn Tk behaviour, and both Node native-adapter test files. No live-window acceptance."})
    cases=native["cases"]
    write("验收摘要.json",{**base,"schema":"board-shell-local-status/2","status":"ui-deferred-by-user",
        "passed":False,"user_decision":"稍后再做界面验收","local_only":True,"uploaded_or_published":False,
        "executables":build["executables"], "python_tests_passed":py, "node_tests_passed":node,
        "source_native_cases_matching_expectations":len(cases),
        "case_results":{s:sum(row["status"]==s for row in cases) for s in ("pass","fail","incomplete")},
        "native_report_verification_passed":True,"source_inputs_unchanged":True,
        "withdrawn_widget_fixture_cases":len(widgets["cases"]),
        "withdrawn_widget_navigation_targets":widgets["total_focus_targets"],
        "withdrawn_native_controls":{"presets":len(flow["cases"]), "counts":flow["counts"],
            "reads":flow["native_reads"], "variants":flow["variants"], "callback_errors":flow["callback_errors"],
            "sample_files_unchanged":flow["samples_unchanged"], "visible_window_acceptance":False},
        "icon_9_frames_bytes_and_rgba_equal":icon["all_pe_groups_preserve_original_nine_frames"],
        "final_frozen_gui":{"status":"deferred","passed":False,"completed_cases":0,"planned_core_cases":8,
            "additional_checks_pending":["柱与筋","尺寸试算","改前对比","高分屏与窄窗口"]},
        "new_review_or_promo_video_completed":False,
        "clean_extracted_cli_validation":"记录生成于打包前。成包解压、程序复测与复算另见压缩包旁的干净解压与冻结复验记录。",
        "limits":["仅核对显式二维和柱状静态包络。板框不扣孔槽，未推断任意三维碰撞。",
                  "未核验走线、电气、实物、制造放行、异机兼容和最新可见窗口。",
                  "模型只用于开发和复审。本应用执行确定性几何计算，无模型接入及厂商实测。"]})
    print(json.dumps({"version":VERSION,"python":py,"node":node,"native":len(cases),"gui":"deferred"}))


if __name__ == "__main__":
    main()
