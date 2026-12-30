"""Trial an actual rectangular heatsink against the chosen cover and obstructions."""
from __future__ import annotations

import math

from .core import ValidationError
from .curve_fit import _facets, _row
from .retro_options import _separation
from .retro_print import solid
from .trial_output import volume


def _trial(facets, bounds, board, device, requested, gap, angle):
    w,d,h = requested
    if angle:
        w,d = d,w
    a,b,_,c,e,z = device["box"]
    cx,cy=(a+c)/2,(b+e)/2
    box=[cx-w/2,cy-d/2,z,cx+w/2,cy+d/2,z+h]
    info=dict(rotation=angle,box=box,span_mm=[w,d],height_mm=None,status="unknown")
    if min(w-c+a,d-e+b)<-1e-7:
        return dict(info,status="base",reason="底面不能完整覆盖热源投影。")
    # A given top contact is intentional. Do not exempt other parts or hole axes.
    for i,(x,y,dia) in enumerate(board.holes,1):
        dx=max(0.,box[0]-x,x-box[3])
        dy=max(0.,box[1]-y,y-box[4])
        if math.hypot(dx,dy)<dia*.5+gap-1e-7:
            return dict(info,status="mount",reason=f"侵入安装孔 {i} 的预留区。")
    objects=[o for o in board.items if o is not device]

    def test(height):
        trial=box.copy()
        trial[5]=z+height
        limiting=min(objects,key=lambda o:_separation(trial,o["box"]))
        distance=_separation(trial,limiting["box"])
        if distance<gap-1e-7:
            return False,limiting["ref"],None
        row=_row(facets,bounds,trial,gap)
        if row["state"]!="clear" or row["outside_bounds"]:
            return False,"壳体",row
        return True,"",row

    fits,limit,check=test(h)
    # Find the largest usable height rounded DOWN to 0.1 mm. Always test the
    # requested height at full precision, even between two tenths.
    lo=0
    hi=max(0,math.floor((bounds["max"][2]-z)*10+1e-7))
    while lo<hi:
        m=(lo+hi+1)//2
        if test(m/10)[0]:
            lo=m
        else:
            hi=m-1
    _,first,_=test((lo+1)/10)
    info.update(status="fits" if fits else "short",height_mm=lo/10,
                limit=first or "壳体",short_mm=0. if fits else round(max(0.,h-lo/10),5),
                shell_clearance_mm=check.get("margin_mm") if check else None,
                witness_mm=check.get("witness_mm") if check else None)
    if not fits:
        info["reason"]=f"{limit} 限制，含预留后可试至 {lo/10:g} mm。"
    return info


def assess(mesh, data, ref, size, gap, *, facets=None, rotation=None):
    device=next((o for o in data.items[1:] if o["ref"]==ref),None)
    result=dict(ref=ref,requested_mm=size,height_mm=None,status="unknown",orientations=[])
    if data.missing or not device:
        return dict(result,reason="缺少热源位号或器件尺寸，未给出高度。")
    if device["box"][2]<data.pcb["box"][5]-1e-7:
        return dict(result,reason="只支持板顶热源。请单独核实背面或嵌入式安装。")
    if facets is None:
        facets=_facets(mesh)
    # Don't interpret a lens cutout as unlimited height even if the fins
    # would bridge over to a solid portion of the cover.
    bounds=mesh["bounds_mm"]
    over=_row(facets,bounds,device["box"],gap)
    if over["roof_z_mm"] is None:
        return dict(result,reason=f"{ref} 上方未见壳面，可能为开口。请先确认镜头和禁入区。")
    angles=[0,90] if size[0]!=size[1] else [0]
    choices=[_trial(facets,bounds,data,device,size,gap,angle) for angle in angles]
    if rotation is not None:
        fixed=next(trial for trial in choices if trial["rotation"]==rotation)
        return dict(result,**fixed,orientations=choices)
    best=max(choices,key=lambda trial:(trial["status"]=="fits",trial["height_mm"] is not None,
                                       trial["height_mm"] or 0.,-trial["rotation"]))
    return dict(result,**best,orientations=choices)


def readiness(decision, sink, heat):
    blockers=[]
    if decision not in ("retain","relieve","frame"):
        blockers.append("shell")
    if sink["status"]!="fits":
        blockers.append("sink")
    if heat["status"]=="short":
        blockers.append("flow")
    elif heat["status"]!="estimate":
        blockers.append("unmeasured")
    return dict(blockers=blockers,physical="pending")


def gauge(info,reopen):
    """A separate non-powered size gauge including base, interface and fins."""
    w,d=info["span_mm"]
    h=info["requested_mm"][2]
    raw=solid([[(0.,0.),(w,0.),(w,d),(0.,d)]],h)
    mesh=reopen(raw,"sink-gauge.stl")
    if (any(abs(a-b)>.002 for a,b in zip(mesh["bounds_mm"]["max"],(w,d,h))) or
            not math.isclose(volume(mesh["triangles_mm"]),w*d*h,rel_tol=1e-5)):
        raise ValidationError("散热片占位块尺寸或体积回读失败。")
    return raw
