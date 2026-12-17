"""Local coupons keep the exact cutout. An optional skeleton independently verifies centres only."""
import math
from .core import ValidationError
from .layout import projection, shapes
from .module_library import val, box2
from .trial import Hole, skeleton
from .trial_frame import _solid
from .trial_output import encode,measure,READBACK_MM
from .stl import slice_stl


def _rectangle(ext):
    x,y,X,Y=ext
    return [(x,y),(X,y),(X,Y),(x,Y)]


def _ring(row):
    if len(row)==4:
        return list(reversed(_rectangle(box2(row))))
    x,y,diam=row
    n=max(48,4*math.ceil(math.pi*math.sqrt(diam/.04)/4))
    if n>640:
        raise ValidationError("开窗过大，请缩小局部试打范围。")
    return [(x+diam/2*math.cos(2*math.pi*i/n),y-diam/2*math.sin(2*math.pi*i/n)) for i in range(n)]


def trial_piece(report,key,mode="panel",thickness=2.4):
    from .layout_reuse import require_original_panel
    require_original_panel(report)
    if not report["passed"]:
        raise ValidationError("当前机械校核未通过，请先解决冲突再生成局部试件。")
    m=next((m for m in report["members"] if m["id"]==key),None)
    if not m or mode not in ("frame","panel"):
        raise ValidationError("请指定有效的元件编号与试打类型。")
    t=val(thickness,"试件厚度",.4,30)
    rings,rectangles,rounds=[],[],[]
    for label,shape in shapes(m):
        if mode=="frame" and not label.startswith(key+"/H"):
            continue
        if len(shape)==3:
            rounds.append(Hole(label,*shape,origin="module"))
        else:
            rectangles.append((label,shape))
        if mode=="panel":
            rings.append(_ring(shape))
    if mode=="frame":
        trial=skeleton(rounds,thickness=t)
        trial.report["unverified"].append("骨架仅测孔距，连筋跨过窗口，不能验证开窗及通风。")
    else:
        if not rings or len(rings)>24:
            raise ValidationError("面板小样需有 1 至 24 个独立孔窗。可只导出 DXF。")
        x,y,X,Y=projection(m["box"],m["face"])
        rim=2.
        outline=_rectangle((x-rim,y-rim,X+rim,Y+rim))
        doc=dict(mode="panel",shape="pattern",rectangles=[],settings=dict(thickness=t,extra_rim_mm=rim))
        trial,mesh=encode(_solid([outline]+rings,t),doc)
        measure(doc,mesh,"z",t/2,rounds)
        section=slice_stl(mesh,"z",t/2)
        found=list(section["unsupported_features"])
        if len(section["holes"])!=len(rounds) or len(found)!=len(rectangles) or len(section["areas"])!=1:
            raise ValidationError("试件截面孔窗数不符。请检查孔径与留边。")
        u,v=doc["origin_mm"][:2]
        for label,s in rectangles:
            match=None
            for i,f in enumerate(found):
                pts=[(a+u,b+v) for a,b in f["points"]]
                a,b=map(min,zip(*pts))
                A,B=map(max,zip(*pts))
                values=[(a+A)/2,(b+B)/2,A-a,B-b]
                if max(abs(i-j) for i,j in zip(values,s))<=READBACK_MM and all(
                        any(math.dist(pt,corner)<=READBACK_MM for pt in pts) for corner in _rectangle((a,b,A,B))):
                    match=i
                    doc["rectangles"].append(dict(label=label,target_uvwh_mm=s,measured_uvwh_mm=values))
                    break
            if match is None:
                raise ValidationError("矩形窗口回读尺寸偏差超过 0.001 mm。")
            found.pop(match)
        doc["unverified"].append("外包络四周另加 2 mm 试件边料。仅验证局部孔窗，不能代表整块壁板。")
    trial.report.update(face=m["face"],instance=key,part=m["part"],scope="local-placement-only")
    return trial
