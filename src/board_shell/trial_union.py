"""Union of two CCW outlines with transversal intersections and no input voids."""
from __future__ import annotations

import math
from .core import ValidationError, _signed_area
from .stl import _contains, _cross2
from .trial_planar import edges


def join_outlines(first, second):
    outlines = [list(edges(ring)) for ring in (first, second)]
    splits = [[{0.:a, 1.:b} for a,b in contour] for contour in outlines]
    for i,(a,b) in enumerate(outlines[0]):
        for j,(c,d) in enumerate(outlines[1]):
            if (max(a[0],b[0]) < min(c[0],d[0]) or min(a[0],b[0]) > max(c[0],d[0]) or
                    max(a[1],b[1]) < min(c[1],d[1]) or min(a[1],b[1]) > max(c[1],d[1])):
                continue
            t0,t1 = _cross2(c,d,a),_cross2(c,d,b)
            s0,s1 = _cross2(a,b,c),_cross2(a,b,d)
            if abs(t0-t1) < 1e-10:
                if abs(t0) < 1e-10:
                    raise ValidationError("连接筋与边界共线，请略调筋宽。")
                continue
            t, s = t0/(t0-t1), s0/(s0-s1)
            if not -1e-10 <= min(t,s) or max(t,s) > 1+1e-10:
                continue
            t = 0. if t < 1e-10 else 1. if t > 1-1e-10 else t
            s = 0. if s < 1e-10 else 1. if s > 1-1e-10 else s
            p = splits[0][i].get(t) or splits[1][j].get(s)
            if p is None:
                p = (a[0]+(b[0]-a[0])*t, a[1]+(b[1]-a[1])*t)
            splits[0][i][t] = splits[1][j][s] = p
    links = {}
    for parts, other in zip(splits, (second, first)):
        for cut in parts:
            line = [cut[k] for k in sorted(cut)]
            for a,b in zip(line,line[1:]):
                if math.dist(a,b) <= 1e-9:
                    continue
                if not _contains(other, ((a[0]+b[0])/2, (a[1]+b[1])/2)):
                    if a in links:
                        raise ValidationError("连接处出现多余分支，请调整连筋宽度。")
                    links[a] = b
    if set(links) != set(links.values()):
        raise ValidationError("无法连续连接立板与圆环，请调整孔环或筋宽。")
    rings = []
    while links:
        start = current = next(iter(links))
        loop = []
        while True:
            loop.append(current)
            current = links.pop(current)
            if current == start:
                break
        rings.append(loop)
    if sum(_signed_area(r) > 0 for r in rings) != 1:
        raise ValidationError("立板与孔组没有可靠相连。请调整立板范围。")
    return sorted(rings, key=_signed_area, reverse=True)
