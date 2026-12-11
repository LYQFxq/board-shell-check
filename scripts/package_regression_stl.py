"""Run ten STL cases through an isolated copy of the frozen v0.3 CLI.

The EXE performs every fresh native EDA read under test. Source Python is used
only to recompute its exported JSON offline. Import and --help open no EDA or UI.
Raw command/EDA diagnostics stay in excluded local work folders; the summary
contains relative sample names, fingerprints and outcomes only.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("local_stl_package_harness", ROOT / "scripts/package_regression.py")
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)
sys.path.insert(0, str(ROOT / "src"))
from board_shell.core import check_geometry

VERSION = "0.3.1"
SECTION = {"mode": "stl", "units": "mm", "axis": "z", "level_mm": -1.5, "max_chord_error_mm": .02}
NORMAL_PROJECT = "control-board-family/normal/ControlInterface5V.eprj3"
EXPECTED_PCB = "8e37378d72ac93fc"
REMOVED_ENVIRONMENT = ("PYTHONPATH", "PYTHONHOME", "HOME", "VIRTUAL_ENV")


@contextmanager
def development_environment_removed():
    saved = {key: os.environ.pop(key) for key in REMOVED_ENVIRONMENT if key in os.environ}
    try:
        yield
    finally:
        for key in REMOVED_ENVIRONMENT:
            os.environ.pop(key, None)
        os.environ.update(saved)


def contained(path, parent):
    try:
        Path(path).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


def source_filename(report, key, required=True):
    source = report.get("sources", {}).get(key)
    if source is None and not required:
        return None
    helper.require(isinstance(source, dict), "来源记录缺少 " + key)
    filename = source.get("filename")
    helper.require(isinstance(filename, str) and filename and Path(filename).name == filename
                   and "/" not in filename and "\\" not in filename and ":" not in filename,
                   "来源记录须使用独立文件名：" + key)
    return filename


def resolve_case(report_path, samples):
    """Keep source selections/pairs verbatim, including three-hole partial cases."""
    report = json.loads(report_path.read_text("utf-8-sig"))
    label = report_path.parent.name
    helper.require(str(report.get("software", "")).endswith(VERSION), label + "：来源软件版本不是" + VERSION)
    helper.require(report.get("pcb", {}).get("pcb_id") == EXPECTED_PCB, label + "：来源PCB不是本轮明确选定的正常原生板")
    helper.require(report.get("panel", {}).get("format") == "stl-section/1", label + "：来源报告不是STL截面")
    config = dict(report["config"])
    had_assembly = config.pop("assembly", None) is not None
    helper.require(config.get("mechanical_input") == SECTION, label + "：截面参数与本轮定义不一致")
    helper.require(isinstance(config.get("pairs"), dict) and bool(config["pairs"]), label + "：必须保留实际显式孔配对")
    if config.get("selected_hole_ids") is not None:
        helper.require(set(config["pairs"]) == set(config["selected_hole_ids"]), label + "：显式选孔与配对不一致")
    config_path = report_path.parent / "config.json"
    if config_path.is_file():
        helper.require(json.loads(config_path.read_text("utf-8-sig")) == config, label + "：来源config.json与报告配置不一致")
    filename = source_filename(report, "mechanical_stl")
    helper.require(filename.lower().endswith(".stl"), label + "：机械来源不是STL")
    mesh = samples / "stl-original" / filename
    helper.require(mesh.is_file(), label + "：STL样件缺失")
    digest = helper.sha256(mesh)
    helper.require(report["sources"]["mechanical_stl"].get("sha256") == digest
                   and report["panel"].get("source_sha256") == digest, label + "：STL样件与原生来源报告指纹不一致")
    assembly_name = source_filename(report, "assembly", required=had_assembly)
    assembly = samples / "control-enclosure" / assembly_name if assembly_name else None
    if assembly is not None:
        helper.require(assembly.suffix.lower() == ".json" and assembly.is_file(), label + "：装配尺寸JSON缺失")
    helper.require(had_assembly == (assembly is not None), label + "：装配来源与检查配置不一致")
    return {"label": label, "source": report, "config": config, "source_report_sha256": helper.sha256(report_path),
            "stl_relative": mesh.relative_to(samples),
            "assembly_relative": assembly.relative_to(samples) if assembly else None}


def discover_cases(evidence, samples):
    reports = sorted(evidence.glob("[0-9][0-9]-*/检查结果.json"))
    helper.require(len(reports) == 10, "需要本轮十份已完成的STL原生来源报告（01至10）")
    helper.require({path.parent.name[:2] for path in reports} == {f"{number:02}" for number in range(1, 11)},
                   "STL原生来源报告编号须为01至10且不重复")
    return [resolve_case(report, samples) for report in reports]


def section_arguments(stl, level=-1.5, units=True):
    arguments = ["--stl", stl, "--section-axis", "z", "--section-mm", str(level), "--max-chord-error-mm", ".02"]
    if units:
        arguments.extend(["--stl-units", "mm"])
    return arguments


def reject_invalid_inputs(harness, inputs):
    """These EXE rejections never request a PCB and are not native-read cases."""
    mesh = inputs / "stl-original/normal-binary.stl"
    definitions = [
        ("negative-missing-units", section_arguments(mesh, units=False), ("--stl-units", "不能猜")),
        ("negative-coplanar-boundary", section_arguments(mesh, level=0), ("STL 截面",)),
        ("negative-open-mesh", section_arguments(inputs / "stl-original/open-mesh-binary.stl"), ("开边", "闭合网格")),
    ]
    outcomes = []
    for label, command, markers in definitions:
        returned = harness.invoke(label, command, expect_success=False)
        diagnostic = returned["diagnostic"]
        helper.require(all(marker in diagnostic for marker in markers), label + "：虽返回非零，但未给出预期输入拒绝原因")
        if label == "negative-coplanar-boundary":
            helper.require("不在网格内部" in diagnostic or "共面" in diagnostic, label + "：未明确拒绝表面/共面截面")
        outcomes.append({"case": label, "exit_code": returned["exit_code"], "expected_rejection": True,
                         "actual_frozen_exe_rejection": True, "actual_frozen_exe_native_read": False,
                         "native_project_requested": False, "diagnostic_reason_matched": True})
    return outcomes


def run(args):
    runtime, samples = args.runtime.resolve(), ROOT / "samples"
    evidence, output = args.native_evidence.resolve(), args.output.resolve()
    helper.require(runtime.is_dir() and (runtime / "BoardShellCLI.exe").is_file(), "--runtime须为含BoardShellCLI.exe的完整运行目录")
    helper.require(Path(args.cli).is_file(), "--cli指定的EDA程序不存在")
    helper.require(args.timeout > 0, "命令超时必须大于零")
    helper.require(not any(contained(output, parent) for parent in (runtime, samples, evidence)), "输出目录不能放入运行包、样件或原生来源证据目录内")
    helper.require(not output.exists() or (output.is_dir() and not any(output.iterdir())), "选择新的空输出目录；不覆盖历史证据")
    cases = discover_cases(evidence, samples)
    helper.require((samples / NORMAL_PROJECT).is_file(), "正常原生工程样件缺失")
    if args.preflight_only:
        print(json.dumps({"preflight_only": True, "native_read_performed": False,
                          "version_expected": VERSION, "cases": [{"case": item["label"], "stl": item["stl_relative"].as_posix(),
                          "assembly": item["assembly_relative"].as_posix() if item["assembly_relative"] else None,
                          "selected_pairs": len(item["config"]["pairs"])} for item in cases]}, ensure_ascii=False, indent=2))
        return
    before_runtime, before_samples = helper.tree_hashes(runtime), helper.tree_hashes(samples)
    output.mkdir(parents=True, exist_ok=True)
    harness = helper.Harness(output / "isolated-cwd/app/BoardShellCLI.exe", Path(args.cli), output, args.timeout)
    app, inputs = harness.cwd / "app", harness.cwd / "inputs"
    shutil.copytree(runtime, app, ignore=shutil.ignore_patterns(".runtime", "__pycache__"))
    for relative in ("control-board-family/normal", "stl-original", "control-enclosure"):
        shutil.copytree(samples / relative, inputs / relative)
    before_inputs, before_copied_app = helper.tree_hashes(inputs), helper.tree_hashes(app)
    summary = {"schema": "board-shell-v03-stl-package-regression/1", "version": VERSION, "passed": False,
               "checked_local": datetime.now().astimezone().isoformat(timespec="seconds"),
               "execution": "Copied frozen EXE; isolated cwd and fresh native read per case; source Python only recomputes exported JSON offline",
               "scope": "Same-host local digital validation; no physical assembly, original-CAD accuracy, fabrication or cross-machine claim",
               "executable": {"filename": "BoardShellCLI.exe", "sha256": helper.sha256(runtime / "BoardShellCLI.exe")},
               "removed_environment": list(REMOVED_ENVIRONMENT), "development_python_path_removed": True,
               "same_host_only": True, "cases": [], "negative_cases": [], "calls": harness.calls}
    current_case = "copy-inputs"
    try:
        with development_environment_removed():
            for case in cases:
                label, source = case["label"], case["source"]
                current_case = label
                config_path = harness.cwd / (label + "-config.json")
                config_path.write_text(json.dumps(case["config"], ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
                target = output / label
                command = ["--project", inputs / NORMAL_PROJECT, "--pcb", source["pcb"]["pcb_id"],
                           *section_arguments(inputs / case["stl_relative"]), "--config", config_path, "--output", target]
                if case["assembly_relative"] is not None:
                    command.extend(["--assembly", inputs / case["assembly_relative"]])
                returned = harness.invoke(label, command)
                report_path, html_path = target / "检查结果.json", target / "检查报告.html"
                helper.require(report_path.is_file() and html_path.is_file(), label + "：缺少完整JSON/HTML报告")
                report = json.loads(report_path.read_text("utf-8-sig"))
                result = report["result"]
                helper.require(str(report.get("software", "")).endswith(VERSION), label + "：运行包版本不符")
                helper.require(returned.get("result") == result, label + "：EXE标准输出与落盘报告不一致")
                for field in ("rows", "assembly", "status", "passed", "outline", "outline_passed", "outline_violations", "board_overrun", "mechanical_issues"):
                    helper.require(result.get(field) == source["result"].get(field), label + "：与原生来源结果不一致：" + field)
                helper.require(report["config"].get("pairs") == case["config"]["pairs"], label + "：显式孔配对被改变")
                helper.require(report["config"].get("selected_hole_ids") == case["config"].get("selected_hole_ids"), label + "：显式选孔被改变")
                helper.require(report["panel"]["source_sha256"] == helper.sha256(inputs / case["stl_relative"]), label + "：报告STL指纹不符")
                helper.require(report["pcb"].get("pcb_id") == EXPECTED_PCB and bool(report["pcb"].get("source_files")), label + "：缺少明确原生PCB与读取快照指纹")
                for field in ("source_files", "source_sha256"):
                    helper.require(report["pcb"].get(field) == source["pcb"].get(field), label + "：原生工程指纹与来源记录不一致：" + field)
                helper.require(check_geometry(report["pcb"], report["panel"], report["config"]) == result, label + "：导出JSON不能全对象复算")
                summary["cases"].append({"case": label, "exit_code": 0, "status": result["status"],
                    "actual_frozen_exe_native_read": True, "matches_source_native_numeric_result": True, "json_recomputed_equal": True,
                    "explicit_pairs_preserved": True, "selected_pairs": len(result["rows"]),
                    "stl_sample": case["stl_relative"].as_posix(), "assembly_sample": case["assembly_relative"].as_posix() if case["assembly_relative"] else None,
                    "source_report_sha256": case["source_report_sha256"],
                    "report_directory": label, "eda_version": report["pcb"].get("eda_version")})
            current_case = "negative-input-checks"
            if not args.skip_negative:
                summary["negative_cases"] = reject_invalid_inputs(harness, inputs)
        summary["passed"] = True
    except Exception as exc:
        summary["failure"] = {"case": current_case, "type": type(exc).__name__, "message": "Regression incomplete; consult the local command diagnostics"}
        raise
    finally:
        summary["input_files_unchanged"] = before_inputs == helper.tree_hashes(inputs)
        summary["original_samples_unchanged"] = before_samples == helper.tree_hashes(samples)
        summary["original_runtime_unchanged"] = before_runtime == helper.tree_hashes(runtime)
        summary["copied_runtime_unchanged"] = before_copied_app == helper.tree_hashes(app)
        summary["native_source_reports_unchanged"] = all(helper.sha256(evidence / case["label"] / "检查结果.json") == case["source_report_sha256"] for case in cases)
        summary["passed"] = summary["passed"] and all(summary[key] for key in
            ("input_files_unchanged", "original_samples_unchanged", "original_runtime_unchanged", "copied_runtime_unchanged", "native_source_reports_unchanged"))
        (output / "package-regression-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False)+"\n",encoding="utf-8")
    helper.require(summary["passed"], "运行包或样件发生变化；未通过不可变输入检查")
    print("PASS: copied v0.3 frozen EXE, ten fresh native STL cases, source row/assembly match and full JSON recomputation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True, help="完整运行目录（含BoardShellCLI.exe）")
    parser.add_argument("--native-evidence", type=Path, default=ROOT / "evidence/v0.3-stl-native-regression")
    parser.add_argument("--output", type=Path, default=ROOT / "evidence/v0.3-package-clean-regression")
    parser.add_argument("--cli", default="E:/电脑软件/lceda-pro/lceda-pro.exe")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--skip-negative", action="store_true", help="仅十个原生工况；跳过独立无PCB的拒绝输入检查")
    parser.add_argument("--preflight-only", action="store_true", help="只核对来源输入与配置，不启动EXE/EDA，不创建输出目录")
    run(parser.parse_args())


if __name__ == "__main__":
    main()
