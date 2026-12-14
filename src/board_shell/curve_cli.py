"""Explicit offline STL selection, paired-board and manual envelope checks."""
import argparse
import json
from pathlib import Path
from .curve_study import analyse, read_boxes, replay, save
from .parts import inventory, select_part, export_part


def main(argv):
    parser = argparse.ArgumentParser(prog="BoardShellCLI curve",description="曲面试装 · 单个闭合曲面壳")
    commands = parser.add_subparsers(dest="action",required=True)
    for name, title in (("parts","列出共边曲面壳"), ("extract","取出指定分件，保留原坐标"),
                        ("check","包络与壳体校核，导出离线报告"), ("replay","按记录重新计算")):
        p = commands.add_parser(name, help=title, description=title)
        p.add_argument("--stl",type=Path,required=True)
        if name != "replay":
            p.add_argument("--units",choices=("mm","cm","m","inch"),required=True)
        if name in ("check","extract"):
            p.add_argument("--part",type=int,required=name=="extract",help="分件列表中的序号")
            p.add_argument("--sha",help="原 SHA-256，防止分件发生变化")
            p.add_argument("--output",type=Path,required=name=="extract",help="新文件（分件）或新目录（报告）")
        if name in ("check","replay"):
            p.add_argument("--review",type=Path,help="已复核的共壳目录或 review.json")
        if name=="check":
            p.add_argument("--boxes",type=Path,help="毫米包络清单，如 samples/curved/palm.json")
            p.add_argument("--gap",type=float,default=.3,help="每面外扩预留 mm")
            p.add_argument("--shift",type=float,nargs=3,default=(0.,0.,0.),help="包络统一平移 XYZ，单位 mm")
        if name=="replay":
            p.add_argument("--record",type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "parts":
            data = inventory(args.stl,args.units)
        elif args.action == "extract":
            data = export_part(select_part(args.stl,args.units,args.part,args.sha),args.output)
        elif args.action == "check":
            items = read_boxes(args.boxes) if args.boxes else ()
            if not items and args.review is None:
                parser.error("请用 --boxes 或 --review 指定需校核的几何。")
            result = analyse(args.stl,args.units,part=args.part,expected_sha=args.sha,items=items,
                             review=args.review,gap=args.gap,shift=args.shift)
            if args.output:
                save(result,args.output)
            data = result.report
        else:
            data = replay(args.stl,args.record,args.review).report
        print(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2))
    except (ValueError,OSError,ArithmeticError) as exc:
        parser.error(str(exc))
