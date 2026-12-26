"""Discrete free-footprint search, heat sink envelope and bulk air energy balance."""
from __future__ import annotations

import math

from .core import ValidationError, _inside_polygon
from .curve_fit import _facets, _row
from .module_library import val, vec
from .obstacles import _through_inside
from .thermal import RHO, CP
from .trial_planar import edges


def air(watts,rise,flow=None):
    if watts is None:
        if flow is not None:
            raise ValidationError("输入风量时请同时给出整机发热功率。")
        return dict(status="missing")
    p=val(watts,"总发热 W",.01,100000)
    k=val(rise,"允许空气温升 K",.1,150)
    needed=3600*p/(RHO*CP*k)
    out=dict(status="unknown",required_m3h=needed,power_w=p,rise_k=k)
    if flow is not None:
        q=val(flow,"实测有效风量 m³/h",0,1e6)
        out.update(status="short" if q<needed else "estimate", measured_m3h=q,
                   margin_m3h=q-needed,estimated_rise_k=k*needed/q if q else None)
    return out


def _separation(a,b):
    return max(max(b[i]-a[i+3],a[i]-b[i+3]) for i in range(3))


def _placement(data,b,gap):
    a,c,_,d,e,_=b
    lo,hi=(a-gap,c-gap),(d+gap,e+gap)
    if any(not _inside_polygon(q,data.rim) for q in (lo,hi,(lo[0],hi[1]),(hi[0],lo[1]))):
        return -1
    if any(_through_inside(p,q,lo,hi) for p,q in edges(data.rim)):
        return -1
    margin=min((math.hypot(max(a-x,0.,x-d),max(c-y,0.,y-e))-r/2 for x,y,r in data.holes),
               default=1e6)
    return min(margin,min((_separation(b,i["box"]) for i in data.items[1:]),default=1e6))


def accessory(mesh,data,size,gap,*,keep=()):
    dims=vec(size,3,"附加模块长宽高",.1,1000)
    out=dict(size_mm=dims,checked=0,options=[])
    if data.missing:
        out["reason"]="请补齐原板元件尺寸后再找空位。"
        return out
    x,y,_,u,v,z=data.pcb["box"]
    raw=[]
    for angle,(w,d,h) in enumerate([dims,[dims[1],dims[0],dims[2]]]):
        if angle and w==d:
            continue
        dx,dy=u-x-w-2*gap,v-y-d-2*gap
        if min(dx,dy)<0:
            continue
        for i in range(9 if dx else 1):
            for j in range(9 if dy else 1):
                a,b=x+gap+i*dx/8,y+gap+j*dy/8
                box=[a,b,z,a+w,b+d,z+h]
                clearance=_placement(data,box,gap)
                if keep:
                    clearance=min(clearance,min(_separation(box,q) for q in keep))
                if clearance+1e-7>=gap:
                    raw.append((clearance,box,angle*90))
    if not raw:
        return out
    facets=_facets(mesh)
    for clearance,b,angle in sorted(raw,reverse=True):
        row=_row(facets,mesh["bounds_mm"],b,gap)
        out["checked"]+=1
        if row["state"]!="clear" or row["outside_bounds"]:
            continue
        if any(_separation(b,t["box"])<0 for t in out["options"]):
            continue
        out["options"].append(dict(box=b,rotation=angle,margin_mm=min(clearance,row["margin_mm"])))
        if len(out["options"])>=3:
            break
    return out


def sink(mesh,data,ref,gap):
    """Height in 0.1 mm increments on the hot part's own footprint."""
    if not ref:
        return {}
    device=next((i for i in data.items[1:] if i["ref"]==ref),None)
    if not device or data.missing:
        return dict(ref=ref,reason="缺少该位号或尚有未知元件，请核对尺寸。")
    a,b,_,d,e,z=device["box"]
    roof=mesh["bounds_mm"]["max"][2]
    facets=_facets(mesh)
    if device["box"][5] <= data.pcb["box"][2]+1e-7:
        return dict(ref=ref,height_mm=None,reason=f"{ref} 为背面件，请复核板下空间。")
    overhead=_row(facets,mesh["bounds_mm"],device["box"],gap)["roof_z_mm"]
    if overhead is None:
        return dict(ref=ref,height_mm=None,reason=f"{ref} 正上方未见壳面，可能是开口。请先核对镜头、接口和禁布区。")
    lo,hi=0,min(3000,max(0,math.floor((min(roof,overhead)-z-gap)*10)))
    while lo<hi:
        mid=(lo+hi+1)//2
        box=[a,b,z,d,e,z+mid/10]
        free=all(_separation(box,o["box"])>=gap-1e-7 for o in data.items if o is not device)
        if free:
            row=_row(facets,mesh["bounds_mm"],box,gap)
            free=row["state"]=="clear" and not row["outside_bounds"]
        if free:
            lo=mid
        else:
            hi=mid-1
    return dict(ref=ref,box=[a,b,z,d,e,z+lo/10],height_mm=lo/10,span_mm=[d-a,e-b])
