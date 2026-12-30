"""Bounded fixture search in the board's front view. The input is never modified."""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import product
import math

from .core import ValidationError
from .rear_map import evaluate, probe


AXES = {"right": (1, 0), "left": (-1, 0), "up": (0, 1), "down": (0, -1)}


@dataclass(frozen=True)
class Travel:
    ref: str
    direction: str
    maximum: float


def _range(spots, travel):
    index = next((i for i, s in enumerate(spots) if s.ref == travel.ref), None)
    if index is None or spots[index].mounted:
        raise ValidationError("只能试移现有自由支点。已对准安装孔的支点保持原位。")
    if travel.direction not in (*AXES, "all"):
        raise ValidationError("请确认允许调整的方向。")
    limit = travel.maximum
    if type(limit) not in (int, float) or not .001 <= limit <= 5 or round(limit, 3) != limit:
        raise ValidationError("行程应为 0.001 至 5 mm，最多三位小数。")
    current = spots[index]
    distances = [v / 1000 for v in range(50, round(limit * 1000), 50)] + [limit]
    choices = [(0., current, "fixed")]
    for direction in (AXES if travel.direction == "all" else [travel.direction]):
        dx, dy = AXES[direction]
        for distance in distances:
            item = replace(current, x=round(current.x + distance * dx, 9),
                           y=round(current.y + distance * dy, 9))
            choices.append((distance, item, direction))
    return index, choices


def _choice(job, moved, moves):
    checks = evaluate(job.plate, moved, job.offset, job.extra)
    if not all(row.usable for row in checks):
        return None
    i = min(range(len(checks)), key=lambda j: checks[j].gap)
    return dict(moves=moves, shifted=len(moves),
                travel_mm=round(sum(m["shift_mm"] for m in moves), 3),
                margin_mm=round(checks[i].gap - job.extra, 9),
                limited_by=moved[i].ref, nearest=checks[i].nearest)


def compare_positions(job, travels):
    """Compare every permitted grid position, including the original and exact end."""
    if not job.plate or not job.spots:
        raise ValidationError("请先读板并设置支点。")
    if len(travels) > 2 or len({t.ref for t in travels}) != len(travels):
        raise ValidationError("可同时调整至多两个不同的自由支点。")
    evaluate(job.plate, job.spots, job.offset, job.extra)
    locked = tuple(s for s in job.spots if s.ref not in {t.ref for t in travels})
    fixed = evaluate(job.plate, locked, job.offset, job.extra)
    anchors = tuple((s.x, s.y, s.d, s.ref) for s in locked)
    fixed_gap = min((c.gap for c in fixed), default=math.inf)
    total = 1
    ranges = []
    for travel in sorted(travels, key=lambda t: t.ref):
        index, choices = _range(job.spots, travel)
        total *= len(choices)
        usable = []
        for distance, item, direction in choices:
            # The distance between two supports is symmetric. Compute only the moving
            # side against fixed supports, and check each moving pair separately below.
            row = probe(job.plate, item.x, item.y, item.d, job.offset, job.extra, others=anchors)
            if row.clear:
                usable.append((index, distance, item, direction, row.gap, bool(row.pending)))
        ranges.append(usable)
    found = pending = 0
    pending_fixed = any(c.pending for c in fixed)
    least = widest = None
    if all(c.clear for c in fixed):
        for group in product(*ranges):
            gap = min((e[4] for e in group), default=fixed_gap)
            if len(group) == 2:
                a, b = group[0][2], group[1][2]
                gap_ab = math.hypot(a.x - b.x, a.y - b.y) - (a.d + b.d)/2 - 2 * job.offset
                if gap_ab <= 1e-10 or gap_ab + 1e-10 < job.extra:
                    continue
                gap = min(gap, gap_ab)
            if pending_fixed or any(v[5] for v in group):
                pending += 1
                continue
            gap = min(gap, fixed_gap)
            found += 1
            cost = (sum(v[1] > 0 for v in group), round(sum(v[1] for v in group), 3))
            near_key = (*cost, -gap)
            far_key = (-gap, *cost)
            if least is None or near_key < least[0]:
                least = near_key, group
            if widest is None or far_key < widest[0]:
                widest = far_key, group

    def confirm(answer):
        if answer is None:
            return None
        moved = list(job.spots)
        moves = []
        for index, distance, item, direction, _, _ in answer[1]:
            moved[index] = item
            if distance:
                moves.append(dict(ref=item.ref, direction=direction, shift_mm=distance,
                                  x_mm=item.x, y_mm=item.y))
        choice = _choice(job, tuple(moved), moves)
        if choice is None:
            raise ValidationError("复核全部支点未通过，已停止推荐。请核对边界。")
        return choice

    return dict(tested=total, usable=found, pending=pending,
                least=confirm(least), widest=confirm(widest))
