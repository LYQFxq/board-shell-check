"""Construct flat hole gauges directly from selected centers; never fit the inputs."""
from __future__ import annotations

import math
from itertools import combinations

from .core import ValidationError, _number
from .stl import _cross2
from .trial_planar import edges, triangulate
from .trial_output import encode, measure


def _around(points, center):
    return sorted(points, key=lambda h: math.atan2(h.v-center[1], h.u-center[0]))


def _junction(holes):
    # For a skew pattern the diagonal intersection generally differs from the centroid.
    centroid = (sum(h.u for h in holes)/len(holes), sum(h.v for h in holes)/len(holes))
    if len(holes) != 4:
        return centroid, []
    ring = _around(holes, centroid)
    a, b, c, d = [p.xy for p in ring]
    if min(_cross2(a, b, c), _cross2(b, c, d), _cross2(c, d, a), _cross2(d, a, b)) <= 1e-6:
        raise ValidationError("四孔需围成凸四边形才能做 X 形。请换孔，或改选两孔做试条。")
    t = _cross2(b, d, a)/(_cross2(b, d, a)-_cross2(b, d, c))
    center = tuple(x+(y-x)*t for x, y in zip(a, c))
    return center, [{ring[i].label, ring[i+2].label} for i in range(2)]


def _point(center, r, a):
    return center[0]+r*math.cos(a), center[1]+r*math.sin(a)


def _profiles(holes, center, rim, web, compensation):
    halves = [(h.diameter+compensation)/2 for h in holes]
    if min(halves) < .2 or max(halves) > 25:
        raise ValidationError("补偿后孔径需在 0.4 至 50 mm 内。")
    if len(holes) == 1:
        c, r = holes[0].xy, halves[0]
        n = max(64, math.ceil(math.pi/math.acos(1-min(.004/(r+rim), .8))))
        return [[_point(c, r+rim, i*math.tau/n) for i in range(n)],
                [_point(c, r, -i*math.tau/n) for i in range(n)]]
    for (h1, r1), (h2, r2) in combinations(zip(holes, halves), 2):
        if math.dist(h1.xy, h2.xy) <= r1+r2+2*rim+.001:
            raise ValidationError(f"{h1.label} 与 {h2.label} 孔环相碰，请减小环宽或换孔。")
    arms = []
    voids = []
    half = web/2
    for h, r in zip(holes, halves):
        rad = r+rim
        if half >= rad:
            raise ValidationError(f"{h.label} 处连筋过宽，请减小筋宽或增加孔环宽度。")
        d = math.dist(center, h.xy)
        if d <= rad+.001:
            raise ValidationError("交点落在孔环内，请换孔、减小环宽或改做两孔试条。")
        angle = math.atan2(h.v-center[1], h.u-center[0])
        arms.append((angle, h, rad, d-math.sqrt(rad*rad-half*half)))
        n = max(64, math.ceil(math.pi/math.acos(1-min(.004/r, .8))))
        voids.append([_point(h.xy, r, -i*math.tau/n) for i in range(n)])
    outer = []
    arms.sort(key=lambda arm: arm[0])
    for (a, h, rad, reach), (b, _, _, next_reach) in edges(arms):
        gap = (b-a) % math.tau
        if gap < 1e-5 or gap > math.pi+1e-6 or half/math.tan(gap/2) >= min(reach, next_reach)-.001:
            raise ValidationError("孔组夹角过小或连筋相叠。请减小筋宽或换一组孔。")
        end = math.pi-math.asin(half/rad)
        count = max(44, math.ceil(end/math.acos(1-min(.012/rad, .8))))
        outer.extend(_point(h.xy, rad, a-end+2*end*i/count) for i in range(count+1))
        if len(holes) > 2:
            outer.append(_point(center, half/math.sin(gap/2), a+gap/2))
    return [outer]+voids


def _solid(rings, thickness):
    tris = []
    for a, b, c in triangulate(rings):
        tris.extend([(a+(thickness,), b+(thickness,), c+(thickness,)),
                     (c+(0.,), b+(0.,), a+(0.,))])
    for r in rings:
        for a, b in edges(r):
            A, B = a+(thickness,), b+(thickness,)
            tris.extend([(a+(0.,), b+(0.,), B), (a+(0.,), B, A)])
    return tris


def profile(holes, *, rim=3.4, web=4., thickness=2.4, compensation=0.):
    holes = tuple(holes)
    if not 1 <= len(holes) <= 4:
        raise ValidationError("请选择 1 至 4 个孔。1 孔做环、2 孔做试条、3 孔做 Y 形、4 孔做 X 形。")
    if len({h.label for h in holes}) != len(holes):
        raise ValidationError("孔号重复，请重新选孔。")
    for h in holes:
        if not h.label or max(abs(_number(v, "孔坐标")) for v in h.xy) > 1e7 or _number(h.diameter, "孔径") <= 0:
            raise ValidationError("孔号、孔坐标或孔径无效。")
    rim, web = _number(rim, "孔环宽"), _number(web, "连筋宽")
    thickness, compensation = _number(thickness, "厚度"), _number(compensation, "直径补偿")
    if not (.4 <= rim <= 30 and .6 <= web <= 40 and .4 <= thickness <= 30):
        raise ValidationError("环宽限 0.4～30 mm，筋宽 0.6～40 mm，厚度 0.4～30 mm。")
    if not -2 <= compensation <= 2:
        raise ValidationError("直径补偿范围为 -2 至 +2 mm，不改变孔心。")
    center, diagonals = _junction(holes)
    rings = _profiles(holes, center, rim, web, compensation)
    report = dict(mode="frame", shape={1:"ring", 2:"strip", 3:"Y", 4:"X"}[len(holes)], junction_uv_mm=list(center),
                  settings=dict(rim=rim, web=web, thickness=thickness, compensation=compensation))
    return rings, diagonals, report


def skeleton(holes, **settings):
    """Generate and read back an unscaled flat gauge. Compensation changes Ø only."""
    holes = tuple(holes)
    rings, diagonals, report = profile(holes, **settings)
    thickness = report["settings"]["thickness"]
    triangles = _solid(rings, thickness)
    trial, mesh = encode(triangles, report)
    measure(report, mesh, "z", thickness/2, holes, report["settings"]["compensation"], diagonals, exact=True)
    return trial
