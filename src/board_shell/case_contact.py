"""Fit a detachable contact gauge between a flat source and a known inner skin.

The rectangular projection must be covered exactly once by a continuous
downward-facing triangular surface. A tolerance interval is geometric only.
"""
from __future__ import annotations

import math

from .core import ValidationError
from .curve_fit import _trim
from .module_library import vec
from .retro_options import _separation
from .stl import _cross3, mesh_issue
from .tray import _binary
from .trial_planar import edges
from .trial_output import volume


def settings(pad,hot,sink_size,power,flow):
    if not hot:
        raise ValidationError("贴壳导热需要一个热源位号。")
    if sink_size is not None or power is not None or flow is not None:
        raise ValidationError("贴壳试装与散热片、通风估算分别进行，请只保留一组参数。")
    t,low,high,tol=vec(pad,4,"垫片厚度、最小和最大压缩率、公差",0.,100.)
    if not 0< t <= 50 or not 0<=low<high<100:
        raise ValidationError("垫厚须大于 0 且不超过 50 mm，压缩百分比须满足 0 ≤ 下限 < 上限 < 100。")
    return [t,low,high,tol]


def _skin(mesh,box):
    """Clip in XY, then require a consistently wound disk with rectangular rim."""
    x,y,_,u,v,z=box
    if mesh["quality"]["connected_surface_shells"]!=1:
        raise ValidationError("请单独选择一个封闭的壳体零件。")
    tris=mesh["triangles_mm"]
    # The sign of signed volume allows globally inverted STL normals.
    signed=math.fsum((a[2]+b[2]+c[2]-3*z)*_cross3(a,b,c)[2] for a,b,c in tris)
    if not signed:
        raise ValidationError("无法判定壳体内外方向。")
    normal=1 if signed>0 else -1
    top=[]
    min_cos=1.
    for tri in tris:
        if max(a[2] for a in tri)<=z:
            continue
        if (all(p[0]<=x for p in tri) or all(p[0]>=u for p in tri) or
                all(p[1]<=y for p in tri) or all(p[1]>=v for p in tri)):
            continue
        n=_cross3(*tri)
        if n[2]*normal>=0:
            continue
        poly=_trim(tri,box,(0,1))
        if len(poly)<3:
            continue
        if min(p[2] for p in poly)<=z:
            raise ValidationError("热源与壳体相交，无法建立接触面。")
        # Reuse vertices on clipped edges and wind each top triangle upwards.
        points=[tuple(round(q,7) for q in p) for p in poly]
        for b,c in zip(points[1:],points[2:]):
            a=points[0]
            if len({a,b,c})<3:
                continue
            dz=_cross3(a,b,c)[2]
            if abs(dz)<1e-12:
                continue
            min_cos=min(min_cos,abs(n[2])/math.hypot(*n))
            top.append((a,b,c) if dz>0 else (a,c,b))
            if len(top)>20000:
                raise ValidationError("接触区超过两万个面，请用较小的可验证网格。")
    target=(u-x)*(v-y)
    area=math.fsum(_cross3(*t)[2] for t in top)/2
    if not top or not math.isclose(area,target,abs_tol=1e-6,rel_tol=1e-7):
        raise ValidationError(f"接触区可能有开口、夹层或重叠，投影面积 {area:.3f} / {target:.3f} mm²，未出件。")
    rim=set()
    used=set()
    for tri in top:
        for a,b in edges(tri):
            if (a,b) in used:
                raise ValidationError("接触面边界重叠，请复查壳体。")
            used.add((a,b))
            if (b,a) in rim:
                rim.remove((b,a))
            else:
                rim.add((a,b))
    # Only the four external sides can be left. Reject vertical steps, seams,
    # holes, folds and double covers, including a hole hidden by an overlap.
    for a,b in rim:
        if not any(abs(a[i]-t)<1e-6 and abs(b[i]-t)<1e-6
                   for i,t in ((0,x),(0,u),(1,y),(1,v))):
            raise ValidationError("接触区含台阶、开口或不连续面，不能用一块导热垫跨过。")
    if not math.isclose(sum(math.dist(a[:2],b[:2]) for a,b in rim),2*(u-x+v-y),
                        abs_tol=1e-5,rel_tol=1e-7):
        raise ValidationError("壳面投影未形成连续的矩形周界。")
    return top,sorted(rim),area,min_cos


def _solid(top,rim,base,shift,flat):
    x,y,z=base
    def high(p):
        return (p[0]-x,p[1]-y,flat if flat is not None else p[2]-z-shift)
    def low(p):
        return (p[0]-x,p[1]-y,0.)
    faces=[]
    for a,b,c in top:
        faces.extend([(high(a),high(b),high(c)),(low(c),low(b),low(a))])
    for a,b in rim:
        faces.extend([(low(a),low(b),high(b)),(low(a),high(b),high(a))])
    return _binary(faces),faces


def _cut(top,x,delta,flat_z):
    segments=[]
    for tri in top:
        pts=[]
        for p,q in edges(tri):
            if (p[0]>x)!=(q[0]>x):
                t=(x-p[0])/(q[0]-p[0])
                pts.append([p[i]+t*(q[i]-p[i]) for i in (1,2)])
        if len(pts)==2:
            (a,b),(c,d)=sorted(pts)
            if c>a+1e-9:
                segments.append([a,b,c,d,b-delta if flat_z is None else flat_z,
                                 d-delta if flat_z is None else flat_z])
    return sorted(segments)


def design(mesh,data,hot,pad,gap,reopen):
    from .cooling_section import section
    device=next((item for item in data.items[1:] if item["ref"]==hot),None)
    if not device or data.missing or device["box"][2]<data.pcb["box"][5]-1e-7:
        raise ValidationError("请指定已知尺寸、位于板顶的平面热源。")
    box=device["box"]
    x,y,_,u,v,z=box
    top,rim,area,cosine=_skin(mesh,box)
    distances=[p[2]-z for tri in top for p in tri]
    a,b=min(distances),max(distances)
    t,pmin,pmax,tol=pad
    # Lower bound allows for local inclination under a Z translation. Check
    # the largest possible gap along Z as the conservative upper bound.
    lo=t*(1-pmax/100)/cosine+tol
    hi=t*(1-pmin/100)-tol
    if hi<lo-1e-7:
        raise ValidationError(f"壳面斜率与 ±{tol:g} mm 公差用完了压缩余量。需至少 {lo:.3f} mm，又不能超过 {hi:.3f} mm。")
    if a<lo-1e-7:
        raise ValidationError(f"最近壳面仅 {a:.3f} mm，低于垫片所需 {lo:.3f} mm。请检查垫厚和预紧。")
    flat_min,flat_max=max(0.,b-hi),a-lo
    possible=flat_min<=flat_max+1e-7
    flat=None
    shift=(lo+hi)*.5
    if possible:
        flat=0. if flat_min<=1e-7 else (flat_min+flat_max)*.5
        heights=[flat,flat]
        lower,upper=a-flat,b-flat
        state="pad" if flat==0. else "flat"
    else:
        heights=[a-shift,b-shift]
        lower=upper=shift
        state="profile"
    if state!="pad" and heights[0]<.1:
        raise ValidationError("导热块局部厚度小于 0.1 mm，需调整垫片或结构。")
    occupied=[x,y,z,u,v,z+b]
    for item in data.items:
        if item is not device and _separation(occupied,item["box"])<gap-1e-7:
            raise ValidationError("导热块和垫片侵入 "+item["ref"]+" 预留区。")
    for i,(X,Y,dia) in enumerate(data.holes,1):
        if math.hypot(max(x-X,0,X-u),max(y-Y,0,Y-v))<dia*.5+gap-1e-7:
            raise ValidationError(f"接触区域占用安装孔 {i} 预留。")
    view=section(mesh,data,dict(box=occupied))
    if not view.get("shell"):
        raise ValidationError("未能提取接触位置的实际截面，请复核壳体。")
    cut=_cut(top,view["x"],shift,z+flat if flat is not None else None)
    if not cut or abs(sum(q[2]-q[0] for q in cut)-(v-y))>.0001:
        raise ValidationError("导热块截面不连续，已停止出件。")
    compression=[100*(1-(upper+tol)/t),100*(1-(lower-tol)*cosine/t)]
    info=dict(status=state,ref=hot,box=occupied,area_mm2=area,span_mm=b-a,
              gap_mm=[a,b],height_mm=heights,flat_possible=possible,
              flat_interval_mm=[flat_min,flat_max],pad_z_mm=[lower,upper],pad=pad,
              slope_deg=math.degrees(math.acos(min(1.,cosine))),compression_pct=compression,
              physical="pending",thermal_test="pending",cut=cut,origin_mm=[x,y,z])
    if state=="pad":
        return info,view,None
    raw,faces=_solid(top,rim,(x,y,z),shift,flat)
    model=reopen(raw,"contact-gauge.stl")
    issue=mesh_issue(model["quality"])
    if issue or model["quality"]["connected_surface_shells"]!=1:
        raise ValidationError(issue or "导热占位块须为连续单件。")
    tris=model["triangles_mm"]
    if len(faces)!=len(tris):
        raise ValidationError("试件三角面数量回读不符。")
    worst=max(math.dist(p,q) for tri,got in zip(faces,tris) for p,q in zip(tri,got))
    if worst>1e-4 or any(abs(a-b)>.0001 for a,b in zip(
            model["bounds_mm"]["max"],[u-x,v-y,heights[1]])):
        raise ValidationError("导热块位置或轮廓回读不符。")
    info.update(max_readback_error_mm=worst,volume_mm3=volume(tris),sha256=model["source_sha256"])
    return info,view,raw
