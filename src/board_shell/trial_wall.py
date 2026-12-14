"""Detect and retain the actual profile and floor datum of a straight upright."""
from __future__ import annotations

from dataclasses import dataclass
import math
from .core import ValidationError, _number, _rectangle, _signed_area
from .stl import _cross3, _fit_circle, slice_stl
from .trial import Hole
from .trial_clip import _clip
from .trial_output import encode, volume

SIDES = ("front", "back", "left", "right")
SIDE_NAMES = {"front":"前立板 −Y", "back":"后立板 +Y", "left":"左立板 −X", "right":"右立板 +X"}


def local(side, x, y):
    # U follows this face as seen from outside. V always points into the shell.
    return {"front":(x,y), "back":(-x,-y), "left":(-y,x), "right":(y,-x)}[side]


def original(side, u, v):
    return {"front":(u,v), "back":(-u,-v), "left":(v,-u), "right":(-v,u)}[side]


@dataclass(frozen=True)
class Wall:
    side: str
    lo: float
    hi: float
    outer: float
    inner: float
    floor: float
    top: float
    openings: tuple

    @property
    def plane(self):
        return (self.inner+self.outer)/2

    @property
    def bores(self):
        found=[]
        for i,ring in enumerate(self.openings):
            row=_fit_circle(list(ring),1e-6,.02)
            if row and row["quality"]=="fine":
                found.append((row["x"],row["y"],row["diameter"],row["approximation_mm"],i))
        return tuple(Hole(f"V{n}",x,z,d,"wall",err,str(i))
                     for n,(x,z,d,err,i) in enumerate(sorted(found),1))

    @property
    def span(self):
        if self.side in ("left","back"):
            return -self.hi, -self.lo
        return self.lo, self.hi


def _find(part, side):
    if part.axis != "z" or not part.holes:
        raise ValidationError("一体立板需先在 Z 向底板截面识别定位孔。")
    if side not in SIDES:
        raise ValidationError("请指定前、后、左或右立板。")
    tris = [tuple((*local(side, x, y), z) for x,y,z in t) for t in part.mesh["triangles_mm"]]
    edge = min(local(side, *h.xy)[1]-h.diameter/2 for h in part.holes)
    planes = {}
    for t in tris:
        if min(p[2] for p in t) <= part.level or not t[0][2] == t[1][2] == t[2][2]:
            continue
        area = _cross3(*t)[2]
        if area > 0:
            planes[t[0][2]] = planes.get(t[0][2], 0.)+area
    if not planes:
        raise ValidationError("未识别到底板上表面，请重新选择底板截面。")
    floor = min(planes)
    faces = {}
    for t in tris:
        v = t[0][1]
        if v >= edge or not v == t[1][1] == t[2][1] or max(p[2] for p in t) <= floor:
            continue
        normal = _cross3(*t)[1]
        if normal:
            faces.setdefault((v, normal > 0), []).extend(t)
    options = []
    for (a, pos), left in faces.items():
        if pos:
            continue
        for (b, positive), right in faces.items():
            if not positive or b <= a+.05:
                continue
            if min(p[2] for p in left) > floor+.001 or min(p[2] for p in right) > floor+.001:
                continue
            lo = max(min(p[0] for p in points) for points in (left, right))
            hi = min(max(p[0] for p in points) for points in (left, right))
            top = min(max(p[2] for p in points) for points in (left, right))
            if hi-lo > 2 and top-floor > .5:
                options.append(((hi-lo)*(top-floor), -(b-a), lo, hi, a, b, top))
    if not options:
        raise ValidationError("该侧未找到直立等厚壁，可改选其他侧、平面骨架或原件裁切。")
    _, _, lo, hi, outer, inner, top = max(options)
    return tris, Wall(side, lo, hi, outer, inner, floor, top, ())


def discover_wall(part, side="front", span=None):
    """Only accept a rectangular, constant-section wall with closed internal cutouts."""
    ts, wall = _find(part, side)
    lo, hi = wall.lo, wall.hi
    if span is not None:
        if not isinstance(span, (list,tuple)) or len(span) != 2:
            raise ValidationError("请填写立板起止坐标。")
        a, b = [_number(n, "立板范围") for n in span]
        lo, hi = (-b, -a) if side in ("left","back") else (a, b)
        if lo < wall.lo-.00002 or hi > wall.hi+.00002 or hi-lo < 1:
            raise ValidationError("立板起止坐标超出识别范围，或跨度不足 1 mm。")
        lo, hi = max(lo, wall.lo), min(hi, wall.hi)
    stats = dict(cut_vertices_merged=0, cut_vertices_snapped=0)
    for k, limit, sign in [(2,wall.floor,1), (1,wall.inner,-1), (1,wall.outer,1), (0,lo,1),(0,hi,-1)]:
        if any(sign*(p[k]-limit) < 0 for t in ts for p in t):
            ts = _clip(ts, k, limit, sign, stats)
    thickness = wall.inner-wall.outer
    for t in ts:
        normal = _cross3(*t)
        if abs(normal[1]) <= 1.e-7*math.hypot(*normal):
            continue
        expected = wall.inner if normal[1] > 0 else wall.outer
        if any(abs(p[1]-expected) > .00002 for p in t):
            raise ValidationError("检测到变厚、台阶、盲孔或斜壁，无法简化成立板骨架。请直接框选原件。")
    _, mesh = encode(ts, {})
    section = slice_stl(mesh, "y", thickness/2)
    if len(section["areas"]) != 1:
        raise ValidationError("立板截面不连续，请扩大立板范围。")
    try:
        _, box = _rectangle(section["areas"][0]["points"])
    except ValidationError:
        raise ValidationError("立板外边不是矩形或选区切穿窗口。请扩大范围或改用原件框选。") from None
    if any(abs(a-b) > .001 for a,b in zip(box, (0.,0.,wall.top-wall.floor,hi-lo))):
        raise ValidationError("立板截面与底面或顶面不匹配。")
    openings = []
    for feature in section["holes"]+section["unsupported_features"]:
        loop = [(u+lo, z+wall.floor) for z,u in feature["points"]]
        openings.append(tuple(loop if _signed_area(loop) < 0 else loop[::-1]))
    area = (hi-lo)*(wall.top-wall.floor) - sum(abs(_signed_area(p)) for p in openings)
    if not math.isclose(area*thickness, volume(ts), rel_tol=.00001, abs_tol=.0001):
        raise ValidationError("立板材料量与等厚截面不符，已停止简化。")
    return Wall(side,lo,hi,wall.outer,wall.inner,wall.floor,wall.top,tuple(openings))
