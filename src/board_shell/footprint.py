"""Simple XY board outlines extruded through a constant thickness.

The outer rectangle is a broad phase only. Internal diagonals of the planar
triangulation are not board edges. No tessellated approximation of the STL
or discrete sampling of the prism is used here.
"""
from __future__ import annotations

from functools import lru_cache
import math

from .core import ValidationError, _distance_segment, _signed_area, validate_outline
from .stl import _cross3
from .trial_planar import edges, triangulate


def outline(item, box):
    """Return the explicit rim without the repeated closing point."""
    if "outline_mm" not in item:
        return None
    raw = item["outline_mm"]
    if item.get("ref") != "PCB":
        raise ValidationError("异形板框 outline_mm 仅用于位号 PCB。元件请填写三轴包络。")
    if not isinstance(raw, (list, tuple)) or not 3 <= len(raw) <= 513:
        raise ValidationError("异形板框需要 3 至 512 个不同的平面顶点。")
    pts = list(raw)
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    if len(pts) > 513:
        raise ValidationError("板框顶点超过 512 个，请简化直线板框。")
    rim = validate_outline(pts)[:-1]
    xs, ys = zip(*rim)
    if any(abs(p-b) > 1e-7 for p,b in zip(
            (min(xs),min(ys),max(xs),max(ys)),(box[0],box[1],box[3],box[4]))):
        raise ValidationError("板框坐标与包络 XY 边界不一致，请核对原点、单位和板框范围。")
    return rim


def rectangle(rim):
    return len(rim) == 4 and all(a[0] == b[0] or a[1] == b[1] for a,b in edges(rim))


def cells(rim):
    return _cells(tuple(map(tuple, rim)))


@lru_cache(maxsize=64)
def _cells(points):
    pts = list(points)
    if _signed_area(pts) < 0:
        pts.reverse()
    return tuple(triangulate([pts]))


def _gap(tri, cell, z0, z1, base, stop):
    """Separating axes for (prism + [-d,d]^3) versus a mesh triangle.

    Prism side normals, Z, the mesh normal and edge cross products suffice.
    Include cube faces and cube edges as padding can introduce extra faces.
    Each normalized interval gap is in axis-padding mm.
    """
    sides = [(b[0]-a[0], b[1]-a[1]) for a,b in edges(cell)]
    axes = [(y,-x,0.) for x,y in sides]
    axes.append(_cross3(*tri))
    for a,b in edges(tri):
        u,v,w = (b[i]-a[i] for i in range(3))
        axes.extend(((v,-u,0.), (0.,w,-v), (-w,0.,u)))
        axes.extend((-w*y, w*x, u*y-v*x) for x,y in sides)
    for x,y,z in axes:
        length = abs(x)+abs(y)+abs(z)
        if not length:
            continue
        s = [x*a+y*b for a,b in cell]
        lo = min(s) + z*(z0 if z >= 0 else z1)
        hi = max(s) + z*(z1 if z >= 0 else z0)
        t = [x*a+y*b+z*c for a,b,c in tri]
        base = max(base, (lo-max(t))/length, (min(t)-hi)/length)
        if base >= stop:
            break
    return base


def _trim_cell(poly, cell, pad=0.):
    # Callers already clipped to the cell's XY box grown by the same pad.
    for (x,y),(X,Y) in edges(cell):
        if not poly:
            break
        dx,dy = X-x,Y-y
        values = [dx*(p[1]-y)-dy*(p[0]-x) + pad*(abs(dx)+abs(dy)) for p in poly]
        out = []
        for i,b in enumerate(poly):
            a = poly[i-1]
            da,db = values[i-1],values[i]
            if da*db < 0.:
                t = da/(da-db)
                out.append(tuple(p+t*(q-p) for p,q in zip(a,b)))
            if db >= 0.:
                out.append(b)
        poly = out
    return poly


def _center(poly):
    return [math.fsum(p[k] for p in poly)/len(poly) for k in range(3)]


def distance(facets, box, rim):
    """Return L-infinity margin, witness, roof and a known interior point."""
    from .curve_fit import EPS, _clip, _trim
    z,Z = box[2],box[5]
    parts = []
    for cell in cells(rim):
        xs,ys = zip(*cell)
        parts.append(((min(xs),min(ys),z,max(xs),max(ys),Z),cell))
    best = roof = math.inf
    witness = None
    x0,y0,_,x1,y1,_ = box
    for a,b,c,A,B,C,tri in facets:
        # Cheap rejection against the entire outline. Even after a hit the
        # lowest overhead surface is still needed for the signed Z reading.
        high = C >= z and c < roof
        lower = max(a-x1,b-y1,x0-A,y0-B)
        if (not high or lower>0) and max(lower,z-C,c-Z) >= best:
            continue
        for bounds,cell in parts:
            x,y,_,X,Y,_ = bounds
            flat = max(a-X,b-Y,x-A,y-B)
            if high and flat <= 0 and c < roof:
                top = _trim_cell(_clip(_trim(tri,bounds,(0,1)),2,z,1),cell)
                if top:
                    roof = min(roof,min(p[2] for p in top))
            lower = max(flat,z-C,c-Z)
            if lower >= best:
                continue
            d = _gap(tri,cell,z,Z,lower,best)
            if d >= best:
                continue
            pad = max(0.,d)+EPS
            region = _trim_cell(_trim(tri,bounds,(0,1,2),pad),cell,pad)
            best, witness = d, _center(region) if region else None
            if abs(d) <= EPS:
                # A shell side coincident with an internal diagonal penetrates
                # the board whenever it reaches an interior material point.
                exact = _trim_cell(_trim(tri,bounds,(0,1,2)),cell)
                if exact:
                    point = _center(exact)
                    if (z+EPS < point[2] < Z-EPS and
                            min(_distance_segment(point[:2],p,q) for p,q in edges(rim)) > EPS):
                        best, witness = -2*EPS, point
    first = parts[0][1]
    interior = [sum(t)/3 for t in zip(*first)] + [(z+Z)/2]
    return best,witness,None if math.isinf(roof) else roof,interior


def intersection(rim, box):
    """Area plus XY bounds of all parts clipped to the given rectangle.

    This is also used for support and first axial contact. The components
    can be disjoint. A single crossing segment counts as contact, area 0.
    """
    from .curve_fit import _trim
    regions = [_trim([(x,y,0.) for x,y in t],box,(0,1)) for t in cells(rim)]
    points = [p for poly in regions for p in poly]
    if not points:
        return 0., None
    xs,ys,_ = zip(*points)
    return (math.fsum(abs(_signed_area(poly)) for poly in regions if len(poly)>=3),
            (min(xs),min(ys),max(xs),max(ys)))


def mounting(rim, box):
    area,_ = intersection(rim, box)
    full = (box[3]-box[0])*(box[4]-box[1])
    if area <= 1e-12:
        return "outside"
    return "within" if math.isclose(full,area,rel_tol=1e-12,abs_tol=1e-11) else "overhang"
