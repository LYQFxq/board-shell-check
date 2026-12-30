"""Verify exported reports from the withdrawn native flow against the separate CLI run.

Reads only the two explicitly supplied local report sets. Does not start an
application, an EDA process or a browser. Keeps user paths out of the receipt.
"""
import argparse
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from verify_reports_v040 import verify_one
from board_shell import DESKTOP_BUILD, __version__
from validate_flow_v040 import preset_ids, validate_flow
from write_build_info_v040 import source_fingerprints

ROOT = Path(__file__).resolve().parents[1]
MATCH = ("stl-normal-binary", "stl-normal-ascii", "stl-h3-plus2", "stl-narrow-right",
         "stl-coarse", "stl-h3-nonround-manual", "stl-boundary-plus0p3", "stl-low-lid",
         "stl-bad-opening", "stl-missing-height", "stl-right-v-notch", "local-pillar",
         "local-rib", "local-rib-tight", "local-rib-clear", "local-rib-unknown",
         "baseline", "h3-offset", "overrun")


def need(value, why):
    if not value:
        raise ValueError(why)


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def checked_engine_data(export):
    """Explicitly resolve three UI provenance/default fields, retain all measurements."""
    model = deepcopy(export["result"])
    cfg = model["config"]
    need(cfg == export["config"], "报告中的配置不一致")
    need(cfg.pop("independent_holes_confirmed", False) is False, "确认方式有变化")
    if "selected_hole_ids" not in cfg:
        need(export["panel"].get("format") != "stl-section/1", "STL 缺少显式选孔")
        cfg["selected_hole_ids"] = list(cfg["pairs"])
    need(set(cfg["selected_hole_ids"]) == set(cfg["pairs"]), "选孔与配对不一致")
    mechanical = cfg.get("mechanical_input")
    if mechanical is not None:
        need(mechanical["mode"] == "stl" and export["panel"].get("format") == "stl-section/1", "机械输入不匹配")
        if "source_sha256" in mechanical or "scope" in mechanical:
            need(mechanical.pop("source_sha256", None) == export["panel"]["source_sha256"] and
                 mechanical.pop("scope", None) == "selected-hole-section-not-full-3d", "截面来源或范围不匹配")
    return {"pcb":export["pcb"], "panel":export["panel"], "result":model}


def crosscheck(controls, cli):
    flow = read(controls/"summary.json")
    ids = preset_ids(read(ROOT/"samples/cases.json"))
    validate_flow(flow, source_fingerprints()["application_source_files"],
                  file_hash(ROOT/"scripts/check_native_flow_v040.py"), ids,
                  writer_version=__version__)
    saved = controls/"private-runtime/reports"
    base = read(cli/"regression-summary.json")
    need(base.get("version") == __version__, "CLI 记录的报告写入版本不同")
    need(base["passed"] and base["input_files_unchanged"] and len(base["cases"]) == len(MATCH)
         and base["mode"] in ("source", "frozen"), "缺少 19 项完整独立 CLI 记录")
    rows = {r["case"]:r for r in flow["cases"]+flow["variants"]}
    need(len(rows) == 29 and set(rows) == {f.parent.name for f in saved.glob("*/检查结果.json")},
         "导出报告缺失或重复")
    results, proofs = {}, {}
    for key in sorted(rows):
        need(key in ids | {"variant-28.3","variant-29"}, "未知预设")
        path = saved/key/"检查结果.json"
        receipt = verify_one(path)
        results[key] = read(path)
        details = receipt["html"]["navigation"]
        need(receipt["result_status"] == rows[key]["status"] and file_hash(path) == receipt["json_sha256"],
             "控件结论与实际报告不同 "+key)
        if key in ids:
            need(details["findings"]==rows[key]["problems"], "报告与控件问题数量不一致 "+key)
        proofs[key] = {"status":receipt["result_status"], "json_sha256":receipt["json_sha256"],
                       "html_sha256":receipt["html_sha256"], "navigation":details,
                       "recomputed":receipt["full_result_recomputation_equal"]}
    paired = {}
    for i, row in enumerate(sorted(base["cases"],key=lambda r:r["case"]),1):
        key, identity = MATCH[i-1], row["case"]
        need(identity.startswith(f"{i:02d}-") and Path(identity).name == identity,
             "CLI 工况编号无效")
        path = cli/identity/"检查结果.json"
        need(file_hash(path) == row["report_files"]["json"]["sha256"], "CLI 报告变动 "+identity)
        need(checked_engine_data(results[key]) == checked_engine_data(read(path)), "控件与 CLI 结果不同 "+key)
        paired[identity] = key
    return {"schema":"board-shell-crosscheck/1", "version":__version__, "desktop_build":DESKTOP_BUILD, "passed":True,
            "time_local":datetime.now().astimezone().isoformat(timespec="seconds"),
            "cli_mode":base["mode"], "visible_window_acceptance":False,
            "native_controls_summary_sha256":file_hash(controls/"summary.json"),
            "cli_summary_sha256":file_hash(cli/"regression-summary.json"),
            "validator_sha256":file_hash(Path(__file__)),
            "report_verifier_sha256":file_hash(ROOT/"scripts/verify_reports_v040.py"),
            "reports":proofs, "matching_cases":paired,
            "scope":"27 项控件预设及两次另存重检，逐份复算并核查 HTML。与独立 CLI 共用的 19 项逐一比较 PCB、机械几何、配置和计算结果。只对齐默认确认标记、DXF 全选列表和已核对的截面来源字段。未作桌面验收。"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controls",type=Path,required=True)
    parser.add_argument("--cli-results",type=Path,default=ROOT/"evidence/v0.4.0-native-regression")
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    receipt = crosscheck(args.controls,args.cli_results)
    with args.output.open("x",encoding="utf-8") as stream:
        json.dump(receipt,stream,ensure_ascii=False,allow_nan=False,indent=2)
        stream.write("\n")
    print("Checked",len(receipt["reports"]),"control reports and",
          len(receipt["matching_cases"]),"cross-module measurements.")
