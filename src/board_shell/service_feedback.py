"""An append-only local log of user observations. A file is not a bench test."""
from datetime import datetime
from pathlib import Path
import json
import uuid

from .core import ValidationError
from .input_guard import read_object
from .module_library import fields, val, caption
from .service_project import fingerprint

METRICS = {"window_u":"开口宽度 U","window_v":"开口高度 V","X":"试件外廓 X","Y":"试件外廓 Y","Z":"试件外廓 Z"}
FITS = {"untested":"未试配","fits":"合适","tight":"偏紧","loose":"偏松","blocked":"无法装入"}
RESULTS = {"outside":"尺寸超差","mismatch":"配合待处理","pending":"尚未试配","recorded":"尺寸在限内，记录为合适"}


def _zone(job,key):
    job.verify()
    zone = next((v for v in job.report["zones"] if v["key"]==key),None)
    if not zone or not zone["current"]:
        raise ValidationError("请先生成所选区域的有效试件。")
    return zone


def measurements(job,key):
    z=_zone(job,key)
    b=z["box"]
    cut=job.report["removed_bounds"]
    dims={}
    if cut and all(b[i]+.001<cut["min"][i] and b[i+3]-.001>cut["max"][i] for i in range(3)):
        x,y,X,Y=job.report["after"]["window_mm"]
        dims.update(window_u=round(X-x,8),window_v=round(Y-y,8))
    dims.update(zip("XYZ",z["current"]["size_mm"]))
    return dims


def process(values):
    keys=("machine","material","orientation","mate","purpose","layer_mm")
    fields(values,keys)
    names=("打印机","材料","打印方向","配合件","验证目的")
    clean={k:caption(values.get(k),name) for k,name in zip(keys,names)}
    clean["layer_mm"]=val(values.get("layer_mm"),"层高",.001,20.)
    return clean


def _conditions(job):
    d=job.report
    a=d["after"]
    # Static state is not evidence for a different assembly or a different tool.
    return fingerprint(dict(ref=a["ref"],settings=a["settings"],axes=a["axes"],rows=a["rows"],
                            shift_mm=d["shift_mm"],review=d["review_hashes"],manual=d["manual"]))


def capture(job,key,metric,actual,tolerance,setup,fit,*,origin,comment=""):
    z=_zone(job,key)
    available=measurements(job,key)
    if not isinstance(metric,str) or metric not in available:
        raise ValidationError("该试件未完整包含指定测量项，请核对裁切范围。")
    if origin not in ("exercise","manual") or not isinstance(fit,str) or fit not in FITS:
        raise ValidationError("请选择记录来源和试配结果。")
    actual=val(actual,"实测尺寸",.0001,20000.)
    target=available[metric]
    tolerance=val(tolerance,"允许双向偏差",0,1000)
    delta=round(actual-target,8)
    status=("outside" if abs(delta)>tolerance+1e-9 else
            "recorded" if fit=="fits" else "pending" if fit=="untested" else "mismatch")
    # Never shrink a functional opening and never lower the engineering reserve.
    suggestion=round(max(0.,-delta),8) if metric.startswith("window_") and fit!="loose" else None
    return dict(schema="board-shell/fit-note-1",units="mm",origin=origin,job=job.stamp,zone=key,
                label=z["label"],geometry=z["current"]["geometry"],trial_sha256=z["current"]["sha256"],
                conditions=_conditions(job),ref=job.report["after"]["ref"],metric=metric,target_mm=target,
                actual_mm=actual,limit_mm=tolerance,deviation_mm=delta,process=process(setup),fit=fit,
                comment=caption(comment,"备注",200) if comment!="" else "",status=status,suggested_mm=suggestion)


def _recreate(job,note):
    try:
        n=capture(job,note["zone"],note["metric"],note["actual_mm"],note["limit_mm"],
                  note["process"],note["fit"],origin=note["origin"],comment=note["comment"])
    except (KeyError,TypeError) as exc:
        raise ValidationError("记录不完整，请重新输入。") from exc
    if n!=note:
        raise ValidationError("记录与当前试件不匹配，请重新测量。")


def save_note(job,note,folder):
    _recreate(job,note)
    folder=Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now().astimezone().isoformat(timespec="seconds")
    data=dict(note=note,recorded_at=stamp)
    data["sha256"]=fingerprint(data)
    name=f'fit-{stamp[:10]}-{uuid.uuid4().hex[:12]}.json'
    path=folder/name
    with path.open("x",encoding="utf8") as out:
        json.dump(data,out,ensure_ascii=False,allow_nan=False,indent=2)
    if load_note(path)!=note:
        raise ValidationError("记录回读失败，请检查文件。")
    return path


def load_note(path):
    path=Path(path)
    if path.stat().st_size>65536:
        raise ValidationError("记录超过 64 KB。")
    data=read_object(path.read_bytes(),"实测记录")
    h=data.pop("sha256",None)
    n=data.get("note")
    if (not h or fingerprint(data)!=h or not isinstance(n,dict)
            or n.get("schema")!="board-shell/fit-note-1" or n.get("units")!="mm"):
        raise ValidationError("记录已被编辑或版本不匹配，不能作为实测依据。")
    return n


def review_note(job,key,note,setup):
    z=_zone(job,key)
    use=process(setup)
    try:
        old=process(note["process"])
        if note["origin"]=="exercise":
            return dict(action="exercise",can_apply=False,reason="练习数据，不能沿用为实测。")
        if note["origin"]!="manual":
            raise ValidationError("记录来源不明确，无法沿用。")
        if z["current"]["geometry"]!=note["geometry"]:
            return dict(action="reprint",can_apply=False,reason="局部几何或原点已变，需重新生成试件。")
        if any(use[k]!=old[k] for k in ("machine","material","orientation","layer_mm")):
            return dict(action="process",can_apply=False,reason="工艺已变，需用当前工艺重新打样。")
        if old!=use or note["conditions"]!=_conditions(job):
            return dict(action="retest",can_apply=False,reason="试件几何可沿用，配合件或装配条件已变，需复测。")
        if note["metric"] not in measurements(job,key) or note["target_mm"]!=measurements(job,key)[note["metric"]]:
            return dict(action="retest",can_apply=False,reason="测量基准已变化，请复测。")
        # Regenerate all claims from the dimensions and this verified selection.
        expected=capture(job,key,note["metric"],note["actual_mm"],note["limit_mm"],
                         old,note["fit"],origin="manual",comment=note["comment"])
        ignored={"label","trial_sha256","job","zone"}
        if {k:v for k,v in note.items() if k not in ignored}!={k:v for k,v in expected.items() if k not in ignored}:
            raise ValidationError("记录尺寸与当前计算不符。")
        can_apply=bool(note["suggested_mm"] and note["status"] in ("outside","mismatch")
                       and note["fit"] in ("tight","blocked"))
        return dict(action="recorded",can_apply=can_apply,reason=RESULTS[note["status"]])
    except (KeyError,TypeError) as exc:
        raise ValidationError("实测记录缺字段，无法用于当前装配。") from exc


def correction(job,key,note,setup):
    """Return an editable hypothesis; never change the input, EDA or process library."""
    if not review_note(job,key,note,setup)["can_apply"]:
        raise ValidationError("当前试件、工艺或配合情况不符合建议补偿条件。")
    options=dict(job.report["after"]["settings"])
    extra=list(options["extra"])
    axis=("window_u","window_v").index(note["metric"])
    extra[axis]=val(extra[axis]+note["suggested_mm"],"建议增量",0,100.)
    return dict(options,extra=extra)
