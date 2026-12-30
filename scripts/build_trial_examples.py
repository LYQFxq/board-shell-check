"""Build the public, offline monitoring-box examples from synthetic inputs only."""
import argparse
from base64 import b64encode
from dataclasses import asdict, replace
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


def render(name, data):
    page = Path(__file__).with_name(name).read_text(encoding="utf-8")
    if page.count("@@DATA@@") != 1 or page.count("@@VERSION@@") != 1:
        raise ValueError("请复核导览模板")
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).replace("<", "\\u003c")
    page = page.replace("@@DATA@@", payload).replace("@@VERSION@@", DESKTOP_BUILD)
    return page.encode("utf8")


def clearance_files(base, job):
    """Replay the same-centre exercise from saved files, including the untouched baseline."""
    from board_shell.mcp_tools import Files, invoke
    from board_shell.reuse_sheet import save_job

    folder = base/"同孔位试验"
    folder.mkdir()
    s1, s2 = job.spots
    job = replace(job, spots=(s1, replace(s2, y=31.75)))
    plate = job.plate
    order = replace(plate, outline=plate.outline[2:] + plate.outline[:2],
                    holes=plate.holes[::-1], marks=plate.marks[::-1])
    wider = replace(plate, marks=tuple(replace(m, u=.9) if m.ref == "J2.1" else m
                                       for m in plate.marks))
    files = Files(base/"samples", folder)
    records = {}
    for label, p in (("原记录", plate), ("重排", order), ("加宽", wider)):
        path = folder/(label + ".json")
        save_job(replace(job, plate=p), path)
        records[path.name] = path.read_bytes()

    a, b, c = ("local:" + name for name in records)
    movement = dict(support="S2", direction="down", maximum_mm=.05)
    requests = [
        ("compare_boards", dict(before=a, after=b, aligned=True)),
        ("compare_boards", dict(before=a, after=c, aligned=True)),
        ("compare_boards", dict(before=a, after=c)),
        ("check_board", dict(board_id=a)),
        ("check_board", dict(board_id=c)),
        ("compare_installations", dict(board_id=a, use_saved_conditions=True)),
        ("compare_installations", dict(board_id=b, use_saved_conditions=True)),
        ("compare_installations", dict(board_id=c, use_saved_conditions=True)),
        ("compare_installations", dict(board_id=c, use_saved_conditions=True, first_move=movement)),
        ("check_board", dict(board_id=c, support="S2", dy_mm=-.05)),
        ("check_board", dict(board_id=c)),
    ]
    replies = [invoke(name, files, args) for name, args in requests]
    if (records != {p.name: p.read_bytes() for p in folder.iterdir()} or replies[4] != replies[10]
            or replies[2]["changed_centres"] is not None or replies[2]["support_changes"]
            or replies[5]["choices"] != replies[6]["choices"] or len(plate.holes) != 4
            or any((r["outline"], r["mounting_holes"], r["matched_centres"], r["changed_centres"])
                   != ("沿用", "沿用", 20, 0) for r in replies[:2])):
        raise ValueError("四孔示例的对齐、记录顺序或复查结果异常")

    rows = []
    for p, spot_id, option, status in zip(
            (plate, order, wider, wider), (3, 3, 4, 9), replies[5:9],
            ("trial_only", "trial_only", "blocked", "trial_only")):
        point = replies[spot_id]["supports"][1]
        mark, = (m for m in p.marks if m.ref == "J2.1")
        if (option["status"] != status or option["thermal_verified"] or option["production_ready"]
                or option["files_written"] or point["nearest"] != mark.ref or point["support"] != "S2"
                or point["projection_clear"] != (status == "trial_only")):
            raise ValueError("复查图中的 S2 与计算结果不一致")
        rows.append(dict(mark=asdict(mark), spot=point, status=status))
    others = [asdict(m) for m in plate.marks if m.ref != "J2.1" and 42 < m.x < 59 and 26 < m.y < 39]
    data = dict(rows=rows, others=others, offset=job.offset, extra=job.extra,
                focus=dict(cx=51.21, cy=34.05, zoom=470))
    records["四孔复查.html"] = render("trial_clearance.html", data)
    records["核验结果.json"] = json.dumps(dict(requests=requests, replies=replies),
                                      ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")
    return {f"{folder.name}/{name}": content for name, content in records.items()}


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
    files["先看这里.html"] = render("trial_examples.html", data)
    files.update(clearance_files(base, job))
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
