"""Exercise a packaged BoardShellCLI.exe from an isolated working directory.

This harness may run from the source checkout, but every EDA read and geometry
check under test is performed by the specified EXE.  It never imports the EDA
bridge or calls read_project itself.  The source DXF reader only constructs the
sample's explicit named H1..H4 correspondences; it does not calculate results.

Example:
  python scripts/package_regression.py --exe <BoardShellCLI.exe> \
    --samples <copied-samples-directory> --output <new-evidence-directory>

No EDA session is opened by importing this module or by using --help.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.core import read_dxf


class PackageRegressionError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise PackageRegressionError(message)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def tree_hashes(path):
    return {p.relative_to(path).as_posix(): sha256(p)
            for p in sorted(Path(path).rglob("*")) if p.is_file()}


def decode_output(raw):
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode("utf-8", errors="replace")


def parse_json(stdout, label):
    try:
        value = json.loads(stdout)
    except json.JSONDecodeError:
        raise PackageRegressionError(label + "：打包程序未返回完整 JSON，详见本地命令日志。") from None
    require(isinstance(value, dict), label + "：JSON 顶层必须为对象。")
    return value


def find_project(samples, folder):
    projects = sorted((samples / folder).glob("*.eprj3"))
    require(len(projects) == 1, folder + " 样件目录必须且仅能包含一个 .eprj3。")
    return projects[0]


def make_named_config(pcb, panel):
    """Original sample specification: Hn maps to DXF layer Hn, never best-fit."""
    expected_names = {"H1", "H2", "H3", "H4"}
    holes = pcb.get("holes", [])
    require(len(holes) == 4 and {h.get("name") for h in holes} == expected_names,
            "原生样件必须返回四个唯一命名的 H1、H2、H3、H4 安装孔。")
    require(len({h.get("id") for h in holes}) == 4 and all(h.get("id") for h in holes),
            "原生安装孔编号必须存在且唯一。")
    by_layer = {}
    for hole in panel["holes"]:
        require(hole["layer"] not in by_layer, "DXF 同名孔图层不唯一，不能生成明确配对。")
        by_layer[hole["layer"]] = hole["id"]
    require(expected_names <= set(by_layer), "DXF 缺少 H1 至 H4 同名安装孔图层。")
    areas = [a for a in panel["areas"] if a["layer"] == "PCB_AREA"]
    require(len(areas) == 1, "DXF 必须包含唯一 PCB_AREA 允许安装范围。")
    return {"area_id": areas[0]["id"],
            "pairs": {h["id"]: by_layer[h["name"]] for h in holes},
            "origin_x": 0, "origin_y": 0, "rotation_deg": 0,
            "tolerance_mm": .30, "edge_tolerance_mm": .01}


class Harness:
    def __init__(self, exe, eda_cli, output, timeout):
        self.exe = exe
        self.eda_cli = eda_cli
        self.output = output
        self.timeout = timeout
        self.cwd = output / "isolated-cwd"
        self.cwd.mkdir()
        self.private = output / "private-runtime"
        self.private.mkdir()
        self.calls = []

    def invoke(self, label, args, expect_success=True):
        require(label not in {c["label"] for c in self.calls}, "测试命令标签重复。")
        call_dir = self.private / label
        call_dir.mkdir()
        command = [str(self.exe), "--cli", str(self.eda_cli),
                   "--workspace", str(call_dir / "eda-snapshots"), *map(str, args)]
        # A frozen EXE must resolve its own bundled Python and resources. The
        # development checkout is not supplied as PYTHONPATH or working dir.
        env = os.environ.copy()
        for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
            env.pop(key, None)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        env["PYTHONNOUSERSITE"] = "1"
        (call_dir / "command.json").write_text(
            json.dumps({"argv": command, "cwd": str(self.cwd),
                        "source_python_environment_removed": True}, ensure_ascii=False, indent=2), "utf-8")
        print("[" + label + "] 运行指定打包 EXE", flush=True)
        try:
            completed = subprocess.run(command, cwd=self.cwd, env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       timeout=self.timeout, check=False,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
        except subprocess.TimeoutExpired as exc:
            (call_dir / "stdout.txt").write_bytes(exc.stdout or b"")
            (call_dir / "stderr.txt").write_bytes(exc.stderr or b"")
            self.calls.append({"label": label, "timed_out": True})
            raise PackageRegressionError(label + "：打包程序超时，详见本地命令日志。") from None
        (call_dir / "stdout.txt").write_bytes(completed.stdout)
        (call_dir / "stderr.txt").write_bytes(completed.stderr)
        stdout, stderr = decode_output(completed.stdout), decode_output(completed.stderr)
        self.calls.append({"label": label, "exit_code": completed.returncode,
                           "expected_success": expect_success})
        if expect_success:
            require(completed.returncode == 0, label + "：打包程序异常退出，详见本地命令日志。")
            return parse_json(stdout, label)
        require(completed.returncode != 0, label + "：无效输入未被拒绝，打包程序错误地返回成功。")
        return {"exit_code": completed.returncode, "diagnostic": stdout + "\n" + stderr}


def verify_case(label, result):
    rows = result.get("rows", [])
    require(len(rows) == 4, label + "：结果必须包含四个安装孔。")
    require({r.get("name") for r in rows} == {"H1", "H2", "H3", "H4"}, label + "：结果孔名不完整。")
    if label == "01-normal":
        require(result.get("passed") is True and all(r.get("passed") is True for r in rows),
                "正常样件未全部通过。")
        require(max(result["board_overrun"].values()) <= .01, "正常样件板框出现意外越界。")
    elif label == "02-h3-offset":
        failed = [r for r in rows if r.get("passed") is False]
        require(result.get("passed") is False and len(failed) == 1 and failed[0]["name"] == "H3",
                "H3 偏移例必须且只能判定 H3 超差。")
        require(abs(failed[0]["dx"] - 2) < .01 and abs(failed[0]["dy"]) < .01,
                "H3 偏移量与约 +2 mm 的样件定义不符。")
        require(max(result["board_overrun"].values()) <= .01, "H3 偏移例板框不应发生越界。")
    else:
        require(result.get("passed") is False and all(r.get("passed") is True for r in rows),
                "板框越界例应四孔通过、总结果不通过。")
        require(abs(result["board_overrun"]["right"] - 1) < .01,
                "板框越界例右侧越界量应约 1 mm。")
        require(max(result["board_overrun"][side] for side in ("left", "bottom", "top")) <= .01,
                "板框越界例出现了非预期方向的越界。")


def read_check_report(case_dir, response, initial_geometry):
    report_path = case_dir / "检查结果.json"
    require(report_path.is_file() and (case_dir / "检查报告.html").is_file(), "打包程序没有生成完整的 JSON 与 HTML 报告。")
    report = json.loads(report_path.read_text("utf-8-sig"))
    require(report.get("result") == response.get("result"), "打包程序 stdout 与落盘报告的计算结果不一致。")
    for field in ("pcb_id", "holes", "outline", "source_files", "source_sha256", "hole_scope", "component_count"):
        require(report.get("pcb", {}).get(field) == initial_geometry.get(field),
                "完整检查与事先显式读取的 PCB 几何/指纹不一致：" + field)
    require(bool(report["pcb"].get("source_files")), "报告缺少原生读取快照逐文件指纹。")
    return report


def run(options):
    exe, samples, output = options.exe.resolve(), options.samples.resolve(), options.output.resolve()
    require(exe.is_file() and exe.suffix.lower() == ".exe", "--exe 必须是存在的打包 .exe 文件。")
    require(samples.is_dir(), "--samples 必须是存在的独立样件目录。")
    require(output != samples and samples not in output.parents, "证据输出目录不能位于被检查的 samples 目录内。")
    require(not output.exists() or (output.is_dir() and not any(output.iterdir())),
            "证据输出目录必须为空，避免将旧证据误认成当前结果。")
    require(options.timeout > 0, "命令超时秒数必须大于零。")
    eda_cli = Path(options.cli).resolve()
    require(eda_cli.is_file(), "--cli 指定的 EDA 程序不存在。")
    projects = {name: find_project(samples, name) for name in ("baseline", "h3-offset")}
    for name in ("normal.dxf", "narrow.dxf"):
        require((samples / "panels" / name).is_file(), "samples/panels 缺少所需底板样件。")
    before = tree_hashes(samples)
    exe_hash = sha256(exe)
    output.mkdir(parents=True, exist_ok=True)
    harness = Harness(exe, eda_cli, output, options.timeout)
    summary = {"schema": "board-shell-check/package-regression-1", "passed": False,
               "checked_local": datetime.now().astimezone().isoformat(timespec="seconds"),
               "executable": {"filename": exe.name, "sha256": exe_hash},
               "execution": "指定打包 EXE，独立 cwd，移除源码 Python 环境；每次调用重新原生读取",
               "scope": "同机本地打包程序回归；不代表异机兼容、物理装配或实体打样验收",
               "cases": [], "negative_and_repeat_checks": [], "commands": harness.calls}
    normal_record = None
    try:
        for label, project_folder, panel_name in (
            ("01-normal", "baseline", "normal.dxf"),
            ("02-h3-offset", "h3-offset", "normal.dxf"),
            ("03-board-overrun", "baseline", "narrow.dxf"),
        ):
            project, panel_path = projects[project_folder], samples / "panels" / panel_name
            listing = harness.invoke(label + "-list", ["--project", project])
            require(listing.get("pcb_id") is None, label + "：列举阶段不得隐式选择 PCB。")
            pcbs = listing.get("pcbs", [])
            require(len(pcbs) == 1 and pcbs[0].get("id"), label + "：本组原创样件应只有一个可选 PCB。")
            pcb_id = pcbs[0]["id"]
            geometry = harness.invoke(label + "-geometry", ["--project", project, "--pcb", pcb_id])
            require(geometry.get("pcb_id") == pcb_id, label + "：明确选择的 PCB 没有被正确读取。")
            panel = read_dxf(panel_path)
            config = make_named_config(geometry, panel)
            case_dir = output / label
            case_dir.mkdir()
            config_path = case_dir / "config.json"
            config_path.write_text(json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")
            response = harness.invoke(label + "-check", ["--project", project, "--pcb", pcb_id,
                "--dxf", panel_path, "--config", config_path, "--output", case_dir])
            result = response.get("result", {})
            verify_case(label, result)
            report = read_check_report(case_dir, response, geometry)
            require(report.get("sources", {}).get("dxf", {}).get("sha256") == sha256(panel_path),
                    label + "：DXF 报告指纹与被测样件不一致。")
            record = {"case": label, "passed": True, "actual_packaged_native_read": True,
                      "project_sample": project.relative_to(samples).as_posix(), "panel_sample": panel_name,
                      "pcb_id": pcb_id, "eda_version": geometry.get("eda_version"),
                      "explicit_name_pairs": {h["name"]: h["name"] for h in geometry["holes"]},
                      "report_directory": label, "result": result}
            summary["cases"].append(record)
            if label == "01-normal":
                normal_record = (project, panel_path, pcb_id, config_path, result, report["pcb"])

        project, panel_path, pcb_id, config_path, normal_result, normal_pcb = normal_record
        repeat_dir = output / "04-repeat-normal"
        repeat = harness.invoke("04-repeat-normal-check", ["--project", project, "--pcb", pcb_id,
            "--dxf", panel_path, "--config", config_path, "--output", repeat_dir])
        require(repeat.get("result") == normal_result, "相同输入重复执行得到不同的校核结果。")
        repeated_report = json.loads((repeat_dir / "检查结果.json").read_text("utf-8-sig"))
        for field in ("pcb_id", "holes", "outline", "source_files", "source_sha256"):
            require(repeated_report["pcb"].get(field) == normal_pcb.get(field),
                    "相同输入重复执行的几何或指纹不一致：" + field)
        summary["negative_and_repeat_checks"].append({"check": "same-input-repeat", "passed": True,
            "result_equal": True, "native_geometry_equal": True, "snapshot_fingerprints_equal": True,
            "note": "不比较报告生成时间；比较完整校核结果、原生几何和快照指纹。"})

        wrong_dir = output / "05-wrong-pcb"
        wrong_id = "0000000000000000-not-a-pcb"
        wrong = harness.invoke("05-wrong-pcb-check", ["--project", project, "--pcb", wrong_id,
            "--dxf", panel_path, "--config", config_path, "--output", wrong_dir], expect_success=False)
        require(any(token in wrong["diagnostic"] for token in ("所选 PCB", "PCB 已不存在", "不同的 PCB")),
                "错误 PCB 返回非零，但未确认是因 PCB 选择错误而拒绝；不能把其它运行故障认作通过。")
        require(not (wrong_dir / "检查结果.json").exists(), "错误 PCB 仍生成了检查结果，可能静默选择了其它 PCB。")
        summary["negative_and_repeat_checks"].append({"check": "wrong-pcb-rejected", "passed": True,
            "exit_code": wrong["exit_code"], "expected_error_confirmed": True,
            "no_result_report": True, "did_not_silently_select_first_pcb": True})

        missing_input = output / "negative-inputs" / "missing-pcb-association"
        missing_input.mkdir(parents=True)
        broken_project = missing_input / project.name
        shutil.copyfile(project, broken_project)
        missing_dir = output / "06-missing-association"
        missing = harness.invoke("06-missing-association-check", ["--project", broken_project, "--pcb", pcb_id,
            "--dxf", panel_path, "--config", config_path, "--output", missing_dir], expect_success=False)
        require("关联" in missing["diagnostic"] and ("缺少" in missing["diagnostic"] or "缺失" in missing["diagnostic"]),
                "缺失关联文件返回非零，但未确认是关联文件缺失所致。")
        require(not (missing_dir / "检查结果.json").exists(), "缺失关联文件仍生成了检查结果。")
        summary["negative_and_repeat_checks"].append({"check": "missing-pcb-association-rejected", "passed": True,
            "exit_code": missing["exit_code"], "expected_error_confirmed": True, "no_result_report": True})
        summary["passed"] = True
    except Exception as exc:
        summary["failure"] = str(exc) if isinstance(exc, PackageRegressionError) else (
            type(exc).__name__ + "：运行未完成，请查看 private-runtime 中的本地命令日志。")
        raise
    finally:
        after = tree_hashes(samples)
        summary["input_files_unchanged"] = before == after
        summary["input_sha256_before"] = before
        summary["input_sha256_after"] = after
        summary["executable_unchanged"] = exe_hash == sha256(exe)
        summary["passed"] = summary["passed"] and summary["input_files_unchanged"] and summary["executable_unchanged"]
        (output / "package-regression-summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")
    require(summary["input_files_unchanged"], "回归期间源样件文件指纹发生变化。")
    require(summary["executable_unchanged"], "回归期间被测打包程序文件发生变化。")
    print("PASS：打包 EXE 三例原生读取、重复结果一致、错误 PCB 与缺关联拒绝，源样件指纹不变。", flush=True)
    return summary


def main():
    parser = argparse.ArgumentParser(description="在独立工作目录中回归指定打包 BoardShellCLI.exe，包含三例和原生负例。")
    parser.add_argument("--exe", required=True, type=Path, help="独立包内的 BoardShellCLI.exe")
    parser.add_argument("--samples", required=True, type=Path, help="独立包的 samples 目录，含 baseline/h3-offset/panels")
    parser.add_argument("--output", required=True, type=Path, help="新的空证据目录，不能位于 samples 内")
    parser.add_argument("--cli", default="E:/电脑软件/lceda-pro/lceda-pro.exe", help="官方 EDA CLI 程序")
    parser.add_argument("--timeout", type=int, default=180, help="每次打包 EXE 调用超时秒数，默认 180")
    options = parser.parse_args()
    try:
        run(options)
    except (PackageRegressionError, OSError, ValueError) as exc:
        print("打包回归未通过：" + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
