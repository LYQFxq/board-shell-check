"""Repeatable local CAD scan / plan / verification commands."""
import argparse
import json
from pathlib import Path

from . import __version__
from .core import ValidationError
from .layout_export import write_bundle,replay_bundle
from .layout_reuse import output_allowed
from .layout_project import open_plan,assess,baseline,make_plan
from .layout_solve import solve
from .module_import import inspect_module
from .module_library import catalog,read_catalog


def main(argv,root):
    parser=argparse.ArgumentParser(prog="BoardShellCheckCLI layout",description="本地元件排布、底图、试件和复核")
    cmd=parser.add_subparsers(dest="command",required=True)
    scan=cmd.add_parser("scan",help="只读提取几何候选，不自动判定圆形用途")
    scan.add_argument("model",type=Path)
    scan.add_argument("--axis",choices=list("xyz"),default="z")
    scan.add_argument("--depth",type=float,help="DXF 向内深度 mm")
    replay=cmd.add_parser("verify",help="重新生成并逐字节对比已导出的方案包")
    replay.add_argument("folder",type=Path)
    replay.add_argument("--review",type=Path,help="两版共壳复核目录")
    replay.add_argument("--project",type=Path,help="从可移动工程重读两版共壳依据")
    run=cmd.add_parser("run",help="校核或搜索并导出独立结果目录")
    which=run.add_mutually_exclusive_group(required=True)
    which.add_argument("--sample",choices=["lid","seven","triad","thermal"])
    which.add_argument("--plan",type=Path)
    which.add_argument("--project",type=Path,help="包含元件与复核依据的 .bscproj 工程")
    run.add_argument("--review",type=Path,help="两版共壳复核目录")
    run.add_argument("--library",type=Path,help="模板可指定自建元件 JSON 库，已存快照优先")
    run.add_argument("--output",type=Path,required=True)
    run.add_argument("--auto",action="store_true",help="在允许范围内搜索实际位置")
    run.add_argument("--pick",type=int,choices=(1,2,3))
    run.add_argument("--piece",help="要试打的元件实例编号")
    run.add_argument("--modes",choices=["panel","frame","both"])
    run.add_argument("--thickness",type=float,default=2.4)
    args=parser.parse_args(argv)
    path=Path(root)/"samples"/"layout"
    project=None
    try:
        if getattr(args,"project",None):
            from .design_project import open_project
            if args.review or getattr(args,"library",None):
                raise ValidationError("工程自带复核依据和元件快照，不能同时指定目录或元件库。")
            project=open_project(args.project)
            if not project.plan:
                raise ValidationError("空工程请先放置元件。")
            if project.scene["kind"]=="dual":
                args.review=project.scene.proof.path.parent
        payload=dict(version=__version__,units="mm")
        if args.command=="scan":
            payload.update(scan=inspect_module(args.model,args.axis,args.depth))
        elif args.command=="verify":
            result=replay_bundle(args.folder,args.review,expected_plan=project.plan if project else None)
            payload.update(verified=True,passed=result["passed"],issues=len(result["issues"]))
        else:
            if args.pick and not args.auto:
                raise ValidationError("--pick 需配合 --auto 使用。")
            if args.modes and not args.piece:
                raise ValidationError("--modes 需指定 --piece 元件编号。")
            lib={} if project else read_catalog(path/"modules.json")
            if args.library:
                extra=read_catalog(args.library)
                if {i.upper() for i in extra}&{k.upper() for k in lib}:
                    raise ValidationError("扩展库编号与内置库重复，请换编号。")
                lib.update(extra)
            source=path/(args.sample+".json") if args.sample else args.plan
            review=args.review or (path/"dual" if args.sample in ("lid","triad","thermal") else None)
            scene,plan=(project.scene,project.plan) if project else open_plan(source,lib,review)
            if review and scene["kind"]!="dual":
                raise ValidationError("这个方案使用自由内腔，不能同时指定 --review。")
            before=assess(scene,plan)
            payload["initial_issues"]=len(before["issues"])
            if args.auto:
                parts=catalog(plan["parts"])
                search=solve(scene,parts,plan["placements"],plan["rules"],plan["step"],cooling=plan["cooling"])
                payload["search"]=search
                n=(args.pick or 1)-1
                if len(search["options"])<=n:
                    raise ValidationError(search["reason"] or "没有该序号的可用方案。")
                rows=search["options"][n]["placements"]
                plan=make_plan(scene,parts,rows,plan["rules"],plan["step"],plan["cooling"],
                               plan.get("baseline") or baseline(plan),plan.get("reuse"))
            modes=("panel","frame") if args.modes=="both" else (args.modes or "panel",) if args.piece else ()
            write_bundle(scene,plan,args.output,args.piece,modes,args.thickness)
            r=assess(scene,plan)
            payload.update(passed=r["passed"],issues=r["issues"],reserve=r["reserve"],changes=len(r["changes"]),
                           cooling=r["cooling"],placements=r["placements"],scene=scene["kind"])
        if args.command in ("verify","run"):
            active=result if args.command=="verify" else r
            payload["mechanical_passed"]=active["passed"]
            payload["passed"]=payload["output_allowed"]=output_allowed(active)
            if "reuse" in active:
                payload["reuse"]=active["reuse"]
            thermal=(active["cooling"] or {}).get("thermal") or {}
            payload["thermal_status"]=thermal.get("status","not_evaluated")
            if thermal:
                payload["speed_pct"]=thermal["settings"]["speed_pct"]
                payload["slow_risk"]=thermal.get("slow_risk")
            payload["physical_test"]="pending"
        print(json.dumps(payload,ensure_ascii=False,allow_nan=False))
    except (OSError,ValueError,RuntimeError) as exc:
        parser.error(str(exc))
    finally:
        if project:
            project.close()
