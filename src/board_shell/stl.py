"""Read-only STL diagnostics and an explicit axis-aligned mesh section.

No CAD kernel, feature history, solid repair or general 3-D collision is used.
Circle candidates approximate THIS section mesh, never the original CAD model.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import hashlib
import math
from pathlib import Path
import struct

from .core import ValidationError, _number, _signed_area as _area

MAX_BYTES = 128 * 1024 * 1024
MAX_TRIANGLES = 200_000
MAX_SECTION_EDGES = 10_000
UNIT_SCALES = {"mm": 1., "cm": 10., "m": 1000., "inch": 25.4}
BASES = {"x": {"normal": "X", "u": "Y", "v": "Z"},
         "y": {"normal": "Y", "u": "Z", "v": "X"},
         "z": {"normal": "Z", "u": "X", "v": "Y"}}


def _cross3(a, b, c):
    ux,uy,uz = b[0]-a[0], b[1]-a[1], b[2]-a[2]
    vx,vy,vz = c[0]-a[0], c[1]-a[1], c[2]-a[2]
    return [uy*vz - uz*vy, uz*vx - ux*vz, ux*vy - uy*vx]


def _finite(values):
    if not all(map(math.isfinite, values)):
        raise ValidationError("STL 含 NaN 或 Infinity。请重新导出有限坐标网格。")


def _parse_ascii(raw):
    try:
        lines = [s.strip() for s in raw.decode("utf-8-sig").splitlines() if s.strip()]
    except UnicodeDecodeError:
        raise ValidationError("STL 不符合 binary 长度结构，也不是有效 UTF-8 ASCII STL。") from None
    if not lines or not (lines[0] == "solid" or lines[0].startswith("solid ")):
        raise ValidationError("ASCII STL 缺少 solid 开始记录。")
    triangles, normals, index = [], [], 1
    def vector(line, keyword, length):
        parts = line.split()
        words = keyword.split()
        if parts[:len(words)] != words or len(parts) != len(words) + length:
            raise ValidationError("ASCII STL 面结构无效：需要三个顶点及完整 facet/loop 记录。")
        try:
            result = [float(x) for x in parts[len(words):]]
        except ValueError:
            raise ValidationError("ASCII STL 含无效浮点数。") from None
        _finite(result)
        return result
    while index < len(lines) and not (lines[index] == "endsolid" or lines[index].startswith("endsolid ")):
        if index + 6 >= len(lines):
            raise ValidationError("ASCII STL 三角面记录截断。")
        normal = vector(lines[index], "facet normal", 3)
        if lines[index+1] != "outer loop" or lines[index+5] != "endloop" or lines[index+6] != "endfacet":
            raise ValidationError("ASCII STL 三角面记录未完整闭合。")
        triangles.append([vector(lines[index+j], "vertex", 3) for j in (2, 3, 4)])
        normals.append(normal)
        index += 7
        if len(triangles) > MAX_TRIANGLES:
            raise ValidationError(f"STL 超过本版 {MAX_TRIANGLES} 三角面限制。请单独导出必要零件。")
    if index != len(lines)-1:
        raise ValidationError("ASCII STL 缺少唯一结束记录或含额外未知内容。")
    return triangles, normals, 0


def _quality(triangles, normals, bounds):
    # Preserve the complete diagnostic for any surface that does not prove
    # itself a closed, consistently oriented two-manifold.
    if triangles and isinstance(normals, (tuple, list)) and len(normals) == len(triangles):
        fast = _closed_quality(triangles, normals, bounds)
        if fast is not None:
            return fast
    return _full_quality(triangles, normals, bounds)


def _closed_quality(triangles, normals, bounds):
    """One oriented link per vertex, no edge/face/adjacency copies.

    A triangle (a,b,c) contributes b -> c to a's link. Each link must
    form ONE simple cycle of length >= 3. This proves every directed edge
    has exactly one reverse edge, excludes duplicate and opposite pairs
    and rejects closed components joined only at a vertex.
    """
    verts, links = {}, []
    def index(point):
        key = tuple(point)
        v = verts.get(key)
        if v is None:
            v = len(links)
            verts[key] = v
            links.append({})
        return v

    span = max(b-a for a,b in zip(bounds["min"], bounds["max"]))
    area_eps = max(1e-20, span*span*1e-14)
    mismatch = 0
    for tri,supplied in zip(triangles,normals):
        a,b,c = index(tri[0]),index(tri[1]),index(tri[2])
        if a==b or b==c or a==c or b in links[a] or c in links[b] or a in links[c]:
            return None
        links[a][b],links[b][c],links[c][a] = c,a,b
        nx, ny, nz = _cross3(*tri)
        norm = math.sqrt(sum((nx*nx, ny*ny, nz*nz)))
        if norm <= area_eps:
            return None
        if any(supplied):
            u, v, w = supplied
            declared = math.sqrt(sum((u*u, v*v, w*w)))
            if declared and sum((nx*u, ny*v, nz*w))/(declared*norm) < .999:
                mismatch += 1

    for fan in links:
        if len(fan) < 3:
            return None
        start = next(iter(fan))
        current = start
        for j in range(len(fan)):
            current = fan.get(current)
            if current is None or (current == start and j+1 < len(fan)):
                return None
        if current != start:
            return None

    # Vertex and face connectivity coincide only after the ring checks.
    seen = bytearray(len(links))
    count = 0
    for v in range(len(links)):
        if seen[v]:
            continue
        count += 1
        stack = [v]
        seen[v] = 1
        while stack:
            for target in links[stack.pop()]:
                if not seen[target]:
                    seen[target] = 1
                    stack.append(target)
    return {"status":"topology-clean", "boundary_edges":0, "nonmanifold_edges":0,
            "nonmanifold_vertices":0, "inconsistent_winding_edges":0,
            "degenerate_triangles":0, "duplicate_triangles":0,
            "stored_normal_mismatches":mismatch, "connected_surface_shells":count,
            "vertex_count":len(links), "edge_count":3*len(triangles)//2,
            "welding":"none", "self_intersection_check":"not-performed",
            "solid_validity":"not-claimed", "area_epsilon_mm2":area_eps}


def _full_quality(triangles, normals, bounds):
    edges, faces, vertex_faces = defaultdict(list), Counter(), defaultdict(list)
    degenerate = mismatch = 0
    parents = list(range(len(triangles)))
    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parents[b] = a
    span = max(b-a for a, b in zip(bounds["min"], bounds["max"]))
    area_eps = max(1e-20, span*span*1e-14)
    for i, (tri, supplied) in enumerate(zip(triangles, normals)):
        pts = [tuple(v) for v in tri]
        faces[tuple(sorted(pts))] += 1
        normal = _cross3(*tri)
        norm = math.sqrt(sum(x*x for x in normal))
        if norm <= area_eps:
            degenerate += 1
        declared = math.sqrt(sum(x*x for x in supplied))
        if declared and norm and sum(x*y for x, y in zip(normal, supplied))/(declared*norm) < .999:
            mismatch += 1
        for p in set(pts):
            vertex_faces[p].append(i)
        for a, b in zip(pts, pts[1:]+pts[:1]):
            key = tuple(sorted((a, b)))
            edges[key].append((i, 1 if (a, b) == key else -1))
    boundary = sum(len(v) == 1 for v in edges.values())
    nonmanifold = sum(len(v) > 2 for v in edges.values())
    winding = sum(len(v) == 2 and v[0][1] == v[1][1] for v in edges.values())
    local_links = defaultdict(list)
    for (a, b), uses in edges.items():
        for face, _ in uses[1:]:
            union(uses[0][0], face)
        if len(uses) == 2:
            pair = (uses[0][0], uses[1][0])
            local_links[a].append(pair)
            local_links[b].append(pair)
    bad_vertices = 0
    for vertex, incident in vertex_faces.items():
        adjacency = defaultdict(set)
        for a, b in local_links[vertex]:
            adjacency[a].add(b); adjacency[b].add(a)
        visited, stack = set(), [incident[0]]
        while stack:
            i = stack.pop()
            if i not in visited:
                visited.add(i); stack.extend(adjacency[i]-visited)
        if len(visited) != len(incident):
            bad_vertices += 1
    duplicates = sum(n-1 for n in faces.values())
    critical = boundary + nonmanifold + winding + degenerate + duplicates + bad_vertices
    return {"status": "invalid-topology" if critical else "topology-clean",
            "boundary_edges": boundary, "nonmanifold_edges": nonmanifold,
            "nonmanifold_vertices": bad_vertices, "inconsistent_winding_edges": winding,
            "degenerate_triangles": degenerate, "duplicate_triangles": duplicates,
            "stored_normal_mismatches": mismatch,
            "connected_surface_shells": len({find(i) for i in range(len(triangles))}),
            "vertex_count": len(vertex_faces), "edge_count": len(edges),
            "welding": "none", "self_intersection_check": "not-performed",
            "solid_validity": "not-claimed", "area_epsilon_mm2": area_eps}


def mesh_issue(q):
    """A disconnected assembly and an unprintable mesh need different remedies."""
    keys = (("boundary_edges", "开边"), ("nonmanifold_edges", "非流形边"),
            ("nonmanifold_vertices", "非流形点"), ("inconsistent_winding_edges", "绕序错误"),
            ("degenerate_triangles", "退化面"), ("duplicate_triangles", "重复面"))
    bad = "、".join(f"{label} {q[key]}" for key, label in keys if q.get(key))
    count = q.get("connected_surface_shells")
    if bad or q.get("status") != "topology-clean":
        return f"STL 网格异常（{bad or '拓扑不明'}）。请修复后重新导出闭合单壳，或在「曲面试装」逐件排查。"
    if count != 1:
        return f"STL 含 {count} 个独立曲面壳。请用「曲面试装」分件复核，或单独导出目标零件。"
    return ""


def read_stl(path, units):
    """Return full immutable-source geometry in mm; units MUST be explicit.

    Bad topology is returned for diagnosis, then refused by slice_stl. This
    performs no healing and does not certify a valid manufacturing solid.
    """
    if not isinstance(units,str) or units not in UNIT_SCALES:
        raise ValidationError("STL 本身不声明单位，请明确选择 mm、cm、m 或 inch；不能自动猜测。")
    source = Path(path)
    if source.suffix.lower() != ".stl" or not source.is_file():
        raise ValidationError("请选择存在的普通 .stl 文件。")
    if source.stat().st_size > MAX_BYTES:
        raise ValidationError("STL 超过本版 128 MB 限制。请单独导出必要零件。")
    raw = source.read_bytes()
    if len(raw) > MAX_BYTES:
        raise ValidationError("STL 超过本版 128 MB 限制。")
    is_binary = False
    if len(raw) >= 84:
        count = struct.unpack_from("<I", raw, 80)[0]
        is_binary = len(raw) == 84 + 50*count
    if is_binary:
        if count > MAX_TRIANGLES:
            raise ValidationError(f"STL 超过本版 {MAX_TRIANGLES} 三角面限制。请单独导出必要零件。")
        triangles, normals, attributes = [], [], 0
        for values in struct.iter_unpack("<12fH", raw[84:]):
            _finite(values[:12])
            normals.append(list(values[:3]))
            triangles.append([list(values[j:j+3]) for j in (3, 6, 9)])
            attributes += bool(values[12])
        format_name = "binary-stl"
    else:
        triangles, normals, attributes = _parse_ascii(raw)
        format_name = "ascii-stl"
    if not triangles:
        raise ValidationError("STL 没有三角面。请导出实际零件网格。")
    scale = UNIT_SCALES[units]
    if scale != 1.:
        triangles = [[[v*scale for v in p] for p in tri] for tri in triangles]
    if any(abs(v) > 1e7 for tri in triangles for p in tri for v in p):
        raise ValidationError("STL 换算后坐标超过 10000000 mm。请核对导出单位和坐标。")
    bounds = {"min": [min(p[i] for t in triangles for p in t) for i in range(3)],
              "max": [max(p[i] for t in triangles for p in t) for i in range(3)]}
    quality = _quality(triangles, normals, bounds)
    warnings = ["仅读取三角网格；未检查完整三维自交、实体有效性或制造可行性。"]
    if quality["connected_surface_shells"] > 1:
        warnings.append("网格含多个独立曲面壳，可保留读取用于预览；截面校核前请拆分并单独导出需要检查的单壳零件。")
    if attributes:
        warnings.append("存在非零 STL 属性字节；未解释其颜色或部件语义。")
    if quality["stored_normal_mismatches"]:
        warnings.append("部分文件法向与顶点绕序不一致；几何法向由顶点重算，未修改源文件。")
    return {"triangles_mm": triangles, "bounds_mm": bounds, "units": "mm",
            "declared_units": units, "scale_to_mm": scale,
            "source_name": source.name, "source_sha256": hashlib.sha256(raw).hexdigest(),
            "format": format_name, "quality": quality,
            "counts": {"triangles": len(triangles), "vertices": quality["vertex_count"],
                       "nonzero_attribute_records": attributes}, "warnings": warnings}


def _cross2(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def _contains(points, p):
    inside = False
    for a, b in zip(points, points[1:]+points[:1]):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]:
            inside = not inside
    return inside


def _meet(a, b, c, d, eps):
    def on(a, b, p):
        return (abs(_cross2(a, b, p)) <= eps*max(1., math.dist(a, b)) and
                min(a[0], b[0])-eps <= p[0] <= max(a[0], b[0])+eps and
                min(a[1], b[1])-eps <= p[1] <= max(a[1], b[1])+eps)
    x, y, z, w = _cross2(a,b,c), _cross2(a,b,d), _cross2(c,d,a), _cross2(c,d,b)
    return (x*y < 0 and z*w < 0) or on(a,b,c) or on(a,b,d) or on(c,d,a) or on(c,d,b)


def _simplify(points, eps):
    changed = True
    while changed and len(points) > 3:
        changed = False
        for i in range(len(points)):
            a, b, c = points[i-1], points[i], points[(i+1)%len(points)]
            if (abs(_cross2(a,b,c)) <= eps*max(math.dist(a,c),eps) and
                    (b[0]-a[0])*(c[0]-b[0])+(b[1]-a[1])*(c[1]-b[1]) >= -eps*eps):
                points = points[:i]+points[i+1:]
                changed = True
                break
    return points


def _canonical(points, ccw=True):
    if (_area(points) > 0) != ccw:
        points = list(reversed(points))
    index = min(range(len(points)), key=lambda i: (round(points[i][1],6), round(points[i][0],6)))
    return points[index:]+points[:index]


def _fit_circle(points, eps, allowed):
    if len(points) < 8:
        return None
    ox = sum(p[0] for p in points)/len(points)
    oy = sum(p[1] for p in points)/len(points)
    shifted = [(x-ox,y-oy) for x,y in points]
    xx = sum(x*x for x,y in shifted); yy = sum(y*y for x,y in shifted)
    xy = sum(x*y for x,y in shifted)
    xq = sum(x*(x*x+y*y)/2 for x,y in shifted)
    yq = sum(y*(x*x+y*y)/2 for x,y in shifted)
    det = xx*yy-xy*xy
    if det <= eps**4:
        return None
    cx, cy = ox+(xq*yy-yq*xy)/det, oy+(yq*xx-xq*xy)/det
    radii = [math.hypot(x-cx,y-cy) for x,y in points]
    radius = sum(radii)/len(radii)
    if radius <= eps:
        return None
    residual = max(abs(r-radius) for r in radii)
    # A near-round candidate is not a cylinder/through-hole certification.
    if residual > max(radius*.02, eps*5):
        return None
    angles = [math.atan2(y-cy,x-cx) for x,y in points]
    ccw = _area(points)>0
    gaps = [((b-a) if ccw else (a-b))%(2*math.pi) for a,b in zip(angles,angles[1:]+angles[:1])]
    if max(gaps) > math.pi/2 + 1e-7 or abs(sum(gaps)-2*math.pi)>1e-5:
        return None
    chord = radius*(1-math.cos(max(gaps)/2))
    margin = residual+chord+eps*2
    return {"x": cx, "y": cy, "diameter": radius*2,
            "approximation_mm": margin, "quality": "fine" if margin <= allowed else "coarse",
            "fit_residual_mm": residual, "max_chord_error_mm": chord,
            "max_angular_gap_deg": math.degrees(max(gaps)), "vertex_count": len(points),
            "numerical_margin_mm": eps*2, "points": points,
            "scope": "section-loop-only", "through_hole_verified": False,
            "source_geometry_error_mm": None}


def _check_edges(loops, eps):
    """Sweep exact section edges; prune only disjoint expanded bounding boxes."""
    entries = []
    for k, loop in enumerate(loops):
        for i, (a,b) in enumerate(zip(loop, loop[1:]+loop[:1])):
            entries.append((min(a[0], b[0]), max(a[0], b[0]), min(a[1], b[1]),
                            max(a[1], b[1]), k, i, a, b))
    entries.sort()
    for idx, (_, right, lo, hi, k, i, a, b) in enumerate(entries):
        stop = right+eps
        for j in range(idx+1, len(entries)):
            left, _, low, high, l, m, c, d = entries[j]
            if left > stop:
                break
            if high < lo-eps or low > hi+eps:
                continue
            if k == l and abs(i-m) in (1, len(loops[k])-1):
                continue
            if _meet(a,b,c,d,eps):
                raise ValidationError("STL 截面轮廓自交、相交或相切，不能可靠区分内外区域。")


def slice_stl(mesh, axis, level_mm, max_chord_error_mm=.02):
    """Cut all triangles, reject ambiguous topology, return explicit 2-D loops.

    x -> U=Y,V=Z; y -> U=Z,V=X; z -> U=X,V=Y (right handed).
    Circular inner loops are candidates, not identified mounting/through holes.
    """
    if not isinstance(axis,str) or axis not in BASES:
        raise ValidationError("STL 截面轴必须明确选择 x、y 或 z。")
    level = _number(level_mm,"STL 截面位置")
    allowed = _number(max_chord_error_mm,"STL 允许近似误差")
    if allowed <= 0:
        raise ValidationError("STL 允许近似误差必须大于零。")
    if not isinstance(mesh,dict) or mesh.get("units") != "mm" or not mesh.get("triangles_mm"):
        raise ValidationError("请先以明确单位读取 STL 网格。")
    quality = mesh.get("quality",{})
    if quality.get("status") != "topology-clean":
        raise ValidationError("STL 存在开边、非流形、绕序错误、重复或退化三角面；请重新导出闭合网格。")
    # Nesting alone does not establish material/void semantics. An outward
    # solid shell inside another solid previously became a false round hole.
    # Keep read_stl diagnostics/preview, but never emit section candidates for
    # multiple (or unverified) surface shells in this restricted version.
    if quality.get("connected_surface_shells") != 1:
        raise ValidationError("STL 含多个独立曲面壳或壳数不明，本版无法可靠区分嵌套实体与孔。请拆分并单独导出需要检查的单壳零件后重试；复杂内腔可改用明确的毫米 DXF。")
    index = "xyz".index(axis)
    ui, vi = (index+1)%3, (index+2)%3
    bounds = mesh["bounds_mm"]
    span = max(b-a for a,b in zip(bounds["min"],bounds["max"]))
    eps = max(1e-7,span*1e-9)
    if not bounds["min"][index]+eps < level < bounds["max"][index]-eps:
        raise ValidationError("STL 截面不在网格内部。请选择避开表面/顶点的截面位置。")
    segments = []
    for triangle in mesh["triangles_mm"]:
        distances = [p[index]-level for p in triangle]
        if min(distances)>eps or max(distances)<-eps:
            continue
        if any(abs(d)<=eps for d in distances):
            raise ValidationError("STL 截面经过网格顶点、边或共面三角形，存在多义。请稍移截面位置后重试。")
        hits = []
        for a,b,da,db in zip(triangle,triangle[1:]+triangle[:1],distances,distances[1:]+distances[:1]):
            if da*db < 0:
                t = da/(da-db)
                hits.append([a[ui]+t*(b[ui]-a[ui]),a[vi]+t*(b[vi]-a[vi])])
        if len(hits)==2 and math.dist(*hits)>eps:
            segments.append(hits)
        elif hits:
            raise ValidationError("STL 三角面截线退化，无法构造可靠轮廓。")
    if not segments:
        raise ValidationError("所选 STL 截面没有闭合轮廓。")
    if len(segments)>MAX_SECTION_EDGES:
        raise ValidationError(f"STL 截面超过 {MAX_SECTION_EDGES} 线段限制，请单独导出必要零件。")
    nodes, buckets = [], defaultdict(list)
    def node(p):
        key = (math.floor(p[0]/eps),math.floor(p[1]/eps))
        candidates = []
        for dx in (-1,0,1):
            for dy in (-1,0,1):
                candidates.extend(i for i in buckets[(key[0]+dx,key[1]+dy)] if math.dist(nodes[i],p)<=eps)
        if len(candidates)>1:
            raise ValidationError("STL 截线端点在数值容差内对应多个节点，无法可靠连接。")
        if candidates:
            return candidates[0]
        i=len(nodes);nodes.append(p);buckets[key].append(i)
        return i
    edges, adjacency = set(),defaultdict(set)
    for a,b in segments:
        i,j=node(a),node(b)
        edge=tuple(sorted((i,j)))
        if i==j or edge in edges:
            raise ValidationError("STL 截线存在重叠或零长度线段，请检查网格。")
        edges.add(edge);adjacency[i].add(j);adjacency[j].add(i)
    if any(len(v)!=2 for v in adjacency.values()):
        raise ValidationError("STL 截线断开或分叉，不能作为闭合安装区域/孔。")
    loops, remaining = [],set(edges)
    while remaining:
        a,b=min(remaining);chain=[a];previous,current=a,b
        seen = {a}
        remaining.remove(tuple(sorted((a,b))))
        while current != chain[0]:
            if current in seen:
                raise ValidationError("STL 截面轮廓重复经过节点。")
            seen.add(current)
            chain.append(current)
            following=next(x for x in adjacency[current] if x!=previous)
            edge=tuple(sorted((current,following)))
            if edge not in remaining:
                raise ValidationError("STL 截面闭环连接多义。")
            remaining.remove(edge);previous,current=current,following
        points=_simplify([nodes[i] for i in chain],eps)
        if len(points)<3 or abs(_area(points))<=eps*eps:
            raise ValidationError("STL 截面轮廓退化。")
        loops.append(points)
    # Intersections/touching boundaries invalidate nesting, even for a mesh
    # whose edge incidence happens to be manifold.
    _check_edges(loops, eps)
    depth=[sum(_contains(other,loop[0]) for j,other in enumerate(loops) if i!=j)
           for i,loop in enumerate(loops)]
    outers=[_canonical(loop) for loop,d in zip(loops,depth) if d%2==0]
    outers.sort(key=lambda p:(round(min(v[1] for v in p),6),round(min(v[0] for v in p),6)))
    areas=[{"id":f"STL:AREA:{i}","layer":f"STL_AREA_{i}","points":p}
           for i,p in enumerate(outers,1)]
    holes,unsupported=[],[]
    inners=[_canonical(loop,False) for loop,d in zip(loops,depth) if d%2]
    inners.sort(key=lambda p:(round(min(v[1] for v in p),6),round(min(v[0] for v in p),6)))
    for i,points in enumerate(inners,1):
        circle=_fit_circle(points,eps,allowed)
        if circle is None:
            unsupported.append({"id":f"STL:INNER:{i}","reason":"非圆或圆近似证据不足的内环，本版未作为安装孔检查。", "points":points})
        else:
            holes.append(circle)
    holes.sort(key=lambda h:(round(h["y"],6),round(h["x"],6)))
    for i,hole in enumerate(holes,1):
        hole.update(id=f"STL:HOLE:S{i}",layer=f"S{i}")
    warnings=list(mesh.get("warnings",[]))+[
        "仅针对所选 STL 网格截面；未验证贯穿孔、原 CAD 尺寸、实物精度或整体三维干涉。",
        "圆孔是截面闭环候选，安装孔身份、配对和装配原点仍须明确确认。"]
    if any(h["quality"]=="coarse" for h in holes):
        warnings.append("存在粗网格圆候选：拟合残差与弦差合成近似裕量超过允许上限，不能按精密孔通过。")
    if unsupported:
        warnings.append("存在未支持的截面内环；不得忽略后给出整体通过。")
    metadata={"source_format":mesh["format"],"declared_units":mesh["declared_units"],
              "scale_to_mm":mesh["scale_to_mm"],"bounds_mm":bounds,"counts":mesh["counts"],
              "quality":quality,"axis":axis,"level_mm":level,"basis":dict(BASES[axis]),
              "max_chord_error_mm":allowed,
              "observed_max_chord_error_mm":max((h["max_chord_error_mm"] for h in holes),default=0.),
              "numerical_tolerance_mm":eps,"section_loop_count":len(loops),
              "section_segment_count":len(segments),"scope":"selected-section-only",
              "source_geometry_error_mm":None,"through_holes_verified":False}
    return {"units":"mm","format":"stl-section/1","source_name":mesh["source_name"],
            "source_sha256":mesh["source_sha256"],"areas":areas,"holes":holes,
            "unsupported_features":unsupported,"mesh_metadata":metadata,"warnings":warnings}
