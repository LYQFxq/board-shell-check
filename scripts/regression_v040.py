"""Real local reads. Use one source run, then an extracted Windows CLI run.

The frozen path consumes only explicit input configuration and verifies every
new report against the source run after each fresh native read. No JSON replay.
"""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell import __version__
from board_shell.assembly import load_assembly_file
from board_shell.core import check_geometry, read_dxf
from board_shell.eda import read_project, project_matches_snapshot
from board_shell.report import export_report
from board_shell.stl import read_stl, slice_stl
from regression import sample_config
import regression_stl_v033 as original

PROJECT = "control-board-family/normal/ControlInterface5V.eprj3"
OBSTACLES = (
    ("12-pillar", "pillar", "fail"),
    ("13-rib", "rib", "fail"),
    ("14-rib-tight", "rib-tight", "fail"),
    ("15-rib-clear", "rib-clear", "pass"),
    ("16-rib-unknown", "rib-unknown", "incomplete"),
)
DXFS = (
    ("17-dxf-normal", "baseline", "normal.dxf", "pass"),
    ("18-dxf-h3", "h3-offset", "normal.dxf", "fail"),
    ("19-dxf-edge", "baseline", "narrow.dxf", "fail"),
)
CASES = [(key, PROJECT, "stl-original/" + stl, "control-enclosure/assembly-" + a + ".json", status)
         for key, stl, a, status in original.CASES] + [
    (key, PROJECT, "stl-original/normal-binary.stl", "control-enclosure/assembly-" + a + ".json", status)
    for key, a, status in OBSTACLES] + [
    (key, project + "/四孔测试.eprj3", "panels/" + dxf, None, status) for key, project, dxf, status in DXFS]
require = original.require


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", "utf-8")


def verify(label, data):
    pcb, panel, config, result = [data[key] for key in ("pcb", "panel", "config", "result")]
    expected = next(c[4] for c in CASES if c[0] == label)
    require(data["software"].endswith(" " + __version__), label + " version mismatch")
    require(result["status"] == expected and result["passed"] is (expected == "pass"), label + " status")
    require(check_geometry(pcb, panel, config) == result, label + " whole recomputation failed")
    if label in {c[0] for c in original.CASES}:
        original.verify_expected(label, result, panel)
        return
    holes = {r["name"]: r for r in result["rows"]}
    require(set(holes) == {"H1", "H2", "H3", "H4"}, label + " hole identity")
    if label == "18-dxf-h3":
        require([h for h in holes if not holes[h]["passed"]] == ["H3"], "DXF must affect H3 only")
        require(abs(holes["H3"]["dx"]-2) < .01 and abs(holes["H3"]["dy"]) < .01, "PCB H3 must move right")
        return
    require(all(r["passed"] for r in result["rows"]), "unrelated hole failed")
    if label == "19-dxf-edge":
        require(abs(result["board_overrun"]["right"]-1) < .01 and result["outline_violations"], "DXF overrun")
        return
    require(result["outline_passed"], "unrelated outline failed")
    if label == "17-dxf-normal":
        require(not result.get("assembly"), "2D-only case cannot claim a 3D result")
        return
    assembly = result["assembly"]
    local = assembly["obstacle_check"]
    require(all(r["passed"] for r in assembly["height_rows"] + assembly["port_rows"]), "unrelated height/port failure")
    rows = {r["ref"]:r for r in local["rows"]}
    require(len(rows) == 14 and len(pcb["components"]) == 13, "expected board + thirteen packages")
    bad = {ref:r["kind"] for ref,r in rows.items() if not r["passed"]}
    require(bad == {"12-pillar":{"PCB":"interference","C4":"interference"}, "13-rib":{"C4":"interference"},
                    "14-rib-tight":{"C4":"clearance"}, "15-rib-clear":{},
                    "16-rib-unknown":{"U1":"unknown"}}[label], f"{label} target mismatch {bad}")
    if label == "12-pillar":
        require(abs(rows["PCB"]["z_overlap_mm"]-1.6) < 1e-8, "board overlap")
        require(abs(rows["C4"]["z_overlap_mm"]-2.4) < 1e-8, "pillar C4 overlap")
    if label == "13-rib":
        require(abs(rows["C4"]["z_overlap_mm"]-1.8) < 1e-8, "rib C4 overlap")
    if label in ("14-rib-tight", "15-rib-clear", "16-rib-unknown"):
        require(abs(rows["C4"]["clearance_mm"]-(.5 if label=="14-rib-tight" else 1.2)) < 1e-8,
                "gap differs from hand-calculated result")


def source_case(cli, work, folder, label, project, plate, assembly):
    if assembly:
        ident = "8e37378d72ac93fc"
    else:
        listing = read_project(cli, project, work_dir=work)
        require(len(listing["pcbs"]) == 1, "unexpected sample board list")
        ident = listing["pcbs"][0]["id"]
    pcb = read_project(cli, project, pcb_id=ident, work_dir=work)
    sources = {"project": project}
    if assembly:
        panel = slice_stl(read_stl(plate, "mm"), "z", -1.5, max_chord_error_mm=.02)
        config = original.config_for(pcb, panel, omit_h3=label=="06-h3-nonround")
        sources.update(mechanical_stl=plate, assembly=assembly)
        config["assembly"] = load_assembly_file(assembly)
    else:
        panel = read_dxf(plate)
        config = sample_config(pcb, panel)
        sources["dxf"] = plate
    result = check_geometry(pcb, panel, config)
    export_report(folder, pcb, panel, config, result, sources)
    write(folder/"config.json", {k:v for k,v in config.items() if k!="assembly"})
    return result


def frozen_case(cli, work, folder, label, project, plate, assembly, exe, source):
    reference = read(source/label/"检查结果.json")
    params = source/label/"config.json"
    packaged = exe.parent/"复现参数"
    if packaged.is_dir():
        standalone = packaged/(label+".json")
        require(sha(standalone) == sha(params), label+" distributed config disagrees with source fixture")
        params = standalone
    command = [exe, "--project", project, "--pcb", reference["pcb"]["pcb_id"], "--cli", cli,
               "--workspace", work, "--config", params, "--output", folder]
    if assembly:
        command.extend(["--stl", plate, "--stl-units", "mm", "--section-axis", "z", "--section-mm", "-1.5",
                        "--max-chord-error-mm", "0.02", "--assembly", assembly])
    else:
        command.extend(["--dxf", plate])
    proc = subprocess.run(list(map(str, command)), cwd=work, capture_output=True, timeout=420,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    (work/(label+".stdout")).write_bytes(proc.stdout)
    (work/(label+".stderr")).write_bytes(proc.stderr)
    require(proc.returncode == 0, label + " frozen command failed. See private runtime stderr.")
    stdout = json.loads(proc.stdout.decode("utf-8-sig"))
    require(stdout["result"] == reference["result"], label + " fresh frozen CLI differs from source baseline")
    actual = read(folder/"检查结果.json")
    for field in ("config","panel","pcb","sources","result"):
        require(reference[field] == actual[field], label + " report differs from source: " + field)
    return stdout["result"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli", default="E:/电脑软件/lceda-pro/lceda-pro.exe")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--source", type=Path, default=ROOT/"evidence/v0.4.0-native-regression")
    parser.add_argument("--frozen", type=Path, help="Windows package root containing BoardShellCLI.exe and samples/")
    parser.add_argument("--only", nargs="+", choices=[c[0] for c in CASES], help="Short run, never full acceptance")
    args = parser.parse_args()
    frozen = args.frozen.resolve() if args.frozen else None
    source = args.source.resolve()
    samples = (frozen or ROOT)/"samples"
    out = (args.output or ROOT/"evidence"/("v0.4.0-frozen-regression" if frozen else
                                            "v0.4.0-native-regression")).resolve()
    require(not out.is_relative_to(samples.resolve()), "keep outputs outside inputs")
    require(not args.only or args.output, "short runs require a separate output directory")
    require(not out.exists(), "select a new output folder")
    require((samples/PROJECT).is_file(), "sample input missing")
    work = out/"private-runtime"
    work.mkdir(parents=True)
    before = original.hashes(samples)
    exe = frozen / "BoardShellCLI.exe" if frozen else None
    selected = [case for case in CASES if not args.only or case[0] in args.only]
    summary = {"version":__version__, "schema":"board-shell-local-regression/4", "passed":False,
               "status":"running", "mode":"frozen" if frozen else "source",
               "started_local":datetime.now().astimezone().isoformat(timespec="seconds"),
               "executable_sha256":sha(exe) if exe else None, "input_sha256_before":before,
               "cases":[], "native_cases_requested":len(selected),
               "scope":"Actual fresh native reads on one host + digital fixtures. No window/media/physical acceptance."}
    if frozen:
        summary["input_configs_from_package"] = (frozen/"复现参数").is_dir()
    # Only code used by this non-window regression is fingerprinted here.
    files = [p for p in (ROOT/"src/board_shell").rglob("*") if p.suffix in (".py",".js")
             and not p.stem.startswith(("ui", "viewport", "display", "window", "review"))]
    summary["engine_files"] = {p.relative_to(ROOT).as_posix():sha(p) for p in sorted(files)}
    path = out/"regression-summary.json"
    try:
        if not frozen:
            summary["readonly_negative_checks"] = original.readonly_negatives(samples/"stl-original")
        for key, project_name, mech_name, assy_name, expected in selected:
            print(key, "fresh", summary["mode"], flush=True)
            folder = out/key
            project, plate = samples/project_name, samples/mech_name
            assembly = samples/assy_name if assy_name else None
            inputs = (args.cli, work, folder, key, project, plate, assembly)
            result = (frozen_case(*inputs, exe, source) if frozen else source_case(*inputs))
            report = read(folder/"检查结果.json")
            verify(key, report)
            require(result == report["result"], "export differs from new computation")
            pcb = report["pcb"]
            require(project_matches_snapshot(project, pcb), "native source changed")
            require(not any("未确认关闭" in w for w in pcb.get("warnings", [])), "reader session cleanup warning")
            require(report["panel"]["source_sha256"] == before[mech_name], "mechanical input changed")
            if assembly:
                for name, fingerprint in report["config"]["assembly"]["source_files"].items():
                    require(before["control-enclosure/" + name] == fingerprint, "assembly source changed")
            summary["cases"].append({"case":key, "status":result["status"], "expected_status":expected,
                "actual_native_cli_read":True, "json_recomputed_equal":True, "fresh_result_equal_source":True if frozen else None,
                "project":project_name, "mechanical":mech_name, "assembly":assy_name,
                "eda_version":pcb["eda_version"], "pcb_id":pcb["pcb_id"], "native_components":pcb["component_count"],
                "report_files":{k:{"filename":name, "sha256":sha(folder/name)}
                    for k,name in (("json","检查结果.json"),("html","检查报告.html"))}})
            write(path, summary)
            print(key, "OK", expected, flush=True)
        if not args.only:
            a, b = (read(out/k/"检查结果.json") for k in ("01-normal-binary", "02-normal-ascii"))
            require(a["panel"]["areas"]==b["panel"]["areas"] and a["panel"]["holes"]==b["panel"]["holes"]
                    and a["result"]["rows"]==b["result"]["rows"], "ASCII/binary equivalents disagree")
            summary["ascii_binary_sections_equal"] = True
        require(all(sha(ROOT/name)==v for name,v in summary["engine_files"].items()), "engine changed during regression")
        summary["status"] = "partial" if args.only else "completed"
    finally:
        after = original.hashes(samples)
        ok = before == after and len(summary["cases"]) == len(selected)
        summary.update(finished_local=datetime.now().astimezone().isoformat(timespec="seconds"),
                       actual_native_cases_completed=len(summary["cases"]), input_sha256_after=after,
                       input_files_unchanged=before==after, passed=ok and summary["status"]=="completed")
        if not ok or summary["status"] == "running":
            summary["status"] = "failed"
        write(path, summary)
    require(ok, "source bytes changed")
    print("verified", len(summary["cases"]), "actual reads, unchanged inputs, exactly recomputed reports")


if __name__ == "__main__":
    main()
