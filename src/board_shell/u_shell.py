"""A two-return sheet from a rectangular EDA outline. All distances are mm."""
from __future__ import annotations

from dataclasses import dataclass
from math import cos, sin, pi, hypot

from .core import (ValidationError, _indexed, _number, _rectangle,
                   transform_point, validate_outline)
from .trial_planar import edges, triangulate

# Limits of this small-board study, not recommendations for a press brake.
FIELDS = (
    ("gap", "板边余量", 3.0, 0.2, 100),
    ("height", "外高", 20.0, 1, 300),
    ("thickness", "板厚", 1.0, 0.2, 6),
    ("radius", "内半径 R", 1.0, 0.1, 30),
    ("k", "K 系数", 0.4, 0.01, 1),
)
MAX_HOLES = 12


@dataclass(frozen=True)
class Settings:
    gap: float = 3.0
    height: float = 20.0
    thickness: float = 1.0
    radius: float = 1.0
    k: float = 0.4
    rotation: int = 0

    @classmethod
    def parse(cls, values, rotation=0):
        numbers = {}
        for key, title, _, low, high in FIELDS:
            value = _number(values.get(key), title)
            if not low <= value <= high:
                raise ValidationError(f"{title}需在 {low:g} 到 {high:g} 之间。")
            numbers[key] = value
        if type(rotation) is not int or rotation not in (0, 90):
            raise ValidationError("选择 PCB 朝向 0° 或逆时针 90°。")
        s = cls(**numbers, rotation=rotation)
        if s.gap < s.radius:
            raise ValidationError("板边余量不能小于内半径 R，否则板边进入圆角区。")
        if s.height - s.radius - s.thickness < 0.1 - 1e-9:
            raise ValidationError("外高减去板厚和内半径后，直边至少要有 0.1 mm。")
        return s


@dataclass(frozen=True)
class Hole:
    ident: str
    label: str
    x: float  # global formed coordinates from the lower-left outer corner
    y: float
    diameter: float


@dataclass(frozen=True)
class Shell:
    settings: Settings
    width: float  # board after optional rotation
    depth: float
    origin_x: float
    origin_y: float
    holes: tuple[Hole, ...]

    @property
    def outside(self):
        s = self.settings
        return self.width + 2*(s.gap + s.thickness), self.depth + 2*s.gap, s.height

    @property
    def bend_radius(self):
        return self.settings.thickness + self.settings.radius

    @property
    def allowance(self):
        s = self.settings
        return pi/2 * (s.radius + s.k*s.thickness)

    @property
    def leg(self):
        return self.settings.height - self.bend_radius

    @property
    def shift(self):
        return self.leg + self.allowance - self.bend_radius

    @property
    def flat(self):
        return self.outside[0] + 2*self.shift, self.outside[1]

    @property
    def folds(self):
        start = self.leg + self.allowance/2
        return start, self.flat[0] - start

    def placement(self, flat=False):
        return dict(origin_x=self.origin_x + (self.shift if flat else 0),
                    origin_y=self.origin_y, rotation_deg=self.settings.rotation)


def candidates(pcb):
    """Only isolated non-plated circular pads. Never infer the role of a pin."""
    all_holes = _indexed(pcb.get("holes", []), "原生孔")
    return [h for h in all_holes.values() if h.get("origin") == "standalone"
            and h.get("source_kind") == "pad" and h.get("metallized") is False
            and h.get("net") == "" and not h.get("component_id")]


def board_bounds(pcb):
    pts = validate_outline(pcb.get("outline"))
    try:
        _, bounds = _rectangle(pts)
    except ValidationError:
        raise ValidationError("底壳仅支持与 X、Y 轴平行的四角矩形板框。异形板请返回原校核页。") from None
    x, y, X, Y = bounds
    if not 1 <= min(X-x, Y-y) or max(X-x, Y-y) > 1000:
        raise ValidationError("此试算仅支持边长 1 至 1000 mm 的矩形 PCB。")
    return bounds


def plan(pcb, selected, settings=Settings()):
    s = Settings.parse(vars(settings), settings.rotation)
    x, y, X, Y = board_bounds(pcb)
    if s.rotation:
        x, y, X, Y = -Y, x, -y, X
    ox, oy = s.gap + s.thickness - x, s.gap - y
    placement = dict(origin_x=ox, origin_y=oy, rotation_deg=s.rotation)
    available = {h["id"]: h for h in candidates(pcb)}
    ids = list(selected)
    if not 1 <= len(ids) <= MAX_HOLES:
        raise ValidationError(f"请选择 1 至 {MAX_HOLES} 个独立、非金属化且无网络的安装圆孔。")
    if len(set(ids)) != len(ids) or not set(ids) <= available.keys():
        raise ValidationError("所选孔重复或已不在本板候选中，请核对孔号和用途。")
    holes = []
    for ident in ids:
        item = available[ident]
        label = item.get("name") or ident
        u, v = transform_point((item["x"], item["y"]), placement)
        d = _number(item["diameter"], "孔径")
        if not 0.2 <= d <= 20:
            raise ValidationError(f"{label} 孔径超出 0.2 至 20 mm 的试算范围。")
        if min(u-ox-x, X+ox-u, v-oy-y, Y+oy-v) <= d/2:
            raise ValidationError(f"{label} 孔触及或越过板边，请核对所选安装孔。")
        for other in holes:
            if hypot(u-other.x, v-other.y) <= (other.diameter+d)/2 + 1e-5:
                raise ValidationError(f"{label} 与 {other.label} 重叠或相切。")
        holes.append(Hole(ident, str(label), u, v, d))
    return Shell(s, X-x, Y-y, ox, oy, tuple(holes))


def profiles(shell):
    """Shared loops for the live CAD view and the exported, closed mesh."""
    s = shell.settings
    width, depth, height = shell.outside
    t, r, outer = s.thickness, s.radius, shell.bend_radius
    left, right = outer, width-outer
    rim = [(left, 0), (right, 0), (right, depth), (left, depth)]
    bores = []
    for h in shell.holes:
        # Clockwise voids. 64 segments give <0.013 mm sagitta for Ø20.
        bores.append([(h.x+h.diameter/2*cos(a), h.y+h.diameter/2*sin(a))
                      for a in (-2*pi*j/64 for j in range(64))])
    sides = []
    for sign, x in ((1, right), (-1, left)):
        def row(a):
            return [(x+sign*R*sin(a), outer-R*cos(a)) for R in (outer, r)]

        # Exact seam heights and tangencies, even with sub-millimetre stock.
        sections = [[(x, 0), (x, t)]]
        sections.extend(row(j*pi/48) for j in range(1, 24))
        sections.extend([[(x+sign*outer, z), (x+sign*r, z)] for z in (outer, height)])
        sides.append((sign, sections))
    return rim, bores, sides


def surface(shell):
    """Join two concentric quarter-circle bends to a triangulated flat web."""
    rim, bores, sides = profiles(shell)
    t, depth = shell.settings.thickness, shell.outside[1]
    faces = []
    def panel(a, b, c, d):
        faces.extend(((a,b,c), (a,c,d)))

    for a,b,c in triangulate([rim, *bores]):
        faces.extend((((*a,t), (*b,t), (*c,t)), ((*c,0), (*b,0), (*a,0))))
    for a,b in [(rim[0],rim[1]), (rim[2],rim[3])] + [e for ring in bores for e in edges(ring)]:
        panel((*a,0), (*b,0), (*b,t), (*a,t))

    for sign, sections in sides:
        def emit(*points):
            panel(*(points if sign == 1 else points[::-1]))

        def point(p, y):
            return p[0], y, p[1]

        for (a,b),(c,d) in zip(sections, sections[1:]):
            emit(point(a,0), point(c,0), point(d,0), point(b,0))
            emit(point(b,depth), point(d,depth), point(c,depth), point(a,depth))
            emit(point(a,0), point(a,depth), point(c,depth), point(c,0))
            emit(point(b,0), point(d,0), point(d,depth), point(b,depth))
        emit(point(c,0), point(c,depth), point(d,depth), point(d,0))
    return faces
