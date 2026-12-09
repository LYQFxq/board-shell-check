"""Actual native EDA -> DXF -> geometry -> shareable report regression.

This never uses cached EDA readings. Each invocation opens a copied native project.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.eda import read_project
from board_shell.core import read_dxf, check_geometry
from board_shell.report import export_report


def tree_hashes(path):
    return {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.rglob("*")) if p.is_file()}


def sample_config(pcb, panel):
    # These mappings are explicit properties of the original sample. Production UI asks the user to confirm each pair.
    by_layer = {h["layer"]: h["id"] for h in panel["holes"]}
    return {"area_id": panel["areas"][0]["id"],
            "pairs": {h["id"]: by_layer[h["name"]] for h in pcb["holes"]},
            "origin_x": 0, "origin_y": 0, "rotation_deg": 0,
            "tolerance_mm": 0.30, "edge_tolerance_mm": 0.01}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", default="E:/电脑软件/lceda-pro/lceda-pro.exe")
    parser.add_argument("--output", type=Path, default=ROOT / "evidence" / "native-regression")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    before = tree_hashes(ROOT / "samples")
    results = []
    for label, project_name, panel_name in [
        ("01-normal", "baseline", "normal.dxf"),
        ("02-h3-offset", "h3-offset", "normal.dxf"),
        ("03-board-overrun", "baseline", "narrow.dxf"),
    ]:
        project = ROOT / "samples" / project_name / "四孔测试.eprj3"
        panel_path = ROOT / "samples" / "panels" / panel_name
        print(f"[{label}] Read actual native project", flush=True)
        listing = read_project(args.cli, project, work_dir=out / "private-runtime", progress=print)
        assert len(listing["pcbs"]) == 1, listing
        pcb_id = listing["pcbs"][0]["id"]
        pcb = read_project(args.cli, project, pcb_id=pcb_id, work_dir=out / "private-runtime", progress=print)
        panel = read_dxf(panel_path)
        config = sample_config(pcb, panel)
        result = check_geometry(pcb, panel, config)
        if label == "01-normal":
            assert result["passed"], result
        elif label == "02-h3-offset":
            failed = [r for r in result["rows"] if not r["passed"]]
            assert not result["passed"] and len(failed) == 1 and failed[0]["name"] == "H3", result
            assert abs(failed[0]["dx"] - 2) < 0.01 and abs(failed[0]["dy"]) < 0.01, result
        else:
            assert not result["passed"] and all(r["passed"] for r in result["rows"]), result
            assert abs(result["board_overrun"]["right"] - 1) < 0.01, result
        case_out = out / label
        export_report(case_out, pcb, panel, config, result, {"project": str(project), "dxf": str(panel_path)})
        (case_out / "config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2), "utf-8")
        results.append({"case": label, "actual_native_cli_read": True, "pcb_id": pcb_id,
                        "eda_version": pcb.get("eda_version"), "result": result})
    after = tree_hashes(ROOT / "samples")
    assert before == after, "Input samples changed during read-only check"
    summary = {"checked_local": datetime.now().astimezone().isoformat(timespec="seconds"),
               "input_files_unchanged": before == after, "input_sha256": after,
               "cases": results, "scope": "same-host actual native CLI, no physical build or second computer"}
    (out / "regression-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), "utf-8")
    print("PASS: three native cases, original samples unchanged", flush=True)


if __name__ == "__main__":
    main()
