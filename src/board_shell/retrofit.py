"""Search four orthogonal poses, prove local relief by replay, build unpowered gauges."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import math
import tempfile

from .core import ValidationError
from .curve_fit import _facets, fit
from .module_library import val
from .parts import read_single, select_part
from .relief import features, propose
from .retro_board import alignments, compare, pose
from .retro_input import snapshot
from .retro_print import gauge
from .stl import slice_stl
from .trial_output import volume

DECISIONS = dict(blank="仅裸板 · 尚未校核器件",blank_blocked="仅裸板 · 试放不满足",
                 frame="原壳不动 · 支架待试装", noframe="当前条件下无法生成支架",
                 retain="原壳可保留",relieve="局部避让可试装",adapter="需转接或重排孔位",
                 blocked="仍有干涉或越界",incomplete="元件尺寸待补",conflict="元件互相重叠")
METHODS = {"fixed":"按当前坐标","register":"四向对孔","center":"按壳中心放置"}


@dataclass
class Result:
    report: dict
    files: dict
    board: object
    display: tuple | None = None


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
        return read_single(path)


class _CoverBatch:
    """A single comparison owns this cache. No path or artifact survives a new run."""
    def __init__(self, path, units, part):
        self.path, self.units, self.part = Path(path), units, part
        self.mesh = select_part(path, units, part)
        self.caps = features(self.mesh)
        self.facets = _facets(self.mesh)
        self.silhouette = _silhouette(self.mesh)
        self.last_cover = None
        # A height change often produces identical board and heat sink gauges.
        # Compare the actual bytes and filenames, never just a part identifier.
        self._checked = lru_cache(maxsize=4)(_reopen)

    def finish(self, result, cover):
        # Region coupons are presentation artifacts, not eligibility checks.
        # All candidates have already had their full modified shell re-opened.
        from .retro_print import coupon
        files, local = coupon(self.mesh, cover, result.report["changes"], self.caps)
        result.report["coupon"] = local
        result.files.update(files)

    def reopen(self, data, name):
        if name in ("mockup.stl", "gauge.stl", "sink-gauge.stl") and len(data) <= 512*1024:
            return self._checked(data, name)
        return _reopen(data, name)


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


def _mount_check(mesh,actual,features,gap,hot,pad,frame,keepouts,trial,files,progress):
    """Evaluate the parts at this pose. Discard all files of unchosen poses."""
    contact_info,frame_info={},{}
    if pad:
        from .case_contact import design
        progress("复核接触面连续性、斜率和压缩范围…")
        try:
            info,view,raw=design(mesh,actual,hot,pad,gap,_reopen)
            contact_info=dict(contact=info,thermal_section=view)
            trial["contact"]=dict(status=info["status"])
            if raw:
                files["contact-gauge.stl"]=raw
        except ValidationError as exc:
            trial["contact"]=dict(status="blocked",reason=str(exc))
            contact_info["contact"]=dict(**trial["contact"],ref=hot,physical="pending",thermal_test="pending")
    if frame:
        from .fitting_frame import build
        progress("连接新板孔，复核支架与背面件、禁入区…")
        try:
            files["frame.stl"],frame_info=build(mesh,actual,features,gap,_reopen,keepouts)
            trial["frame"]=dict(status="frame",volume_mm3=frame_info["volume_mm3"])
        except ValidationError as exc:
            frame_info=dict(reason=str(exc))
            trial["frame"]=dict(status="blocked",**frame_info)
    return contact_info,frame_info


def _cases(mesh,data,features,mode,gap,wall,allow,progress,drop,hot=None,sink_size=None,
           pad=None,frame=False,keepouts=(),facets=None,sink_rotation=None):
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
    if facets is None:
        facets=_facets(mesh)
    if sink_size:
        from .cooling_fit import assess
    for n,(placement,lower) in enumerate(choices,1):
        progress(f"正在检查第 {n}/{len(choices)} 个板位…")
        deg,shift = placement["rotation"],placement["shift"]
        actual = pose(data,deg,*shift,-lower)
        before = fit(mesh,actual.items,gap,facets=facets)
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
        cooling=None
        if sink_size and resolved and not proposal[-1] and not actual.missing:
            progress(f"正在试装散热片，第 {n}/{len(choices)} 个板位…")
            test_mesh=proposal[2]
            cooling=assess(test_mesh,actual,hot,sink_size,gap,rotation=sink_rotation,
                           facets=facets if test_mesh is mesh else None)
            trial["cooling"]=dict(status=cooling["status"],height_mm=cooling["height_mm"],
                                  rotation=cooling.get("rotation"))
            score=(0,cooling["status"]!="fits",cooling["height_mm"] is None,
                   cooling.get("short_mm",0.),*score[1:])
        contact_info,frame_info={},{}
        if (frame or pad) and resolved and not proposal[-1] and not actual.missing:
            contact_info,frame_info=_mount_check(proposal[2],actual,features,gap,hot,pad,
                  frame and not mounts["aligned"],keepouts,trial,proposal[5],progress)
            thermal_failure=(trial.get("contact",{}).get("status")=="blocked" or
                             bool(cooling and cooling["status"]!="fits"))
            score=(0,thermal_failure,bool(frame_info.get("reason")),*score[1:])
        if rank is None or score < rank:
            rank=score
            best=actual,before,mounts,n,proposal,cooling,contact_info,frame_info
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


def _gauge(data, files, reopen):
    content = gauge(data)
    flat = reopen(content,"gauge.stl")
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
          module=None, power=None, rise=10., flow=None, hot=None, progress=None, drop=0., frame=False, avoid=None, sink_size=None, pad=None, sink_rotation=None, _batch=None, _display=False):
    progress = progress or (lambda message:None)
    if type(frame) is not bool:
        raise ValidationError("请核对免改壳支架开关。")
    if data.blank=="native":
        if frame or any(x is not None for x in (sink_size,module,hot,power,flow,pad)):
            raise ValidationError("仅裸板不能评估器件、散热或生成支架。请先补齐元件包络和高度。")
        allow=False
    if data.blank=="model" and hot is not None:
        raise ValidationError("裸板模型不含热源，请配好器件尺寸再试装散热件。")
    if frame:
        allow = False
    gap = val(gap,"每面预留",.05,20.)
    wall = val(wall,"柱壁预留",.5,10.)
    from .retro_options import accessory, air, sink
    if type(allow) is not bool or not isinstance(mode,str) or not isinstance(units,str):
        raise ValidationError("请核对换板方式、单位与修改开关。")
    from .module_library import caption, vec
    if hot is not None:
        hot=caption(hot,"发热件位号")
    if pad is not None:
        from .case_contact import settings
        pad=settings(pad,hot,sink_size,power,flow)
        allow=False
    if sink_size is not None:
        if not hot:
            raise ValidationError("试装散热片需要指定热源位号。")
        sink_size=vec(sink_size,3,"散热片长、宽、总高",.1,1000.)
    if module is not None:
        module=vec(module,3,"附件长宽高",.1,1000)
    heat=air(power,rise,flow)
    options=dict(part=part,units=units,mode=mode,gap=gap,wall=wall,allow=allow,module=module,
                 power=power,rise=rise,flow=flow,hot=hot)
    if pad:
        options["pad"]=pad
    if sink_size:
        options["sink_size"]=sink_size
    if sink_rotation is not None:
        if (not sink_size or sink_size[0]==sink_size[1] or type(sink_rotation) is not int
                or sink_rotation not in (0,90) or mode!="fixed" or allow or frame or module):
            raise ValidationError("请复查原壳试装的散热片方向与固定条件。")
        options["sink_rotation"]=sink_rotation
    if frame:
        options["frame"]=True
    keepouts=[]
    if avoid is not None:
        if not frame or not isinstance(avoid,(tuple,list)) or len(avoid)>12:
            raise ValidationError("禁入区只用于免改壳支架，最多 12 块。")
        options["avoid"]=[]
        for item in avoid:
            left,bottom,width,depth=vec(item,4,"禁入区左下 X、Y、宽、深")
            if min(width,depth)<=0:
                raise ValidationError("禁入区宽和深必须大于零。")
            options["avoid"].append([left,bottom,width,depth])
            keepouts.append([left,bottom,left+width,bottom+depth])
    drop=val(drop,"允许下移",0.,30.)
    if drop:
        options["drop"]=drop
    progress("读取旧壳并识别向下伸出的直筋、空心柱…")
    if _batch is None:
        mesh=select_part(path,units,part)
        caps,facets,reopen=features(mesh),None,_reopen
    else:
        if (Path(path),units,part) != (_batch.path,_batch.units,_batch.part):
            raise ValidationError("上盖文件或所选实体已变化，请重新计算。")
        mesh,caps,facets,reopen=_batch.mesh,_batch.caps,_batch.facets,_batch.reopen
    best,trials=_cases(mesh,data,caps,mode,gap,wall,allow,progress,drop,hot,sink_size,pad,frame,keepouts,facets,sink_rotation)
    actual,before,mounts,pick,proposal,cooling,contact_info,frame_info=best
    after,removed,final_mesh,changes,holds,files,conflicts=proposal
    decision = ("blocked" if not _clear(after) else "conflict" if conflicts else
                "incomplete" if actual.missing else "adapter" if not mounts["aligned"] else
                "relieve" if changes else "retain")
    if actual.blank=="native" or (actual.blank=="model" and not actual.holes and not frame and not changes):
        decision="blank" if _clear(after) else "blank_blocked"
    progress("回读等比例试打板与孔位…")
    try:
        proof=_gauge(actual,files,reopen)
    except ValidationError as error:
        proof=dict(reason=str(error))
    progress("核对带元件试件的顶高、体积与孔位…")
    from .retro_print import mockup
    try:
        if actual.blank:
            blocks=dict(reason="仅试板框和已筛选的独立孔。器件和散热未检查。")
        else:
            files["mockup.stl"],blocks=mockup(actual,proof,reopen)
    except ValidationError as error:
        blocks=dict(reason=str(error))
    adapter={}
    if frame and decision=="adapter":
        decision="frame" if "frame.stl" in files else "noframe"
    elif decision=="adapter" and not actual.missing and not conflicts:
        from .retro_adapter import transfer
        progress("孔距不一致，正在检查板下转接路径…")
        try:
            files["adapter.stl"],adapter=transfer(final_mesh,actual,caps,gap,_reopen)
        except ValidationError as error:
            adapter=dict(reason=str(error))
    seats={}
    if actual.blank!="native" and mounts["aligned"] and _clear(after) and not actual.missing and not conflicts:
        from .retro_adapter import seat_plan
        seats=seat_plan(actual,caps,mounts,changes,files,_reopen)
    local={}
    if _batch is not None:
        _batch.last_cover=final_mesh
    elif changes:
        from .retro_print import coupon
        progress("正在裁切改前、改后同位置的试打小件…")
        parts,local=coupon(mesh,final_mesh,changes,caps)
        files.update(parts)
    progress("核对散热片空间和附加模块候选位置…")
    if pad:
        cooling={}
    elif not sink_size:
        cooling = sink(final_mesh,actual,hot,gap) if _clear(after) else {}
    elif not cooling:
        cooling=dict(status="unchecked",ref=hot,height_mm=None,requested_mm=sink_size,
                     orientations=[],reason="请先解决壳体干涉、器件重叠或尺寸缺失，再试装散热片。")
    elif cooling["status"]=="fits":
        from .cooling_fit import gauge as sink_gauge
        files["sink-gauge.stl"]=sink_gauge(cooling,reopen)
    positions = {}
    if module is not None:
        keep=[x["box"] for x in (cooling,contact_info.get("contact",{}))
              if x.get("status") in ("fits","profile","flat","pad") and x.get("box")]
        positions = (accessory(final_mesh,actual,module,gap,keep=keep) if _clear(after) and not conflicts else
                     dict(options=[],reason="先解决板壳或元件干涉。"))
    report=dict(mockup=blocks,seats=seats,silhouette=(_batch.silhouette if _batch else _silhouette(mesh)),options=options,air=heat,sink=cooling,accessory=positions,adapter=adapter,coupon=local,schema="board-shell/retrofit-1",units="mm",input=snapshot(data),board=snapshot(actual),
                method=mode,chosen=pick,trials=trials,required_mm=gap,wall_mm=wall,allow_relief=allow,
                before=before,after=after,decision=decision,physical="pending",conflicts=conflicts,
                features=[dict(kind=f["kind"],z_mm=f["z"],bounds=f["bounds"],
                               center_mm=list(f["center"])) for f in caps],
                changes=changes,holds=holds,removed_mm3=removed,mounts=mounts,gauge=proof)
    if pad:
        if not contact_info:
            contact_info["contact"]=dict(status="blocked",ref=hot,
                reason="先解决板壳干涉、器件冲突及尺寸缺失。",physical="pending",thermal_test="pending")
        report.update(contact_info)
    if sink_size:
        from .cooling_fit import readiness
        from .cooling_section import section
        report["thermal_section"]=section(final_mesh,actual,cooling)
        report["readiness"]=readiness(decision,cooling,heat)
    if frame:
        if not frame_info:
            if decision=="blocked":
                blocked = "、".join(row["ref"] for row in after["rows"] if row["state"]!="clear")
                frame_info["reason"]="原壳保持不动，"+blocked+" 仍受阻或预留不足。先调整板位、检查底面高度，再生成支架。"
            elif decision=="retain":
                frame_info["reason"]="安装孔已对中，直接核对原柱和隔套，无需新增支架。"
            elif decision=="incomplete":
                frame_info["reason"]="缺少元件尺寸，请先补齐高度和占位后再出支架。"
            else:
                frame_info["reason"]="元件包络存在冲突，请先核对板上尺寸。"
        if decision=="frame" and "volume_mm3" in proof:
            from .retro_print import backing
            try:
                gauges,parts=backing(actual,_reopen)
                if parts:
                    frame_info["back_gauges"]=parts
                    files.update(gauges)
            except ValidationError as error:
                frame_info["back_warning"]="背面占位件未生成。"+str(error)+"请另行核对背面尺寸。"
        report["frame"]=frame_info
    display=None
    if _display and not (actual.blank or frame or pad):
        from .fit_scene import pair
        display=pair(report,mesh,final_mesh)
    return Result(report,files,actual,display)
