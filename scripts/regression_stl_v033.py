"""Eleven fresh native EDA reads against original STL sections and assembly files.

Never replay an earlier PCB JSON as a native read. Each native call opens its
own read-only snapshot/session and closes it through read_project. Run this
serially with all other EDA automation. --negative-only never calls EDA.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.assembly import load_assembly_file
from board_shell.core import ValidationError, check_geometry
from board_shell.eda import _file_hashes, read_project
from board_shell.report import export_report
from board_shell.stl import read_stl, slice_stl
from board_shell.ui_acceptance import verify_notch_result

MECHANICAL_INPUT = {"mode": "stl", "units": "mm", "axis": "z", "level_mm": -1.5,
                    "max_chord_error_mm": .02}
PAIRING = {"H1": "S1", "H2": "S2", "H3": "S4", "H4": "S3"}
CASES = (
    ("01-normal-binary", "normal-binary.stl", "normal", "pass"),
    ("02-normal-ascii", "normal-ascii.stl", "normal", "pass"),
    ("03-h3-plus2", "h3-plus2x-binary.stl", "normal", "fail"),
    ("04-narrow-right", "narrow-right-binary.stl", "normal", "fail"),
    ("05-coarse", "coarse8-binary.stl", "normal", "incomplete"),
    ("06-h3-nonround", "h3-nonround-inner-binary.stl", "normal", "incomplete"),
    ("07-boundary-plus0p3", "h3-plus0p3x-binary.stl", "normal", "incomplete"),
    ("08-low-lid", "normal-binary.stl", "low-lid", "fail"),
    ("09-bad-opening", "normal-binary.stl", "bad-opening", "fail"),
    ("10-missing-height", "normal-binary.stl", "missing-height", "incomplete"),
    ("11-right-v-notch", "right-v-notch-binary.stl", "normal", "fail"),
)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def hashes(folder):
    folder = Path(folder)
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def input_hashes(project, stls, mechanics):
    return {"native_project": _file_hashes(project), "stl_inputs": hashes(stls),
            "mechanical_inputs": hashes(mechanics)}


def config_for(pcb, panel, *, omit_h3=False):
    mounts = {}
    for hole in pcb.get("holes", []):
        if hole.get("origin") == "standalone" and hole.get("metallized") is False:
            name = hole.get("name")
            require(name not in mounts, "Native standalone installation hole name is duplicated")
            mounts[name] = hole["id"]
    require(set(mounts) == set(PAIRING), "Native H1/H2/H3/H4 identities changed; do not guess a replacement")
    require(len(panel["areas"]) == 1, "Original fixture must expose exactly one selected outer section")
    targets = {}
    for hole in panel["holes"]:
        require(hole["layer"] not in targets, "STL candidate layers are not unique")
        targets[hole["layer"]] = hole["id"]
    names = [name for name in PAIRING if not (omit_h3 and name == "H3")]
    expected_layers = {PAIRING[name] for name in names}
    require(set(targets) == expected_layers, "STL round candidates changed; explicit sample pairing is no longer valid")
    return {"area_id": panel["areas"][0]["id"],
            "selected_hole_ids": [mounts[name] for name in names],
            "pairs": {mounts[name]: targets[PAIRING[name]] for name in names},
            "origin_x": 20, "origin_y": 20, "rotation_deg": 0,
            "tolerance_mm": .30, "edge_tolerance_mm": .01,
            "mechanical_input": dict(MECHANICAL_INPUT)}


def verify_expected(label, result, panel):
    expected = next(case[3] for case in CASES if case[0] == label)
    require(result["status"] == expected, f"{label}: expected {expected}, got {result['status']}")
    require(result["passed"] is (expected == "pass"), f"{label}: passed/status mismatch")
    rows = {row["name"]: row for row in result["rows"]}
    expected_names = {"H1", "H2", "H4"} if label == "06-h3-nonround" else set(PAIRING)
    require(set(rows) == expected_names, f"{label}: selected native mounting identities changed")
    assembly = result["assembly"]
    require(len(assembly["height_rows"]) == 13, f"{label}: expected all thirteen real component height rows")
    require(len(assembly["port_rows"]) == 1 and assembly["port_rows"][0]["ref"] == "J1",
            f"{label}: expected explicit J1 service projection")
    require(result["config"]["mechanical_input"] == MECHANICAL_INPUT, "Mechanical mode must exactly match CLI contract")
    require(panel["mesh_metadata"]["scope"] == "selected-section-only", "STL scope changed")
    require(panel["mesh_metadata"]["source_geometry_error_mm"] is None, "Do not invent CAD or manufacturing precision")

    if label == "11-right-v-notch":
        verify_notch_result(result, panel)
    if label not in {"04-narrow-right", "11-right-v-notch"}:
        require(result["outline_passed"], f"{label}: unrelated outline failure")
    if label not in {"08-low-lid", "09-bad-opening", "10-missing-height"}:
        require(assembly["status"] == "pass", f"{label}: unrelated assembly change")
    if label != "06-h3-nonround":
        require(not panel["unsupported_features"] and not result["mechanical_issues"], f"{label}: unexpected unsupported feature")
    if label not in {"03-h3-plus2", "05-coarse", "06-h3-nonround", "07-boundary-plus0p3"}:
        require(all(row["status"] == "pass" for row in rows.values()), f"{label}: unrelated hole failure")

    if label in {"01-normal-binary", "02-normal-ascii"}:
        require(all(row["quality"] == "fine" and row["distance_interval_mm"][1] < .01
                    for row in rows.values()), f"{label}: normal section interval changed")
    elif label == "03-h3-plus2":
        require({name for name,row in rows.items() if row["status"] != "pass"} == {"H3"}, "H3+2 must affect H3 only")
        require(rows["H3"]["status"] == "fail" and -2.02 < rows["H3"]["dx"] < -1.98,
                "H3 native-minus-STL dx must be approximately -1.999 mm")
        require(abs(rows["H3"]["dy"]) < .005, "H3+2 introduced an unrelated Y difference")
    elif label == "04-narrow-right":
        require(not result["outline_passed"] and abs(result["board_overrun"]["right"] - 1) < .01,
                "Narrow right must produce approximately one millimetre overrun")
        require(all(row["passed"] for row in rows.values()), "Narrow boundary must leave all mounting pairs passing")
        require(assembly["passed"], "Narrow range must not alter assembly dimensions")
    elif label == "05-coarse":
        require(all(row["status"] == "incomplete" and row["quality"] == "coarse"
                    and row["error_budget_mm"] > .12 for row in rows.values()), "Coarse polygon cannot masquerade as a precision circle")
    elif label == "06-h3-nonround":
        require(len(panel["unsupported_features"]) == len(result["mechanical_issues"]) == 1,
                "H3 ellipse must remain one explicit unsupported inner loop")
        require(all(row["status"] == "pass" and row["quality"] == "fine" for row in rows.values()),
                "Other three selected circles must remain fine and passing")
        require("H3" not in rows and result["passed"] is False,
                "Unselected H3 must never be called checked or passing")
    elif label == "07-boundary-plus0p3":
        row = rows["H3"]
        require(row["status"] == "incomplete" and row["quality"] == "fine", "Boundary uncertainty must remain incomplete")
        require(row["distance_interval_mm"][0] < .3 < row["distance_interval_mm"][1],
                "H3 centre interval must straddle the explicit 0.30 mm tolerance")
        require(all(r["status"] == "pass" for name,r in rows.items() if name != "H3"),
                "Boundary case must not alter other mounting pairs")
    elif label == "08-low-lid":
        require(assembly["status"] == "fail", "Low lid must fail assembly")
        require({row["ref"] for row in assembly["height_rows"] if row["status"] != "pass"} == {"C4", "J1"},
                "Only C4/J1 heights should fail for the original low lid")
        require(all(row["passed"] for row in assembly["port_rows"]), "Low lid must leave side opening passing")
    elif label == "09-bad-opening":
        require(all(row["passed"] for row in assembly["height_rows"]), "Bad opening must leave every height passing")
        port = assembly["port_rows"][0]
        require(port["status"] == "fail" and port["margins_mm"]["left"] < -.99,
                "Bad opening must fail the independent J1 projection")
        require(port["orientation_passed"] and port["recess_passed"], "Bad opening must not fake an orientation or recess fault")
    elif label == "10-missing-height":
        require(assembly["status"] == "incomplete", "Missing height must remain unknown")
        row = next(r for r in assembly["height_rows"] if r["ref"] == "U1")
        require(row["status"] == "incomplete" and "max_height_mm" in row["missing"]
                and "clearance_mm" not in row and "z_max_mm" not in row, "Missing U1 must not be drawn or computed as zero")
        require(all(r["passed"] for r in assembly["height_rows"] if r["ref"] != "U1"),
                "Missing U1 must leave other component heights passing")
        require(all(r["passed"] for r in assembly["port_rows"]), "Missing U1 height must not alter J1 projection")


def readonly_negatives(stls):
    """Real parser/slice refusals only; these are never labelled native cases."""
    normal = Path(stls) / "normal-binary.stl"
    actions = (
        ("missing-units", lambda: read_stl(normal, None)),
        ("open-mesh", lambda: slice_stl(read_stl(Path(stls)/"open-mesh-binary.stl", "mm"), "z", -1.5)),
        ("coplanar-z0", lambda: slice_stl(read_stl(normal, "mm"), "z", 0)),
        ("outside-plane", lambda: slice_stl(read_stl(normal, "mm"), "z", 10)),
        ("multiple-solid-shells", lambda: slice_stl(read_stl(Path(stls)/"multishell-solid-pillar-binary.stl", "mm"), "z", -1.5)),
    )
    results = []
    for name, action in actions:
        try:
            action()
        except ValidationError as exc:
            results.append({"case": name, "actual_readonly_parser_or_slice": True,
                            "actual_native_cli_read": False, "outcome": "rejected",
                            "error_type": type(exc).__name__, "message": str(exc)})
        else:
            raise AssertionError(name + ": unsupported input was accepted instead of refused")
    return results


def _write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+"\n", "utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--pcb", default="8e37378d72ac93fc", help="Explicit native PCB identity of the original control-board sample")
    parser.add_argument("--cli", default="E:/电脑软件/lceda-pro/lceda-pro.exe")
    parser.add_argument("--stls", type=Path, default=ROOT/"samples"/"stl-original")
    parser.add_argument("--mechanics", type=Path, default=ROOT/"samples"/"control-enclosure")
    parser.add_argument("--output", type=Path, default=ROOT/"evidence"/"v0.3.3-native-regression")
    parser.add_argument("--negative-only", action="store_true", help="Run five read-only negative checks; never invoke EDA")
    args = parser.parse_args()
    if not args.negative_only and args.project is None:
        parser.error("--project is required for real native regression")
    out, stls, mechanics = args.output.resolve(), args.stls.resolve(), args.mechanics.resolve()
    project = args.project.resolve() if args.project else None
    require(stls.is_dir() and mechanics.is_dir(), "STL/mechanical input directories do not exist")
    if project:
        require(project.is_file(), "Native project file does not exist")
    for input_folder in (stls, mechanics) + ((project.parent,) if project else ()):
        require(not out.is_relative_to(input_folder), "Regression output must not be written inside an input directory")
    require(not out.exists() or not any(out.iterdir()), "Use an empty output directory so no prior evidence is overwritten or reused")
    for _, filename, assembly_name, _ in CASES:
        require((stls/filename).is_file(), "Missing original STL input: " + filename)
        require((mechanics/("assembly-"+assembly_name+".json")).is_file(), "Missing mechanical assembly input")
    before = input_hashes(project, stls, mechanics) if project else {"stl_inputs": hashes(stls), "mechanical_inputs": hashes(mechanics)}
    out.mkdir(parents=True, exist_ok=True)
    summary = {"schema": "board-shell-v033-stl-native-regression/1",
               "version": "0.3.3", "started_local": datetime.now().astimezone().isoformat(timespec="seconds"),
               "status": "running", "native_cases_requested": 0 if args.negative_only else len(CASES),
               "cases": [], "readonly_negative_checks": [], "input_sha256_before": before,
               "scope": "Real fresh native EDA reads plus selected STL mesh sections and explicit 2.5D assembly metadata; no general 3D, original CAD, manufacturing, electrical or physical acceptance"}
    error = None
    try:
        summary["readonly_negative_checks"] = readonly_negatives(stls)
        if not args.negative_only:
            for label, filename, assembly_name, expected in CASES:
                print("["+label+"] fresh native EDA read", flush=True)
                pcb = read_project(args.cli, project, pcb_id=args.pcb, work_dir=out/"private-runtime", progress=print)
                require(pcb.get("pcb_id") == args.pcb, "Reader silently selected a different native PCB")
                require(pcb.get("source_files") == before["native_project"], "EDA snapshot differs from the frozen source inputs")
                require(pcb.get("component_count") == 13 and pcb.get("coverage", {}).get("status") == "complete",
                        "Native component identity/coverage did not match original sample")
                stl_path = stls/filename
                assembly_path = mechanics/("assembly-"+assembly_name+".json")
                mesh = read_stl(stl_path, "mm")
                panel = slice_stl(mesh, "z", -1.5, max_chord_error_mm=.02)
                require(panel["source_sha256"] == before["stl_inputs"][filename], "STL changed before this case read")
                config = config_for(pcb, panel, omit_h3=label == "06-h3-nonround")
                plain_config = dict(config)
                config["assembly"] = load_assembly_file(assembly_path)
                for relative, digest in config["assembly"]["source_files"].items():
                    require(digest == before["mechanical_inputs"][relative], "Assembly snapshot differs from frozen mechanical inputs")
                result = check_geometry(pcb, panel, config)
                verify_expected(label, result, panel)
                case_out = out/label
                paths = export_report(case_out, pcb, panel, config, result,
                                      {"project": project, "mechanical_stl": stl_path, "assembly": assembly_path})
                payload = json.loads(Path(paths["json"]).read_text("utf-8"))
                require(payload["result"] == result, "Exported result differs from actual calculation")
                require(check_geometry(payload["pcb"], payload["panel"], payload["config"]) == payload["result"],
                        "Entire exported result cannot be reproduced from embedded inputs")
                require(payload["sources"]["mechanical_stl"] == {"filename": filename,"sha256": panel["source_sha256"]},
                        "Report mechanical source is not the actual STL snapshot")
                require(payload["sources"]["project"]["files"] == pcb["source_files"], "Report native source hashes differ from actual snapshot")
                require(payload["sources"]["assembly"]["files"] == config["assembly"]["source_files"], "Report assembly source hashes differ from actual snapshot")
                _write(case_out/"config.json", plain_config)
                summary["cases"].append({"case": label, "expected_status": expected, "status": result["status"],
                    "actual_native_cli_read": True, "json_recomputed_equal": True,
                    "pcb_id": pcb["pcb_id"], "eda_version": pcb["eda_version"],
                    "native_component_count": pcb["component_count"], "native_round_candidates": len(pcb["holes"]),
                    "selected_mounting_names": [row["name"] for row in result["rows"]],
                    "unselected_installation_hole_names": ["H3"] if label == "06-h3-nonround" else [],
                    "unselected_holes_not_claimed_checked": True,
                    "stl_file": filename, "assembly_file": assembly_path.name,
                    "stl_sha256": panel["source_sha256"], "stl_counts": mesh["counts"],
                    "unsupported_feature_count": len(panel["unsupported_features"]),
                    "report_files": {key: {"filename": Path(path).name,"sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}
                                     for key,path in paths.items()}, "result": result})
                print(label+": "+result["status"]+" (expected), entire report recomputed", flush=True)
                _write(out/"regression-summary.json", summary)
            require(len(summary["cases"]) == 11, "All eleven native cases must execute")
            # Same float32 geometry, but independently exported/parsed source files.
            a = json.loads((out/"01-normal-binary"/"检查结果.json").read_text("utf-8"))
            b = json.loads((out/"02-normal-ascii"/"检查结果.json").read_text("utf-8"))
            require(a["panel"]["areas"] == b["panel"]["areas"] and a["panel"]["holes"] == b["panel"]["holes"],
                    "Original ASCII/binary source geometry did not produce identical sections")
            require(a["result"]["rows"] == b["result"]["rows"], "Native baseline mounting results changed between fresh reads")
            summary["ascii_binary_sections_equal"] = True
        summary["status"] = "completed-negative-only" if args.negative_only else "completed"
    except Exception as exc:
        error = exc
        summary.update(status="failed", error_type=type(exc).__name__, error=str(exc))
    finally:
        after = input_hashes(project, stls, mechanics) if project else {"stl_inputs": hashes(stls), "mechanical_inputs": hashes(mechanics)}
        summary.update(finished_local=datetime.now().astimezone().isoformat(timespec="seconds"),
                       input_sha256_after=after, input_files_unchanged=before == after,
                       actual_native_cases_completed=len(summary["cases"]))
        if before != after:
            summary.update(status="failed", error_type="InputChanged", error="Original native/STL/mechanical files changed")
            error = error or AssertionError(summary["error"])
        _write(out/"regression-summary.json", summary)
    if error:
        raise error
    print("PASS: "+("five read-only refusals; zero native sessions" if args.negative_only else
          "eleven fresh native cases + five read-only refusals + whole-result recomputation")+"; all source hashes unchanged", flush=True)


if __name__ == "__main__":
    main()

