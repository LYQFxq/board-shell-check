"""BoardShellCLI adapt run / replay. 0 calculated, 2 invalid, 3 needs redesign or data."""
from __future__ import annotations

import csv
import json
from pathlib import Path
import sys

from .core import ValidationError
from .input_guard import check_destination
from .retro_board import SHAPES, pose, sample
from .retro_export import publish,replay
from .retro_input import native,read_board
from .retrofit import DECISIONS,METHODS,study


def execute(a,root):
    if a.command=="replay":
        return replay(a.stl,a.record)
    if not a.sample and not a.stl:
        raise ValidationError("请为实际 PCB 指定原壳 --stl。")
    source=a.stl or root/"samples"/"curved"/"dome.stl"
    check_destination(a.output,[source,a.board,a.profile,a.project])
    if a.output.exists():
        raise ValidationError("请指定新的 --output 目录。")
    model = a.board and a.board.suffix.lower() in (".obj",".zip",".stl")
    if a.blank and (not a.project or any((a.cli,a.profile,a.workspace))):
        raise ValidationError("只读裸板请用 --project --blank，无需 --cli、--workspace 或 --profile。")
    if a.mount_diameter is not None and not model and not a.blank:
        raise ValidationError("--mount-diameter 仅用于 OBJ、ZIP、裸板 STL 或 --blank 板形预检。")
    if not a.project and any((a.cli,a.profile,a.pcb,a.workspace,a.thickness!=1.6)):
        raise ValidationError("嘉立创工程专用参数请配合 --project 使用。")
    if not a.project and not model and a.z!=8.:
        raise ValidationError("--z 用于原生工程和三维板，请用 --shift 调整其它输入。")
    import hashlib
    def fingerprints():
        hashes=[]
        for path in (a.board,a.profile):
            if path and path.is_file():
                if path.stat().st_size>48*1024**2:
                    raise ValidationError("输入文件超过 48 MiB。")
                with path.open("rb") as stream:
                    hashes.append(hashlib.file_digest(stream,"sha256").digest())
        return hashes
    inputs=fingerprints()
    if a.blank:
        from .native_blank import read_blank
        from .eda import project_matches_snapshot
        data,pcb=read_blank(a.project,a.pcb,z=a.z,thickness=a.thickness,mount_diameter=a.mount_diameter)
    elif a.project:
        from .eda import read_project,project_matches_snapshot
        if not a.cli:
            raise ValidationError("原生工程需要 --cli 指定嘉立创 EDA 专业版程序。")
        from .windows_update import home_for
        pcb=read_project(a.cli,a.project,a.pcb,a.workspace or home_for(root)/".runtime"/"eda",read_single=True)
        data=native(pcb,a.profile,a.z,a.thickness)
    elif a.board:
        data=read_board(a.board,a.variant,z=a.z,mount_diameter=a.mount_diameter)
    else:
        data=sample(a.sample)
    if a.mode!="fixed" and (a.rotate or any(a.shift[:2])):
        raise ValidationError("手动旋转、XY 平移与自动对孔或居中不能同时使用。")
    data=pose(data,a.rotate,*a.shift)
    result=study(source,data,part=a.part,mode=a.mode,gap=a.gap,wall=a.wall,drop=a.drop,allow=not a.no_change,
                 frame=a.frame,avoid=a.avoid,pad=a.pad,sink_size=a.sink_size,module=a.module,power=a.power,rise=a.rise,flow=a.flow,hot=a.hot)
    if a.project and not project_matches_snapshot(a.project,pcb):
        raise ValidationError("工程已改变，请重读。")
    if fingerprints()!=inputs:
        raise ValidationError("板模型或尺寸表已变化，请重读。")
    publish(result,source,a.output)
    return result



def inventory(a):
    from .spacer_compare import compare, export_comparison, verify_comparison
    if a.command=="compare":
        if a.output.exists():
            raise ValidationError("请指定新的对比目录。")
        record=a.record.parent if a.record.is_file() else a.record
        if a.output.resolve().is_relative_to(record.resolve()):
            raise ValidationError("请将对比目录放在原换板方案外。")
        tolerance=dict(zip(("height","x","y","sink"),a.tolerance)) if a.tolerance else None
        result=compare(a.stl,replay(a.stl,a.record),spacers=a.spacers,floor_z=a.floor_z,
                       max_edits=a.max_edits,power=a.power,rise=a.rise,flow=a.flow,reserve=a.reserve,tolerance=tolerance)
        export_comparison(result,a.stl,a.output)
    else:
        result=verify_comparison(a.stl,a.record,a.comparison)
    r=result.report
    print(json.dumps(dict(**{k:r[k] for k in ("ranges","notes","alternative") if k in r},status=r["status"],selected_mm=r["selected_mm"],air=r["air"],
                          physical=r["physical"],rows=[{k:v[k] for k in ("spacer_mm","bottom_mm",
                          "edits","removed_mm3","blocked","worst") if k in v} for v in r["rows"]]),ensure_ascii=False,indent=2))
    return 0 if a.command=="verify-compare" or result.best else 3


def main(args,root):
    import argparse
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,"reconfigure"):
            stream.reconfigure(encoding="utf8")
    parser=argparse.ArgumentParser(prog="BoardShellCLI adapt",description="旧壳换板 · 单壳毫米 STL")
    cmds=parser.add_subparsers(dest="command",required=True)
    run=cmds.add_parser("run",help="试算、回读、另存试打件")
    sources=run.add_mutually_exclusive_group(required=True)
    sources.add_argument("--sample",choices=list(SHAPES))
    sources.add_argument("--board",type=Path,help="板位 JSON、共壳 review.json、嘉立创 OBJ/ZIP 或裸板 STL")
    sources.add_argument("--project",type=Path,help="嘉立创 EDA 专业版 .eprj3")
    run.add_argument("--stl",type=Path,help="原壳 STL，毫米")
    run.add_argument("--part",type=int)
    run.add_argument("--variant",choices=("A","B"),default="B")
    run.add_argument("--blank",action="store_true",help="只读文件夹工程的板框，配 --mount-diameter 筛选候选圆孔。未检查器件。")
    run.add_argument("--cli",type=Path)
    run.add_argument("--profile",type=Path,help="原生工程的尺寸 CSV、装配 JSON、同版 OBJ/ZIP")
    run.add_argument("--pcb")
    run.add_argument("--workspace",type=Path)
    run.add_argument("--z",type=float,default=8.,help="原生工程或三维板的板底 Z")
    run.add_argument("--mount-diameter",type=float,help="三维板安装孔径，±0.05 mm，默认不选孔")
    run.add_argument("--thickness",type=float,default=1.6)
    run.add_argument("--mode",choices=list(METHODS),default="fixed")
    run.add_argument("--rotate",type=int,choices=(0,90,180,270),default=0)
    run.add_argument("--shift",type=float,nargs=3,default=(0.,0.,0.))
    run.add_argument("--gap",type=float,default=1.)
    run.add_argument("--drop",type=float,default=0.,help="最大允许下移 mm，比较原位、半程和允许下限，默认不变")
    run.add_argument("--wall",type=float,default=.9)
    run.add_argument("--no-change",action="store_true",help="只验证原壳")
    run.add_argument("--module",type=float,nargs=3,help="附加模块长、宽、高")
    run.add_argument("--hot",help="发热元件位号")
    run.add_argument("--pad",type=float,nargs=4,metavar=("T","MIN","MAX","TOL"),
                     help="贴壳导热垫标称厚度 mm，最小与最大压缩百分比，总装配高度公差 ±mm，须配 --hot")
    run.add_argument("--sink-size",type=float,nargs=3,metavar=("W","D","H"),
                     help="散热片长、宽、总高（含导热界面），配合 --hot，比较 0° 和 90°")
    run.add_argument("--frame",action="store_true",help="保留原壳，试算绕开背面件的支架")
    run.add_argument("--avoid",type=float,nargs=4,action="append",metavar=("X","Y","W","D"),
                     help="支架禁入区，原壳坐标左下 X、Y 和宽、深，最多 12 块")
    run.add_argument("--power",type=float,help="总发热 W")
    run.add_argument("--rise",type=float,default=10.,help="温升限值 K")
    run.add_argument("--flow",type=float,help="实测有效风量 m³/h")
    run.add_argument("--output",type=Path,required=True)
    check=cmds.add_parser("replay",help="对照原始 STL 重算并核对所有生成物")
    check.add_argument("--record",type=Path,required=True)
    check.add_argument("--stl",type=Path,required=True)

    compare=cmds.add_parser("compare",help="固定孔位，比较库存隔套、底面间隙和风量")
    compare.add_argument("--stl",type=Path,required=True)
    compare.add_argument("--record",type=Path,required=True,help="原换板目录或 retrofit.json")
    compare.add_argument("--spacers",type=float,nargs="+",required=True,help="隔套高度列表 mm")
    compare.add_argument("--floor-z",type=float,required=True,help="底盖内表面最高点 Z，原壳坐标 mm")
    compare.add_argument("--max-edits",type=int,required=True,help="最多改动几处，0 不许改")
    compare.add_argument("--reserve",type=float,default=0.,help="在原预留上增加 mm")
    compare.add_argument("--power",type=float,required=True,help="总发热 W")
    compare.add_argument("--rise",type=float,required=True,help="允许空气温升 K")
    compare.add_argument("--flow",type=float,help="壳内有效风量 m³/h，未知时只给出缺项")
    compare.add_argument("--tolerance", type=float, nargs=4, metavar=("H","X","Y","S"),
                         help="锁定原壳。依次给隔套实高 ±、定位 X ±、定位 Y ±、散热片总高 +，单位 mm")
    compare.add_argument("--output",type=Path,required=True)
    verify=cmds.add_parser("verify-compare",help="复算全部隔套并核对报告和选定的试打件")
    verify.add_argument("--stl",type=Path,required=True)
    verify.add_argument("--record",type=Path,help="指定后同时复核原换板目录")
    verify.add_argument("--comparison",type=Path,required=True,help="对比目录或 compare.json")
    a=parser.parse_args(args)
    try:
        if a.command in ("compare","verify-compare"):
            return inventory(a)
        r=execute(a,Path(root)).report
    except (OSError,ValidationError,UnicodeError,csv.Error,ValueError,TypeError) as exc:
        print(str(exc),file=sys.stderr)
        return 2
    summary=DECISIONS[r["decision"]]
    if r["board"].get("blank") and not summary.startswith("仅裸板"):
        summary="仅裸板 · "+summary
    if r["air"]["status"]=="short":
        summary+=" · 风量不足"
    extra={}
    if r.get("frame"):
        extra["frame"]={k:v for k,v in r["frame"].items() if k in (
            "reason","size_mm","origin_mm","beam_mm","saved_pct","volume_mm3","clearance_mm")}
    if r.get("readiness"):
        from .cooling_section import heading
        summary=heading(r)
        extra.update(readiness=r["readiness"],sink=r["sink"])
    if r.get("contact"):
        from .contact_report import heading
        summary=heading(r)
        extra["contact"]={k:v for k,v in r["contact"].items() if k!="cut"}
    from .retro_report import pending_checks, pending_title
    summary=pending_title(r,summary)
    print(json.dumps(dict(decision=r["decision"],summary=summary,**extra,
                          before=r["before"]["counts"],after=r["after"]["counts"],
                          position=r["trials"][r["chosen"]-1],
                          mounts=r["mounts"],changes=r["changes"],missing=r["board"]["missing"],
                          air=r["air"],physical=r["physical"]),ensure_ascii=False,indent=2))
    if a.command=="replay":
        return 0
    if pending_checks(r):
        return 3
    if r.get("contact",{}).get("status")=="blocked":
        return 3
    if r.get("readiness",{}).get("blockers") or r["air"]["status"]=="short":
        return 3
    return 0 if r["decision"] in ("retain","relieve","frame") else 3
