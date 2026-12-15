"""Orthogonal keep-clear sweeps and single-path bulk-air estimates stay independent."""
import math

from .core import ValidationError
from .layout import AXES, projection, solids, EPS
from .module_library import fields, ident, val, distance2
from .thermal import estimate


def _span(shape,y):
    x,v,w=shape[:3]
    dy=abs(y-v)
    if dy>=shape[-1]/2:
        return None
    half=math.sqrt(max(0,(w/2)**2-dy**2)) if len(shape)==3 else w/2
    return x-half,x+half


def _intervals(shape,y):
    if isinstance(shape,dict):
        p=shape["rim"]
        cuts=sorted(a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1])
                    for a,b in zip(p,p[1:]+p[:1]) if (a[1]>y)!=(b[1]>y))
        return zip(cuts[::2],cuts[1::2])
    t=_span(shape,y)
    return [t] if t else []


def coverage(vent,shapes):
    """Integrate rectangles exactly. Add strips only for curved spans, merge all overlaps."""
    if not shapes:
        return 0.
    total=blocked=0.
    bottom=vent[1]-vent[-1]/2
    top=bottom+vent[-1]
    cuts={bottom,top}
    for s in shapes:
        if isinstance(s,dict):
            cuts.update(y for x,y in s["rim"] if bottom<y<top)
            continue
        cuts.update(a for a in (s[1]-s[-1]/2,s[1]+s[-1]/2) if bottom<a<top)
    if len(vent)==3 or any(isinstance(s,dict) or len(s)==3 for s in shapes):
        cuts.update(bottom+i*vent[-1]/512 for i in range(1,512))
    edges=sorted(cuts)
    for start,end in zip(edges,edges[1:]):
        y=(start+end)/2
        height=end-start
        if y<=bottom or y>=top:
            continue
        a,b=_span(vent,y)
        total+=(b-a)*height
        last=a
        for u,v in sorted(t for shape in shapes for t in _intervals(shape,y)):
            if u>=b:
                break
            blocked+=max(0.,min(v,b)-max(last,u))*height
            last=max(last,v)
            if last>=b:
                break
    return min(100.,100*blocked/total)


def screen(scene,library,report,settings,*,inlets=True):
    if settings is None:
        return None
    fields(settings,("fan","watts","rise","depth","system"))
    key=ident(settings.get("fan"))
    fan=next((m for m in report["members"] if m["id"]==key),None)
    if not fan or library[fan["part"]]["kind"]!="fan":
        raise ValidationError("通风检查需指定已放置的风扇编号。")
    if len(fan["cuts"])!=1:
        raise ValidationError("通风初筛需一个圆形或矩形风口。")
    watts=val(settings.get("watts"),"由通风带走的热量 W",.01,100000)
    dt=val(settings.get("rise"),"允许空气温升 K",.1,100)
    depth=val(settings.get("depth"),"风扇背后预留深度",.1,5000)
    flow=3.1*watts/dt
    free=val(library[fan["part"]].get("free_air_m3h",0),"自由风量",0,1e6)
    sweep=_sweep(scene,report,fan,depth)
    dual=scene["kind"]=="dual"
    openings=[_sweep(scene,report,m,depth) for m in report["members"]
              if inlets and library[m["part"]]["kind"]=="intake"]
    cap=sum(o["area_mm2"] for o in openings) if openings else None
    data=dict(fan=key,watts=watts,rise=dt,depth=depth,required_m3h=flow,free_air_m3h=free,**sweep,
              intakes=openings,opening_mm2=cap,
              status="insufficient" if free>0 and flow>free+EPS else ("unknown" if not free else "unverified"),
              limit="单风扇近海平面初筛，仅查直投影和自由风量。工作点与温度需实测。")
    if "system" in settings:
        thermal=estimate(library[fan["part"]],settings["system"],watts,dt,dual,cap)
        data["thermal"]=thermal
        if thermal["cases"]:
            data["required_m3h"]=max(r["required_m3h"] for r in thermal["cases"])
            data["effective_free_m3h"]=thermal["curve"][-1][0]
            data["status"]="insufficient" if data["required_m3h"]>data["effective_free_m3h"]+EPS else "unverified"
            data["limit"]=thermal["limitations"]
    return data


def _rim_shadows(rim,box,vent,k,start,sign,depth):
    from .footprint import cells
    from .curve_fit import _trim
    from .obstacles import _circle_polygon, _rectangle_polygon
    x,y,d=vent[:3]
    radius=d/2
    if k==2:
        if len(vent)==3:
            blocked=_circle_polygon(dict(center_xy_mm=[x,y],radius_mm=radius),rim)[0]
        else:
            h=vent[3]/2
            rect=[(x-radius,y-h),(x+radius,y-h),(x+radius,y+h),(x-radius,y+h)]
            blocked=_rectangle_polygon(rect,rim)[0]
        if blocked:
            yield max(0.,min((box[j]-start)*sign for j in (2,5))),{"rim":rim}
        return
    # Side ventilation. Limit the horizontal interval by the closest board
    # height inside the round opening, then clip to the finite sweep length.
    u=1-k
    z,Z=box[2],box[5]
    dz=max(z-y,y-Z,0.)
    if dz>=vent[-1]/2-EPS:
        return
    half=math.sqrt(max(0.,radius**2-dz**2)) if len(vent)==3 else radius
    band=list(box)
    band[k],band[k+3]=sorted((start,start+sign*depth))
    band[u],band[u+3]=x-half,x+half
    for tri in cells(rim):
        p=_trim([(a,b,0.) for a,b in tri],band,(k,u))
        if not p:
            continue
        a,b=min(t[u] for t in p),max(t[u] for t in p)
        lo,hi=min((t[k]-start)*sign for t in p),max((t[k]-start)*sign for t in p)
        if b-a>EPS and hi-lo>EPS:
            yield max(lo,0.),[(a+b)/2,(z+Z)/2,b-a,Z-z]


def _sweep(scene,report,fan,depth):
    key,face=fan["id"],fan["face"]
    vent=fan["cuts"][0]
    area=math.pi*(vent[2]/2)**2 if len(vent)==3 else vent[2]*vent[3]
    _,_,k,sign=AXES[face]
    start=fan["box"][k+(3 if sign>0 else 0)]
    hits=[]
    shadow=[]
    def inspect(name,board,box,disk=None,rim=None):
        a,b=sorted([(box[k]-start)*sign,(box[k+3]-start)*sign])
        if a>=depth-EPS or b<=EPS:
            return
        if rim:
            parts=list(_rim_shadows(rim,box,vent,k,start,sign,depth))
            if parts:
                hits.append(dict(ref=name,board=board,distance_mm=min(h for h,_ in parts)))
                shadow.extend((board,s) for _,s in parts)
            return
        x,y,X,Y=projection(box,face)
        other=disk if disk and k==2 else [(x+X)/2,(y+Y)/2,X-x,Y-y]
        if distance2(vent,other)<-EPS:
            hits.append(dict(ref=name,board=board,distance_mm=max(a,0.)))
            shadow.append((board,other))
    for t in scene["fixed"]:
        inspect(t["ref"],t["board"],t["box"],t["disk"],t.get("outline_mm"))
    for m in report["members"]:
        for name,box in solids(m):
            if name!=key:
                inspect(name,"",box)
    wall=(scene["box"][k+(3 if sign>0 else 0)]-start)*sign
    if wall<depth-EPS:
        hits.append(dict(ref="对面壁",board="",distance_mm=max(0.,wall)))
        shadow.append(("",vent))
    dual=scene["kind"]=="dual"
    projection_pct={k:coverage(vent,[s for board,s in shadow if not board or board==k])
                    for k in (("A","B") if dual else ("单机",))}
    return dict(id=key,face=face,projection_pct=projection_pct,area_mm2=area,vent=vent,
                obstructions=sorted(hits,key=lambda o:(o["distance_mm"],o["board"],o["ref"])))
