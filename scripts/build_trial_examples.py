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


def field_exercises(target):
    """The portable app and the public sample ZIP use the same self-checked records."""
    from board_shell.field_check import demo_case, demo_lid_case, demo_readings, read_case
    from board_shell.field_pack import export_path, export_temperatures, replay
    from board_shell.plan_pack import plan_id
    from board_shell.temperature_compare import blank_rows, Protocol

    target.mkdir()
    guide = {}
    for phase, case, original, trial, cut in (
            ("board", demo_case()[0], "01-装板受阻", "02-左筋退让", 2.),
            ("lid", demo_lid_case(), "03-合盖受阻", "04-折边退让", 2.7)):
        before = export_path(case, target/original)
        after = export_path(case, target/trial, adopt=cut)
        if (before != replay(target/original) or after != replay(target/trial)
                or after["before"] != before["before"] or not before["sample"] or before["production_ready"]
                or not before["before"]["final_clear"] or after["after"]["status"] != "clear"):
            raise ValueError("复查练习的原状和试改不对应")
        end = read_case((target/trial/"试改输入.json").read_bytes())
        hit = before["before"]["stages"][phase]["first_contact"]
        def boxes(scene):
            return {part.name: asdict(part) for part in scene.boxes}
        guide[phase] = dict(hit=hit, stroke=case.scene.stroke, clearance=case.scene.clearance,
                            plate=[case.scene.height,case.scene.thickness], base=boxes(case.scene),
                            changed=boxes(end.scene)[case.limit.name], moving_face=case.limit.name,
                            cut=cut, minimum=before["suggested_mm"],
                            gap=after["after"]["stages"][phase]["closest"]["min_gap_mm"])
    for sealed, measured, blank in ((False, "05-通风温升", "07-通风空表"),
                                    (True, "06-密闭温升", "08-密闭空表")):
        p, rows = demo_readings(demo_case(sealed=sealed)[1])
        hot = export_temperatures(p, rows, target/measured)
        identity = plan_id(b"hesun-empty-form", dict(sealed=sealed))
        empty = export_temperatures(Protocol(identity, sealed=sealed), blank_rows(), target/blank)
        if (hot != replay(target/measured) or empty != replay(target/blank) or not hot["sample"]
                or empty["sample"] or empty["status"] != "pending" or hot["production_ready"]
                or hot["surface"]["differences_k"] != [-5, -6, -7]
                or (hot["air"] is None) != sealed):
            raise ValueError("测温练习、空表或复算内容有误")
        if not sealed:
            guide["heat"] = {k: hot[k] for k in ("surface", "air")}
    # Use the verified bytes for downloads even if the browser ignores
    # download attributes on file:// links. Keep relative links as fallback.
    downloads = ("02-左筋退让/局部退让.dxf", "04-折边退让/局部退让.dxf",
                 "07-通风空表/温升记录.csv", "08-密闭空表/温升记录.csv")
    guide["downloads"] = {name: b64encode((target/name).read_bytes()).decode("ascii")
                           for name in downloads}
    (target/"练习.html").write_bytes(render("trial_field.html", guide))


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
    exercises = base/"装入与温升"
    field_exercises(exercises)
    for file in exercises.rglob("*"):
        if file.is_file():
            files[file.relative_to(base).as_posix()] = file.read_bytes()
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
    outputs = parser.add_mutually_exclusive_group(required=True)
    outputs.add_argument("--output", type=Path, help="另存为新的 ZIP 文件")
    outputs.add_argument("--field-dir", type=Path, help="仅构建便携版装入与温升练习，指定新目录")
    args = parser.parse_args()
    if args.field_dir is not None:
        try:
            field_exercises(args.field_dir)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        print("合榫装入与温升练习已复算。")
        return
    path = args.output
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
