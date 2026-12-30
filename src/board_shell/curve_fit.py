"""Fixed-pose box envelopes against all triangles of one explicit STL surface.

The reported margin is the largest uniform padding per box face (L-infinity),
not a Euclidean distance, overlap volume, or a required movement. No sampling.
"""
from __future__ import annotations

from collections import Counter
from itertools import chain
import math

from .core import ValidationError
from . import footprint
from .module_library import block, caption, val
from .stl import _cross3, mesh_issue

EPS = 1e-7
STATES = {"hit":"包络干涉", "inside":"落入实体", "touch":"贴面待核", "tight":"预留不足",
          "outside":"超出壳界", "unknown":"需复核", "clear":"未触壳"}


def _clip(poly, k, limit, sign):
    """Closed halfspace clipping preserves edge and vertex contact."""
    out = []
    for i, b in enumerate(poly):
        a = poly[i-1]
        da, db = (a[k]-limit)*sign, (b[k]-limit)*sign
        if da*db < 0:
            t = da/(da-db)
            out.append(tuple(limit if j == k else a[j]+(b[j]-a[j])*t for j in range(3)))
        if db >= 0:
            out.append(b)
    return out


def _trim(tri, box, axes, pad=0.):
    poly = tri
    for k in axes:
        poly = _clip(_clip(poly,k,box[k]-pad,1),k,box[k+3]+pad,-1)
        if not poly:
            break
    return poly


def _axis_gap(tri, center, half, base, bound):
    """SAT for triangle/AABB. L1-normalize every axis so each unit of padding
    grows its projection interval by one at each end. No axis changes as the
    box grows. The last separating interval to close gives the first contact.
    """
    a,b,c = tri
    axes = [_cross3(a,b,c)]
    for p, q in ((a,b), (b,c), (c,a)):
        x,y,z = q[0]-p[0], q[1]-p[1], q[2]-p[2]
        axes.extend(((0.,-z,y),(z,0.,-x),(-y,x,0.)))
    cx,cy,cz = center
    dx,dy,dz = half
    for x,y,z in axes:
        u,v,w = abs(x),abs(y),abs(z)
        length = u+v+w
        if not length:
            continue
        radius = u*dx+v*dy+w*dz
        t = x*cx+y*cy+z*cz
        d = a[0]*x+a[1]*y+a[2]*z-t
        e = b[0]*x+b[1]*y+b[2]*z-t
        f = c[0]*x+c[1]*y+c[2]*z-t
        base = max(base, (max(min(d,e,f),-max(d,e,f))-radius)/length)
        if base >= bound:
            break
    return base


class _Facets(tuple):
    """Keep scan order for ties, but bound small runs of neighbouring faces."""

    def __init__(self, records):
        self.blocks = []
        for start in range(0, len(self), 48):
            run = self[start:start+48]
            x,y,z,X,Y,Z,_ = zip(*run)
            self.blocks.append(((min(x),min(y),min(z),max(X),max(Y),max(Z)), run))


def _facets(mesh):
    return _Facets((min(a[0],b[0],c[0]), min(a[1],b[1],c[1]), min(a[2],b[2],c[2]),
             max(a[0],b[0],c[0]), max(a[1],b[1],c[1]), max(a[2],b[2],c[2]), (a,b,c))
            for a,b,c in mesh["triangles_mm"])


def _distance(facets, box):
    x,y,z,X,Y,Z = box
    center = ((x+X)/2, (y+Y)/2, (z+Z)/2)
    half = ((X-x)/2, (Y-y)/2, (Z-z)/2)
    best = roof = math.inf
    closest = None
    for bounds, run in getattr(facets, "blocks", ((None, facets),)):
        if bounds is not None:
            a,b,c,A,B,C = bounds
            # A distant face can still set the roof. Skip a run only when it
            # cannot improve EITHER quantity, using the same strict ties below.
            overhead = C >= z and c < roof and a <= X and A >= x and b <= Y and B >= y
            if not overhead and (a-X >= best or b-Y >= best or c-Z >= best or
                                 x-A >= best or y-B >= best or z-C >= best):
                continue
        for a,b,c,A,B,C,tri in run:
            # Minimum overhead surface over the FULL footprint, not one ray through its center.
            if C >= z and c < roof and a <= X and A >= x and b <= Y and B >= y:
                top = _clip(_trim(tri,box,(0,1)),2,z,1)
                if top:
                    roof = min(roof, min(p[2] for p in top))
            if a-X >= best or b-Y >= best or c-Z >= best or x-A >= best or y-B >= best or z-C >= best:
                continue
            lower = max(a-X,b-Y,c-Z,x-A,y-B,z-C)
            distance = _axis_gap(tri, center, half, lower, best)
            if distance < best:
                best, closest = distance, tri
    # For intersections, choose an interior point of an actual clipped triangle.
    region = _trim(closest, box, (0,1,2), max(0.,best)+EPS)
    witness = [sum(p[k] for p in region)/len(region) for k in range(3)] if region else None
    return best, witness, (None if math.isinf(roof) else roof)


def _inside(facets, box):
    """A box wholly inside solid material never crosses its boundary.

    Use ray parity only when the center is separated from all triangles.
    Discard rays near shared edges. Fall back to signed solid angle rather
    than counting ambiguous crossings on a shared diagonal twice.
    """
    point = tuple((a+b)*.5 for a,b in zip(box,box[3:]))
    for k in (2,0,1):
        u,v = (k+1)%3, (k+2)%3
        x,y,z = point[u],point[v],point[k]
        count = 0
        candidates = facets
        if isinstance(facets, _Facets):
            candidates = chain.from_iterable(
                run for b, run in facets.blocks
                if b[u] <= x <= b[u+3] and b[v] <= y <= b[v+3] and b[k+3] >= z)
        for rec in candidates:
            if rec[u] > x or rec[u+3] < x or rec[v] > y or rec[v+3] < y or rec[k+3] < z:
                continue
            a,b,c = rec[-1]
            ax,ay = a[u]-x,a[v]-y
            bx,by = b[u]-x,b[v]-y
            cx,cy = c[u]-x,c[v]-y
            p,q,r = bx*cy-by*cx,cx*ay-cy*ax,ax*by-ay*bx
            tol = 1e-11*max(1.,abs(p)+abs(q)+abs(r))
            if min(p,q,r) < -tol and max(p,q,r) > tol:
                continue
            if min(abs(p),abs(q),abs(r)) <= tol:
                break
            if (p*a[k]+q*b[k]+r*c[k])/(p+q+r) > z:
                count += 1
        else:
            return bool(count%2)

    def angle(tri):
        a,b,c = [(t[0]-point[0],t[1]-point[1],t[2]-point[2]) for t in tri]
        x,y,z = math.hypot(*a),math.hypot(*b),math.hypot(*c)
        det = (a[0]*(b[1]*c[2]-b[2]*c[1]) + a[1]*(b[2]*c[0]-b[0]*c[2])
               + a[2]*(b[0]*c[1]-b[1]*c[0]))
        dot = sum(z*a[i]*b[i]+y*a[i]*c[i]+x*b[i]*c[i] for i in range(3))
        return 2*math.atan2(det, x*y*z+dot)
    winding = abs(math.fsum(angle(t[-1]) for t in facets))/(4*math.pi)
    if winding < 1e-5:
        return False
    if abs(winding-1.) < 1e-5:
        return True
    return None


def _row(facets, bounds, box, gap, rim=None):
    probe = box
    if rim and not footprint.rectangle(rim):
        distance, witness, roof, center = footprint.distance(facets, box, rim)
        probe = center*2
    else:
        distance, witness, roof = _distance(facets, box)
    outside = any(box[i] < bounds["min"][i]-EPS or box[i+3] > bounds["max"][i]+EPS for i in range(3))
    inside = False if distance < -EPS or outside else _inside(facets, probe)
    if not witness or inside is None:
        state = "unknown"
    elif distance < -EPS:
        state = "hit"
    elif inside:
        state, roof = "inside", None
        witness = [(a+b)/2 for a,b in zip(probe,probe[3:])]
    elif distance <= EPS:
        state = "touch"
    elif outside:
        state = "outside"
    elif distance < gap-EPS:
        state = "tight"
    else:
        state = "clear"
    return dict(state=state, witness_mm=witness, roof_z_mm=roof, outside_bounds=outside,
                margin_mm=None if state in ("unknown","hit","inside") else max(0.,distance),
                roof_delta_mm=roof-box[5] if roof is not None else None)


def fit(mesh, items, gap=.3, *, facets=None):
    issue = mesh_issue(mesh["quality"])
    if issue:
        raise ValidationError(issue)
    gap = val(gap,"每面预留",0.,100.)
    if not isinstance(items,(list,tuple)) or not 1 <= len(items) <= 150:
        raise ValidationError("请指定 1 至 150 项待验包络。")
    if facets is None:
        facets = _facets(mesh)
    rows, seen, cache = [], set(), {}
    for item in items:
        if not isinstance(item,dict):
            raise ValidationError("每个包络都需给定位号和三轴范围。")
        ref = caption(item.get("ref"),"位号")
        board = item.get("board","")
        if board not in ("","A","B") or (board,ref) in seen:
            raise ValidationError("板版次应为 A、B 或空，每一版内位号须唯一。")
        seen.add((board,ref))
        box = block(item.get("box"))
        if min(b-a for a,b in zip(box,box[3:])) < .0001:
            raise ValidationError("包络厚度不能小于 0.0001 mm。")
        rim = footprint.outline(item, box)
        key = (tuple(box),tuple(map(tuple,rim or ())))
        if key not in cache:
            cache[key] = _row(facets, mesh["bounds_mm"], box, gap, rim)
        rows.append(dict(ref=ref, board=board, box=box, **cache[key]))
        if rim:
            rows[-1]["outline_mm"] = rim
    irregular = any("outline_mm" in row for row in rows)
    return dict(schema="board-shell/curve-fit-1",
                scope="one-surface-static-prisms" if irregular else "one-surface-static-boxes",
                source=mesh["source_name"], source_sha256=mesh["source_sha256"],
                units="mm", declared_units=mesh["declared_units"], bounds_mm=mesh["bounds_mm"],
                part=mesh.get("part_id",1), parts=mesh.get("part_count",1), triangles=len(facets),
                physical_test="pending", required_mm=gap, metric="axis-padding-Linf",
                rows=rows, counts=dict(Counter(row["state"] for row in rows)),
                warnings=list(mesh["warnings"])+[
                    ("带板框的 PCB 按真实直线外轮廓和板厚检查，保留凹口及斜边，内孔不扣除。其余物体使用轴对齐包络。"
                     if irregular else "包络按轴对齐实心长方体逐件检查。孔槽、圆角不扣除，圆柱按外接方框，可能偏保守。"),
                    ("余量按 XYZ 三轴同时向两侧扩张计算。Z 余量只看真实投影范围内的上方壳面。"
                     if irregular else "余量为六个面同时外扩至碰壳的单面值，不是欧氏距离。Z 余量仅针对正上方。"),
                    "未触壳仅说明该位置的给定包络。未检查进出路径、器件互碰、安装支承、材料公差或整机适配。"])
