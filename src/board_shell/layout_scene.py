"""Guarded model of a new inner space or a reverified two-PCB tray. All distances in mm."""
from dataclasses import asdict
from pathlib import Path
import json

from .core import ValidationError, check_geometry
from .footprint import rectangle, outline
from .module_library import vec, val, block, caption
from .tray import read_tray
from .trial_link import from_review, verify, _load


class Scene(dict):
    """Only the source digest and reviewed geometry go into shared files."""
    proof = None


def manual_scene(size):
    w,h,d=vec(size,3,"内腔长宽高",1,5000)
    return Scene(kind="manual",box=[0.,0.,0.,w,h,d],fixed=[],protected=[],gap_floor=0.,
                 sources={},notes=["自由内腔没有关联电路板，未验证板上器件、原有孔和肋。"])


def target(row,key,is_obstacle):
    xy=row["xy"]
    z,Z=vec(row["z_range_mm"],2,"器件高度")
    ref=caption(row["id" if is_obstacle else "ref"],"位号")
    disk=None
    if xy["shape"]=="circle":
        x,y=vec(xy["center_xy_mm"],2)
        r=val(xy["radius_mm"],"半径",.0001)
        disk=[x,y,r*2]
        x,y,X,Y=x-r,y-r,x+r,y+r
    elif xy["shape"]=="polygon":
        pts=[vec(pt,2) for pt in xy["points"]]
        x,y=map(min,zip(*pts))
        X,Y=map(max,zip(*pts))
    else:
        raise ValidationError("器件截面不受支持，请核对共壳结果。")
    result=dict(board=key,ref=ref,box=block([x,y,z,X,Y,Z]),disk=disk,
                gap=val(row.get("required_clearance_mm",0),"器件净距",0))
    if not is_obstacle and row.get("type")=="board" and xy["shape"]=="polygon" and not rectangle(pts):
        result["outline_mm"]=outline(dict(ref=ref,outline_mm=pts),result["box"])
    return result


def review_scene(folder):
    """Recompute both variants and re-read the physical tray before accepting their envelopes."""
    root=Path(folder)
    part=from_review(root)
    verify(part)
    ref=part.reference
    src={p.relative_to(root).as_posix():sha for p,sha in ref.files}
    src["revised-tray.stl"]=part.mesh["source_sha256"]
    meta=_load(root/"review.json",src["review.json"])[0]
    tray,panel=read_tray(part.path)
    if json.loads(json.dumps(asdict(tray)))!=meta["revised_shell"] or panel["source_sha256"]!=src["revised-tray.stl"]:
        raise ValidationError("共壳记录与实际 STL 内腔不一致，请重新生成复核。")
    x,y,X,Y=tray.inside
    u,v,U,V=tray.window
    fixed=[]
    gap=0.
    openings=[dict(ref="J1-WINDOW",face="front",shape=[(u+U)/2,(v+V)/2,U-u,V-v])]
    for h in part.holes:
        openings.append(dict(ref=h.label,face="bottom",shape=[h.u,h.v,tray.diameter]))
        fixed.append(dict(ref=h.label+"-POST",board="",box=[h.u-3,h.v-3,0.,h.u+3,h.v+3,ref.standoff],
                          disk=[h.u,h.v,6.],gap=0.))
    try:
        for key in ("A","B"):
            name=f"after-{key}/检查结果.json"
            data=_load(root/name,src[name])[0]
            result=check_geometry(data["pcb"],data["panel"],data["config"])
            asm=result["assembly"]
            obs=asm["obstacle_check"]
            if (data["result"]!=result or not asm["passed"] or not result["passed"] or not obs["targets"]
                    or not obs["passed"] or asm["port_rows"][0]["ref"]!="J1"):
                raise ValidationError(f"{key} 版复算未通过，不能载入元件排布。")
            stack=data["config"]["assembly"]["stack"]
            if (stack["base_z_mm"]!=0 or stack["lid_inner_z_mm"]!=tray.height or ref.standoff<=0 or
                    data["panel"]["holes"]!=panel["holes"]):
                raise ValidationError("底面、板柱、盖高或孔位与共壳模型不一致。")
            gap=max(gap,*(val(stack[f"required_{k}_clearance_mm"],"净距",0) for k in ("top","bottom")))
            fixed.extend(target(t,key,False) for t in obs["targets"])
            fixed.extend(target(t,key,True) for t in obs["obstacles"])
            # Protect the route from the front aperture to the electrical connector.
            Yj=asm["port_rows"][0]["front_xy_mm"][1]
            if Yj>y:
                fixed.append(dict(ref="J1-ACCESS",board=key,box=[u,y,v,U,Yj,V],disk=None,gap=0.))
        if len(fixed)>2000:
            raise ValidationError("两版占位超过 2000 项，请分区检查。")
    except (KeyError,IndexError,TypeError,AttributeError) as e:
        raise ValidationError("共壳文件缺少器件、基准或障碍物信息。") from e
    verify(part)
    scene=Scene(kind="dual",box=block([x,y,0.,X,Y,tray.height]),fixed=fixed,protected=openings,gap_floor=gap,
                sources=src,notes=["依据共壳复核的两版器件、前窗通道和障碍。多边形按外接矩形，圆柱按原半径。",
                    "四根隔柱按示例外径 6 mm 占位，顶盖为拟增面，范围为内腔投影。"])
    if any(t.get("outline_mm") for t in fixed):
        scene["notes"][0]="两版 PCB 按真实直线板框与板厚检查，未扣内孔。其余多边形按外接矩形，圆柱按原半径。"
    scene.proof=part
    return scene
