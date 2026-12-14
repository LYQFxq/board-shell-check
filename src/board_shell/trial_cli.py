"""Offline trial commands for repeatable tests and headless desktop automation."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .trial import Hole, inspect_part, inspect_dxf
from .trial_export import save, replay
from .trial_link import from_review, design
from .trial_wall import SIDES


def main(argv):
    parser = argparse.ArgumentParser(prog="BoardShellCheckCLI trial", description="按所选孔位生成一件试打骨架或框选原件")
    parser.add_argument("mode", choices=("scan","frame","upright","crop","replay"))
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--stl", type=Path)
    source.add_argument("--dxf", type=Path)
    source.add_argument("--review", type=Path, help="通过复核的共壳导出目录")
    parser.add_argument("--units", choices=("mm","cm","inch","m"))
    parser.add_argument("--axis", choices=("x","y","z"))
    parser.add_argument("--level", type=float)
    parser.add_argument("--select", nargs="+", help="如 P1 P3 或 H1 H3")
    parser.add_argument("--point", action="append", type=float, nargs=3, metavar=("U","V","D"))
    parser.add_argument("--side", choices=SIDES)
    parser.add_argument("--span", type=float, nargs=2)
    parser.add_argument("--post-height", type=float)
    parser.add_argument("--post-diameter", type=float)
    parser.add_argument("--solid-wall", action="store_true")
    parser.add_argument("--wall-holes", nargs="*", help="仅保留指定立板圆孔，例如 V2。不写此项时保留全部")
    parser.add_argument("--box", type=float, nargs=6, metavar=("X0","Y0","Z0","X1","Y1","Z1"))
    parser.add_argument("--allow-split", action="store_true")
    for name in ("rim","web","thickness","compensation"):
        parser.add_argument("--"+name, type=float)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args(argv)
    make = args.mode in ("frame","upright")
    settings = {k:getattr(args,k) for k in ("rim","web","thickness","compensation") if getattr(args,k) is not None}
    if bool(args.stl) != bool(args.units) or (not args.stl and (args.axis or args.level is not None)):
        parser.error("读取 STL 必须显式指定 --units，关联共壳时使用已复核截面与单位。")
    if not make and (args.select or args.point or settings):
        parser.error("孔号、手工孔和骨架尺寸仅用于 frame 或 upright。")
    if args.mode != "upright" and (args.side or args.span or args.solid_wall or args.wall_holes is not None
                                   or args.post_height is not None or args.post_diameter is not None):
        parser.error("立板选项仅适用于 upright。")
    if (args.mode=="crop") != bool(args.box) or (args.allow_split and not args.box):
        parser.error("crop 需要 --box 指定 6 个坐标，剖开孔需明确 --allow-split。")
    if (args.mode=="replay") != bool(args.record):
        parser.error("replay 需要 --record trial.json。")
    if (make or args.mode=="crop") and not args.output:
        parser.error("生成实体请指定 --output 新目录。")
    if args.mode=="scan" and args.output:
        parser.error("scan 在控制台显示识别信息，不写文件。")
    try:
        part = (from_review(args.review) if args.review else inspect_dxf(args.dxf) if args.dxf else
                inspect_part(args.stl, args.units, args.axis or "z", args.level) if args.stl else None)
        if args.mode=="scan":
            if not part:
                parser.error("scan 需要 --stl、--dxf 或 --review。")
            report = dict(axis=part.axis, level_mm=part.level, holes=[asdict(h) for h in part.holes],
                          bounds_mm=part.bounds, notes=part.notes, suggested=part.suggested,
                          selection_hint=part.selection_hint)
        else:
            if make:
                points = [Hole(f"M{i}", *values) for i,values in enumerate(args.point or (),1)]
                if args.mode=="upright":
                    settings.update(side=args.side or "front", span=args.span, lighten=not args.solid_wall,
                                  wall_holes=args.wall_holes)
                    for key in ("post_height","post_diameter"):
                        if getattr(args,key) is not None:
                            settings[key]=getattr(args,key)
                trial = design(part, args.mode, args.select, points, **settings)
            elif args.mode=="crop":
                trial = design(part, "crop", box=args.box, allow_split=args.allow_split)
            else:
                trial = replay(part, args.record)
            if args.output:
                save(part, trial, args.output)
            report = trial.report
        print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, OSError, ArithmeticError) as exc:
        parser.error(str(exc))
