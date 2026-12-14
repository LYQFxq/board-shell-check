"""Box clipping of source STL triangles. No parametric reconstruction."""
from __future__ import annotations

import math
from .core import ValidationError, _number
from .stl import MAX_TRIANGLES
from .trial_planar import edges, triangulate
from .trial_output import encode, measure, volume


def _seal(border, axis, side):
    # Directed *cap* edges, on a plane whose outside normal is -side.
    links = dict(border)
    if len(links) != len(border) or set(links) != set(links.values()):
        raise ValidationError("切口出现分叉或悬边，请将边界移离相切点。")
    u, v = (axis+1) % 3, (axis+2) % 3
    if side > 0:
        u, v = v, u
    rings, points = [], {}
    while links:
        start = current = next(iter(links))
        loop = []
        while True:
            p = (current[u], current[v])
            loop.append(p)
            points[p] = current
            current = links.pop(current)
            if current == start:
                break
        rings.append(loop)
    return [tuple(points[p] for p in tri) for tri in triangulate(rings)]


_CUT_EPS_MM = .00002


def _short_edges(out, boundary, new_points, stats):
    """Collapse only connected, newly created cut subdivisions within 20 nm.

    A cut nearly through a tessellation diagonal can make a sliver shorter
    than the float32 ULP. Never weld unrelated or pre-existing source vertices.
    """
    tiny = [(a, b) for a, b in boundary if math.dist(a, b) < _CUT_EPS_MM
            and (a in new_points or b in new_points)]
    if not tiny:
        return out, boundary
    near = {}
    for a, b in tiny:
        near.setdefault(a, set()).add(b)
        near.setdefault(b, set()).add(a)
    ranges = [(min(p[k] for t in out for p in t), max(p[k] for t in out for p in t)) for k in range(3)]
    remap = {}
    while near:
        group, stack = set(), [next(iter(near))]
        while stack:
            p = stack.pop()
            if p not in group:
                group.add(p)
                stack.extend(near.pop(p))
        known = group-new_points
        if len(known) > 1:
            raise ValidationError("选区触及源模型极小特征，请调整切面。")
        best = min(known or group, key=lambda p: (-sum(v in r for v, r in zip(p, ranges)), p))
        if any(math.dist(p, best) > _CUT_EPS_MM for p in group):
            raise ValidationError("切面附近出现连续微小边，无法可靠归并，请调整切面。")
        remap.update({p:best for p in group if p != best})
    def sub(points):
        return tuple(remap.get(p, p) for p in points)
    stats["cut_vertices_merged"] += len(remap)
    return ([t for t in map(sub, out) if len(set(t)) == 3],
            [(a, b) for a, b in map(sub, boundary) if a != b])


def _clip(tris, k, cut, side, stats):
    """Intersect with side*(coordinate-cut)>=0 and immediately close the cut."""
    out, table, boundary = [], {}, set()
    # Previously cut facets carry subdivisions slightly off an exact box corner.
    # Align these vertices globally before classifying incident triangles.
    snaps = {p: p[:k]+(cut,)+p[k+1:] for t in tris for p in t
             if 0 < abs(p[k]-cut) < _CUT_EPS_MM}
    if snaps:
        occupied = {p for t in tris for p in t if p[k] == cut}
        if occupied.intersection(snaps.values()) or len(set(snaps.values())) != len(snaps):
            raise ValidationError("切面太靠近重叠的细小特征，请稍移切面。")
        stats["cut_vertices_snapped"] += len(snaps)
        tris = [tuple(snaps.get(p, p) for p in t) for t in tris]

    def hit(a, b):
        if a[k] == cut:
            return a
        if b[k] == cut:
            return b
        key = (a, b) if a < b else (b, a)
        if key not in table:
            left, right = key
            t = (cut-left[k])/(right[k]-left[k])
            table[key] = tuple(cut if j == k else x+(y-x)*t
                               for j, (x, y) in enumerate(zip(left, right)))
        return table[key]

    for tri in tris:
        dist = [side*(p[k]-cut) for p in tri]
        if max(dist) <= 0:   # Coplanar patches are replaced by an oriented cap.
            continue
        if min(dist) > 0:
            out.append(tri)
            continue
        poly = []
        for i, a in enumerate(tri):
            if dist[i-1]*dist[i] < 0:
                poly.append(hit(tri[i-1], a))
            if dist[i] >= 0:
                poly.append(a)
        for a, b in edges(poly):
            if a[k] == cut == b[k]:
                if (a, b) in boundary:
                    boundary.remove((a, b))
                elif (b, a) in boundary:
                    raise ValidationError("切口轮廓重叠，请将边界轻移后重试。")
                else:
                    boundary.add((b, a))
        out.extend((poly[0], poly[j], poly[j+1]) for j in range(1, len(poly)-1))
    if not out:
        raise ValidationError("选区没有保留实体材料，请调整打印范围。")
    if boundary:
        out, boundary = _short_edges(out, boundary, set(table.values()), stats)
        out.extend(_seal(sorted(boundary), k, side))
    if len(out) > MAX_TRIANGLES:
        raise ValidationError("切割后网格过密，请降低细分或缩小源模型。")
    return out


def _limits(part, box):
    if not isinstance(box, (list, tuple)) or len(box) != 6:
        raise ValidationError("请填 X、Y、Z 三个坐标的起止值。")
    lo = tuple(_number(x, "范围下限") for x in box[:3])
    hi = tuple(_number(x, "范围上限") for x in box[3:])
    for k in range(3):
        if (min(hi[k], part.bounds[k+3])-max(lo[k], part.bounds[k])) < .0001:
            raise ValidationError(f"{'XYZ'[k]} 范围无效，最小值需小于最大值，并与模型重叠。")
    return lo, hi


def _included(part, lo, hi, allow_split):
    kept, notes = [], []
    u, v, k = part.axes
    if not lo[k] < part.level < hi[k]:
        return [], ["参考截面在选区外，本次仅校验网格，未对孔。"]
    for h in part.holes:
        guard = h.diameter/2+h.error
        inside = min(h.u-lo[u], hi[u]-h.u, h.v-lo[v], hi[v]-h.v)
        separation = math.hypot(max(0., lo[u]-h.u, h.u-hi[u]), max(0., lo[v]-h.v, h.v-hi[v]))
        if inside > guard:
            kept.append(h)
        elif separation <= guard:
            if not allow_split:
                raise ValidationError(f"边界切到 {h.label}，请扩大或缩小选区，或明确允许剖开孔。")
            notes.append(f"{h.label} 接触切边，未计入完整孔核验。")
    return kept, notes


def crop(part, box, *, allow_split=False):
    """Crop XYZ limits in source coordinates. Output is translated to positive XYZ."""
    lo, hi = _limits(part, box)
    kept, notes = _included(part, lo, hi, allow_split)
    tris = [tuple(tuple(p) for p in t) for t in part.mesh["triangles_mm"]]
    initial = volume(tris)
    if initial <= 0:
        raise ValidationError("原网格体积非正，请检查面朝向后重新导出。")
    stats = {"cut_vertices_merged": 0, "cut_vertices_snapped": 0, "cut_merge_limit_mm": _CUT_EPS_MM}
    for k in (1, 0, 2):
        if lo[k] > part.bounds[k]:
            tris = _clip(tris, k, lo[k], 1, stats)
        if hi[k] < part.bounds[k+3]:
            tris = _clip(tris, k, hi[k], -1, stats)
    report = dict(mode="crop", shape="box", settings=dict(box=list(lo+hi), allow_split=allow_split),
                  source_volume_mm3=initial, **stats)
    trial, mesh = encode(tris, report)
    if report["volume_mm3"] > initial*1.0002:
        raise ValidationError("裁切后体积异常增大，已阻止导出。")
    report["unverified"] = notes
    if kept:
        measure(report, mesh, part.axis, part.level, kept)
    elif not notes:
        notes.append("选区内没有可核对的完整圆孔，仅校验网格。")
    return trial
