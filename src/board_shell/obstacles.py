"""Static prismatic clearance in the declared assembly frame, all units in mm.

The PCB is a filled outer envelope. Holes are not automatically subtracted.
Only explicitly sourced local package envelopes participate. This module never
recognises shapes from STL or assumes a component is a point.
"""
import math
from functools import lru_cache

from .core import (ValidationError, _distance_segment, _inside_polygon, _number,
                   _xy, transform_point, validate_outline)

EPS = 1e-8
SCOPE = ("局部静态包络。PCB 按外轮廓实心包络处理，不扣孔槽。元件使用有依据的最大安装包络。"
         "未声明的障碍、运动路径及真实三维曲面均不判断。")
LABELS = {"interference": "包络干涉", "keepout": "侵入禁区", "clearance": "净距不足",
          "touch": "接触", "clear": "通过", "unknown": "资料不足"}


def _source_ok(value):
    return (isinstance(value, dict) and value.get("kind") in ("assembly_spec", "datasheet", "measurement")
            and isinstance(value.get("title"), str) and bool(value["title"].strip()))


def _positive(value, label):
    n = _number(value, label)
    if n <= EPS:
        raise ValidationError(f"{label}必须为正且大于数值精度。")
    return n


def _footprint(spec, label, point):
    center = _xy(spec.get("center_xy_mm"), label + "中心")
    shape = spec.get("shape")
    if (shape == "circle" and "size_xy_mm" in spec) or (shape == "rect" and "radius_mm" in spec):
        raise ValidationError(f"{label} 圆柱半径与矩形尺寸不能混用。")
    if _number(spec.get("rotation_deg", 0), label + "局部旋转") != 0:
        raise ValidationError(f"{label} 不接受额外旋转。元件包络轴向由原生封装和装配旋转决定。")
    if shape == "circle":
        return {"shape": "circle", "center_xy_mm": point(center),
                "radius_mm": _positive(spec.get("radius_mm"), label + "半径")}
    if shape == "rect":
        width, depth = _xy(spec.get("size_xy_mm"), label + "矩形尺寸")
        _positive(width, label + "宽度")
        _positive(depth, label + "深度")
        return {"shape": "polygon", "points": [
            point([center[0] + a * width / 2, center[1] + b * depth / 2])
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]}
    raise ValidationError(f"{label}仅支持 circle 圆柱或 rect 矩形柱。")


def normalize_obstacle(spec):
    """Obstacle coordinates are already in the assembly frame. Never rotate them with the PCB."""
    if not isinstance(spec, dict) or not isinstance(spec.get("id"), str) or not spec["id"].strip():
        raise ValidationError("每个局部障碍都要有非空的唯一编号。")
    ident = spec["id"].strip()
    if spec.get("kind") not in ("solid", "keepout"):
        raise ValidationError(f"{ident} 请明确实体 solid 或禁区 keepout，不接受空腔。")
    z0, z1 = _xy(spec.get("z_range_mm"), ident + " Z 下限与上限")
    if z1 - z0 <= EPS:
        raise ValidationError(f"{ident} Z 上限必须大于下限。")
    required = _number(spec.get("required_clearance_mm"), ident + " 净距要求")
    if required < 0:
        raise ValidationError(f"{ident} 净距要求不能为负数。")
    return {"id": ident, "kind": spec["kind"], "xy": _footprint(spec, ident, list),
            "z_range_mm": [z0, z1], "required_clearance_mm": required, "source": spec.get("source")}


def _target(component, profile, height, config, *, allow_bottom=False):
    ref = component["ref"]
    spec = profile.get("xy_envelope") if isinstance(profile, dict) else None
    target = {"ref": ref, "id": "component/" + ref, "type": "component"}
    if height.get("status") == "incomplete" or height.get("side") not in (("top","bottom") if allow_bottom else ("top",)):
        return {**target, "reason": "请确认顶面元件、封装与安装高度依据。"}
    if not isinstance(spec, dict) or not _source_ok(spec.get("source")):
        return {**target, "reason": "请补充元件局部 XY 包络和尺寸依据。"}
    angle = component.get("rotation_deg", component.get("rotation"))
    if angle is None or component.get("x") is None or component.get("y") is None:
        return {**target, "reason": "原生元件缺少 XY 或旋转角度，请重读。"}
    if height["z_max_mm"] - height["z_min_mm"] <= EPS:
        return {**target, "reason": "零厚度不能作为三维占位，请核实元件安装高度。"}
    x, y = _xy([component["x"], component["y"]], ref)
    theta = math.radians(_number(angle, ref + "旋转"))
    c, s = math.cos(theta), math.sin(theta)

    def world(p):
        return transform_point([x + c*p[0] - s*p[1], y + s*p[0] + c*p[1]], config)

    return {**target, "xy": _footprint(spec, ref, world), "source": spec["source"],
            "z_range_mm": [height["z_min_mm"], height["z_max_mm"]]}


def _edges(points):
    return zip(points, points[1:] + points[:1])


def _circle_polygon(circle, points):
    center, radius = circle["center_xy_mm"], circle["radius_mm"]
    if _inside_polygon(center, points):
        return True, 0.
    gap = min(_distance_segment(center, a, b) for a, b in _edges(points)) - radius
    return gap < -EPS, max(0., gap)


def _through_inside(a, b, low, high):
    """Clip a segment to the *open* rectangle. A shared edge is contact."""
    start, stop = 0., 1.
    for axis in (0, 1):
        delta = b[axis] - a[axis]
        left, right = low[axis] + EPS/2, high[axis] - EPS/2
        if delta == 0:
            if not left < a[axis] < right:
                return False
        else:
            t0, t1 = (left - a[axis]) / delta, (right - a[axis]) / delta
            start, stop = max(start, min(t0, t1)), min(stop, max(t0, t1))
            if stop <= start:
                return False
    return True


@lru_cache(maxsize=4)
def _edge_runs(outline):
    """Index the unaltered edges of the few boards in the active motion study."""
    edges = tuple(_edges(outline))
    runs = []
    for i in range(0, len(edges), 8):
        batch = edges[i:i + 8]
        xs, ys = zip(*(tuple(a for a, _ in batch) + (batch[-1][1],)))
        runs.append((min(xs), min(ys), max(xs), max(ys), batch))
    xs, ys = zip(*outline)
    return (min(xs), min(ys), max(xs), max(ys)), runs


def _rectangle_gap(rect, outline):
    """Exact XY gap for a box against an immutable board, including concave notches."""
    if len(outline) < 64:
        return _rectangle_polygon(rect, outline)[1]
    (x0, y0, x1, y1), runs = _edge_runs(outline)
    low, high = rect[0], rect[2]
    left, bottom = low
    right, top = high
    cx, cy = (left + right) / 2, (bottom + top) / 2
    if (x0 - EPS <= cx <= x1 + EPS and y0 - EPS <= cy <= y1 + EPS
            and _inside_polygon((cx, cy), outline)):
        return 0.
    # Separation of two enclosing rectangles bounds every distance in a batch
    # from below. A skipped batch can neither touch the box nor improve best.
    order = [(math.hypot(max(0., left-xmax, xmin-right), max(0., bottom-ymax, ymin-top)), i)
             for i, (xmin, ymin, xmax, ymax, _) in enumerate(runs)]
    sides = tuple(_edges(rect))
    best = math.inf
    for lower, i in sorted(order):
        if lower > best + EPS:
            break
        for a, b in runs[i][-1]:
            if lower == 0. and _through_inside(a, b, low, high):
                return 0.
            best = min(best, min(_distance_segment(p, a, b) for p in rect),
                       min(_distance_segment(a, c, d) for c, d in sides))
    return best


def _rectangle_polygon(rect, points):
    # No convex-hull shortcut. A concave notch may contain the entire obstacle.
    low, high = rect[0], rect[2]
    center = [(a + b) / 2 for a, b in zip(low, high)]
    if (_inside_polygon(center, points)
            or any(_through_inside(a, b, low, high) for a, b in _edges(points))):
        return True, 0.
    # If the interiors are disjoint, a closest pair includes a vertex of one polygon.
    return False, min(min(_distance_segment(p, a, b) for p in rect for a, b in _edges(points)),
                      min(_distance_segment(p, a, b) for p in points for a, b in _edges(rect)))


def _xy_relation(obstacle, target):
    if obstacle["shape"] == "circle":
        if target["shape"] == "circle":
            gap = (math.dist(obstacle["center_xy_mm"], target["center_xy_mm"])
                   - obstacle["radius_mm"] - target["radius_mm"])
            return gap < -EPS, max(0., gap)
        return _circle_polygon(obstacle, target["points"])
    if target["shape"] == "circle":
        return _circle_polygon(target, obstacle["points"])
    return _rectangle_polygon(obstacle["points"], target["points"])


def _compare(obstacle, target):
    required = obstacle["required_clearance_mm"]
    row = {"obstacle_id": obstacle["id"], "target_id": target["id"],
           "ref": target["ref"], "required_clearance_mm": required}
    reason = target.get("reason")
    if not _source_ok(obstacle["source"]):
        reason = "请提供障碍尺寸依据。"
    if reason:
        return {**row, "passed": False, "status": "incomplete", "kind": "unknown", "message": reason}
    xy_overlap, xy_gap = _xy_relation(obstacle["xy"], target["xy"])
    a, b = obstacle["z_range_mm"]
    c, d = target["z_range_mm"]
    common = min(b, d) - max(a, c)
    z_gap = max(0., -common)
    gap = math.hypot(xy_gap, z_gap)
    overlap = xy_overlap and common > EPS
    if overlap:
        kind = "interference" if obstacle["kind"] == "solid" else "keepout"
    elif gap + EPS < required:
        kind = "clearance"
    else:
        kind = "touch" if gap <= EPS else "clear"
    passed = kind in ("touch", "clear")
    return {**row, "status": "pass" if passed else "fail", "passed": passed,
            "kind": kind, "message": LABELS[kind], "xy_overlap": xy_overlap,
            "xy_gap_mm": xy_gap, "z_gap_mm": z_gap, "z_overlap_mm": max(0., common),
            "clearance_mm": gap, "shortfall_mm": max(0., required - gap)}


def check_obstacles(pcb, config, specs, components, profiles, heights, stack):
    if not isinstance(specs, list) or not specs:
        raise ValidationError("obstacles 需要至少一个明确的障碍。若不检查局部障碍，请移除此字段。")
    if len(specs) * (1 + len(components)) > 40000:
        raise ValidationError("局部包络对超过 40000 组，请将障碍分组检查。")
    obstacles = [normalize_obstacle(spec) for spec in specs]
    if len({ob["id"].casefold() for ob in obstacles}) != len(obstacles):
        raise ValidationError("局部障碍编号重复，请逐个指定唯一编号。")
    board = [transform_point(p, config) for p in validate_outline(pcb.get("outline"))[:-1]]
    targets = [{"id": "board", "type": "board", "ref": "PCB",
                "xy": {"shape": "polygon", "points": board},
                "z_range_mm": [stack["pcb_bottom_z_mm"], stack["pcb_top_z_mm"]]}]
    by_ref = {row["ref"]: row for row in heights}
    targets.extend(_target(c, profiles.get(ref), by_ref[ref], config) for ref, c in components.items())
    rows = [_compare(ob, target) for ob in obstacles for target in targets]
    failures = sum(r["status"] == "fail" for r in rows)
    missing = sum(r["status"] == "incomplete" for r in rows)
    status = "incomplete" if missing else "fail" if failures else "pass"
    return {"status": status, "passed": status == "pass", "scope": SCOPE, "rows": rows,
            "obstacles": obstacles, "targets": targets, "failed_count": failures,
            "incomplete_count": missing}
