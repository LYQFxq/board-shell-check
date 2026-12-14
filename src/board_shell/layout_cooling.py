"""Advisory vent keep-clear sweep and a single-fan free-air upper bound."""
import math

from .core import ValidationError
from .layout import AXES, projection, solids, EPS
from .module_library import fields, ident, val, distance2


def screen(scene,library,report,settings):
    if settings is None:
        return None
    fields(settings,("fan","watts","rise","depth"))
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
    face=fan["face"]
    vent=fan["cuts"][0]
    area=math.pi*(vent[2]/2)**2 if len(vent)==3 else vent[2]*vent[3]
    _,_,k,sign=AXES[face]
    start=fan["box"][k+(3 if sign>0 else 0)]
    hits=[]
    def inspect(name,board,box,disk=None):
        a,b=sorted([(box[k]-start)*sign,(box[k+3]-start)*sign])
        if a>=depth-EPS or b<=EPS:
            return
        x,y,X,Y=projection(box,face)
        other=disk if disk and k==2 else [(x+X)/2,(y+Y)/2,X-x,Y-y]
        if distance2(vent,other)<-EPS:
            hits.append(dict(ref=name,board=board,distance_mm=max(a,0.)))
    for t in scene["fixed"]:
        inspect(t["ref"],t["board"],t["box"],t["disk"])
    for m in report["members"]:
        for name,box in solids(m):
            if name!=key:
                inspect(name,"",box)
    wall=(scene["box"][k+(3 if sign>0 else 0)]-start)*sign
    if wall<depth-EPS:
        hits.append(dict(ref="对面壁",board="",distance_mm=max(0.,wall)))
    return dict(fan=key,face=face,watts=watts,rise=dt,depth=depth,required_m3h=flow,
                free_air_m3h=free,area_mm2=area,vent=vent,
                obstructions=sorted(hits,key=lambda o:(o["distance_mm"],o["board"],o["ref"])),
                status="insufficient" if free>0 and flow>free+EPS else ("unknown" if not free else "unverified"),
                limit="单风扇、海拔 0–100 m 近似。仅检查风口向内直投影。风阻、回风口、工作点和温度均待实测。")
