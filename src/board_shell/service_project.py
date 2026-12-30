"""One immutable selection links functional faces, geometry and local trial files."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import struct
import tempfile

from . import __version__
from .core import ValidationError
from .input_guard import read_object
from .module_library import block,caption,fields
from .service import assess
from .service_opening import open_window
from .tray import _binary
from .trial import _inspect_mesh, inspect_part
from .trial_link import design


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(doc):
    return digest(json.dumps(doc,ensure_ascii=False,allow_nan=False,sort_keys=True,
                             separators=(",",":")).encode("utf-8"))


def regions(raw):
    if not isinstance(raw,(list,tuple)) or not 1<=len(raw)<=12:
        raise ValidationError("请选择 1 至 12 个试件区域。")
    clean = []
    seen = set()
    for row in raw:
        fields(row,("label","box"))
        name = caption(row.get("label"),"试件区域名",32)
        if name in seen or "|" in name:
            raise ValidationError("区域名不能重复或包含 | 。")
        seen.add(name)
        clean.append(dict(label=name,box=block(row.get("box"),name)))
    return clean


def read_zones(path):
    path = Path(path)
    if path.stat().st_size>65536:
        raise ValidationError("区域清单超过 64 KB。")
    data = read_object(path.read_bytes(),"试件区域")
    fields(data,("schema","units","zones"))
    if data.get("schema")!="board-shell/service-zones-1" or data.get("units")!="mm":
        raise ValidationError("应使用毫米区域清单，参见 service-zones.json。")
    return regions(data.get("zones"))


def demo_zones(samples):
    return read_zones(Path(samples)/"service-zones.json")


def _geometry(trial):
    """Face order and cyclic vertex rotation are irrelevant. Keep winding and datum."""
    facets = []
    for t in trial.triangles:
        a,b,c = (tuple(0. if x==0 else x for x in p) for p in t)
        facets.append(min((a,b,c),(b,c,a),(c,a,b)))
    body = hashlib.sha256(struct.pack("<3d",*trial.report["origin_mm"]))
    for a,b,c in sorted(facets):
        body.update(struct.pack("<9f",*a,*b,*c))
    return body.hexdigest()


def _crop(part, bounds):
    trial = design(part,"crop",box=bounds,allow_split=False)
    r = trial.report
    desc = dict(geometry=_geometry(trial),sha256=r["sha256"],size_mm=r["size_mm"],
                origin_mm=r["origin_mm"],volume_mm3=r["volume_mm3"])
    return desc,trial


@dataclass(frozen=True)
class Plan:
    study: object
    report: dict
    shell: bytes
    trials: dict
    proposal: object
    stamp: str
    baseline: Path | None = None

    def verify(self):
        self.study.verify()
        if self.baseline is not None and (not self.baseline.is_file() or digest(self.baseline.read_bytes())!=self.report["baseline_sha256"]):
            raise ValidationError("对比基准已变化，请重新选择基准并复算。")
        if fingerprint(self.report)!=self.stamp or digest(self.shell)!=self.report["shell_sha256"]:
            raise ValidationError("联动结果已变化，请重新试算。")
        for zone in self.report["zones"]:
            if zone["current"] is None:
                continue
            item = self.trials[zone["key"]]
            if digest(item.data)!=zone["current"]["sha256"] or fingerprint(item.report)!=zone["record_sha256"]:
                raise ValidationError("局部试件数据已更改，请重新生成。")


def _auto_area(study,before,proposal):
    """Try whole-millimetre cuts around the removed wall, not the entire cavity."""
    from math import floor,ceil
    from .service_layout import suggested_zone
    zone=suggested_zone(study,before)
    if proposal:
        direction=before["settings"]["direction"]
        k="XYZ".index(direction[1])
        removed=proposal.window.removed_bounds
        for rim in (6,7,5,8):
            box=[(floor if i<3 else ceil)(v) for i,v in enumerate(zone["box"])]
            if direction[0]=="-":
                box[k+3]=min(box[k+3],ceil(removed["max"][k]+rim))
            else:
                box[k]=max(box[k],floor(removed["min"][k]-rim))
            if all(box[i]<removed["min"][i] and box[i+3]>removed["max"][i] for i in range(3)):
                yield dict(zone,box=box)
    yield zone


def _measure_regions(folder, old_bytes, new_bytes, zone_list,auto=None,*,checked_window=None):
    old = folder/"before.stl"
    new = folder/"shell.stl"
    original = None
    if old_bytes is not None:
        old.write_bytes(old_bytes)
        original = inspect_part(old,"mm")
    new.write_bytes(new_bytes)
    # Only open_window's private, float32 round-tripped mesh may be reused.
    # The original and any external baseline are independently validated.
    if checked_window is not None and checked_window["source_sha256"] == digest(new_bytes):
        current = _inspect_mesh(new, checked_window)
    else:
        current = inspect_part(new,"mm")
    selected = None
    if auto is not None:
        # Probe auto candidates only. Never widen or shift a human-specified box.
        fallback=None
        for candidate in auto:
            test=regions([candidate])
            if fallback is None:
                fallback=test
            try:
                box = test[0]["box"]
                new_crop = _crop(current,box)
                previous = _crop(original,box)[0] if original else None
            except ValidationError:
                continue
            selected = (new_crop, previous)
            zone_list=test
            break
        else:
            zone_list=fallback
    rows, trials = [],{}
    for i,zone in enumerate(zone_list,1):
        key = f"Z{i:02}"
        row = dict(**zone,key=key,action="review",previous=None,current=None,reason="")
        rows.append(row)
        try:
            b,trial = selected[0] if selected else _crop(current,zone["box"])
        except ValidationError as exc:
            row["reason"] = "当前件裁切失败。"+str(exc)
            continue
        trials[key] = trial
        row.update(current=b,record_sha256=fingerprint(trial.report))
        if original is None:
            row.update(action="new",reason="无基准，首次生成")
            continue
        try:
            a = selected[1] if selected else _crop(original,zone["box"])[0]
        except ValidationError as exc:
            row["reason"] = "基准件无法比较。"+str(exc)
            continue
        row["previous"] = a
        if a["geometry"]==b["geometry"]:
            row.update(action="same",reason="形状及位置一致" if a["sha256"]==b["sha256"] else "面序不同，形状及位置一致")
        else:
            row.update(action="reprint",reason="装配坐标下的网格有变，建议重打")
    return rows,trials


def plan(study,ref,workspace,*,zones,open_copy=False,baseline=None,**options):
    """Only the two poses explicitly supplied are compared. Never infer an offset."""
    zone_list = regions(zones) if zones is not None else None
    if type(open_copy) is not bool:
        raise ValidationError("请明确是否试开窗口。")
    before = assess(study,ref,**options)
    proposal = open_window(study,before) if open_copy else None
    original = _binary(study.mesh["triangles_mm"])
    shell = proposal.data if proposal else original
    after = proposal.after if proposal else before
    old_bytes = original if proposal else None
    if baseline is not None:
        from .parts import select_part
        baseline = Path(baseline).resolve()
        base = select_part(baseline,"mm")
        old_bytes = baseline.read_bytes()
        if digest(old_bytes)!=base["source_sha256"]:
            raise ValidationError("基准壳已改变，请重读。")
    context = study.report
    report = dict(schema="board-shell/service-1",version=__version__,units="mm",
                  source_sha256=study.mesh["source_sha256"],shell_sha256=digest(shell),
                  source_units=context["declared_units"],part=context["part"],
                  review_hashes=context["review_hashes"],shift_mm=context["shift_mm"],
                  requested_mm=context["requested_mm"],required_mm=context["required_mm"],
                  manual=context["manual"],before=before,after=after,
                  baseline_sha256=digest(old_bytes) if old_bytes is not None else None,
                  baseline_kind="file" if baseline else "source" if proposal else "none",
                  auto_zone=zones is None,opened=bool(proposal),physical_test="pending",
                  blade_mm=proposal.window.blade_mm if proposal else None,
                  removed_bounds=proposal.window.removed_bounds if proposal else None,
                  removed_mm3=proposal.window.removed_mm3 if proposal else 0.)
    workspace = Path(workspace)
    workspace.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=workspace,prefix=".service-") as root:
        auto=_auto_area(study,before,proposal) if zones is None else None
        rows,trials = _measure_regions(Path(root),old_bytes,shell,zone_list,auto,
                                       checked_window=proposal.window.mesh if proposal else None)
    report.update(zones=rows,counts=dict(Counter(r["action"] for r in rows)))
    job = Plan(study,report,shell,trials,proposal,fingerprint(report),baseline)
    job.verify()
    return job
