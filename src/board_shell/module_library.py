"""User-confirmed, rigid installation patterns. Local origin is the centre of the mounting box."""
from pathlib import Path
import math
import re

from .core import ValidationError, _number
from .input_guard import read_object


KINDS={"fan":"风扇","intake":"进风框","camera":"摄像头","display":"显示屏","battery":"电池盒",
       "connector":"接口","switch":"开关","other":"自定义"}


def val(raw,label="尺寸",lo=-10000,hi=10000):
    n=_number(raw,label)
    if not lo<=n<=hi:
        raise ValidationError(f"{label}需在 {lo:g} 至 {hi:g} 之间。")
    return n


def vec(raw,n,label="尺寸",lo=-10000,hi=10000):
    if not isinstance(raw,(list,tuple)) or len(raw)!=n:
        raise ValidationError(f"{label}需要 {n} 个数值。")
    return [val(x,label,lo,hi) for x in raw]


def block(raw,label="占位范围"):
    box=vec(raw,6,label)
    if any(a>=b for a,b in zip(box,box[3:])):
        raise ValidationError(f"{label}的起点必须小于终点。")
    return box


def ident(raw):
    if not isinstance(raw,str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,23}",raw):
        raise ValidationError("编号需英文开头，限 24 个英文字母、数字、横线或下划线。")
    return raw


def caption(value,name="名称",limit=60):
    if (not isinstance(value,str) or not value.strip() or len(value)>limit or
            any(not c.isprintable() and c!="　" for c in value)):
        raise ValidationError(f"{name}需为一行非空文字，最多 {limit} 字。")
    return value.strip()


def fields(raw,names):
    if not isinstance(raw,dict) or any(k not in names for k in raw):
        raise ValidationError("字段不完整或名称不受支持，请使用本版模板。")


def box2(shape):
    x,y,a,b=shape[0],shape[1],shape[2]/2,shape[-1]/2
    return (x-a,y-b,x+a,y+b)


def distance2(a,b):
    """Signed edge gap of disks and axis-aligned windows, in mm."""
    dx,dy=abs(a[0]-b[0]),abs(a[1]-b[1])
    r=0.
    for s in (a,b):
        if len(s)==3:
            r+=s[2]/2
        else:
            dx-=s[2]/2
            dy-=s[3]/2
    return math.hypot(max(dx,0),max(dy,0))+min(max(dx,dy),0)-r


def pressure_curve(raw,free):
    """One stable branch only. Flow in m³/h, static pressure in Pa."""
    if not isinstance(raw,list) or not 3<=len(raw)<=256:
        raise ValidationError("风扇曲线需要 3 至 256 个点，含堵转和自由送风两端。")
    pts=[vec(row,2,"风扇曲线 m³/h、Pa",0,1e6) for row in raw]
    if (pts[0][0]!=0 or pts[0][1]<=0 or pts[-1][1]!=0 or free<=0
            or not math.isclose(pts[-1][0],free,rel_tol=1e-7,abs_tol=1e-9)):
        raise ValidationError("核对风扇曲线单位和端点。起点为零风量，终点为已填自由风量、零静压。")
    if any(q>=Q or p<P or p<=0 for (q,p),(Q,P) in zip(pts,pts[1:])):
        raise ValidationError("仅支持风量严格递增、静压不回升的单支曲线。请核对重复点和失速区。")
    return pts


def pattern(raw):
    fields(raw,("id","kind","size","name","source","holes","cuts","service","fixed_clip","free_air_m3h","pq","pq_source"))
    key=ident(raw.get("id"))
    name=caption(raw.get("name"))
    note=caption(raw.get("source"),"依据",410)
    kind=raw.get("kind")
    if not isinstance(kind,str) or kind not in KINDS:
        raise ValidationError(f"{key} 的元件类型不受支持。")
    w,h,d=vec(raw.get("size"),3,key+" 外形",.05,5000)
    result=dict(id=key,name=name,kind=kind,source=note,size=[w,h,d])
    seen=[]
    for group in ("holes","cuts","service"):
        items=raw.get(group,[])
        if not isinstance(items,list) or len(items)>80:
            raise ValidationError(f"{key} 的 {group} 需要不超过 80 项的列表。")
        result[group]=[]
        for i,item in enumerate(items,1):
            label=f"{key} {group} #{i}"
            if group=="service":
                box=block(item,label)
                if box[2]<0:
                    raise ValidationError(f"{label} 需在面板内表面以内。")
                result[group].append(box)
                continue
            n=4 if group=="cuts" and isinstance(item,(list,tuple)) and len(item)==4 else 3
            s=vec(item,n,label)
            x0,y0,x1,y1=box2(s)
            if min(s[2:])<.05 or max(abs(x0),abs(x1))>w/2+1e-6 or max(abs(y0),abs(y1))>h/2+1e-6:
                raise ValidationError(f"{label} 超出安装外形或尺寸无效，请核对基准。")
            if any(distance2(s,b)<1.e-5 for b in seen):
                raise ValidationError(f"{label} 与其他孔或窗相交。请核对尺寸及原点。")
            seen.append(s)
            result[group].append(s)
    clip=raw.get("fixed_clip")
    # Early copies of this one 44 mm exercise predate the typed world datum.
    # Both versions used the same shell clip and a right- or left-hand outlet.
    if "fixed_clip" not in raw and note.startswith(("走线试验 · 圆线静态保守包络", "走线试验 · 圆线保守包络")):
        clip=dict(face="bottom",turn=0,local=[36,0,3.5],xyz=[96,50,3.5])
    if "fixed_clip" in raw or clip is not None:
        fields(clip,("face","turn","local","xyz","trace"))
        face,turn=clip.get("face"),clip.get("turn")
        if (face not in ("top","bottom","left","right","front","back") or
                type(turn) is not int or turn not in (0,90,180,270)):
            raise ValidationError(f"{key} 固定线夹的安装面或角度无效。")
        local=vec(clip.get("local"),3,"线夹局部坐标")
        xyz=vec(clip.get("xyz"),3,"线夹装配坐标")
        zones=result["service"]
        if not zones or not all(zones[-1][i]<=x<=zones[-1][i+3] for i,x in enumerate(local)):
            raise ValidationError(f"{key} 末段预留未包含固定线夹，请从走线试验重新导出。")
        result["fixed_clip"]=dict(face=face,turn=turn,local=local,xyz=xyz)
        if "trace" in clip:
            route=clip["trace"]
            if not isinstance(route,list) or len(route)!=len(zones)+1:
                raise ValidationError("线夹中心线与分段包络数量不符，请重新导出。")
            path=[vec(t,3,"走线点") for t in route]
            if path[-1]!=xyz:
                raise ValidationError("走线终点偏离机壳线夹，请重新导出。")
            result["fixed_clip"]["trace"]=path
    if kind=="intake" and len(result["cuts"])!=1:
        raise ValidationError("每个进风框需要一个圆形或矩形进风窗。螺钉孔不计入进风面积。")
    if kind=="fan":
        result["free_air_m3h"]=val(raw.get("free_air_m3h",0),"自由风量",0,1e6)
        if "pq" in raw or "pq_source" in raw:
            result["pq"]=pressure_curve(raw.get("pq"),result["free_air_m3h"])
            result["pq_source"]=caption(raw.get("pq_source"),"风扇曲线来源",200)
    elif any(k in raw for k in ("free_air_m3h","pq","pq_source")):
        raise ValidationError("仅风扇可填写自由风量和风扇曲线。")
    return result


def catalog(doc):
    fields(doc,("schema","units","parts"))
    if doc.get("schema")!="board-shell/modules-1" or doc.get("units")!="mm":
        raise ValidationError("请选择毫米版元件库文件。")
    if not isinstance(doc.get("parts"),list) or not 1<=len(doc["parts"])<=500:
        raise ValidationError("每份元件库需有 1 至 500 项。")
    parts={}
    seen=set()
    for raw in doc["parts"]:
        p=pattern(raw)
        if p["id"].upper() in seen:
            raise ValidationError("元件库编号重复，请使用不同编号。")
        seen.add(p["id"].upper())
        parts[p["id"]]=p
    return parts


def read_catalog(path):
    path=Path(path)
    if path.stat().st_size>8*1024**2:
        raise ValidationError("元件库超过 8 MiB，请拆分。")
    return catalog(read_object(path.read_bytes(),"元件库"))
