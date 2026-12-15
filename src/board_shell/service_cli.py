"""Local CLI for a linked service-space study. No native writes or network."""
import argparse
import json
from pathlib import Path
import sys

from .core import ValidationError
from .curve_study import analyse,read_boxes
from .input_guard import read_object,check_destination
from .service import assess
from .service_export import save,replay
from .service_layout import suggested_zone
from .service_project import plan,read_zones,demo_zones
from .service_feedback import capture,save_note
from .module_library import fields


def _options(p):
    p.add_argument("--scan",type=float,nargs=3,metavar=("LOW","HIGH","STEP"),help="固定本次壳体，反查 B 版起点 终点 步长")
    p.add_argument("--move-b",type=float,default=0.,help="B 相对工程位置沿投影第一轴试移 mm")
    p.add_argument("--reserve",type=float,default=0.,help="窗边最低预留 mm，原生工作面有下限")
    p.add_argument("--extra",type=float,nargs=2,default=[0.,0.],help="窗口总加宽、加高 mm")
    p.add_argument("--changed-only",action="store_true",help="仅输出首次和有变化的试件")
    p.add_argument("--zones",type=Path,help="毫米试件区域清单")


def _parser():
    parser=argparse.ArgumentParser(prog="BoardShellCLI service",description="联动验证 · 直线操作空间与试件变更")
    commands=parser.add_subparsers(dest="action",required=True)
    for name,desc in (("demo","两版工程复核快照，自动试开监控壳副本"),("check","校核实际工作面与所选壳体"),
                      ("replay","使用原始输入和记录复算"),("note","复算后按明示来源记录试装值")):
        p=commands.add_parser(name,help=desc,description=desc)
        p.add_argument("--workspace",type=Path)
        p.add_argument("--baseline",type=Path,help="已对齐的单件毫米基准壳 STL")
        if name!="demo":
            p.add_argument("--stl",type=Path,required=True)
            p.add_argument("--review",type=Path,help="两版共壳复核目录或 review.json")
        if name in ("replay","note"):
            p.add_argument("--record",type=Path,required=True,help="service.json")
            if name=="note":
                p.add_argument("--entry",type=Path,required=True,help="显式指定来源和工艺的输入 JSON")
                p.add_argument("--output",type=Path,required=True,help="追加记录的目录")
        else:
            _options(p)
            p.add_argument("--output",type=Path,required=name=="demo",help="全新输出目录")
        if name=="check":
            p.add_argument("--units",choices=("mm","cm","m","inch"),required=True)
            p.add_argument("--boxes",type=Path)
            p.add_argument("--part",type=int)
            p.add_argument("--gap",type=float,default=.3)
            p.add_argument("--shift",nargs=3,type=float,default=(0.,0.,0.))
            p.add_argument("--ref",required=True)
            p.add_argument("--kind",choices=("face","tool","extract"),default="face")
            p.add_argument("--direction",default="-Y",help="--direction=-Y 或 +X 等六个正交方向")
            p.add_argument("--size",nargs=2,type=float,help="工具宽、高 mm")
            p.add_argument("--offset",nargs=2,type=float,default=[0.,0.],help="工具中心相对本体面中心的 UV 偏移")
            p.add_argument("--open-copy",action="store_true",help="在新副本上试切完整矩形通道，需 --output")
    return parser


def run(args,base):
    workspace=args.workspace or base/".runtime"/"service"
    if args.action in ("note","replay"):
        job=replay(args.stl,args.record,workspace,review=args.review,baseline=args.baseline)
        if args.action=="replay":
            return job.report
        if args.entry.stat().st_size>65536:
            raise ValidationError("输入超过 64 KB。")
        row=read_object(args.entry.read_bytes(),"试装录入")
        fields(row,("zone","metric","actual_mm","limit_mm","process","fit","origin","comment"))
        note=capture(job,row.get("zone"),row.get("metric"),row.get("actual_mm"),row.get("limit_mm"),
                     row.get("process"),row.get("fit"),origin=row.get("origin"),comment=row.get("comment",""))
        path=save_note(job,note,args.output)
        return dict(file=path.name,note=note)
    options=dict(reserve=args.reserve,move_b=args.move_b,extra=args.extra)
    if args.action=="demo":
        folder=base/"samples"/"curved"
        study=analyse(folder/"dome-clear.stl","mm",review=base/"samples"/"layout"/"dual")
        ref,opening="J1",True
        areas=read_zones(args.zones) if args.zones else demo_zones(folder)
    else:
        items=read_boxes(args.boxes) if args.boxes else ()
        study=analyse(args.stl,args.units,part=args.part,items=items,review=args.review,gap=args.gap,shift=args.shift)
        options.update(kind=args.kind,direction=args.direction,size=args.size,offset=args.offset)
        ref,opening=args.ref,args.open_copy
        current=assess(study,ref,**options)
        if not args.output:
            if opening or args.baseline or args.zones or args.changed_only:
                raise ValidationError("试开窗、裁切和改版比较需要 --output 全新目录。")
            if args.scan:
                from .service_sweep import scan
                return scan(study,ref,*args.scan,**current["settings"])
            return current
        areas=read_zones(args.zones) if args.zones else [suggested_zone(study,current)]
    if workspace.resolve().is_relative_to(args.output.resolve()):
        raise ValidationError("工作目录应位于导出目录外。")
    check_destination(args.output,[study.path,args.baseline,args.zones,getattr(args,"boxes",None)])
    job=plan(study,ref,workspace,open_copy=opening,baseline=args.baseline,zones=areas,**options)
    save(job,args.output,changed_only=args.changed_only,sweep=args.scan)
    return job.report


def main(argv):
    parser=_parser()
    args=parser.parse_args(argv)
    base=Path(sys.executable).resolve().parent if getattr(sys,"frozen",False) else Path(__file__).resolve().parents[2]
    try:
        print(json.dumps(run(args,base),ensure_ascii=False,allow_nan=False,indent=2))
    except (ValueError,OSError,ArithmeticError) as exc:
        parser.error(str(exc))
