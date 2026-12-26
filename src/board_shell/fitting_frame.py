"""An open, one-piece bridge between two different hole patterns. Coordinates in mm."""
from __future__ import annotations

from heapq import heappop, heappush
import math

from .core import ValidationError, _signed_area
from .curve_fit import fit
from .retro_adapter import mount_seats, _adapter
from .stl import slice_stl, mesh_issue
from .trial_output import volume


def _route(start, goal, forbidden, bounds):
    """Shortest rectilinear path on a 1 mm grid, charging for turns as a tie breaker."""
    x0, y0, x1, y1 = bounds
    if start in forbidden or goal in forbidden:
        raise ValidationError("支座空间与禁入区重叠，请调整板位或复核实测尺寸。")
    first = (*start, 0)
    prev = {first: None}
    cost = {first: (0, 0)}
    q = [(0, 0, 0, first)]
    while q:
        _, bends, n, cur = heappop(q)
        if cost[cur] != (n, bends):
            continue
        x, y, last = cur
        if (x,y) == goal:
            points = []
            while cur is not None:
                points.append(cur[:2])
                cur = prev[cur]
            # No intermediate vertices along a constant direction.
            points.reverse()
            return [p for i,p in enumerate(points) if not i or i==len(points)-1 or
                    (points[i-1][0]!=points[i+1][0] and points[i-1][1]!=points[i+1][1])]
        for u,v,axis in ((x-1,y,1),(x+1,y,1),(x,y-1,2),(x,y+1,2)):
            if not (x0<=u<=x1 and y0<=v<=y1) or (u,v) in forbidden:
                continue
            node = (u,v,axis)
            score = (n+1, bends+int(last!=0 and last!=axis))
            if score < cost.get(node, (math.inf,0)):
                cost[node], prev[node] = score, cur
                heappush(q, (n+1+abs(goal[0]-u)+abs(goal[1]-v),score[1],n+1,node))
    raise ValidationError("禁入区阻断支座间路径。当前网格和梁宽下找不到连通支架。")


def _contours(rectangles):
    """Union the actual beam rectangles. Cancel shared edges, keep internal windows."""
    xs = sorted({x for a,_,b,_ in rectangles for x in (a,b)})
    ys = sorted({y for _,a,_,b in rectangles for y in (a,b)})
    if len(xs)*len(ys) > 20000:
        raise ValidationError("绕行次数过多，请缩小试算区域。")
    boundary = set()
    for x, u in zip(xs,xs[1:]):
        for y, v in zip(ys,ys[1:]):
            if not any(a<=x and u<=c and b<=y and v<=d for a,b,c,d in rectangles):
                continue
            loop = [(x,y),(u,y),(u,v),(x,v),(x,y)]
            for p,q in zip(loop,loop[1:]):
                if (q,p) in boundary:
                    boundary.remove((q,p))
                else:
                    boundary.add((p,q))
    next_point = dict(boundary)
    if len(boundary)!=len(next_point):
        raise ValidationError("两段梁仅点相接，不能生成有效实体。")
    rings = []
    while next_point:
        a = min(next_point)
        ring = [a]
        p = next_point.pop(a)
        while p != a:
            ring.append(p)
            p = next_point.pop(p)
        simple = [p for i,p in enumerate(ring)
                  if ring[i-1][0]!=ring[(i+1)%len(ring)][0] and ring[i-1][1]!=ring[(i+1)%len(ring)][1]]
        rings.append(simple)
    if sum(_signed_area(r)>0 for r in rings)!=1:
        raise ValidationError("支架必须为完整单件。")
    return sorted(rings, key=lambda r:-_signed_area(r))


def _layout(mesh, seats, floor, obstacles, gap, half):
    centers=[tuple(round(t) for t in s["center_mm"]) for s in seats]
    limits=mesh["bounds_mm"]
    (l,b,_),(r,t,_) = limits["min"], limits["max"]
    x0,y0 = math.ceil(l+half+gap),math.ceil(b+half+gap)
    x1,y1 = math.floor(r-half-gap),math.floor(t-half-gap)
    if (x1-x0+1)*(y1-y0+1)>185000:
        raise ValidationError("支架计算区域过大，请单独导出安装区域。")
    if any(not (x0<=x<=x1 and y0<=y<=y1) for x,y in centers):
        raise ValidationError("支座离壳边太近，放不下当前梁宽。")
    # A facet's projection is conservatively boxed for path planning.
    # Every finished beam is checked again against the actual mesh.
    forbidden = set()
    def forbid(left,bottom,right,top):
        pad = half+gap-1e-7
        for y in range(max(y0,math.ceil(bottom-pad)),min(y1,math.floor(top+pad))+1):
            for x in range(max(x0,math.ceil(left-pad)),min(x1,math.floor(right+pad))+1):
                forbidden.add((x,y))
    for a,c,u,v in obstacles:
        forbid(a,c,u,v)
    for face in mesh["triangles_mm"]:
        xs,ys,zs = zip(*face)
        if min(zs)<floor+2+gap-1e-7 and max(zs)>floor-gap+1e-7:
            forbid(min(xs),min(ys),max(xs),max(ys))
    cx,cy = (sum(ax)/len(centers) for ax in zip(*centers))
    centers.sort(key=lambda p:math.atan2(p[1]-cy,p[0]-cx))
    routes, strips = [], []
    for start, end in zip(centers, centers[1:]+centers[:1]):
        path = _route(start,end,forbidden,(x0,y0,x1,y1))
        routes.append(path)
        for (x,y),(u,v) in zip(path,path[1:]):
            strips.append([min(x,u)-half,min(y,v)-half,max(x,u)+half,max(y,v)+half])
    if len(strips)>110:
        raise ValidationError("绕行折点过多，请简化禁入区域。")
    return _contours(strips), strips, routes


def _overlaps(rect, obstacle, gap):
    a,b,c,d = rect
    x,y,u,v = obstacle
    return min(c-x, d-y, u-a, v-b) > -gap + 1e-7


def build(mesh, board, caps, gap, reopen, keepouts=()):
    seats, floor = mount_seats(mesh,board,caps,gap)
    blocks = [(list(rect), f"禁入区 {i+1}") for i,rect in enumerate(keepouts)]
    probes = []
    for i,s in enumerate(seats,1):
        a,b = s["center_mm"]
        r = s["radius_mm"]
        rect = [a-r,b-r,a+r,b+r]
        top = floor+s["height_mm"]
        for comp in board.items[1:]:
            x,y,z,u,v,w = comp["box"]
            if (z<top+gap-1e-7 and w>floor-gap+1e-7
                    and _overlaps(rect,(x,y,u,v),gap)):
                raise ValidationError(f"支座 {i} 与 {comp['ref']} 空间冲突，不能通过连梁绕开。")
        if any(_overlaps(rect,k,gap) for k,_ in blocks):
            raise ValidationError(f"支座 {i} 落入禁入区或预留范围，不能保留此孔位。")
        # Shell seats touch their known horizontal post face. Other geometry
        # must not penetrate their entire height.
        probes.append(dict(ref=f"S{i}",box=[a-r,b-r,floor+2,a+r,b+r,top-.01]))
    if fit(mesh,probes,.001)["counts"]!={"clear":len(seats)}:
        raise ValidationError("支座与原壳相交，请改变板位或垫高。")
    for comp in board.items[1:]:
        x,y,z,u,v,w = comp["box"]
        if z<floor+2+gap-1e-7 and w>floor-gap+1e-7:
            blocks.append(([x,y,u,v],comp["ref"]))
    half = max(4,math.ceil(max(s["radius_mm"]+max(abs(v-round(v)) for v in s["center_mm"])
                                for s in seats)+.7))
    rings,strips,routes = _layout(mesh,seats,floor,[k for k,_ in blocks],gap,half)
    beams = []
    for i,(x,y,u,v) in enumerate(strips,1):
        for rect,name in blocks:
            if _overlaps((x,y,u,v),rect,gap):
                raise ValidationError(f"第 {i} 段梁未避开 {name}。")
        beams.append(dict(ref=f"B{i}",box=[x,y,floor,u,v,floor+2]))
    verify = fit(mesh,beams,gap)
    if verify["counts"]!={"clear":len(beams)}:
        raise ValidationError("连梁与壳体的三维复查未通过。")
    x,y = map(min,zip(*rings[0]))
    for s in seats:
        s["local_mm"]=[s["center_mm"][0]-x,s["center_mm"][1]-y]
    local = [[(a-x,b-y) for a,b in r] for r in rings]
    raw = _adapter(local[0],seats,2.,windows=local[1:])
    part = reopen(raw,"frame.stl")
    error = mesh_issue(part["quality"])
    if error:
        raise ValidationError(error)
    section = slice_stl(part,"z",1.)
    actual = list(section["holes"])
    if len(actual)!=len(seats):
        raise ValidationError("支架 STL 的安装孔数量不符。")
    worst = 0.
    for s in seats:
        want = [*s["local_mm"],s["bore_mm"]]
        i = min(range(len(actual)),key=lambda j:math.dist(want[:2],[actual[j]["x"],actual[j]["y"]]))
        got = actual.pop(i)
        worst = max(worst,math.dist(want,[got["x"],got["y"],got["diameter"]]))
    if worst>.003:
        raise ValidationError("支架 STL 孔位或直径回读超差。")
    vol = volume(part["triangles_mm"])
    w,h,H = part["bounds_mm"]["max"]
    plane = sum(_signed_area(r) for r in local)
    ref = vol + (w*h-plane)*2.
    return raw, dict(origin_mm=[x,y,floor],size_mm=[w,h,H],supports=seats,beam_mm=2*half,plate_mm=2.,
                     stand_off_mm=2.,strips_mm=strips,rings_mm=rings,paths_mm=routes,
                     avoided=[dict(bounds=rect,name=name) for rect,name in blocks],
                     sha256=part["source_sha256"],volume_mm3=vol,solid_mm3=ref,saved_pct=100*(1-vol/ref),
                     units="mm",max_hole_error_mm=worst,
                     clearance_mm=min(r["margin_mm"] for r in verify["rows"]),physical="pending")
