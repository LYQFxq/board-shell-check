"""A detachable two-pattern trial plate, with seats reaching two different Z planes."""
from __future__ import annotations

import math

from .core import ValidationError
from .curve_fit import fit
from .obstacles import _circle_polygon
from .retro_board import posts
from .retro_print import circle
from .stl import slice_stl
from .tray import _binary
from .trial_planar import edges, triangulate


def _adapter(rim,seats,base,*,windows=()):
    tris, bottom, top = [],[rim],[rim]

    def wall(ring,lo,hi):
        for a,b in edges(ring):
            u,v,w,z=(*a,lo),(*b,lo),(*a,hi),(*b,hi)
            tris.extend([(u,v,z),(u,z,w)])

    def plane(rings,height,up):
        for tri in triangulate(rings):
            tris.append([(*p,height) for p in (tri if up else reversed(tri))])

    wall(rim,0,base)
    for void in windows:
        bottom.append(void)
        top.append(void)
        wall(void,0,base)
    for s in seats:
        x,y = s["local_mm"]
        inside=circle(x,y,s["bore_mm"])[::-1]
        outside=circle(x,y,2*s["radius_mm"])
        h=s["height_mm"]
        top.append(outside[::-1])
        bottom.append(inside)
        wall(inside,0,h)
        wall(outside,base,h)
        plane([outside,inside],h,True)
    plane(bottom,0,False)
    plane(top,base,True)
    return _binary(tris)


def mount_seats(mesh,data,caps,gap):
    old=posts(caps)
    if len(old)<2 or len(data.holes)<2 or len(old)+len(data.holes)>16:
        raise ValidationError("需至少两个原壳柱位和两个板孔，总数至多 16。")
    z=data.pcb["box"][2]
    floor=z-4.
    if floor < mesh["bounds_mm"]["min"][2]+gap:
        raise ValidationError("板下高度不足以容纳 2 mm 转接板和 2 mm 垫高。")
    seats=[]
    for post in old:
        x,y=post["center"]
        radius=min(post["radius"],post["inner"]+1.5)
        if radius-post["inner"]<1 or post["z"]-floor<2.5 or post["z"]-floor>25:
            raise ValidationError("旧柱接触面或标高不适合自动转接。")
        _,space=_circle_polygon(dict(center_xy_mm=(x,y),radius_mm=radius),data.rim)
        if space < gap:
            raise ValidationError("旧柱延长段经过 PCB，无法从板下直接接到原柱。")
        seats.append(dict(kind="shell",center_mm=[x,y],bore_mm=2*post["inner"],
                          radius_mm=radius,height_mm=post["z"]-floor))
    for x,y,d in data.holes:
        seats.append(dict(kind="pcb",center_mm=[x,y],bore_mm=d,radius_mm=d/2+1.4,height_mm=4.))
    if any(s["bore_mm"]>8. or s["bore_mm"]<1. for s in seats):
        raise ValidationError("仅自动生成直径 1 至 8 mm 的转接孔。")
    for i,s in enumerate(seats):
        for other in seats[:i]:
            if math.dist(s["center_mm"],other["center_mm"]) < s["radius_mm"]+other["radius_mm"]+gap:
                raise ValidationError("两组支承位置太近，需改用偏置支架。")
    return seats, floor


def transfer(mesh,data,caps,gap,reopen):
    seats,floor=mount_seats(mesh,data,caps,gap)
    x,y = [min(s["center_mm"][i]-s["radius_mm"] for s in seats)-1.5 for i in range(2)]
    u,v = [max(s["center_mm"][i]+s["radius_mm"] for s in seats)+1.5 for i in range(2)]
    base=[x,y,floor,u,v,floor+2]
    plate=fit(mesh,[dict(ref="转接底板",box=base)],gap)
    if plate["counts"]!={"clear":1}:
        raise ValidationError("转接底板路径与壳体相冲。")
    probes=[]
    for n,s in enumerate(seats,1):
        a,b=s["center_mm"]
        s["local_mm"]=[a-x,b-y]
        r=s["radius_mm"]
        box=[a-r,b-r,floor+2,a+r,b+r,floor+s["height_mm"]]
        for comp in data.items[1:]:
            t=comp["box"]
            for part in (box,base):
                if all(min(part[k+3],t[k+3])>max(part[k],t[k])+1e-6 for k in range(3)):
                    raise ValidationError("转接件与 "+comp["ref"]+" 的包络相交。")
        # A known horizontal seat touches the old boss intentionally.
        box[5]-=.01
        probes.append(dict(ref=f"S{n}",box=box))
    if fit(mesh,probes,.001)["counts"]!={"clear":len(seats)}:
        raise ValidationError("转接柱与壳体重叠，需调整。")
    raw=_adapter([(0.,0.),(u-x,0.),(u-x,v-y),(0.,v-y)],seats,2.)
    model=reopen(raw,"adapter.stl")
    section=slice_stl(model,"z",1.)
    actual=list(section["holes"])
    if len(actual)!=len(seats):
        raise ValidationError("转接件回读孔数异常。")
    for seat in seats:
        want=[*seat["local_mm"],seat["bore_mm"]]
        i=min(range(len(actual)),key=lambda i:math.dist(want[:2],[actual[i]["x"],actual[i]["y"]]))
        got=actual.pop(i)
        if math.dist(want,[got["x"],got["y"],got["diameter"]])>.003:
            raise ValidationError("转接件回读孔距或孔径异常。")
    return raw,dict(origin_mm=[x,y,floor],size_mm=model["bounds_mm"]["max"],supports=seats,
                    sha256=model["source_sha256"],plate_mm=2.,stand_off_mm=2.)

def seat_plan(data,caps,mounts,changes,files,reopen):
    """Report the actual axial air gaps. A trial shim does not certify a fastener."""
    from .core import _distance_segment
    from .retro_print import solid
    if not mounts["aligned"]:
        return {}
    top=data.pcb["box"][5]
    details=[]
    inside=0.
    outside=30.
    for pair in mounts["pairs"]:
        post=posts(caps)[pair["post"]-1]
        x,y,d=data.holes[pair["hole"]-1]
        a,b=post["center"]
        step=next((s for s in changes if tuple(s["center_mm"])==(a,b) and s["kind"]=="boss"),{})
        low=step.get("new_z_mm",post["z"])
        outer=step.get("neck_mm",post["radius"])
        details.append(dict(hole=pair["hole"],center_mm=[a,b],gap_mm=low-top,
                            offset_mm=pair["offset_mm"],bore_mm=post["inner"]*2,board_hole_mm=d))
        inside=max(inside,post["inner"],d/2+pair["offset_mm"])
        outside=min(outside,outer,min(_distance_segment((a,b),p,q) for p,q in edges(data.rim)))
        for item in data.items[1:]:
            l,m,z,u,v,Z=item["box"]
            if z < low and Z > top:
                outside=min(outside,math.hypot(max(0,l-a,a-u),max(0,m-b,b-v)))
    result=dict(locations=details,count=len(details))
    heights=[n["gap_mm"] for n in details]
    height=min(heights)
    if max(heights)-height>.01 or not .3<=height<=10:
        return dict(result,reason="柱位标高不一致或超出隔套试算范围，请逐孔处理。")
    dia=math.floor((outside-.05)*200)/100
    bore=math.ceil((inside+.09)*200)/100
    if dia-bore<1.6:
        return dict(result,reason="柱底可用环宽不足，请核实螺钉和垫片。")
    center=dia/2
    try:
        raw=solid([circle(center,center,dia),circle(center,center,bore)],height)
        mesh=reopen(raw,"spacer.stl")
        holes=slice_stl(mesh,"z",height*.5)["holes"]
        if (len(holes)!=1 or abs(holes[0]["diameter"]-bore)>.003 or
                abs(mesh["bounds_mm"]["max"][2]-height)>.001):
            raise ValidationError("隔套回读尺寸不符。")
    except ValidationError as err:
        return dict(result,reason=str(err))
    files["spacer.stl"]=raw
    return dict(result,height_mm=height,bore_mm=bore,outer_mm=dia)
