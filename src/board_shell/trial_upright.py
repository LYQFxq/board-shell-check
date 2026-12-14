"""One-piece hole skeleton, mounting tabs, upright and preserved source windows."""
from __future__ import annotations

from dataclasses import replace
import math

from .core import ValidationError, _number
from .stl import slice_stl, _fit_circle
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


def _posts(holes,settings):
    height, od = settings["post_height"],settings["post_diameter"]
    if not (0 <= height <= 100 and 0 <= od <= 100) or 0 < height < .4:
        raise ValidationError("柱高为 0 时使用外置隔柱。一体柱高限 0.4 至 100 mm，柱外径填 0 自动取值。")
    if height == 0:
        return []
    radii = []
    for h in holes:
        inner = (h.diameter+settings["compensation"])/2
        outer = od/2 if od else inner+min(1.6,settings["rim"]*.65)
        if not inner+.6 <= outer <= inner+settings["rim"]-.15:
            raise ValidationError(f"{h.label} 柱外径不合适。柱壁至少 0.60 mm，且需落在孔环内。可填 0 自动取值。")
        radii.append(outer)
    return radii


def _plate(rings, wall, lower, holes, radii, height):
    out = []
    top = wall.floor
    foot = triangulate(rings)
    upper = list(rings)
    first = len(rings)-len(radii)
    for i, (h,outer) in enumerate(zip(holes,radii),first):
        bore=rings[i]
        boss=[(h.u+(u-h.u)*outer/math.dist(h.xy,(u,v)),h.v+(v-h.v)*outer/math.dist(h.xy,(u,v)))
              for u,v in bore]
        upper[i]=boss
        # Both loops are clockwise. Reverse the outside of the cylinder.
        for (a,b),(c,d) in zip(edges(bore),edges(boss)):
            _quad(out,(*d,top),(*c,top),(*c,top+height),(*d,top+height))
            _quad(out,(*a,top+height),(*b,top+height),(*d,top+height),(*c,top+height))
    for a,b,c in triangulate(upper) if radii else foot:
        out.append(((*a,top),(*b,top),(*c,top)))
    for a,b,c in foot:
        out.append(((*c,lower),(*b,lower),(*a,lower)))
    seam = 0
    for i,loop in enumerate(rings):
        end = top+height if i >= first else top
        for a,b in edges(loop):
            if a[1] == b[1] == wall.inner:
                seam += 1
                continue
            _quad(out, (*a,lower),(*b,lower),(*b,end),(*a,end))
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


def _wall_selection(part,side,span,chosen):
    full = discover_wall(part,side)
    wall = full if span is None or tuple(span)==full.span else discover_wall(part,side,span)
    numbers = {}
    for bore in wall.bores:
        hits = [h for h in full.bores if math.dist(h.xy,bore.xy) <= READBACK_MM]
        if len(hits)!=1:
            raise ValidationError("立板范围变化后孔号不唯一，未沿用原选择。")
        numbers[int(bore.source_id)] = hits[0]
    available = {h.label for h in numbers.values()}
    if chosen is None:
        chosen = sorted(available)
    if not isinstance(chosen,(tuple,list)) or not all(isinstance(t,str) for t in chosen):
        raise ValidationError("请明确选择立板圆孔。")
    if len(chosen)!=len(set(chosen)) or not set(chosen) <= available:
        raise ValidationError("所选立板圆孔不在当前范围内。请扩大范围或取消该孔。")
    active,keep = {},[]
    for i,ring in enumerate(wall.openings):
        if i in numbers:
            if numbers[i].label not in chosen:
                continue
            active[len(keep)] = numbers[i]
        keep.append(ring)
    omitted = [h.label for h in full.bores if h.label not in chosen]
    return replace(wall,openings=tuple(keep)),active,omitted


def _measure_vertical(active,openings,wall,rows):
    measured,links = [],[]
    for i,h in active.items():
        fit = _fit_circle(openings[i],1.e-6,.02)
        if not fit or fit["quality"]!="fine" or abs(fit["diameter"]-h.diameter)>READBACK_MM:
            raise ValidationError("立板圆孔回读孔径或精度异常。")
        xyz=(*original(wall.side,h.u,wall.plane),h.v)
        point=(*original(wall.side,fit["x"],wall.plane),fit["y"])
        if math.dist(xyz,point)>READBACK_MM:
            raise ValidationError("立板孔中心偏差超出 0.001 mm。")
        measured.append(dict(label=h.label,source_xyz_mm=list(xyz),measured_xyz_mm=list(point),
                             height_from_floor_mm=point[2]-wall.floor, diameter_mm=h.diameter,
                             measured_diameter_mm=fit["diameter"],margin_mm=fit["approximation_mm"]))
        for row in rows:
            p = (*row["measured_uv_mm"],wall.floor)
            target = math.dist((*row["uv_mm"],wall.floor),xyz)
            dist = math.dist(p,point)
            if abs(dist-target)>READBACK_MM:
                raise ValidationError("底面至立板孔的空间距离回读失败。")
            links.append(dict(a=row["label"],b=h.label,delta_xyz_mm=[a-b for a,b in zip(point,p)],
                              target_mm=target,measured_mm=dist))
    return measured,links


def _check_posts(trial, holes, radii, z):
    """Measure the circular seats on the final top faces, in source coordinates."""
    if not radii:
        return []
    shift = trial.report["origin_mm"]
    pts = {tuple(v+delta for v,delta in zip(pt,shift)) for tri in trial.triangles
           if all(abs(p[2]+shift[2]-z) < READBACK_MM for p in tri) for pt in tri}
    measured = []
    for h,rad in zip(holes,radii):
        rim=[p for p in pts if abs(math.dist(p[:2],h.xy)-rad)<READBACK_MM]
        if len(rim)<32:
            raise ValidationError(f"{h.label} 的支柱端面不可确认。")
        diam=2*sum(math.dist(p[:2],h.xy) for p in rim)/len(rim)
        if abs(diam-2*rad)>READBACK_MM:
            raise ValidationError("支柱外径回读异常。")
        measured.append(dict(label=h.label,diameter_mm=diam,seat_z_mm=sum(p[2] for p in rim)/len(rim)))
    return measured


def upright(part, holes, *, side="front", span=None, lighten=True, wall_holes=None,
            post_height=0., post_diameter=0., **settings):
    if not isinstance(lighten, bool):
        raise ValidationError("请选择是否镂空立板。")
    wall,active,omitted = _wall_selection(part,side,span,wall_holes)
    rotated = [replace(h,u=u,v=v) for h in holes for u,v in [local(side, *h.xy)]]
    rings, diagonals, report = profile(rotated, **settings)
    spec = report["settings"]
    rail, tab_names = _rail(rotated, spec, wall)
    plate = join_outlines(rings[0], rail)+rings[1:]
    bottom = wall.floor-spec["thickness"]
    relief = _remove_blank(wall, spec["web"]) if lighten else []
    voids = [list(loop) for loop in wall.openings]+relief
    height=_number(post_height,"支柱高度")
    spec.update(post_height=height,post_diameter=_number(post_diameter,"柱外径"))
    radii=_posts(rotated,spec)
    local_mesh = _plate(plate, wall, bottom, rotated, radii, height)+_faces(wall, bottom, voids)
    triangles = [tuple((*original(side,u,v),z) for u,v,z in t) for t in local_mesh]
    report.update(mode="upright", junction_uv_mm=list(original(side, *report["junction_uv_mm"])))
    spec.update(side=side, span=list(wall.span), lighten=lighten, wall_holes=[h.label for h in active.values()])
    trial, mesh = encode(triangles, report)
    measure(report, mesh, "z", (bottom+wall.floor)/2, holes, spec["compensation"], diagonals)
    openings = _read_wall(mesh, report, wall, voids)
    bore_rows,links = _measure_vertical(active,openings,wall,report["holes"])
    posts=_check_posts(trial,holes,radii,wall.floor+height)
    report["upright"] = dict(side=side, source_floor_mm=wall.floor, height_mm=wall.top-wall.floor,
        post_height_mm=height, post_count=len(posts), posts=posts, external_spacer_mm=None,
        measured_bores=bore_rows, cross_pairs=links, omitted=omitted,
        wall_mm=wall.inner-wall.outer, span_mm=list(wall.span), hole_tabs=tab_names,
        opening_count=len(openings), opening_profiles_local_uz_mm=openings,
        relief_count=len(relief), print_datum_z_mm=wall.floor-report["origin_mm"][2],
        preserved_scope="straight-wall-and-selected-centers")
    return trial
