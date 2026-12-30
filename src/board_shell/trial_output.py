"""Inspect final binary STL bytes and measure the geometry that a slicer receives."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from itertools import combinations
import math
import struct

from .core import ValidationError
from .stl import MAX_TRIANGLES, _cross3, _quality, slice_stl
from .tray import _binary, _decoded

READBACK_MM = .001


@dataclass(frozen=True)
class Trial:
    data: bytes
    report: dict
    triangles: list


def volume(triangles):
    x,y,z = triangles[0][0]
    def terms():
        for a,b,c in triangles:
            u,v,w = _cross3(a,b,c)
            yield sum(((a[0]-x)*u, (a[1]-y)*v, (a[2]-z)*w))
    return math.fsum(terms())/6


def bounds(triangles):
    return {"min": [min(p[k] for t in triangles for p in t) for k in range(3)],
            "max": [max(p[k] for t in triangles for p in t) for k in range(3)]}


def encode(triangles, report):
    if not triangles or len(triangles) > MAX_TRIANGLES:
        raise ValidationError("没有可打印的几何，或输出超过 20 万个三角面。请调整范围。")
    box = bounds(triangles)
    origin = box["min"]
    data = _binary(triangles, origin)
    tris = _decoded(data)
    normals = [fields[:3] for fields in struct.iter_unpack("<12fH", data[84:])]
    final = bounds(tris)
    quality = _quality(tris, normals, final)
    size = final["max"]
    if quality["status"] != "topology-clean":
        raise ValidationError("写回 STL 后有破边、退化或绕序问题。请将切面稍移或调整尺寸。")
    if quality["connected_surface_shells"] != 1:
        raise ValidationError("结果分成多个独立块，请扩大选区保留连接材料，或分别选取单件。")
    if any(abs(lo) > 1e-7 or abs(hi-(b-a)) > READBACK_MM
           for lo, hi, a, b in zip(final["min"], size, origin, box["max"])):
        raise ValidationError("STL 范围回读偏差超过 0.001 mm，请缩小模型尺寸或核对单位。")
    vol = volume(tris)
    if vol < 1e-6 or not math.isclose(vol, volume(triangles), rel_tol=2e-4, abs_tol=1e-5):
        raise ValidationError("体积非正或精度不足，无法确认试件方向和体积。")
    sha = hashlib.sha256(data).hexdigest()
    report.update(schema="board-shell/trial-1", sha256=sha, units="mm", size_mm=size,
                  origin_mm=origin, volume_mm3=vol, topology=quality, triangles=len(tris),
                  readback_limit_mm=READBACK_MM, holes=[], pairs=[], unverified=[],
                  physical_test="pending", scope="selected-features-only")
    mesh = dict(units="mm", source_name="trial.stl", source_sha256=sha,
                format="binary-stl", declared_units="mm", scale_to_mm=1.,
                triangles_mm=tris, quality=quality, bounds_mm=final,
                counts={"triangles": len(tris), "vertices": quality["vertex_count"]})
    return Trial(data, report, tris), mesh


def measure(report, mesh, axis, level, holes, adjustment=0., diagonals=(), exact=False):
    k = "xyz".index(axis)
    u, v = (k+1) % 3, (k+2) % 3
    origin = report["origin_mm"]
    section = slice_stl(mesh, axis, level-origin[k])
    rows = report["holes"]
    found = list(section["holes"])
    if exact and (len(found) != len(holes) or len(section["areas"]) != 1 or section["unsupported_features"]):
        raise ValidationError("骨架回读的轮廓或开孔数量与设计不一致。")
    for h in holes:
        options = [(math.dist(h.xy, (p["x"]+origin[u], p["y"]+origin[v])), i)
                   for i, p in enumerate(found)]
        if not options or min(options)[0] > READBACK_MM:
            raise ValidationError(f"{h.label} 在成品截面中缺失或偏移超过 0.001 mm，请扩大选区。")
        deviation, i = min(options)
        p = found.pop(i)
        nominal = h.diameter+adjustment
        if abs(p["diameter"]-nominal) > READBACK_MM or p["quality"] != "fine":
            raise ValidationError(f"{h.label} 回读孔径或网格精度不符合设计，请核对孔环和选区。")
        rows.append(dict(label=h.label, origin=h.origin, source_id=h.source_id, uv_mm=list(h.xy),
                         diameter_mm=h.diameter, input_margin_mm=h.error, target_mm=nominal,
                         measured_diameter_mm=p["diameter"], measured_uv_mm=[p["x"]+origin[u], p["y"]+origin[v]],
                         print_uv_mm=[p["x"], p["y"]], center_error_mm=deviation,
                         mesh_margin_mm=p["approximation_mm"]))
    for left, right in combinations(rows, 2):
        a, b = left["label"], right["label"]
        requested = math.dist(left["uv_mm"], right["uv_mm"])
        measured = math.dist(left["measured_uv_mm"], right["measured_uv_mm"])
        if abs(requested-measured) > READBACK_MM:
            raise ValidationError(f"{a} 至 {b} 的孔距回读偏差超过 0.001 mm。")
        report["pairs"].append(dict(a=a, b=b, target_mm=requested, measured_mm=measured,
                                    delta_mm=measured-requested, diagonal={a, b} in diagonals))
    report["measured_plane"] = {"axis": axis, "level_mm": level-origin[k]}
