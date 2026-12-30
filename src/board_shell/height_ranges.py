"""Find the allowed spacer heights by clipping shell facets, without a step grid."""
from __future__ import annotations

from .curve_fit import EPS, _inside, _trim
from .footprint import _trim_cell, cells, rectangle


def _hull(points):
    """Convex hull of a triangle swept by a rectangle of XY translations."""
    points = sorted(set(points))

    def chain(order):
        run = []
        for x, y in order:
            while len(run) >= 2:
                (a, b), (u, v) = run[-2:]
                if (u-a)*(y-b) > (v-b)*(x-a):
                    break
                run.pop()
            run.append((x, y))
        return run[:-1]

    return chain(points) + chain(reversed(points))


def swept(item, tol, extra=0.):
    """Translate the whole rigid assembly. Do not add relative error between its parts."""
    x, y, z, X, Y, Z = item["box"]
    dx, dy, dz = tol["x"], tol["y"], tol["height"]
    low, top = z-dz, Z+dz+extra
    rim = item.get("outline_mm")
    if rim and rim[0] == rim[-1]:
        rim = rim[:-1]
    if not rim or rectangle(rim):
        yield [x-dx, y-dy, low, X+dx, Y+dy, top], None
        return
    for tri in cells(rim):
        polygon = _hull((a+i, b+j) for a, b in tri for i in (-dx, dx) for j in (-dy, dy))
        xs, ys = zip(*polygon)
        yield [min(xs), min(ys), low, max(xs), max(ys), top], polygon


def _cuts(facets, box, polygon, gap, start, end):
    # At height h the material occupies [z-h, Z-h]. A clipped triangle
    # forbids an open interval. Tangency at exactly the requested gap is OK.
    x, y, z, X, Y, Z = box
    pad = max(0., gap-1e-10)
    for a, b, c, A, B, C, tri in facets:
        if (a > X+pad or b > Y+pad or A < x-pad or B < y-pad
                or z-C-gap > end or Z-c+gap < start):
            continue
        poly = _trim(tri, box, (0, 1), pad)
        if polygon:
            poly = _trim_cell(poly, polygon, pad)
        if poly:
            values = [p[2] for p in poly]
            yield z-max(values)-gap, Z-min(values)+gap


def _outside(facets, probes, height):
    # No facet can be crossed inside a surviving interval. One interior
    # point per connected part suffices to reject material trapped in solid.
    for x, y, z in probes:
        if _inside(facets, [x, y, z-height]*2) is not False:
            return False
    return True


def windows(facets, bounds, parts, tol, floor, gap, rotation):
    """Input geometry is at zero spacer height. Limits refer to NOMINAL height."""
    low, high = .3+tol["height"], 10.-tol["height"]
    lower = upper = "stock"
    cuts, probes = [], []
    for ref, part, extra in parts:
        for i, (box, polygon) in enumerate(swept(part, tol, extra)):
            x, y, z, X, Y, Z = box
            if any(box[k] < bounds["min"][k]-EPS or box[k+3] > bounds["max"][k]+EPS
                   for k in (0, 1)):
                return []
            if Z-bounds["max"][2] > low:
                low, lower = Z-bounds["max"][2], ref
            if z-bounds["min"][2] < high:
                high, upper = z-bounds["min"][2], ref
            if z-floor-gap < high:
                high, upper = z-floor-gap, "floor"
            if high < low-1e-9:
                return []
            if not i:
                cx, cy = (x+X)/2, (y+Y)/2
                if polygon:
                    cx, cy = (sum(axis)/len(polygon) for axis in zip(*polygon))
                probes.append((cx, cy, (z+Z)/2))
            cuts.extend((a, b, ref) for a, b in _cuts(facets, box, polygon, gap, low, high))
    intervals = []

    def keep(end, cause):
        end = max(low, end)
        if _outside(facets, probes, (low+end)/2):
            intervals.append(dict(min_mm=low, max_mm=end, rotation=rotation,
                                  low_ref=lower, high_ref=cause))

    for a, b, ref in sorted(cuts):
        if b <= low or a > high:
            continue
        if a >= low-1e-9:
            keep(a, ref)
        low, lower = b, ref
        if low > high+1e-9:
            break
    if low <= high+1e-9:
        keep(high, upper)
    return intervals
