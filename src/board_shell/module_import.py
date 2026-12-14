"""Conservative shape-to-pattern conversion. No inherited paths, electric meaning or bolt sizing."""
from pathlib import Path

from .cohousing import digest
from .core import ValidationError
from .module_library import val, pattern
from .trial import inspect_part, inspect_dxf


def inspect_module(path,axis="z",depth=None):
    p=Path(path)
    ext=p.suffix.lower()
    if axis not in ("x","y","z"):
        raise ValidationError("请选择正交识别轴。")
    if not p.is_file() or p.stat().st_size>64*1024**2:
        raise ValidationError("请选择单件模型，文件需小于 64 MiB。")
    if ext in (".step",".stp"):
        from .module_step import inspect_step
        draft=inspect_step(p,axis)
    elif ext in (".dxf",".stl"):
        if ext==".dxf":
            if axis!="z":
                raise ValidationError("DXF 请使用 XY 平面，即 Z 轴。")
            depth=val(depth,"DXF 元件向内深度",.05,5000)
            part=inspect_dxf(p)
            if len(part.section["areas"])!=1:
                raise ValidationError("请只保留一个元件外框与候选圆孔，其他窗口可在编辑器添加。")
            area=part.section["areas"][0]["points"]
            low=[min(x) for x in zip(*area)]+[0.]
            high=[max(x) for x in zip(*area)]+[depth]
            notes=["二维外形按外接矩形，向内深度由用户给定。全部圆形都需确认用途。"]
        else:
            part=inspect_part(p,"mm",axis)
            low=part.mesh["bounds_mm"]["min"]
            high=part.mesh["bounds_mm"]["max"]
            notes=list(part.notes)+[f"STL 按毫米，截面 {axis.upper()} = {part.level:g} mm。仅列出高精度且贯通的候选圆孔。"]
        i,j,k=part.axes
        u,v=(low[i]+high[i])/2,(low[j]+high[j])/2
        circles=[[h.u-u,h.v-v,h.diameter] for h in part.holes]
        draft=dict(size=[high[a]-low[a] for a in (i,j,k)],circles=circles,notes=notes,
                   sha256=part.mesh["source_sha256"])
    else:
        raise ValidationError("支持单件 STEP、STP、STL 或毫米 ASCII DXF。")
    if digest(p)!=draft["sha256"]:
        raise ValidationError("读取期间模型已变化，请重新选择。")
    if len(draft["circles"])>80:
        raise ValidationError("候选圆孔超过 80 个，请单独导出目标安装区域。")
    def mm(value):
        return round(value,5) or 0.
    draft.update(axis=axis,format=ext[1:].upper(),size=[mm(x) for x in draft["size"]],
                 circles=sorted([[mm(x) for x in row] for row in draft["circles"]],key=lambda h:(h[1],h[0])))
    return draft


def from_scan(scan,roles,key,name,kind):
    if len(roles)!=len(scan["circles"]) or any(r not in ("hole","window","omit") for r in roles):
        raise ValidationError("请逐个确认识别圆形的用途。")
    part=dict(id=key,name=name,kind=kind,size=scan["size"],holes=[],cuts=[],
              source=f'{scan["format"]} · {scan["axis"].upper()} 轴 · mm · SHA256 {scan["sha256"]}。外接尺寸与候选圆由用户确认。')
    for role,c in zip(roles,scan["circles"]):
        if role!="omit":
            part["holes" if role=="hole" else "cuts"].append(c)
    return pattern(part)
