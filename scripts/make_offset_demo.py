"""Create a disposable EDA-native hole-offset demo and verify a fresh reopen.

Example (from source root):
  python scripts/make_offset_demo.py --eda <lceda-pro.exe> \
    --project samples/baseline/四孔测试.eprj3 --output work/demo-offset --hole H3 --dx 2

The input project stays read-only. No account/network/mode APIs are called.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from board_shell.core import ValidationError
from board_shell.eda import _CLI, _file_hashes, _snapshot_project, read_project


def run(options):
    project = Path(options.project).resolve()
    output = Path(options.output).resolve()
    if output == project.parent or project.parent in output.parents:
        raise ValidationError("输出目录必须位于输入工程文件夹之外，不能修改原工程或其子目录。")
    if output in project.parents:
        raise ValidationError("输出目录不能包含输入工程目录。请选择全新的独立输出位置。")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValidationError("输出目录已存在且非空。为保留原有数据，请选择全新目录。")
    destination = Path(options.json).resolve() if options.json else output / "offset-demo-result.json"
    if destination.suffix.lower() != ".json":
        raise ValidationError("验证输出必须使用 .json 扩展名，不能覆盖工程或其它类型文件。")
    if destination == project.parent or project.parent in destination.parents:
        raise ValidationError("验证 JSON 不能写入原始输入工程目录。请选择输出副本或独立证据目录。")
    if destination.exists():
        raise ValidationError("验证 JSON 已存在。请使用新的证据文件名以保留既有记录。")
    dx = float(options.dx)
    if not math.isfinite(dx) or dx == 0:
        raise ValidationError("--dx 必须是非零的有限毫米数。")
    work_dir = Path(options.work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="offset-demo-", dir=work_dir))
    initial_hashes = _file_hashes(project)
    snapshot, source_name, _ = _snapshot_project(project, run_dir)
    output.mkdir(parents=True, exist_ok=True)
    shutil.copytree(snapshot.parent, output, dirs_exist_ok=True)
    copied_project = output / source_name
    progress = lambda status: print(status, file=sys.stderr, flush=True)
    listing = read_project(options.eda, copied_project, work_dir=run_dir / "before-list", progress=progress)
    pcb_id = options.pcb
    if pcb_id is None:
        if len(listing["pcbs"]) != 1:
            choices = ", ".join(f'{p["name"]} ({p["id"]})' for p in listing["pcbs"])
            raise ValidationError("工程含多块 PCB，必须通过 --pcb 明确指定编号：" + choices)
        pcb_id = listing["pcbs"][0]["id"]
    elif not any(p["id"] == pcb_id for p in listing["pcbs"]):
        raise ValidationError("--pcb 编号不在副本工程内。")
    before = read_project(options.eda, copied_project, pcb_id, run_dir / "before-read", progress)
    matching = [h for h in before["holes"] if h.get("name") == options.hole]
    if len(matching) != 1:
        raise ValidationError("--hole 必须唯一匹配受支持的独立圆形 NPTH 安装孔。")
    target = matching[0]
    mutation_dir = run_dir / "native-mutation"
    mutation_dir.mkdir()
    cli = _CLI(options.eda, mutation_dir)
    session_id = None
    mutation = None
    try:
        progress("在独立输出副本中通过原生 EDA API 移动目标孔并保存…")
        opened = cli.run(["open", "--path", copied_project, "--headless", "true"])
        if not isinstance(opened, dict) or not opened.get("sessionId"):
            raise ValidationError("EDA 没有返回副本修改会话编号。")
        session_id = str(opened["sessionId"])
        payload = {"pcb_id": pcb_id, "hole_name": options.hole, "dx_mm": dx,
                   "expected_x_mm": target["x"], "expected_y_mm": target["y"]}
        mutation = cli.run(["invoke", "--session", session_id, "--code-file",
                            Path(__file__).resolve().parent / "js" / "change_hole.js",
                            "--args", json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                            "--timeout", "45000"], timeout=55)
        if not isinstance(mutation, dict) or mutation.get("saved") is not True:
            raise ValidationError("EDA 未确认副本已保存。")
    finally:
        if session_id is not None:
            cli.run(["session", "close", "--session", session_id, "--destroy", "true"], timeout=30)
    progress("关闭修改会话后，从磁盘副本重新打开并校验…")
    after = read_project(options.eda, copied_project, pcb_id, run_dir / "after-reopen", progress)
    old_holes = {h["id"]: h for h in before["holes"]}
    new_holes = {h["id"]: h for h in after["holes"]}
    if old_holes.keys() != new_holes.keys():
        raise ValidationError("重新打开后安装孔集合发生变化，不能认定为仅移动目标孔。")
    comparisons = []
    for hole_id, old in old_holes.items():
        new = new_holes[hole_id]
        delta_x, delta_y = new["x"] - old["x"], new["y"] - old["y"]
        is_target = hole_id == target["id"]
        unchanged = max(abs(delta_x), abs(delta_y), abs(new["diameter"] - old["diameter"])) <= .00001
        if not is_target and not unchanged:
            raise ValidationError("其它安装孔发生变化，演示未通过仅目标孔修改校验。")
        if is_target and (abs(delta_x - dx) > .002 or abs(delta_y) > .00001 or
                          abs(new["diameter"] - old["diameter"]) > .00001):
            raise ValidationError("目标孔的实际位移与预期不符，或 Y/孔径发生变化。")
        comparisons.append({"name": old["name"], "target": is_target,
                            "before_x_mm": old["x"], "before_y_mm": old["y"],
                            "after_x_mm": new["x"], "after_y_mm": new["y"],
                            "actual_dx_mm": delta_x, "actual_dy_mm": delta_y,
                            "unchanged": unchanged})
    outline_unchanged = (len(before["outline"]) == len(after["outline"]) and
                         all(abs(a - b) <= .00001 for p, q in zip(before["outline"], after["outline"])
                             for a, b in zip(p, q)))
    if not outline_unchanged:
        raise ValidationError("板框发生变化，演示未通过仅目标孔修改校验。")
    input_unchanged = initial_hashes == _file_hashes(project)
    if not input_unchanged:
        raise ValidationError("原始输入文件的指纹变化，停止生成成功声明，请核对输入。")
    evidence = {"schema": "board-shell-offset-demo/1", "operation": "EDA 原生副本修改、保存、关闭、重新打开验证",
                "eda_version": after["eda_version"], "project_name": source_name,
                "pcb_id": pcb_id, "hole": options.hole, "intended_dx_mm": dx,
                "input_unchanged": True, "saved_and_reopened": True,
                "outline_unchanged": True, "only_target_hole_moved": True,
                "holes": comparisons, "before_source_files": before["source_files"],
                "after_source_files": after["source_files"],
                "native_grid_comparison_tolerance_mm": .002,
                "note": "实际位移由保存、关闭、重开后的原生坐标相减计算；EDA 网格量化可能使实际值与设定值相差约 0.0012 mm。"}
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
    return evidence


def main():
    parser = argparse.ArgumentParser(description="只在独立副本中通过 EDA 原生 API 移动安装孔，并保存重开验证。")
    parser.add_argument("--eda", required=True, help="lceda-pro.exe 路径")
    parser.add_argument("--project", required=True, help="输入 .eprj3（保持只读）")
    parser.add_argument("--output", required=True, help="新的独立输出目录，已存在非空则拒绝")
    parser.add_argument("--pcb", help="PCB 编号；多 PCB 工程必须指定")
    parser.add_argument("--hole", default="H3", help="唯一安装孔名称，默认 H3")
    parser.add_argument("--dx", type=float, default=2, help="X 位移毫米数，默认 +2")
    parser.add_argument("--work-dir", default="work/offset-demo-runs", help="本地诊断目录")
    parser.add_argument("--json", help="可分享验证 JSON 路径；默认输出副本内 offset-demo-result.json")
    options = parser.parse_args()
    try:
        run(options)
    except (ValidationError, OSError, ValueError) as exc:
        print("样件生成未通过：" + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
