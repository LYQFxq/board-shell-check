"""Continuous relative translations in Z. XY coordinates remain in the board datum."""
from __future__ import annotations

from dataclasses import dataclass, replace
from functools import lru_cache
import math

from .core import ValidationError, validate_outline
from .obstacles import _rectangle_polygon

EPS = 1e-8
GROUPS = {"board": "随板件", "fixed": "壳内固定件", "lid": "随盖件"}
STAGES = {"board": "装入电路板", "lid": "合上盖子"}


@dataclass(frozen=True)
class Box:
    """Minimum XYZ and three sizes, measured in the final assembled position."""
    name: str
    group: str
    x: float
    y: float
    z: float
    dx: float
    dy: float
    dz: float
    source: str

    @property
    def points(self):
        x, y, u, v = self.x, self.y, self.x + self.dx, self.y + self.dy
        return ((x, y), (u, y), (u, v), (x, v))


@dataclass(frozen=True)
class Setup:
    outline: tuple
    height: float
    thickness: float
    inner: float
    stroke: float
    clearance: float
    boxes: tuple = ()
    checked: tuple = ()
    top_mm: float | None = None
    rear_mm: float | None = None


def _pair(moving, fixed, xy, a, b, c, d, scene):
    """[a,b] descends from offset H to zero. [c,d] stays fixed.

    The swept interval is [a,b+H]. At travel s, Z projections overlap
    precisely on H+a-d <= s <= H+b-c. Reserve uses the same interval
    extended by the remaining vertical leg of the clearance triangle.
    """
    h, needed = scene.stroke, scene.clearance
    start, end = h + a - d, h + b - c
    nearest = math.hypot(xy, max(0., start-h, -end))
    final = math.hypot(xy, max(0., a-d, c-b))
    contact = nearest <= EPS
    near = nearest + EPS < needed
    border = start - math.sqrt(max(0., needed**2 - xy**2))
    t = min(h, max(0., start)) if contact else None
    return dict(moving=moving, fixed=fixed, min_gap_mm=nearest, end_gap_mm=final,
                contact_mm=t, exit_mm=min(h, max(0., end)) if contact else None,
                remaining_mm=h-t if contact else None,
                reserve_at_mm=min(h, max(0., border)) if near else t,
                kind="contact" if contact else "clearance" if near else "clear",
                final_clear=final > EPS and final + EPS >= needed)


def _stage(rows):
    rows.sort(key=lambda r: (r["reserve_at_mm"] is None, r["reserve_at_mm"] or 0.,
                             r["min_gap_mm"], r["moving"], r["fixed"]))
    risks = [r for r in rows if r["kind"] != "clear"]
    first = min((r for r in risks if r["contact_mm"] is not None),
                key=lambda r: r["contact_mm"], default=None)
    return dict(first_contact=first, issues=risks,
                closest=min(rows, key=lambda r: r["min_gap_mm"], default=None),
                final_clear=all(r["final_clear"] for r in rows))


def _box_gap(a, b):
    return math.hypot(max(0., a.x-b.x-b.dx, b.x-a.x-a.dx),
                      max(0., a.y-b.y-b.dy, b.y-a.y-a.dy))


# Edits to Z and to a different rib leave these XY calculations unchanged.
# Keep only immutable geometry, never a decision, a source record or an approval.
@lru_cache(maxsize=4)
def _rim(points):
    validate_outline([*points, points[0]])


@lru_cache(maxsize=128)
def _planar(points, outline):
    return _rectangle_polygon(points, outline)[1]


def _sweep(scene):
    board, fixed, lid = ([b for b in scene.boxes if b.group == key] for key in GROUPS)
    z, top = scene.height, scene.height + scene.thickness
    down = [_pair("PCB", "底面", 0., z, top, -math.inf, 0., scene)]
    close = [_pair("盖内平面", "PCB", 0., scene.inner, math.inf, z, top, scene)]
    for item in board:
        down.append(_pair(item.name, "底面", 0., item.z, item.z+item.dz, -math.inf, 0., scene))
        close.append(_pair("盖内平面", item.name, 0., scene.inner, math.inf,
                           item.z, item.z+item.dz, scene))
    for rib in fixed:
        close.append(_pair("盖内平面", rib.name, 0., scene.inner, math.inf,
                           rib.z, rib.z+rib.dz, scene))
        gap = _planar(rib.points, scene.outline)
        down.append(_pair("PCB", rib.name, gap, z, top, rib.z, rib.z+rib.dz, scene))
        for item in board:
            down.append(_pair(item.name, rib.name, _box_gap(item, rib),
                              item.z, item.z+item.dz, rib.z, rib.z+rib.dz, scene))
    for lip in lid:
        gap = _planar(lip.points, scene.outline)
        close.append(_pair(lip.name, "PCB", gap, lip.z, lip.z+lip.dz, z, top, scene))
        close.append(_pair(lip.name, "底面", 0., lip.z, lip.z+lip.dz, -math.inf, 0., scene))
        for part in board + fixed:
            close.append(_pair(lip.name, part.name, _box_gap(lip, part),
                               lip.z, lip.z+lip.dz, part.z, part.z+part.dz, scene))
    return {"board": _stage(down), "lid": _stage(close)}


def _dimension(value, label, *, signed=False, zero=False):
    if (type(value) not in (int, float) or not (-50000 if signed else 0) <= value <= 50000
            or (not (signed or zero) and value < .001)
            or abs(value - round(value, 3)) > 1e-9):
        raise ValidationError(f"{label}需为有效毫米数，长宽高和行程为正，最多三位小数。")


def _validate(scene):
    if not isinstance(scene, Setup) or not isinstance(scene.outline, tuple) or not 3 <= len(scene.outline) <= 800:
        raise ValidationError("需提供 3 至 800 个顶点的简单直线板框。")
    if any(not isinstance(point, tuple) or len(point) != 2 or
           any(type(n) not in (float, int) or not -50000 <= n <= 50000 for n in point)
           for point in scene.outline):
        raise ValidationError("请检查板框顶点的毫米坐标。")
    _rim(scene.outline)
    for key, label in (("height", "架高"), ("thickness", "板厚"), ("inner", "内高"),
                       ("stroke", "行程"), ("clearance", "路径预留")):
        _dimension(getattr(scene, key), label, zero=key == "clearance")
    if (not isinstance(scene.checked, tuple) or len(scene.checked) > 3 or
            not all(isinstance(k, str) and k in GROUPS for k in scene.checked)
            or len(set(scene.checked)) != len(scene.checked)):
        raise ValidationError("请核对随板件、壳内固定件和随盖件的检查范围。")
    if not isinstance(scene.boxes, tuple) or len(scene.boxes) > 48:
        raise ValidationError("一次最多登记 48 个局部包络。")
    seen = {"pcb", "底面", "盖内平面"}
    for item in scene.boxes:
        if (not isinstance(item, Box) or not isinstance(item.name, str)
                or not 1 <= len(item.name) <= 24 or item.name.strip() != item.name
                or not item.name.isprintable() or item.name.casefold() in seen
                or not isinstance(item.group, str) or item.group not in GROUPS):
            raise ValidationError("包络类别不明、名称缺失或重名。名称限 24 字，不用 PCB、底面或盖内平面。")
        seen.add(item.name.casefold())
        if not isinstance(item.source, str) or not item.source.isprintable() or len(item.source) > 64:
            raise ValidationError("包络来源最多 64 个可显示字符。")
        for axis in "xyz":
            _dimension(getattr(item, axis), item.name + " " + axis.upper(), signed=True)
            _dimension(getattr(item, "d"+axis), item.name + " " + axis.upper() + " 长度")
        if item.group == "fixed" and (item.z < 0 or item.z + item.dz > scene.inner + EPS):
            raise ValidationError(f"{item.name} 的壳内包络需位于底面和盖内平面之间。")
        if item.group == "lid" and item.z >= scene.inner:
            raise ValidationError(f"{item.name} 请填伸入壳内的部分，起点须低于盖内平面。")


def _required_stroke(scene):
    items, fixed, lid = ([b for b in scene.boxes if b.group == key] for key in GROUPS)
    entry = max([scene.inner] + [b.z+b.dz for b in fixed])
    low = min([scene.height] + [b.z for b in items])
    highest = max([entry, scene.height+scene.thickness] + [b.z+b.dz for b in items])
    tongue = min([scene.inner] + [b.z for b in lid])
    return round(max(0., entry-low, highest-tongue) + scene.clearance, 3)


def inspect_path(scene):
    _validate(scene)
    stages = _sweep(scene)
    missing = [key for key in GROUPS if key not in scene.checked]
    missing.extend("来源 "+b.name for b in scene.boxes if not b.source.strip())
    parts = [p for p in scene.boxes if p.group == "board"]
    for k, expected, measured in (
            ("top", scene.top_mm,
             max([0.] + [p.z+p.dz-scene.height-scene.thickness for p in parts])),
            ("rear", scene.rear_mm, max([0.] + [scene.height-p.z for p in parts]))):
        if expected is not None:
            _dimension(expected, "原方案高度", zero=True)
            if abs(measured-expected) > EPS:
                missing.append(k)
    stroke = _required_stroke(scene)
    if scene.stroke + EPS < stroke:
        missing.append("stroke")
    blocked = any(stage["issues"] for stage in stages.values())
    status = "blocked" if blocked else "pending" if missing else "clear"
    return dict(status=status, stages=stages, missing=missing, required_stroke_mm=stroke,
                final_clear=all(s["final_clear"] for s in stages.values()), production_ready=False)


FACES = {"x+": "X 大端", "x-": "X 小端", "y+": "Y 大端", "y-": "Y 小端",
         "z+": "Z 上端", "z-": "Z 下端"}


@dataclass(frozen=True)
class Limit:
    name: str
    face: str
    max_mm: float
    keep_mm: float


def _limits(scene, allowed):
    if (not isinstance(allowed, Limit) or not isinstance(allowed.face, str)
            or allowed.face not in FACES):
        raise ValidationError("请指定可缩短的筋端，其他对象保持不变。")
    item = next((b for b in scene.boxes if b.name == allowed.name), None)
    if not item or item.group not in ("fixed", "lid"):
        raise ValidationError("只允许试改已登记的壳内固定件或随盖件。")
    _dimension(allowed.max_mm, "最多缩短")
    _dimension(allowed.keep_mm, "至少保留")
    axis = allowed.face[0]
    side = round(getattr(item, "d"+axis)*1000)
    usable = min(round(allowed.max_mm*1000), side-round(allowed.keep_mm*1000))
    if usable <= 0:
        raise ValidationError("须保留的长度已达到或超过原尺寸，没有缩短空间。")
    return item, axis, usable


def _cut(scene, limit, amount):
    item, axis, usable = _limits(scene, limit)
    if not 0 < amount <= usable:
        raise ValidationError(f"超过本端行程或保留要求，最多可缩短 {usable/1000:g} mm。")
    change = {"d"+axis: (round(getattr(item, "d"+axis)*1000)-amount)/1000}
    if limit.face[1] == "-":
        change[axis] = (round(getattr(item, axis)*1000)+amount)/1000
    new = replace(item, **change)
    return replace(scene, boxes=tuple(new if b is item else b for b in scene.boxes))


def trial_trim(scene, limit, amount_mm):
    """Return a new hypothetical scene, never a change to a part on disk."""
    _validate(scene)
    _dimension(amount_mm, "缩短量")
    return _cut(scene, limit, round(amount_mm*1000))


def find_trim(scene, limit):
    """Search on a 1 µm grid. A one-face trim is nested, so gaps cannot decrease."""
    if limit is None:
        return None
    before = inspect_path(scene)
    _, _, high = _limits(scene, limit)
    if before["status"] != "blocked" or before["missing"]:
        return None

    def feasible(amount):
        after = _cut(scene, limit, amount)
        return not any(phase["issues"] for phase in _sweep(after).values())

    if not feasible(high):
        return None
    low = 0
    while high - low > 1:
        mid = (high+low)//2
        if feasible(mid):
            high = mid
        else:
            low = mid
    return high / 1000
