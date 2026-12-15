"""A conservative rectangular opening on a *copy* of one selected STL shell."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
import struct

from .core import ValidationError
from .curve_fit import fit
from .service import assess
from .service_cut import subtract
from .stl import _quality, _cross3, mesh_issue
from .trial_output import bounds, volume
from .tray import _binary, _decoded


@dataclass(frozen=True)
class Window:
    original: object
    mesh: dict
    report: dict
    data: bytes
    blade_mm: list
    removed_mm3: float
    removed_bounds: dict

    @property
    def proof(self):
        return self.original.proof

    def verify(self):
        self.original.verify()
        if hashlib.sha256(self.data).hexdigest() != self.mesh["source_sha256"]:
            raise ValidationError("开窗副本已变化，请重新生成。")


@dataclass(frozen=True)
class Proposal:
    window: Window
    after: dict

    @property
    def data(self):
        return self.window.data


def _blade(study, assessment):
    direct = assessment["settings"]["direction"]
    u,v = ["XYZ".index(a) for a in assessment["axes"]]
    k = "XYZ".index(direct[1])
    faces = [r["datum_mm"][k] for r in assessment["rows"]]
    bounds0 = study.mesh["bounds_mm"]
    box = [0.]*6
    box[u],box[v],box[u+3],box[v+3] = assessment["window_mm"]
    # Stop before the first component face. Never cut back through the board
    # or the rear wall to clear a path.
    if direct[0]=="-":
        box[k],box[k+3] = bounds0["min"][k]-1.,min(faces)-.01
    else:
        box[k],box[k+3] = max(faces)+.01,bounds0["max"][k]+1.
    if box[k]>=box[k+3] or any(box[i]<=bounds0["min"][i] or box[i+3]>=bounds0["max"][i]
                              for i in (u,v)):
        raise ValidationError("窗口超出壳体或没有可用壁厚，请调整位置或缩小开口。")
    return box,k


def _cut(study,box,k):
    # Early cap diagonals can collapse only after the final float32 STL
    # round trip. Retry identical planes in the other order, including
    # connectivity, volume and readback checks. Never enlarge the window.
    try:
        return _validated_cut(study,box,k,False)
    except ValidationError as first:
        try:
            return _validated_cut(study,box,k,True)
        except ValidationError:
            raise first from None


def _validated_cut(study,box,k,reverse):
    original = study.mesh["triangles_mm"]
    result,removed,caps = subtract(original,box,k,reverse)
    # One isolated piece, and only four lateral cut faces. Axial caps signal
    # stopping inside material. Do not silently carve an internal pocket.
    q = _quality(removed,[_cross3(*t) for t in removed],bounds(removed))
    axes = {i for i in range(6) if any(all(p[i%3]==box[i] for p in t) for t in caps)}
    if mesh_issue(q) or axes!={i for i in range(6) if i%3!=k}:
        raise ValidationError("开口未形成四周完整的单层窗口，或会切掉多处结构。请检查工作面或调整尺寸。")
    data = _binary(result)
    decoded = _decoded(data)
    normals = [row[:3] for row in struct.iter_unpack("<12fH",data[84:])]
    final = bounds(decoded)
    quality = _quality(decoded,normals,final)
    issue = mesh_issue(quality)
    if issue:
        raise ValidationError("开窗副本回读未通过。"+issue+" 请轻微调整开口余量。")
    delta = volume(original)-volume(decoded)
    if delta<=0 or not math.isclose(delta,volume(removed),rel_tol=.0002,abs_tol=.001):
        raise ValidationError("切除体积与 STL 回读不一致，未生成副本。")
    mesh = dict(triangles_mm=decoded, source_name="shell.stl",units="mm",declared_units="mm",scale_to_mm=1.,
                source_sha256=hashlib.sha256(data).hexdigest(),format="binary-stl",quality=quality,part_id=1,
                part_count=1,bounds_mm=final,counts={"triangles":len(decoded),"vertices":quality["vertex_count"]},
                warnings=["开窗几何副本，未核定壁厚、强度和实际装配。"])
    return data,mesh,delta,bounds(removed)


def open_window(study, assessment):
    study.verify()
    if assessment!=assess(study,assessment["ref"],**assessment["settings"]):
        raise ValidationError("切换了模型或操作条件，请先重新检查通道。")
    if not any(r["shell"] in ("blocked","tight") for r in assessment["rows"]):
        raise ValidationError("没有需要切除的壳体遮挡，请核对邻件或保留原壳。")
    box,k = _blade(study,assessment)
    data,mesh,volume_removed,removed_bounds = _cut(study,box,k)
    items = [{k:r[k] for k in ("board","ref","box","outline_mm") if k in r}
             for r in study.report["rows"]]
    report = dict(study.report)
    report.update(fit(mesh,items,report["required_mm"]))
    window = Window(study,mesh,report,data,box,volume_removed,removed_bounds)
    after = assess(window,assessment["ref"],**assessment["settings"])
    if any(r["shell"]!="clear" for r in after["rows"]):
        raise ValidationError("开窗后通道仍受阻或贴面，请增加预留或调整操作方向。")
    options=assessment["settings"]
    if options["kind"]!="face" and any(r["reference_window_mm"] for r in after["rows"]):
        native=assess(window,assessment["ref"],direction=options["direction"],
                      move_b=options["move_b"],reserve=options["reserve"])
        if any(r["shell"]!="clear" for r in native["rows"]):
            raise ValidationError("量规可以通过，但原端子工作面被挡。请调整开口或位置。")
    return Proposal(window,after)
