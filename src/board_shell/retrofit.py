"""Search four orthogonal poses, prove local relief by replay, build unpowered gauges."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import math
import tempfile

from .core import ValidationError
from .curve_fit import fit
from .module_library import val
from .parts import select_part
from .relief import features, propose
from .retro_board import alignments, compare, pose
from .retro_input import snapshot
from .retro_print import gauge
from .stl import slice_stl
from .trial_output import volume

DECISIONS = dict(retain="原壳可保留",relieve="局部避让可试装",adapter="需转接或重排孔位",
                 blocked="仍有干涉或越界",incomplete="元件尺寸待补",conflict="元件互相重叠")
METHODS = {"fixed":"按当前坐标","register":"四向对孔","center":"按壳中心放置"}


@dataclass
class Result:
    report: dict
    files: dict
    board: object


def _silhouette(mesh,limit=6000):
    """Both sides of the Z silhouette, inclusive of openings and inner contours."""
    edges=set()
    for a,b,c in mesh["triangles_mm"]:
        if (b[0]-a[0])*(c[1]-a[1])<=(c[0]-a[0])*(b[1]-a[1]):
            continue
        for p,q in ((a,b),(b,c),(c,a)):
            key=(p,q) if p<q else (q,p)
            if key in edges:
                edges.remove(key)
            else:
                edges.add(key)
    if len(edges)>limit:
        return []
    return [[round(s,4) for s in (*a[:2],*b[:2])] for a,b in sorted(edges)]


def _count(check):
    return len(check["rows"])-check["counts"].get("clear",0)


def _clear(check):
    return not _count(check) and not any(i["outside_bounds"] for i in check["rows"])


def _center(board, mesh):
    lo,hi = (mesh["bounds_mm"][k] for k in ("min","max"))
    box = board.pcb["box"]
    return [(lo[i]+hi[i]-box[i]-box[i+3])/2 for i in range(2)]


def _reopen(data, name):
    with tempfile.TemporaryDirectory(prefix="retro-") as tmp:
        path = Path(tmp) / name
        path.write_bytes(data)
        return select_part(path,"mm")


def _interference(items):
    hits = []
    for i,p in enumerate(items):
        for q in items[i+1:]:
            a,b=p["box"],q["box"]
            if all(min(a[k+3],b[k+3])>max(a[k],b[k])+1e-6 for k in range(3)):
                hits.append([p["ref"],q["ref"]])
    return hits


def _resolve(mesh,actual,before,caps,gap,wall,allow,progress):
    conflicts = _interference(actual.items[1:])
    changes,holds,files = [],[],{}
    after,removed,final_mesh = before,0.,mesh
    if (allow and not _clear(before) and not actual.missing and not conflicts and
            not any(i["outside_bounds"] for i in before["rows"])):
        progress("正在试改局部筋柱，并重新读取生成的 STL…")
        try:
            content,steps,holds=propose(mesh,actual.items,gap,wall=wall,candidates=caps)
            if content:
                test = _reopen(content,"cover.stl")
                check,delta=_confirm(mesh,test,actual.items,gap)
                if _clear(check):
                    after,removed,changes,final_mesh=check,delta,steps,test
                    files["cover.stl"]=content
                else:
                    holds.append(dict(reason="局部避让后仍有未解决项，已保留原壳与原问题。"))
        except ValidationError as error:
            holds.append(dict(reason="候选壳回读未通过，已保留原壳。"+str(error)))
    return after,removed,final_mesh,changes,holds,files,conflicts


def _cases(mesh,data,features,mode,gap,wall,allow,progress,drop):
    choices=[dict(rotation=0,shift=[0,0])]
    if mode=="register":
        choices=alignments(data,features)[:8]
        if not choices:
            # Unrelated CAD coordinate systems are common. Test a datum even
            # when none of the old bores line up. This cannot certify mounting.
            from .retro_board import posts
            centers=[p["center"] for p in posts(features)]
            if not centers:
                centers=[mesh["bounds_mm"]["min"][:2],mesh["bounds_mm"]["max"][:2]]
            cx,cy=[(max(axis)+min(axis))/2 for axis in zip(*centers)]
            choices=[dict(rotation=0,shift=[0,0])]
            for deg in (0,90,180,270):
                x,y,_,u,v,_=pose(data,deg).pcb["box"]
                shift=[cx-(x+u)/2,cy-(y+v)/2]
                if deg or math.hypot(*shift)>1e-7:
                    choices.append(dict(rotation=deg,shift=shift))
    elif mode=="center":
        choices=[dict(rotation=0,shift=_center(data,mesh))]
    if mode not in METHODS:
        raise ValidationError("请指定换板方式。")
    # An open cover contains no bottom plate model. The lowest envelope,
    # including solder tails, must still clear the rim datum by the whole gap.
    levels=[0.]
    if drop:
        room=min(row["box"][2] for row in data.items)-mesh["bounds_mm"]["min"][2]-gap
        limit=math.floor(max(0.,min(room,drop))*1000)/1000
        if limit>0:
            levels.extend(sorted(set(n for n in (math.floor(limit*500)/1000,limit) if n>0)))
    choices=[(placement,lower) for placement in choices for lower in levels]
    trials, best, rank = [],None,None
    for n,(placement,lower) in enumerate(choices,1):
        progress(f"正在检查第 {n}/{len(choices)} 个板位…")
        deg,shift = placement["rotation"],placement["shift"]
        actual = pose(data,deg,*shift,-lower)
        before = fit(mesh,actual.items,gap)
        mounts = compare(actual.holes,features)
        outside=sum(row["outside_bounds"] for row in before["rows"])
        hard=sum(row["state"] not in ("clear","tight") for row in before["rows"])
        proposal=_resolve(mesh,actual,before,features,gap,wall,allow,progress)
        after,removed,_,changes,_,_,_=proposal
        resolved=_clear(after)
        trial = dict(rotation=deg,shift=shift,counts=before["counts"],matched=mounts["matched"],
                     verified_clear=resolved,removed_mm3=removed,changes=len(changes))
        if drop:
            trial["drop_mm"]=lower
        trials.append(trial)
        # A contact-free placement wins. Compare actual re-opened volume losses,
        # breaking sub-mm³ ties by preserving the connector orientation.
        score=(0,round(removed,3),deg!=0,len(changes),lower,math.hypot(*shift)) if resolved else (
               1,outside,hard,_count(before),deg!=0,lower,math.hypot(*shift))
        if rank is None or score < rank:
            rank=score
            best=actual,before,mounts,n,proposal
    return best,trials


def _confirm(original, new, items, gap):
    old = [n for side in ("min","max") for n in original["bounds_mm"][side]]
    now = [n for side in ("min","max") for n in new["bounds_mm"][side]]
    if any(abs(a-b)>.001 for a,b in zip(old,now)):
        raise ValidationError("修改造成外形边界变化。")
    removed = volume(original["triangles_mm"])-volume(new["triangles_mm"])
    if removed <= 0:
        raise ValidationError("局部修改未减少实体体积。")
    return fit(new,items,gap), removed


def _gauge(data, files):
    content = gauge(data)
    flat = _reopen(content,"gauge.stl")
    x,y,z,X,Y,Z = data.pcb["box"]
    if any(abs(a-b)>.002 for a,b in zip(flat["bounds_mm"]["max"],[X-x,Y-y,Z-z])):
        raise ValidationError("试打板回读尺寸不符。")
    section = slice_stl(flat,"z",(Z-z)*.5)
    holes = list(section["holes"])
    if len(holes)!=len(data.holes):
        raise ValidationError("试打板回读孔数不符。")
    for u,v,d in data.holes:
        row = min(holes,key=lambda h:math.dist([u-x,v-y,d],[h["x"],h["y"],h["diameter"]]))
        if math.dist([u-x,v-y,d],[row["x"],row["y"],row["diameter"]]) > .003:
            raise ValidationError("试打板回读孔心或孔径不符。")
        holes.remove(row)
    files["gauge.stl"] = content
    return dict(size_mm=flat["bounds_mm"]["max"],holes=len(section["holes"]),
                volume_mm3=volume(flat["triangles_mm"]),sha256=flat["source_sha256"])


def study(path,data,*,part=None,units="mm",mode="fixed",gap=1.,wall=.9,allow=True,
          module=None, power=None, rise=10., flow=None, hot=None, progress=None, drop=0.):
    progress = progress or (lambda message:None)
    gap = val(gap,"每面预留",.05,20.)
    wall = val(wall,"柱壁预留",.5,10.)
    from .retro_options import accessory, air, sink
    if type(allow) is not bool or not isinstance(mode,str) or not isinstance(units,str):
        raise ValidationError("请核对换板方式、单位与修改开关。")
    from .module_library import caption, vec
    if hot is not None:
        hot=caption(hot,"发热件位号")
    if module is not None:
        module=vec(module,3,"附件长宽高",.1,1000)
    heat=air(power,rise,flow)
    options=dict(part=part,units=units,mode=mode,gap=gap,wall=wall,allow=allow,module=module,
                 power=power,rise=rise,flow=flow,hot=hot)
    drop=val(drop,"允许下移",0.,30.)
    if drop:
        options["drop"]=drop
    progress("读取旧壳并识别向下伸出的直筋、空心柱…")
    mesh=select_part(path,units,part)
    caps=features(mesh)
    (actual,before,mounts,pick,proposal),trials=_cases(mesh,data,caps,mode,gap,wall,allow,progress,drop)
    after,removed,final_mesh,changes,holds,files,conflicts=proposal
    decision = ("blocked" if not _clear(after) else "conflict" if conflicts else
                "incomplete" if actual.missing else "adapter" if not mounts["aligned"] else
                "relieve" if changes else "retain")
    progress("回读等比例试打板与孔位…")
    try:
        proof=_gauge(actual,files)
    except ValidationError as error:
        proof=dict(reason=str(error))
    progress("核对带元件试件的顶高、体积与孔位…")
    from .retro_print import mockup
    try:
        files["mockup.stl"],blocks=mockup(actual,proof,_reopen)
    except ValidationError as error:
        blocks=dict(reason=str(error))
    adapter={}
    if decision=="adapter" and not actual.missing and not conflicts:
        from .retro_adapter import transfer
        progress("孔距不一致，正在检查板下转接路径…")
        try:
            files["adapter.stl"],adapter=transfer(final_mesh,actual,caps,gap,_reopen)
        except ValidationError as error:
            adapter=dict(reason=str(error))
    seats={}
    if mounts["aligned"] and _clear(after) and not actual.missing and not conflicts:
        from .retro_adapter import seat_plan
        seats=seat_plan(actual,caps,mounts,changes,files,_reopen)
    local={}
    if changes:
        from .retro_print import coupon
        progress("正在裁切改前、改后同位置的试打小件…")
        parts,local=coupon(mesh,final_mesh,changes,caps)
        files.update(parts)
    progress("核对散热片空间和附加模块候选位置…")
    cooling = sink(final_mesh,actual,hot,gap) if _clear(after) else {}
    positions = {}
    if module is not None:
        positions = (accessory(final_mesh,actual,module,gap) if _clear(after) and not conflicts else
                     dict(options=[],reason="先解决板壳或元件干涉。"))
    report=dict(mockup=blocks,seats=seats,silhouette=_silhouette(mesh),options=options,air=heat,sink=cooling,accessory=positions,adapter=adapter,coupon=local,schema="board-shell/retrofit-1",units="mm",input=snapshot(data),board=snapshot(actual),
                method=mode,chosen=pick,trials=trials,required_mm=gap,wall_mm=wall,allow_relief=allow,
                before=before,after=after,decision=decision,physical="pending",conflicts=conflicts,
                features=[dict(kind=f["kind"],z_mm=f["z"],bounds=f["bounds"],
                               center_mm=list(f["center"])) for f in caps],
                changes=changes,holds=holds,removed_mm3=removed,mounts=mounts,gauge=proof)
    return Result(report,files,actual)
