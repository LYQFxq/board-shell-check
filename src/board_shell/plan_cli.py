"""Offline entry point for plan comparison, print templates and exact replay."""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path

from .assembly_choices import GOALS, demo_job
from .input_guard import check_destination
from .joint_plan import Travel
from .plan_pack import export_plan, replay_plan
from .prescreen import um
from .reuse_sheet import load_job


def _run(p, args, argv):
    if args.check:
        if len(argv) != 2:
            p.error("请单独使用 plan --check 方案目录。")
        return replay_plan(args.check)
    if not args.output:
        p.error("请用 --output 指定尚不存在的输出目录。")
    if args.sealed and args.flow is not None:
        p.error("密闭壳不使用风量估算。")
    if args.demo:
        job, moves, other = demo_job()
    else:
        check_destination(args.output, (args.record,))
        job, moves, other = load_job(args.record), (), None
    if args.lock:
        moves = ()
    if args.move:
        moves = tuple(Travel(ref, direction, um(mm, "行程", positive=True)/1000)
                      for ref, direction, mm in args.move)
    if args.other_height is not None:
        other = args.other_height
    if args.keep_sink:
        other = None
    changes = {key: value for key, value in (("watts", args.power), ("rise", args.rise),
               ("flow", args.flow)) if value is not None}
    if changes:
        data = {k: v for k, v in job.thermal.items() if k in ("watts", "rise", "flow")}
        job = replace(job, thermal=dict(data, **changes))
    return export_plan(job, moves, args.output, goal=args.goal, other_height=other, sealed=args.sealed)


def main(argv):
    p = argparse.ArgumentParser(prog="plan", allow_abbrev=False,
                                description="比较支点位置、隔套、散热片与风量，输出独立试装资料。")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--demo", action="store_true", help="自制样例，允许 S2 向下 4 mm，其他最高件 16.6 mm")
    mode.add_argument("--record", type=Path, help="合榫保存的预检 JSON。默认锁定支点与散热片")
    mode.add_argument("--check", type=Path, help="从原始记录复算并逐件核对结果目录")
    motion = p.add_mutually_exclusive_group()
    motion.add_argument("--move", nargs=3, action="append", metavar=("S2", "down", "4"),
                        help="指定一个自由支点、方向和最大毫米数，至多两次。方向 right/left/up/down/all")
    motion.add_argument("--lock", action="store_true", help="锁定所有支点")
    sinks = p.add_mutually_exclusive_group()
    sinks.add_argument("--other-height", help="确认散热组件为当前最高件，给出其余元件的最大高度 mm，允许换片")
    sinks.add_argument("--keep-sink", action="store_true", help="只用原组件")
    p.add_argument("--power", help="整机发热 W")
    p.add_argument("--rise", help="允许进出风温升 K")
    p.add_argument("--flow", help="装机有效风量 m³/h")
    p.add_argument("--sealed", action="store_true", help="密闭盒，跳过通风计算")
    p.add_argument("--goal", choices=GOALS, default="margin", help="选择要复核的方案")
    p.add_argument("--output", type=Path, help="新建报告目录，父目录应已存在")
    args = p.parse_args(argv)
    try:
        result = _run(p, args, argv)
    except (ValueError, OSError, RuntimeError) as exc:
        p.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    if result["blockers"]:
        return 3
    return 0 if result["can_export_gauge"] else 4
