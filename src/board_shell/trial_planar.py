"""Oriented planar faces with voids. Keep every boundary subdivision."""
from __future__ import annotations

import math

from .core import ValidationError, _signed_area
from .stl import _cross2, _contains, _meet


def edges(ring):
    return zip(ring, ring[1:] + ring[:1])


def _intersects(a, b, c, d):
    if (max(a[0], b[0]) < min(c[0], d[0]) or max(c[0], d[0]) < min(a[0], b[0]) or
            max(a[1], b[1]) < min(c[1], d[1]) or max(c[1], d[1]) < min(a[1], b[1])):
        return False
    return _meet(a, b, c, d, 1e-9)


def _validate(rings):
    if sum(map(len, rings)) > 3200:
        raise ValidationError("切口轮廓过密，请换一个切面或先降低 STL 细分。")
    seen = set()
    segments = []
    for ring in rings:
        if len(ring) < 3 or abs(_signed_area(ring)) < 1e-8:
            raise ValidationError("存在零面积轮廓，请调整选区或孔位。")
        for a, b in edges(ring):
            if a in seen or math.dist(a, b) < 1e-7:
                raise ValidationError("轮廓相切或存在极短边，请轻移切面或调整连筋。")
            seen.add(a)
            segments.append((a, b) if a < b else (b, a))
    segments.sort()
    for i, (a, b) in enumerate(segments):
        for j in range(i+1, len(segments)):
            c, d = segments[j]
            if c[0] > b[0]:
                break
            if a not in (c, d) and b not in (c, d) and _intersects(a, b, c, d):
                raise ValidationError("轮廓交叠，不能生成单件。请缩小孔环或连筋，或调整所选范围。")


def _bridge(outer, holes):
    """Join each inner to a visible existing vertex. No new boundary points."""
    rim = list(outer)
    for i, inner in enumerate(holes):
        a = min(inner)
        candidates = sorted(range(len(rim)), key=lambda j: math.dist(rim[j], a))
        for index in candidates:
            b = rim[index]
            # A bridge endpoint occurs twice. Join through the material wedge
            # of this occurrence, never through the other side of an earlier cut.
            prev, nxt = rim[index-1], rim[(index+1) % len(rim)]
            left = _cross2(prev, b, a)
            right = _cross2(b, nxt, a)
            turn = _cross2(prev, b, nxt)
            if (min(left,right) if turn >= 0 else max(left,right)) < -1e-9:
                continue
            if abs(left) < 1e-9 or abs(right) < 1e-9:
                continue
            mid = ((a[0]+b[0])/2, (a[1]+b[1])/2)
            if not _contains(outer, mid) or any(_contains(h, mid) for h in holes):
                continue
            if any(_intersects(a, b, c, d) for ring in [rim]+holes[i:] for c, d in edges(ring)
                   if a not in (c, d) and b not in (c, d)):
                continue
            j = inner.index(a)
            rim = rim[:index+1] + inner[j:] + inner[:j+1] + rim[index:]
            break
        else:
            raise ValidationError("无法跨过内孔可靠封口，请调整试件范围。")
    return rim


def _ear(poly, i):
    a, b, c = poly[i-1], poly[i], poly[(i+1) % len(poly)]
    if _cross2(a, b, c) <= 1e-9:
        return False
    left, right = min(a[0], b[0], c[0]), max(a[0], b[0], c[0])
    low, high = min(a[1], b[1], c[1]), max(a[1], b[1], c[1])
    for p in poly:
        if left <= p[0] <= right and low <= p[1] <= high and p not in (a, b, c):
            if (_cross2(a, b, p) >= -1e-9 and _cross2(b, c, p) >= -1e-9
                    and _cross2(c, a, p) >= -1e-9):
                return False
    return True


def _ears(poly):
    pivot = 0
    while len(poly) >= 3:
        n = len(poly)
        for offset in range(n):
            i = (pivot+offset) % n
            if _ear(poly, i):
                yield poly[i-1], poly[i], poly[(i+1) % n]
                del poly[i]
                pivot = i-1
                break
        else:
            raise ValidationError("无法保留全部切口边界封口。请将切面稍移，避开薄壁、切点或尖角。")


def triangulate(rings):
    """Return CCW triangles for CCW islands and CW voids, including nested islands."""
    _validate(rings)
    areas = [_signed_area(r) for r in rings]
    groups = {i: [] for i, area in enumerate(areas) if area > 0}
    for i, hole in enumerate(rings):
        containers = [j for j, r in enumerate(rings) if i != j and _contains(r, hole[0])]
        if (areas[i] > 0) != (len(containers) % 2 == 0):
            raise ValidationError("内外圈方向或嵌套异常，请确认网格朝向、孔距与连筋宽度。")
        if areas[i] < 0:
            groups[min(containers, key=lambda j: abs(areas[j]))].append(hole)
    triangles = []
    for i, holes in groups.items():
        poly = _bridge(rings[i], sorted(holes, key=min))
        triangles.extend(_ears(poly))
    total = math.fsum(_cross2(a, b, c)/2 for a, b, c in triangles)
    if not math.isclose(total, sum(areas), rel_tol=1e-9, abs_tol=1e-7):
        raise ValidationError("封口三角形面积不守恒，已停止导出。")
    return triangles
