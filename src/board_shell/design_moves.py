"""One free component, fixed neighbours, explicit grid. No inference between samples."""
from collections import Counter
from math import ceil, dist, floor

from .core import ValidationError
from .layout import EPS, TURNS, check, inspect_one, member, normal, projection
from .layout_project import assess
from .layout_cooling import screen
from .layout_reuse import compare, FixedPanel
from .layout_solve import _candidates
from .module_library import catalog


def _selected(plan, key):
    row = next((r for r in plan["placements"] if r["id"] == key), None)
    if row is None:
        raise ValidationError("请先选择要调整的元件。")
    if row["locked"]:
        raise ValidationError("位置已锁定。请先解除锁定并应用。")
    return row


def probe(scene, plan, key, uv, turn=None):
    row = _selected(plan, key)
    angle = row["turn"] if turn is None else turn
    if angle != row["turn"] and not row["rotate"]:
        raise ValidationError("未允许旋转，只能平移选中件。")
    new = normal(dict(row, uv=uv, turn=angle))
    proposal = dict(plan, placements=[new if r["id"] == key else r for r in plan["placements"]])
    return dict(plan=proposal, report=assess(scene, proposal))


def _scan(a, b, current, gap):
    if a > b:
        return []
    lo, hi = ceil((a-current-EPS)/gap), floor((b-current+EPS)/gap)
    return [round(current+i*gap, 8) for i in range(lo, hi+1)]


def explore(scene, plan, key, stop=None):
    """Check each U/V grid position. Also try approved in-place turns and a datum return."""
    row = _selected(plan, key)
    parts = catalog(plan["parts"])
    report = check(scene, parts, plan["placements"], plan["rules"])
    others = [m for m in report["members"] if m["id"] != key]
    part = parts[row["part"]]
    axes, valid = {}, {}
    face, start = row["face"], row["uv"]
    bounds = projection(scene["box"], face)
    region = row.get("region", bounds)
    rules = plan["rules"]
    panel = FixedPanel(scene, plan) if plan.get("reuse", {}).get("required") else None
    before = []
    if "baseline" in plan:
        base = plan["baseline"]
        old = next((r for r in base["placements"] if r["id"] == key), None)
        if old and old["face"] == face:
            before = [member(scene, catalog(base["parts"])[old["part"]], old)]
    tested = 0

    def trial(uv, turn):
        nonlocal tested
        if stop and stop():
            raise ValidationError("已取消选中件试排。")
        tested += 1
        candidate = member(scene, part, dict(row, uv=uv, turn=turn))
        if panel and not panel.accepts(candidate):
            return "旧壳孔窗"
        bad, worst = inspect_one(scene, candidate, others, rules, quick=True)
        if bad:
            first = bad[0]
            return (first["board"]+" "+first["against"]).strip()
        if uv != start or turn != row["turn"]:
            valid[(*uv, turn)] = dict(uv=uv, turn=turn, travel=dist(uv, start),
                                      reserve=worst["reserve"], against=worst["against"])
        return None

    for axis, name in enumerate("UV"):
        lo = max(bounds[axis], region[axis])
        hi = min(bounds[axis+2], region[axis+2])
        # Always retain the chosen pitch for ordinary jobs. Explicitly mark large grids.
        multiplier = max(1, ceil((hi-lo)/(plan["step"]*256)))
        pitch = plan["step"]*multiplier
        coords = _scan(lo, hi, start[axis], pitch)
        bands, causes, current = [], Counter(), None
        for value in coords:
            pos = list(start)
            pos[axis] = value
            cause = trial(pos, row["turn"])
            if cause is None:
                if current is None:
                    current = [value, value]
                    bands.append(current)
                current[1] = value
            else:
                causes[cause] += 1
                current = None
        axes[name] = dict(bands=bands, limits=dict(causes.most_common(4)), step=pitch,
                          coarsened=multiplier > 1, tested=len(coords))
    if panel:
        for registered in panel.datums(row):
            trial(registered["uv"], registered["turn"])
    elif before:
        old = before[0]
        trial(old["uv"], row["turn"])
        if row["rotate"] and old["turn"] != row["turn"]:
            trial(old["uv"], old["turn"])
    if row["rotate"]:
        for turn in TURNS:
            if turn != row["turn"]:
                trial(start, turn)
    # A real fan can be pinned in both one-axis sweeps yet fit at a corner.
    # Reuse the bounded 2D grid (including wall and region boundaries) without
    # running the multi-part solver or replacing any neighbour.
    grid = {"coarsened": False}
    for candidate in _candidates(scene, part, row, plan["step"], rules["wall"], grid):
        trial(candidate["uv"], candidate["turn"])
    options = list(valid.values())
    offers = []
    result = dict(axes=axes, tested=tested, offers=offers, coarsened=grid["coarsened"],
                  vent_tested=0, vent_sampled=False)
    if not options:
        return result

    def nearest(c):
        return c["travel"], c["turn"] != row["turn"], -c["reserve"]

    def keep(c, reason):
        if any((r["uv"], r["turn"]) == (c["uv"], c["turn"]) for r in offers):
            return
        result = probe(scene, plan, key, c["uv"], c["turn"])["report"]
        air = result.get("cooling")
        offers.append(dict(c, goal=reason, passed=result["passed"], conflicts=len(result["issues"]),
                           reuse=(result.get("reuse") or {}).get("status"),
                           coverage=air["projection_pct"] if air else {},
                           obstructions=len(air["obstructions"]) if air else 0,
                           thermal=(air.get("thermal") or {}).get("status") if air else None))

    if before and plan.get("reuse"):
        for c in sorted(options, key=nearest):
            if stop and stop():
                raise ValidationError("已取消选中件试排。")
            proposed = member(scene, part, dict(row, uv=c["uv"], turn=c["turn"]))
            if compare(before, [proposed], plan["reuse"])["status"] == "ok":
                keep(c, "保留孔窗")
                break
    keep(min(options, key=nearest), "少移动")
    keep(min(options, key=lambda c: (-c["reserve"], *nearest(c))), "多留余量")
    if plan["cooling"]:
        # A chosen part can block the fan even when that part is not the fan.
        # Retain the actual geometry of every neighbour when comparing shadows.
        cooling = {k:v for k,v in plan["cooling"].items() if k!="system"}
        ordered = sorted(options, key=lambda c: (*c["uv"], c["turn"]))
        if len(ordered) > 128:
            result["vent_sampled"] = True
            ordered = [ordered[round(i*(len(ordered)-1)/127)] for i in range(128)]
        result["vent_tested"] = len(ordered)

        def blockage(c):
            if stop and stop():
                raise ValidationError("已取消选中件试排。")
            m = member(scene, part, dict(row, uv=c["uv"], turn=c["turn"]))
            air = screen(scene, parts, dict(members=[*others, m]), cooling, inlets=False)
            return max(air["projection_pct"].values()), -c["reserve"], *nearest(c)

        rating, best = min(((blockage(c),c) for c in ordered), key=lambda pair:pair[0])
        if rating[0] + EPS < min(max(o["coverage"].values()) for o in offers):
            keep(best, "少遮挡")
    for axis, name in enumerate("UV"):
        along = [c for c in options if c["uv"][axis] != start[axis] and c["uv"][1-axis] == start[1-axis]]
        if along:
            keep(min(along, key=nearest), "只动 "+name)
    return result
