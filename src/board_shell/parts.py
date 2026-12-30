"""Read-only component picker for STL assemblies. No welding or auto-repair."""
from __future__ import annotations

from array import array
import hashlib
from pathlib import Path
import struct

from .core import ValidationError
from .stl import (MAX_BYTES, MAX_TRIANGLES, UNIT_SCALES, _finite, _parse_ascii, _quality, _closed_quality,
                  mesh_issue)
from .tray import _binary, _decoded
from .trial_output import bounds, volume, READBACK_MM


# Only the inexpensive binary edge index has a larger allowance than a single part.
INDEX_LIMIT = 600_000


class PartIndex:
    """Keep binary records compact. Components are connected by exact shared edges."""

    def __init__(self, path, units, *, _require_single=False):
        self.path = Path(path)
        if not isinstance(units, str) or units not in UNIT_SCALES:
            raise ValidationError("请先确认 STL 单位（mm / cm / m / inch）。")
        self.units, self.scale = units, UNIT_SCALES[units]
        if self.path.suffix.lower() != ".stl" or not self.path.is_file():
            raise ValidationError("请选择存在的 .stl 文件。")
        if self.path.stat().st_size > MAX_BYTES:
            raise ValidationError("STL 超过 128 MB，请单独导出目标零件。")
        raw = self.path.read_bytes()
        self.sha = hashlib.sha256(raw).hexdigest()
        count = struct.unpack_from("<I", raw, 80)[0] if len(raw) >= 84 else -1
        self.raw = None
        if count >= 0 and len(raw) == 84+50*count:
            if count > INDEX_LIMIT:
                raise ValidationError("分件索引最多读取 60 万面二进制 STL，请先拆分。")
            self.raw = raw
        else:
            self.facets, self.normals, _ = _parse_ascii(raw)
            count = len(self.facets)
        if not count:
            raise ValidationError("STL 没有三角面。")
        self.count = count
        # A generated gauge must already be one shell. The full quality test
        # in choose() verifies connectivity, winding and manifold topology.
        # Only the assembly picker needs a second pass to label components.
        self._index(_require_single)

    def _index(self, single):
        self.groups = [range(self.count)] if single else self._connected()
        self.rows = [self._row(group, check=single) for group in self.groups]
        # Stable IDs: larger parts first, then position, then original record order.
        order = sorted(range(len(self.rows)), key=lambda i: (-self.rows[i]["triangles"],
                                                             self.rows[i]["bounds_mm"]["min"]))
        self.groups = [self.groups[i] for i in order]
        self.rows = [dict(self.rows[i], id=j) for j, i in enumerate(order, 1)]

    def _records(self, i, *, check=False):
        if self.raw is None:
            return self.facets[i], self.normals[i]
        f = struct.unpack_from("<12fH", self.raw, 84+i*50)
        if check:
            _finite(f[:12])
        return (f[3:6], f[6:9], f[9:12]), f[:3]

    def _connected(self):
        parent = array("I", range(self.count))

        def find(i):
            while i != parent[i]:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        points, edges = {}, {}
        for i in range(self.count):
            tri, _ = self._records(i, check=True)
            ids = [points.setdefault(tuple(p), len(points)) for p in tri]
            for a, b in zip(ids, ids[1:]+ids[:1]):
                key = (a << 24)+b if a < b else (b << 24)+a
                previous = edges.setdefault(key, i)
                if previous != i:
                    parent[find(i)] = find(previous)
        groups = {}
        for i in range(self.count):
            root = find(i)
            if root not in groups:
                if len(groups) >= 4096:
                    raise ValidationError("有超过 4096 个不相连的曲面壳，请先检查破面或拆分文件。")
                groups[root] = array("I")
            groups[root].append(i)
        return list(groups.values())

    def _row(self, group, *, check):
        lo, hi = [float("inf")]*3, [-float("inf")]*3
        for i in group:
            for p in self._records(i, check=check)[0]:
                for k, val in enumerate(p):
                    if val < lo[k]:
                        lo[k] = val
                    if val > hi[k]:
                        hi[k] = val
        if any(abs(v*self.scale) > 1e7 for v in lo+hi):
            raise ValidationError("STL 换算后坐标超过 10000000 mm，请核对导出单位。")
        return dict(triangles=len(group), within_limit=len(group) <= MAX_TRIANGLES,
                    bounds_mm={"min": [v*self.scale for v in lo], "max": [v*self.scale for v in hi]})

    def summary(self):
        return dict(source=self.path.name, source_sha256=self.sha, declared_units=self.units,
                    triangles=self.count, parts=self.rows, scope="edge-connected-surfaces",
                    note="按共边列出曲面壳。数量不等同于零件数，单选后再验拓扑。请核对内腔和嵌套关系。")

    def choose(self, part=None, *, _probe=False):
        if _probe and self.count > MAX_TRIANGLES:
            self._index(False)
            return self.choose(part)
        if part is None and len(self.groups) == 1:
            part = 1
        if type(part) is not int or not 1 <= part <= len(self.groups):
            raise ValidationError(f"包含 {len(self.groups)} 个曲面壳，请明确选择 1 至 {len(self.groups)} 中的一件。")
        group = self.groups[part-1]
        if len(group) > MAX_TRIANGLES:
            raise ValidationError(f"该单壳有 {len(group)} 面，超过 {MAX_TRIANGLES} 面，请从原设计适当简化后重试。")
        tris, normals = [], []
        if self.raw is not None and self.scale == 1.:
            # Vertices are already tuples of finite floats in mm.
            for i in group:
                t, normal = self._records(i)
                tris.append(list(t))
                normals.append(normal)
        else:
            for i in group:
                t, normal = self._records(i)
                tris.append([tuple(x*self.scale for x in p) for p in t])
                normals.append(normal)
        box = self.rows[part-1]["bounds_mm"]
        if _probe:
            q = _closed_quality(tris, normals, box)
            if q is None or q["connected_surface_shells"] != 1:
                # Reuse the same input bytes even if the file changed on disk.
                del tris, normals
                self._index(False)
                return self.choose()
        else:
            q = _quality(tris, normals, box)
        issue = mesh_issue(q)
        if issue:
            raise ValidationError(f"第 {part} 件 · "+issue)
        if volume(tris) <= 1e-7:
            raise ValidationError(f"第 {part} 件为反向内表面或非正体积，不能当作独立实心壳。请回原设计核实。")
        warnings = ["仅检查选中曲面壳，不检查自交、其它零件或装配路径。"]
        if len(self.groups) > 1:
            warnings.append("已按共边分件，原文件可能含嵌套空腔或相交件，请核实所选壳的实体含义。")
        return dict(triangles_mm=tris, units="mm", declared_units=self.units, scale_to_mm=self.scale,
                    source_name=self.path.name, source_sha256=self.sha, part_id=part,
                    part_count=len(self.groups), quality=q, bounds_mm=box, warnings=warnings,
                    format="binary-stl" if self.raw else "ascii-stl",
                    counts={"triangles": len(tris), "vertices": q["vertex_count"]})


def inventory(path, units):
    return PartIndex(path, units).summary()


def read_single(path):
    """Reopen internal mm output. Reject disconnected geometry, never select a subset."""
    return PartIndex(path, "mm", _require_single=True).choose()


def select_part(path, units, part=None, expected_sha=None):
    # With no part selected, a clean single shell needs no assembly labels.
    index = PartIndex(path, units, _require_single=part is None)
    if expected_sha and index.sha != expected_sha:
        raise ValidationError("原 STL 已变化，请刷新分件清单。")
    return index.choose(part, _probe=part is None)


def export_part(mesh, destination):
    """Export in original assembly coordinates, explicitly converted to mm, no recentering."""
    target = Path(destination)
    if target.suffix.lower() != ".stl":
        raise ValidationError("分件输出请选择新的 .stl 文件。")
    data = _binary(mesh["triangles_mm"])
    decoded = _decoded(data)
    if any(abs(x-y) > READBACK_MM for a, b in zip(decoded, mesh["triangles_mm"])
           for p, q in zip(a, b) for x, y in zip(p, q)):
        raise ValidationError("分件坐标写回偏差超过 0.001 mm，未输出。")
    normals = [v[:3] for v in struct.iter_unpack("<12fH", data[84:])]
    issue = mesh_issue(_quality(decoded, normals, bounds(decoded)))
    if issue:
        raise ValidationError("分件冻结为毫米 STL 后无法复核。"+issue)
    with target.open("xb") as stream:
        stream.write(data)
    return dict(file=target.name, units="mm", origin="assembly", sha256=hashlib.sha256(data).hexdigest(),
                source_sha256=mesh["source_sha256"], part=mesh["part_id"], triangles=len(decoded))
