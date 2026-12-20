"""Fixed output paths, source checks at both ends and exact replay of a service pack."""
from pathlib import Path
import json
import os
import tempfile

from .core import ValidationError,read_dxf
from .curve_study import analyse
from .input_guard import check_destination,read_object
from .module_library import fields,vec
from .service_sweep import scan
from .service_project import plan,digest,fingerprint
from .shared_export import _drawing,_quad
from .trial import inspect_part
from .trial_export import replay as repeat_crop
from .trial_report import report_html
from .service_report import summary_html


def _write(path,data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n","utf8",newline="\n")


def _generate(job,folder,changed_only,sweep=None):
    job.verify()
    if type(changed_only) is not bool:
        raise ValidationError("请明确导出全部试件或仅导出需打印区。")
    report=job.report
    axes=report["after"]["axes"]
    names=dict(shell="shell.stl",dxf=f"window-{axes}.dxf",html="联动复核.html",record="service.json")
    shell=folder/names["shell"]
    shell.write_bytes(job.shell)
    part=inspect_part(shell,"mm")
    if part.mesh["source_sha256"]!=report["shell_sha256"]:
        raise ValidationError("导出壳体与当前联动不一致。")
    points=_quad(*report["after"]["window_mm"])
    drawing=folder/names["dxf"]
    _drawing(drawing,{"SERVICE_"+axes:points})
    check=read_dxf(drawing,require_holes=False)
    if check["units"]!="mm" or len(check["areas"])!=1 or check["areas"][0]["points"]!=[list(p) for p in points]:
        raise ValidationError("窗口投影回读不一致。")
    saved=[]
    for z in report["zones"]:
        if not z["current"] or changed_only and z["action"] not in ("reprint","new"):
            continue
        key=z["key"]
        trial=job.trials[key]
        loc=folder/"trials"/key
        loc.mkdir(parents=True)
        (loc/"source-crop.stl").write_bytes(trial.data)
        _write(loc/"trial.json",trial.report)
        fresh=repeat_crop(part,loc/"trial.json")
        if fresh.data!=(loc/"source-crop.stl").read_bytes():
            raise ValidationError("试件与联动复算不一致，未导出。")
        # replay() has checked every field and rebuilt the same bytes. Keep
        # the file's original version footer when proving an older package.
        (loc/"试打核验单.html").write_text(report_html(trial,"source-crop.stl"),"utf8",newline="\n")
        saved.append(key)
    areas=[dict(label=r["label"],box=r["box"]) for r in report["zones"]]
    _write(folder/"zones.json",dict(schema="board-shell/service-zones-1",units="mm",zones=areas))
    trace=None
    if sweep is not None:
        sweep=vec(sweep,3,"反查范围")
        state=report["after"]
        model=job.proposal.window if job.proposal else job.study
        trace=scan(model,state["ref"],*sweep,**state["settings"])
        _write(folder/"sweep.json",trace)
    (folder/names["html"]).write_text(summary_html(job,saved,trace),"utf8",newline="\n")
    hashes={file.relative_to(folder).as_posix():digest(file.read_bytes())
            for file in sorted(folder.rglob("*")) if file.is_file()}
    record=dict(result=report,stamp=job.stamp,changed_only=changed_only,exported=saved,files=hashes)
    if sweep is not None:
        record["sweep"]=sweep
    _write(folder/names["record"],record)
    job.verify()
    return names,record


def save(job,destination,*,changed_only=False,sweep=None):
    target=Path(destination).absolute()
    check_destination(target,[job.study.path,job.baseline])
    if os.path.lexists(target):
        raise ValidationError("输出目录已存在，请用新目录，旧版本将保留。")
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent,prefix=".publish-") as td:
        stage=Path(td)/"result"
        stage.mkdir()
        names,_=_generate(job,stage,changed_only,sweep)
        if os.path.lexists(target):
            raise ValidationError("目标目录已有数据，请改用新位置。")
        stage.rename(target)
    return {k:target/n for k,n in names.items()}


def load_record(path):
    if path.stat().st_size>8*1024**2:
        raise ValidationError("联动记录超过 8 MB。")
    meta=read_object(path.read_bytes(),"联动记录")
    fields(meta,("result","stamp","changed_only","exported","files","sweep"))
    if type(meta.get("changed_only")) is not bool or not isinstance(meta.get("exported"),list) or not isinstance(meta.get("files"),dict):
        raise ValidationError("导出清单字段不完整。")
    r=meta.get("result")
    if not isinstance(r,dict) or r.get("schema")!="board-shell/service-1" or fingerprint(r)!=meta.get("stamp"):
        raise ValidationError("请选择未经修改的 service.json。")
    return meta


def verify_saved(job,record,expected=None):
    """The list of paths is derived here. Never follow paths supplied in a record."""
    job.verify()
    path=Path(record)
    m=load_record(path)
    if expected is not None and m!=expected or m["stamp"]!=job.stamp:
        raise ValidationError("当前依据与导出不符，请重新复算。")
    r=job.report
    known={"shell.stl","联动复核.html","zones.json",f'window-{r["after"]["axes"]}.dxf'}
    exported=[]
    if "sweep" in m:
        known.add("sweep.json")
    for z in r["zones"]:
        if z["current"] and (not m["changed_only"] or z["action"] in ("new","reprint")):
            exported.append(z["key"])
            known.update(f'trials/{z["key"]}/{n}' for n in ("source-crop.stl","trial.json","试打核验单.html"))
    files=m.get("files")
    if not isinstance(files,dict) or set(files)!=known or m.get("exported")!=exported:
        raise ValidationError("导出清单已变化，请重新生成。")
    for name in known:
        f=path.parent/name
        if (not f.is_file() or not f.resolve().is_relative_to(path.parent.resolve())
                or digest(f.read_bytes())!=files[name]):
            raise ValidationError(f"{name} 与原导出不一致，请重新生成。")
    return m


def _previous_record(job, version="0.8.0"):
    """Recreate previous metadata from freshly recomputed geometry only.

    No bytes from the saved JSON are used to replace current geometry or
    results. The caller still compares every hash, including the HTML.
    """
    from dataclasses import replace
    from copy import deepcopy
    if version=="0.8.0" and any(r.get("outline_mm") for r in job.study.report["rows"]):
        raise ValidationError("旧联动记录没有保留异形板框。请重新生成并核对新结论。")
    trials={key:replace(t,report=dict(t.report,version=version)) for key,t in job.trials.items()}
    result=deepcopy(job.report)
    result["version"]=version
    for row in result["zones"]:
        if row["current"]:
            row["record_sha256"]=fingerprint(trials[row["key"]].report)
    return replace(job,report=result,trials=trials,stamp=fingerprint(result))


def replay(stl,record,workspace,*,review=None,baseline=None):
    path=Path(record)
    data=load_record(path)
    r=data["result"]
    try:
        if bool(r["review_hashes"])!=(review is not None) or (r["baseline_kind"]=="file")!=(baseline is not None):
            raise ValidationError("请按记录指定原两版复核目录、对比壳体，勿混用其他依据。")
        s=analyse(stl,r["source_units"],part=r["part"],expected_sha=r["source_sha256"],
                  items=r["manual"],review=review,gap=r["requested_mm"],shift=r["shift_mm"])
        areas=[dict(label=v["label"],box=v["box"]) for v in r["zones"]]
        options=r["before"]["settings"]
        fields(options,("direction","kind","size","offset","reserve","move_b","extra"))
        job=plan(s,r["before"]["ref"],workspace,zones=None if r["auto_zone"] else areas,
                 open_copy=r["opened"],baseline=baseline,**options)
        if r.get("version") in ("0.8.0","0.8.1","0.9.0","0.9.1","0.9.2") and job.report["version"]=="0.9.3":
            job=_previous_record(job,r["version"])
        with tempfile.TemporaryDirectory(dir=workspace,prefix=".repeat-") as td:
            _,expected=_generate(job,Path(td),data["changed_only"],data.get("sweep"))
        verify_saved(job,path,expected)
        return job
    except (TypeError,KeyError,IndexError,AttributeError) as exc:
        raise ValidationError("记录数据不完整，请核对联动版本和来源。") from exc
