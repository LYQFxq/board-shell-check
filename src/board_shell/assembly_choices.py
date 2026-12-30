"""Rank permitted movements and axial stacks. Do not infer heat transfer from height."""
from __future__ import annotations

from dataclasses import replace

from .core import ValidationError
from .joint_plan import Travel, compare_positions
from .reuse_sheet import practice
from .mcp_review import plane_row
from .rear_map import evaluate
from .prescreen import cooling, inventory, pair_options, um
from .retro_options import air


GOALS = {"minimal": "少改动", "margin": "留余量", "cooling": "散热片空间"}


def _dimensions(job, other_height):
    data = job.dims
    pairing = pair_options(data)
    if pairing.options.high is None:
        return None, []
    stack = um(data["stack"], "组件总高")
    current = um(job.installed, "现用架高", positive=True) if job.installed else None
    fixed = um(data["base"], "固定高度") if str(data.get("base", "")).strip() else None
    original = None if fixed is None or other_height is None else (stack - fixed) / 1000
    assemblies = [(original, stack, False)]
    if other_height is not None:
        floor = um(other_height, "其他最高件")
        if fixed is None or not str(data.get("sinks", "")).strip():
            raise ValidationError("换片前请填写固定高度、当前组件总高和裸片库存。")
        if floor > stack:
            raise ValidationError("其他最高件高于当前总高，请先确认原来的限高件。")
        for sink in inventory(data["sinks"], "裸散热片"):
            if sink != stack - fixed:
                assemblies.append((sink / 1000, max(sink + fixed, floor), True))

    reserve = um(data["margin"], "每侧预留")
    low = round(pairing.options.low * 1000)
    high = round(pairing.options.high * 1000)
    rows = []
    for sink, total, changed in assemblies:
        for row in pairing.options.rows:
            h = round(row.height * 1000)
            above, below = high + stack - total - h, h - low
            if min(above, below) < 0:
                continue
            rows.append(dict(height_mm=h / 1000, washer_mm=row.washer,
                             base_spacer_mm=round(row.height - row.washer, 3),
                             stack_mm=total / 1000, sink_mm=sink, sink_changed=changed,
                             height_changed=None if current is None else h != current,
                             height_delta_mm=None if current is None else (h-current) / 1000,
                             extra_lid_mm=above / 1000, extra_floor_mm=below / 1000,
                             top_mm=(above+reserve) / 1000, bottom_mm=(below+reserve) / 1000))
    summary = dict(minimum_mm=low / 1000, original_maximum_mm=high / 1000,
                   original_sink_mm=original, combinations=len(assemblies)*len(pairing.options.rows),
                   usable=len(rows))
    best_high = high + stack - min(total for _, total, _ in assemblies)
    support = next((row.height for row in pairing.options.rows
                    if round(row.height*1000) >= low), None)
    add = None if support is None else max(0, round(support*1000) - best_high) / 1000
    summary.update(best_maximum_mm=best_high / 1000, minimum_inner_add_mm=max(0, low-best_high)/1000,
                   stock_inner_add_mm=add, rescue_height_mm=support)
    return summary, rows


def _combine(goal, position, row):
    limits = ((position["margin_mm"], position["limited_by"]),
              (row["extra_lid_mm"], "上盖"), (row["extra_floor_mm"], "底部"))
    weakest, who = min(limits, key=lambda item: item[0])
    changes = position["shifted"] + int(bool(row["height_changed"])) + int(row["sink_changed"])
    return dict(position, **row, goal=goal, changes=changes, weakest_mm=weakest,
                plane_limited_by=position["limited_by"], limited_by=who)


def _rank(goal, choice):
    c = choice
    cost = (c["changes"], c["travel_mm"], abs(c["height_delta_mm"] or 0), c["washer_mm"])
    if goal == "minimal":
        return (*cost, -c["weakest_mm"])
    robust = (-c["weakest_mm"], *cost, -(c["sink_mm"] or 0))
    return (-(c["sink_mm"] or 0), *robust) if goal == "cooling" else robust


def _heat(job, sealed, blockers, missing):
    if type(sealed) is not bool:
        raise ValidationError("请确认外壳是否密闭。")
    value = cooling(job.thermal)
    budget = None if sealed or value is None else value.air
    output = dict(kind="sealed" if sealed else "vented", nominal=budget, doubled=None,
                  capacity_w=None, surface_rise_k=value.surface_rise if value else None,
                  point=value.point if value else "")
    if budget is None:
        missing.append("sealed_test" if sealed else "power_rise")
        return output
    q = budget.get("measured_m3h")
    if q is None:
        missing.append("effective_flow")
    else:
        output["capacity_w"] = budget["power_w"] * q / budget["required_m3h"]
        if budget["status"] == "short":
            blockers.append("airflow")
    if budget["power_w"] <= 50000:
        output["doubled"] = air(2 * budget["power_w"], budget["rise_k"], q)
    return output


def plan_job(job, travels=(), *, other_height=None, sealed=False):
    """Only consider alternative sinks when the operator supplies the other-part limit."""
    positions = compare_positions(job, travels)
    current = [plane_row(s, c, job.extra) for s, c in zip(
        job.spots, evaluate(job.plate, job.spots, job.offset, job.extra))]
    axial, rows = _dimensions(job, other_height) if job.dims else (None, [])
    choices = []
    if rows and positions["usable"]:
        for goal in GOALS:
            position = positions["least" if goal == "minimal" else "widest"]
            choices.append(min((_combine(goal, position, row) for row in rows),
                               key=lambda c: _rank(goal, c)))
    blockers, missing = [], []
    if not job.plate.complete:
        missing.append("plane_coverage")
    if not positions["usable"]:
        if positions["pending"]:
            missing.append("pending_hole")
        else:
            blockers.append("travel")
    if axial is None:
        missing.append("dimensions")
    elif not rows:
        blockers.append("stack")
    heat = _heat(job, sealed, blockers, missing)
    return dict(positions=positions, current=current, choices=choices, axial=axial, heat=heat,
                known_height=bool(job.installed), other_height_mm=None if other_height is None
                else um(other_height, "其他最高件") / 1000,
                blockers=blockers, missing=missing, thermal_verified=False,
                can_export_gauge=bool(choices and not blockers and not missing),
                status="blocked" if blockers else "measure" if missing else "trial_only",
                production_ready=False)


def demo_job():
    """Synthetic field exercise. Every number, including effective flow, is assumed."""
    old = practice()[1]
    dims = dict(old.dims, inner="27.3", stock="4 4.6 5 5.5 6 6.5", washers="",
                sinks="12 14 14.3 15 16")
    demo = replace(old, shell="监控盒试算", dims=dims, installed="6",
                   thermal=dict(watts="18", rise="10", flow="6"))
    return demo, (Travel("S2", "down", 4.),), "16.6"


def changed_job(job, choice):
    """Create an independent trial record. A different layout needs new measurements."""
    moves = {m["ref"]: m for m in choice["moves"]}
    spots = tuple(replace(s, x=moves[s.ref]["x_mm"], y=moves[s.ref]["y_mm"])
                  if s.ref in moves else s for s in job.spots)
    data = dict(job.dims, stack=str(choice["stack_mm"]))
    if choice["sink_changed"]:
        sink_stack = um(data["base"], "固定高度") + round(choice["sink_mm"]*1000)
        if sink_stack < um(data["stack"], "组件总高"):
            data.pop("base")
            data.pop("sinks")
    pair_options(data, str(choice["height_mm"]))
    checks = evaluate(job.plate, spots, job.offset, job.extra)
    if not all(c.usable for c in checks):
        raise ValidationError("当前坐标未通过支点复核，请重新比较。")
    heat = {k: v for k, v in job.thermal.items() if k in ("watts", "rise")}
    return replace(job, spots=spots, dims=data, installed=str(choice["height_mm"]), thermal=heat)
