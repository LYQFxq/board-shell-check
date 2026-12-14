"""One-piece hole skeleton, mounting tabs, upright and preserved source windows."""
from __future__ import annotations

from dataclasses import replace
import math

from .core import ValidationError, _signed_area
from .stl import slice_stl
from .trial_frame import profile
from .trial_planar import edges, triangulate
from .trial_output import encode, measure, READBACK_MM
from .trial_union import join_outlines
from .trial_wall import discover_wall, local, original


def _rail(holes, settings, wall):
    # Bring a short tongue from each near-side ring to a full-width rail.
    width = settings["web"]
    inner = wall.inner
    first = min(h.v for h in holes)
    margin = min(h.v-inner-(h.diameter+settings["compensation"])/2-settings["rim"] for h in holes)
    if margin < .65:
        raise ValidationError("孔环离立板过近，请减小环宽或改选其他侧。")
    back = inner+min(max(1., width*.4), margin-.2)
    near = [h for h in holes if h.v-first <= width and wall.lo+width/2+.05 < h.u < wall.hi-width/2-.05]
    if not near:
        raise ValidationError("没有选中能接至立板的孔，请扩大立板范围或更换孔组。")
    near.sort(key=lambda h: h.u)
    if len(near) > 2:
        near = [near[0], near[-1]]
    path = [(wall.lo, inner), (wall.hi, inner), (wall.hi, back)]
    for h in reversed(near):
        r = (h.diameter+settings["compensation"])/2+settings["rim"]
        if width/2 >= r-.05:
            raise ValidationError("连接舌宽于孔环。请减小筋宽。")
        # The end lies inside the outer disk. Hole voids are subtracted later.
        high = h.v
        path.extend([(h.u+width/2,back), (h.u+width/2,high),
                     (h.u-width/2,high), (h.u-width/2,back)])
    path.append((wall.lo, back))
    return path, [h.label for h in near]


def _remove_blank(wall, web):
    """Keep a perimeter and full webs around original cutouts, trim blank bays."""
    border = min(max(2.0,web*.8), 8.)
    limits = []
    for loop in wall.openings:
        xs = [p[0] for p in loop]
        limits.append((min(xs),max(xs)))
    zones = []
    left = wall.lo
    for x, X in sorted(limits)+[(wall.hi,wall.hi)]:
        if x-left > 2*border+6:
            zones.append((left+border,x-border))
        left = max(left, X)
    low, high = wall.floor+border, wall.top-border
    if high-low < 6:
        return []
    voids = []
    for a,b in zones:
        # Two diagonal braces remain in each broad bay. For small bays retain
        # the full face to avoid inventing a slot close to an actual opening.
        w, h = b-a, high-low
        if min(w,h) < max(9.,web*2.5):
            continue
        dx = web*.45*math.hypot(w,h)/h
        dy = web*.45*math.hypot(w,h)/w
        cx, cz = (a+b)/2, (low+high)/2
        if min(b-cx-dx, high-cz-dy) < 2:
            continue
        voids.extend([[(a+dx,low),(cx,cz-dy),(b-dx,low)],
                      [(b,low+dy),(cx+dx,cz),(b,high-dy)],
                      [(b-dx,high),(cx,cz+dy),(a+dx,high)],
                      [(a,high-dy),(cx-dx,cz),(a,low+dy)]])
    return voids


def _quad(out, a,b,c,d):
    out.extend(((a,b,c),(a,c,d)))


def _plate(rings, wall, lower):
    out = []
    top = wall.floor
    for a,b,c in triangulate(rings):
        out.append(((*a,top),(*b,top),(*c,top)))
        out.append(((*c,lower),(*b,lower),(*a,lower)))
    seam = 0
    for loop in rings:
        for a,b in edges(loop):
            if a[1] == b[1] == wall.inner:
                seam += 1
                continue
            _quad(out, (*a,lower),(*b,lower),(*b,top),(*a,top))
    if seam != 1:
        raise ValidationError("骨架与立板连接边界异常。")
    return out


def _faces(wall, lower, voids):
    # At the rear the face starts at the assembly datum, leaving the underside
    # open for the base. At the front it extends down to the build plane.
    l,r,z,t = wall.lo, wall.hi, wall.floor, wall.top
    front = [(l,lower),(r,lower),(r,z),(r,t),(l,t),(l,z)]
    back = [(l,z),(r,z),(r,t),(l,t)]
    def front_point(p):
        return p[0], wall.outer, p[1]
    def back_point(p):
        return p[0], wall.inner, p[1]
    out = []
    for a,b,c in triangulate([front]+voids):
        out.append(tuple(map(front_point, (a,b,c))))
    for a,b,c in triangulate([back]+voids):
        out.append(tuple(map(back_point, (c,b,a))))
    for loop in [front]+voids:
        for a,b in edges(loop):
            _quad(out, front_point(a), back_point(a), back_point(b), front_point(b))
    return out


def _read_wall(mesh, report, wall, voids):
    vertical = wall.side in ("left","right")
    k = 0 if vertical else 1
    shift = report["origin_mm"]
    plane = original(wall.side, 0, wall.plane)[k]
    section = slice_stl(mesh, "xy"[k], plane-shift[k])
    def local_point(point):
        p = list(shift)
        p[(k+1)%3] += point[0]
        p[(k+2)%3] += point[1]
        return local(wall.side, p[0], p[1])[0], p[2]
    rings = [[local_point(p) for p in row["points"]]
             for row in section["holes"]+section["unsupported_features"]]
    if len(rings) != len(voids) or len(section["areas"]) != 1:
        raise ValidationError("试件立板回读的开口数量不一致。")
    measured = []
    for expected in voids:
        match = next((loop for loop in rings if len(loop)==len(expected) and
                      all(any(math.dist(p,q) <= READBACK_MM for p in loop) for q in expected)), None)
        if not match:
            raise ValidationError("立板开口回读坐标不符。")
        rings.remove(match)
        measured.append([list(p) for p in match])
    return measured[:len(wall.openings)]


def upright(part, holes, *, side="front", span=None, lighten=True, **settings):
    if not isinstance(lighten, bool):
        raise ValidationError("请选择是否镂空立板。")
    wall = discover_wall(part, side, span)
    rotated = [replace(h,u=u,v=v) for h in holes for u,v in [local(side, *h.xy)]]
    rings, diagonals, report = profile(rotated, **settings)
    spec = report["settings"]
    rail, tab_names = _rail(rotated, spec, wall)
    plate = join_outlines(rings[0], rail)+rings[1:]
    bottom = wall.floor-spec["thickness"]
    relief = _remove_blank(wall, spec["web"]) if lighten else []
    voids = [list(loop) for loop in wall.openings]+relief
    local_mesh = _plate(plate, wall, bottom)+_faces(wall, bottom, voids)
    triangles = [tuple((*original(side,u,v),z) for u,v,z in t) for t in local_mesh]
    report.update(mode="upright", junction_uv_mm=list(original(side, *report["junction_uv_mm"])))
    spec.update(side=side, span=list(wall.span), lighten=lighten)
    trial, mesh = encode(triangles, report)
    measure(report, mesh, "z", (bottom+wall.floor)/2, holes, spec["compensation"], diagonals)
    openings = _read_wall(mesh, report, wall, voids)
    report["upright"] = dict(side=side, source_floor_mm=wall.floor, height_mm=wall.top-wall.floor,
        wall_mm=wall.inner-wall.outer, span_mm=list(wall.span), hole_tabs=tab_names,
        opening_count=len(openings), opening_profiles_local_uz_mm=openings,
        relief_count=len(relief), print_datum_z_mm=wall.floor-report["origin_mm"][2],
        preserved_scope="straight-wall-and-selected-centers")
    return trial
