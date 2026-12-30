"""Build the public, offline monitoring-box examples from synthetic inputs only."""
import argparse
from base64 import b64encode
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))

from board_shell import DESKTOP_BUILD
from board_shell.assembly_choices import demo_job
from board_shell.plan_pack import export_plan, replay_plan


GOALS = {"minimal": "少改动", "margin": "留余量", "cooling": "散热片空间"}
REPORT = {"原始预检.json", "方案对比.html", "plan.json"}
GAUGES = {"试装预检.json", "支点纸样.html", "待测记录.csv",
          "support-map.stl", "spacer-gauge.stl", "stack-gauge.stl"}


def assemble(base):
    job, moves, height = demo_job()
    hot = replace(job, thermal=dict(job.thermal, watts="36"))
    conditions = (("18W", job, "trial_only"), ("36W", hot, "blocked"), ("密闭", job, "measure"))
    data, files = {"cases": {}}, {}
    for goal, label in GOALS.items():
        for mode, sample, status in conditions:
            path = Path("试装样例")/label/mode
            folder = base/path
            folder.parent.mkdir(parents=True, exist_ok=True)
            result = export_plan(sample, moves, folder, goal=goal, other_height=height, sealed=mode == "密闭")
            trial = mode == "18W"
            expected = REPORT | GAUGES if trial else REPORT
            if ({p.name for p in folder.iterdir()} != expected or result != replay_plan(folder)
                    or result["status"] != status or result["selected"] != goal
                    or result["can_export_gauge"] is not trial or result["physical"] != "pending"
                    or result["thermal_verified"] is not False or result["production_ready"] is not False):
                raise ValueError(f"{label} {mode} 报告、试件或实测状态不符")
            for name in expected:
                files[(path/name).as_posix()] = (folder/name).read_bytes()
            choice = next(c for c in result["choices"] if c["goal"] == goal)
            if trial:
                original = json.loads(files[(path/"原始预检.json").as_posix()])["input"]
                change, = result["changes_review"]["moved"]
                if (change["ref"] != "S2" or change["from_mm"] != [49, 34] or
                        change["to_mm"][0] != 49 or change["before_nearest"] != "JP2.2"
                        or change["after_nearest"] != "J2.1" or result["changes_review"]["fixed"] != ["S1"]):
                    raise ValueError("练习的板图基准已变，请重新核对导览图")
                # An Edge window opened from disk can ignore the suggested name of a file: URL.
                # Offer exactly the verified trial bytes with a plan-specific download name.
                downloads = {f: b64encode(files[(path/f).as_posix()]).decode("ascii")
                             for f in GAUGES if f.endswith((".csv", ".stl"))}
                data["cases"][goal] = dict(name=label, item=choice, move=change, ids={}, downloads=downloads)
                data.update(head=original["spots"][1]["d"], offset=original["offset"], extra=original["extra"],
                            marks=[q for q in original["plate"]["marks"] if 42 < q["x"] < 59 and 26 < q["y"] < 39],
                            heat=result["heat"]["nominal"])
            elif choice != data["cases"][goal]["item"]:
                raise ValueError("固定尺寸时，工况变化不应悄悄改变试装方案")
            elif mode == "36W":
                if result["blockers"] != ["airflow"]:
                    raise ValueError("风量不足时应停止出件")
                data["hot"] = result["heat"]["nominal"]
            elif result["missing"] != ["sealed_test"] or result["heat"]["nominal"] is not None:
                raise ValueError("密闭盒需另测")
            data["cases"][goal]["ids"][mode] = result["identity"]
    if len({i for row in data["cases"].values() for i in row["ids"].values()}) != 9:
        raise ValueError("不同工况不能混用同一个方案编号")
    page = Path(__file__).with_name("trial_examples.html").read_text(encoding="utf-8")
    if page.count("@@DATA@@") != 1 or page.count("@@VERSION@@") != 1:
        raise ValueError("请复核导览模板")
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).replace("<", "\\u003c")
    page = page.replace("@@DATA@@", payload).replace("@@VERSION@@", DESKTOP_BUILD)
    files["先看这里.html"] = page.encode("utf8")
    return files


def build():
    with TemporaryDirectory() as temp:
        files = assemble(Path(temp))
    # Fixed ZIP metadata keeps repeated builds on the same toolchain comparable.
    output = BytesIO()
    with ZipFile(output, "w") as package:
        for filename, data in sorted(files.items()):
            info = ZipInfo(filename)
            info.create_system = 0
            info.external_attr = 32
            package.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="另存为新的 ZIP 文件")
    path = parser.parse_args().output
    if path.suffix.lower() != ".zip" or path.exists() or path.is_symlink():
        parser.error("请使用尚不存在的 .zip 文件名。")
    try:
        body = build()
        with path.open("xb") as stream:
            stream.write(body)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print("已生成合榫试装样例。解压后打开「先看这里.html」。")


if __name__ == "__main__":
    main()
