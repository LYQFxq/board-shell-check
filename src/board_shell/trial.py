"""Local print studies. All coordinates and all internal measurements are mm."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import math
from pathlib import Path

from .core import ValidationError, _number
from .stl import BASES, _cross2, mesh_issue, read_stl, slice_stl
from .trial_frame import skeleton
from .trial_clip import crop


@dataclass(frozen=True)
class Hole:
    label: str
    u: float
    v: float
    diameter: float
    origin: str = "manual"
    error: float = 0.
    source_id: str = ""

    @property
    def xy(self):
        return self.u, self.v


@dataclass(frozen=True)
class Part:
    path: Path
    mesh: dict
    axis: str
    level: float
    section: dict
    holes: tuple[Hole, ...]
    notes: tuple[str, ...]
    reference: object = None

    @property
    def axes(self):
        k = "xyz".index(self.axis)
        return (k+1) % 3, (k+2) % 3, k

    @property
    def bounds(self):
        box = self.mesh["bounds_mm"]
        return tuple(box["min"] + box["max"])

    def _corners(self):
        """Four same-bore corners around one larger, centred port. Never fit the part."""
        if len(self.holes)!=5 or self.reference or self.mesh["format"]=="dxf":
            return ()
        port=max(self.holes,key=lambda h:h.diameter)
        corners=[h for h in self.holes if h is not port]
        if len(corners)!=4 or port.diameter-2*port.error <= max(h.diameter+2*h.error for h in corners)+.0001:
            return ()
        if max(h.diameter-2*h.error for h in corners)>min(h.diameter+2*h.error for h in corners)+.0001:
            return ()
        # Equal radii and antipodal pairs identify a rectangle in any orientation.
        # The tolerance covers numerical/mesh error only, never PCB mounting tolerance.
        tol=min(.03,max(.0001,2*max(h.error for h in self.holes)))
        radii=[math.dist(port.xy,h.xy) for h in corners]
        if max(radii)-min(radii)>tol:
            return ()
        for a in corners:
            opposite=(2*port.u-a.u,2*port.v-a.v)
            if sum(math.dist(h.xy,opposite)<=tol for h in corners if h is not a)!=1:
                return ()
        return tuple(h.label for h in corners)

    @property
    def suggested(self):
        """Never guess the role of a lone optical port or mixed-size openings."""
        if not 1 <= len(self.holes) <= 4:
            return self._corners()
        if not self.reference and self.mesh["format"] != "dxf":
            # Repeated nominal diameter must be consistent with the mesh error.
            low = max(h.diameter - 2*h.error for h in self.holes)
            high = min(h.diameter + 2*h.error for h in self.holes)
            if len(self.holes) == 1 or low > high + .0001:
                return ()
        return tuple(h.label for h in self.holes)

    @property
    def selection_hint(self):
        if self._corners():
            return "已预选四角同径孔，中央大孔未选。请确认用途，X 形骨架仅试孔距。"
        if len(self.holes) > 4:
            return "识别到超过 4 个圆口，请点选或框选本次要核对的 1 至 4 孔。"
        if self.holes and not self.suggested:
            return "单个或不同直径的圆口可能是镜头、接口或通风口。请手动确认用途并选孔。"
        return "圆口按孔径和截面推荐，请核实用途。" if self.holes and not self.reference else ""


def _levels(mesh, k):
    """Prefer the midpoint of a thin, broadly triangulated flange or floor."""
    counts = Counter(p[k] for t in mesh["triangles_mm"] for p in t)
    planes = sorted(counts)
    bands = [(counts[a]+counts[b], a, b) for a, b in zip(planes, planes[1:]) if b-a > .00001]
    bands.sort(key=lambda row: (-row[0], row[1]))
    return [(a+b)/2 for _, a, b in bands[:6]]


def _clear(triangles, k, h):
    """Is the interior of the inscribed disk clear along the entire projection?

    Projection is intentionally conservative: a blind cap, rib or offset second
    plate inside this disk precludes automatic use, even far from the slice.
    """
    u, v = (k+1) % 3, (k+2) % 3
    x, y = h["x"], h["y"]
    radius = h["diameter"]/2-h["approximation_mm"]-1.e-7
    if radius <= 0:
        return False
    for tri in triangles:
        if (min(tri[0][u], tri[1][u], tri[2][u]) >= x+radius or
                max(tri[0][u], tri[1][u], tri[2][u]) <= x-radius or
                min(tri[0][v], tri[1][v], tri[2][v]) >= y+radius or
                max(tri[0][v], tri[1][v], tri[2][v]) <= y-radius):
            continue
        a, b, c = [(p[u]-x, p[v]-y) for p in tri]
        signs = []
        for p, q in ((a,b), (b,c), (c,a)):
            dx, dy = q[0]-p[0], q[1]-p[1]
            sq = dx*dx+dy*dy
            t = min(1, max(0, -(dx*p[0]+dy*p[1])/sq)) if sq else 0
            if (p[0]+t*dx)**2+(p[1]+t*dy)**2 < radius*radius:
                return False
            signs.append(_cross2(p, q, (0, 0)))
        if min(signs) > 0 or max(signs) < 0:
            return False
    return True


def inspect_part(path, units, axis="z", level=None):
    """Read a single reference mesh. Automatic scan always names its chosen plane."""
    if not isinstance(axis, str) or axis not in BASES:
        raise ValidationError("识别轴应为 x、y 或 z。")
    return _inspect_mesh(path, read_stl(path, units), axis, level)


def _inspect_mesh(path, mesh, axis="z", level=None):
    """Run the same section scan on an already decoded, verified STL."""
    problem = mesh_issue(mesh["quality"])
    if problem:
        raise ValidationError(problem)
    k = "xyz".index(axis)
    levels = [_number(level, "截面坐标")] if level is not None else _levels(mesh, k)
    if not levels:
        raise ValidationError("沿所选方向找不到可用截面，请核对模型单位或换轴。")
    best = None
    reason = "截面未找到圆孔，可换轴、指定截面或手动加点。"
    for height in levels:
        try:
            section = slice_stl(mesh, axis, height)
        except ValidationError as exc:
            if level is not None:
                raise
            reason = str(exc)
            continue
        holes, notes = [], []
        for index, h in enumerate(section["holes"], 1):
            name = f"P{index}"
            if h["quality"] != "fine":
                notes.append(f"{name} 的网格近似误差超过 0.02 mm，未自动选取。")
                continue
            if not _clear(mesh["triangles_mm"], k, h):
                notes.append(f"{name} 沿 {axis.upper()} 轴有遮挡，可能是盲孔或阶梯孔，未自动选取。")
                continue
            holes.append(Hole(name, h["x"], h["y"], h["diameter"], "mesh",
                              h["approximation_mm"], h["id"]))
        if section["unsupported_features"]:
            notes.append("非圆内环未作为圆孔。")
        if not holes:
            notes.append("本截面未找到可用圆孔，可换轴、指定截面或手动加点。")
        part = Part(Path(path), mesh, axis, height, section, tuple(holes), tuple(notes))
        if best is None or len(holes) > len(best.holes):
            best = part
        if len(holes) >= 2:
            break
    return best or Part(Path(path), mesh, axis, levels[0], {}, (), (reason,))


def inspect_dxf(path):
    """A flat DXF supports hole gauges only. Never synthesize a case around it."""
    import re
    from .core import read_dxf
    panel=read_dxf(path)
    names=Counter(h["layer"] for h in panel["holes"])
    holes=[]
    points=[p for area in panel["areas"] for p in area["points"]]
    for i,h in enumerate(panel["holes"],1):
        x,y,d=h["x"],h["y"],h["diameter"]
        layer=h["layer"]
        name=layer if names[layer]==1 and re.fullmatch(r"H[0-9]{1,4}",layer) else f"P{i}"
        holes.append(Hole(name,x,y,d,"dxf",0.,h["id"]))
        h["points"]=[(x+d/2*math.cos(j*math.pi/16),y+d/2*math.sin(j*math.pi/16)) for j in range(32)]
        points.extend(h["points"])
    x,y=zip(*points)
    panel["unsupported_features"]=[]
    data=dict(format="dxf", declared_units="mm", bounds_mm=dict(min=[min(x),min(y),0.],max=[max(x),max(y),0.]),
              source_sha256=panel["source_sha256"],triangles_mm=[])
    return Part(Path(path),data,"z",0.,panel,tuple(holes),("DXF 仅用于平面孔位试件。",))
