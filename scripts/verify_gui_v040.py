"""Read-only GUI report recomputation and exact native-baseline comparison.

Reads saved report JSON/optional HTML bytes only. It never reads runtime logs,
invokes EDA, operates UI, imports replay data into the app or changes reports.
--case 01-normal verifies only that actual export; global passed stays false
until all eight GUI reports have been requested and independently verified.
"""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from board_shell.core import check_geometry

CASES={"01-normal":"01-normal-binary","02-h3":"03-h3-plus2","03-coarse":"05-coarse",
       "04-low":"08-low-lid","05-opening":"09-bad-opening","06-missing":"10-missing-height","07-boundary":"07-boundary-plus0p3","08-notch":"11-right-v-notch"}
SECTION_FIELDS={"mode","units","axis","level_mm","max_chord_error_mm"}
VERSION="0.4.0"


class VerificationError(ValueError):pass


def require(condition,message):
    if not condition:raise VerificationError(message)


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def sources(report):
    result={}
    for name,aliases in (("project",("project","eda_project")),("mechanical_stl",("mechanical_stl",)),("assembly",("assembly","assembly_json"))):
        matches=[report.get("sources",{})[key] for key in aliases if key in report.get("sources",{})]
        require(len(matches)==1 and isinstance(matches[0],dict),"来源记录缺失或重复："+name)
        result[name]=matches[0]
    return result


def normalized_config(report):
    config=dict(report["config"])
    mechanical=config.get("mechanical_input")
    require(isinstance(mechanical,dict) and SECTION_FIELDS<=set(mechanical),"缺少明确STL单位与截面参数")
    require(not (set(mechanical)-SECTION_FIELDS-{"source_sha256","scope"}),"存在未核对的机械输入配置字段")
    if "source_sha256" in mechanical:
        require(mechanical["source_sha256"]==report["panel"].get("source_sha256"),"界面截面配置的源摘要不一致")
    if "scope" in mechanical:
        require(mechanical["scope"]=="selected-hole-section-not-full-3d","界面机械范围声明与所选截面不符")
    config["mechanical_input"]={key:mechanical[key] for key in SECTION_FIELDS}
    # UI keeps this v0.1 boundary flag false; the full-coverage native contract
    # has no such key. Only complete source/API coverage makes it irrelevant.
    if report.get("pcb",{}).get("coverage",{}).get("status")=="complete":
        require("independent_holes_confirmed" not in config or config["independent_holes_confirmed"] is False,
                "完整覆盖报告只允许缺省或显式False的范围确认元数据")
        config.pop("independent_holes_confirmed",None)
    return config


def compare_reports(gui,native):
    require(str(gui.get("software","")).endswith(VERSION) and str(native.get("software","")).endswith(VERSION),"GUI与原生报告必须同为"+VERSION)
    require(gui.get("panel",{}).get("format")=="stl-section/1" and native.get("panel",{}).get("format")=="stl-section/1","报告不是本轮STL截面")
    require(check_geometry(gui["pcb"],gui["panel"],gui["config"])==gui["result"],"GUI导出JSON不能全对象复算")
    require(check_geometry(native["pcb"],native["panel"],native["config"])==native["result"],"对应原生基准JSON不能全对象复算")
    require(sources(gui)==sources(native),"GUI与对应原生报告的输入来源指纹不一致")
    require(gui["pcb"]==native["pcb"],"GUI与原生PCB几何/元件/覆盖/来源指纹不一致")
    require(gui["panel"]==native["panel"],"GUI与原生STL截面几何、网格参数或近似裕量不一致")
    require(normalized_config(gui)==normalized_config(native),"GUI选孔、配对、基准、容差或装配尺寸与原生基准不一致")
    for report in (gui,native):
        require(report["result"].get("config")==report["config"],"结果记录的配置与报告顶层配置不一致")
    left={key:value for key,value in gui["result"].items() if key!="config"}
    right={key:value for key,value in native["result"].items() if key!="config"}
    require(left==right,"GUI与原生对应结果数字、状态、板框或装配子项不完全相等")
    return {"whole_gui_result_recomputed_equal":True,"whole_native_result_recomputed_equal":True,
            "native_numeric_result_exactly_equal":True,"input_sources_equal":True,"geometry_and_coverage_equal":True,
            "configuration_equal_after_documented_ui_metadata_normalization":True,
            "status":gui["result"]["status"],"selected_holes":len(gui["result"]["rows"]),
            "height_rows":len(gui["result"].get("assembly",{}).get("height_rows",[])),
            "port_rows":len(gui["result"].get("assembly",{}).get("port_rows",[])),"source_inputs":sources(gui)}


def run(args):
    requested=list(dict.fromkeys(args.case or CASES))
    summary={"schema":"board-shell-v040-gui-report-verification/1","version":VERSION,"passed":False,"status":"pending",
        "checked_local":datetime.now().astimezone().isoformat(timespec="seconds"),"requested_cases":requested,"reports":[],
        "scope":"Offline saved actual GUI exports and exact native baselines only; no EDA/UI/log access, no screenshot or interaction acceptance",
        "native_read_performed_by_this_verifier":False,"runtime_logs_read":False,
        "metadata_normalization":"GUI source_sha256/scope supplement the same five mechanical parameters; independent_holes_confirmed ignored only for complete coverage"}
    before={}
    try:
        for case in requested:
            folder=args.input/case
            file=folder/"检查结果.json"
            baseline=args.native_input/CASES[case]/"检查结果.json"
            require(file.is_file(),case+"：实际GUI JSON尚未导出；不记为通过")
            require(baseline.is_file(),case+"：对应原生基准报告缺失")
            for path in (file,baseline):before[path]=sha(path)
            gui=json.loads(file.read_text("utf-8-sig"));native=json.loads(baseline.read_text("utf-8-sig"))
            record=compare_reports(gui,native)
            record.update(case=case,native_case=CASES[case],json_sha256=before[file],native_json_sha256=before[baseline])
            html=folder/"检查报告.html"
            if html.is_file():before[html]=sha(html);record["html_sha256"]=before[html]
            record["passed"]=True
            summary["reports"].append(record)
        require(all(sha(path)==digest for path,digest in before.items()),"读取核查期间报告文件发生变化")
        summary["requested_cases_passed"]=True
        summary["report_files_unchanged"]=True
        summary["passed"]=set(requested)==set(CASES) and len(summary["reports"])==8
        summary["status"]="complete" if summary["passed"] else "partial-requested-only"
    except (VerificationError,ValueError,OSError,KeyError,TypeError) as exc:
        summary["requested_cases_passed"]=False
        summary["status"]="failed-or-missing-requested-report"
        summary["error"]=str(exc) if isinstance(exc,VerificationError) else type(exc).__name__+"：报告读取或结构失败"
    summary["verified_case_count"]=len(summary["reports"])
    summary["pending_or_unverified_cases"]=[case for case in CASES if case not in {row["case"] for row in summary["reports"]}]
    summary["all_eight_gui_reports_verified"]=summary["passed"]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")
    print(json.dumps({key:summary[key] for key in ("passed","status","requested_cases","requested_cases_passed","verified_case_count","pending_or_unverified_cases")},ensure_ascii=False,indent=2))
    return 0 if summary["requested_cases_passed"] else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input",type=Path,default=ROOT/"evidence/v0.4.0-gui-reports")
    parser.add_argument("--native-input",type=Path,default=ROOT/"evidence/v0.4.0-native-regression")
    parser.add_argument("--output",type=Path,default=ROOT/"evidence/v0.4.0-gui-report-verification.json")
    parser.add_argument("--case",action="append",choices=list(CASES),help="只核查明确请求的已导出例；不指定时要求全部八例")
    return run(parser.parse_args())


if __name__=="__main__":raise SystemExit(main())
