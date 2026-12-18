"""CLI for the same work orders as the native page."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import json
import sys

from .bench import prepare, evaluate
from .bench_fit import blank, rebase, HEAD
from .bench_geometry import example
from .bench_record import export, load_json, replay, verify, STATE, DOCUMENT
from .core import ValidationError
from .design_project import open_project
from .layout_scene import review_scene
from .service_project import fingerprint


def edited_form(last, path):
    """The operator edits only the form in a copy of a verified work order."""
    copy = load_json(path)
    if not last or "form" not in copy or fingerprint(dict(copy, form=last["form"])) != fingerprint(last):
        raise ValidationError("读数来源与原工单不一致。请复制本次工单，只填副本的 form。")
    form = copy["form"]
    before = last["form"]
    if not isinstance(form, dict):
        raise ValidationError("工单读数必须为对象。")
    if before["boards"] != blank()["boards"] and any(
            before[k].strip() and before[k] != form.get(k) for k in HEAD):
        raise ValidationError("更换样件、材料或量具需新建工单，不能沿用旧读数。")
    return form


def run(args, root):
    with ExitStack() as stack:
        if args.project:
            project = stack.enter_context(open_project(args.project, scratch=args.scratch))
            base = prepare(project.scene, project.plan)
        else:
            folder = args.review or root/"samples/layout/dual"
            base = prepare(review_scene(folder.parent if folder.name=="review.json" and folder.is_file() else folder))
        if args.verify:
            return verify(base, args.verify)
        last = replay(base, args.resume) if args.resume else None
        settings = dict(last["result"]["settings"]) if last else example()
        if not last and (args.project or args.review):
            settings["rib"] = False
        form = last["form"] if last else blank()
        if args.settings:
            changes = load_json(args.settings)
            if any(k != "confirmed" and settings.get(k) != x for k, x in changes.items()):
                settings["confirmed"] = False
            settings.update(changes)
            if last:
                form = rebase(last["result"], evaluate(base, settings), form)
        if args.form:
            form = edited_form(last, args.form)
        return export(base, settings, form, args.output)


def main(argv, root):
    p = argparse.ArgumentParser(description="双板共壳装配复核；默认读取随包的离线双版样件")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--review", type=Path, help="双版资料目录或 review.json")
    source.add_argument("--project", type=Path, help="含双板资料的 .bscproj")
    p.add_argument("--scratch", type=Path, help="工程临时目录")
    act = p.add_mutually_exclusive_group(required=True)
    act.add_argument("--output", type=Path, help="新工单目录")
    act.add_argument("--verify", type=Path, help=f"重算并核对 {DOCUMENT}、报告和试件")
    p.add_argument("--resume", type=Path, help="原始工单 JSON")
    p.add_argument("--settings", type=Path, help="修改操作条件的 JSON 对象")
    p.add_argument("--form", type=Path, help="与 --resume 配合，只填原工单副本中的 form")
    args = p.parse_args(argv)
    if args.verify and (args.resume or args.settings or args.form):
        p.error("复算时不能更换读数、条件或来源工单。")
    if args.form and (not args.resume or args.settings):
        p.error("录入实测须指定 --resume 原工单，不能同时更换装配条件。")
    try:
        doc = run(args, root)
        r = doc["result"]
        summary = dict(operations=STATE[r["status"]], layout=r["mechanical"] if r["has_plan"] else None,
                       revision={level:sum(i["level"]==level for i in r["issues"]) for level in ("需改","待核")},
                       blocked={k:v["blocked"] for k,v in r["boards"].items()},
                       suggestion=doc["suggestion"], observations=doc["observations"], checksum=doc["checksum"])
        if sys.stdout:
            print(json.dumps(summary, ensure_ascii=False, allow_nan=False))
        return 0
    except (OSError, ValidationError) as exc:
        if sys.stderr:
            print(f"装配复核失败：{exc}", file=sys.stderr)
        return 2
