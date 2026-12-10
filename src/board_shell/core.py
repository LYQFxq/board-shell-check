"""Strict, dependency-free 2D board / mounting-panel checks (millimetres).

Coordinates are never fitted.  The user supplies a rigid transform and every
hole correspondence explicitly.  Unsupported geometry raises ValidationError.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path


class ValidationError(ValueError):
    """An input cannot be checked reliably by this version."""


def _number(value, label):
    try:
        result = float(value)
    except (ValueError, TypeError):
        raise ValidationError(f"{label}必须是有限数字。") from None
    if isinstance(value, bool) or not math.isfinite(result):
        raise ValidationError(f"{label}必须是有限数字。")
    return result


def _xy(value, label="坐标"):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValidationError(f"{label}需要 X、Y 两个毫米坐标。")
    return [_number(value[0], label + "X"), _number(value[1], label + "Y")]


def _same(a, b, eps=1e-7):
    return math.hypot(a[0] - b[0], a[1] - b[1]) <= eps


def _cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_meet(a, b, c, d):
    def on(p, q, r):
        return (abs(_cross(p, q, r)) <= 1e-7 and
                min(p[0], q[0]) - 1e-7 <= r[0] <= max(p[0], q[0]) + 1e-7 and
                min(p[1], q[1]) - 1e-7 <= r[1] <= max(p[1], q[1]) + 1e-7)
    c1, c2, c3, c4 = _cross(a, b, c), _cross(a, b, d), _cross(c, d, a), _cross(c, d, b)
    if c1 * c2 < 0 and c3 * c4 < 0:
        return True
    return on(a, b, c) or on(a, b, d) or on(c, d, a) or on(c, d, b)


def _distance_segment(point, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    square = dx*dx+dy*dy
    if square == 0:
        return math.hypot(point[0]-a[0], point[1]-a[1])
    t = max(0., min(1., ((point[0]-a[0])*dx+(point[1]-a[1])*dy)/square))
    return math.hypot(point[0]-a[0]-t*dx, point[1]-a[1]-t*dy)


def _inside_polygon(point, polygon):
    """Boundary-inclusive ray test; caller supplies a validated simple polygon."""
    inside = False
    x, y = point
    for a, b in zip(polygon, polygon[1:]+polygon[:1]):
        if _distance_segment(point, a, b) <= 1e-10:
            return True
        if (a[1] > y) != (b[1] > y) and x < a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]):
            inside = not inside
    return inside


def _linear_band(value, slope, low, high):
    if abs(slope) < 1e-15:
        return (0., 1.) if low-1e-12 <= value <= high+1e-12 else None
    t0, t1 = sorted(((low-value)/slope, (high-value)/slope))
    t0, t1 = max(0., t0), min(1., t1)
    return (t0, t1) if t0 <= t1+1e-12 else None


def _boundary_buffer_intervals(a, b, polygon, tolerance):
    """Exact segment/capsule intersections for an outward numeric tolerance.

    Merely sampling the edge midpoint could miss an excursion through a
    concavity. The union of these intervals covers every point within the
    declared tolerance of any boundary segment, including its end caps.
    """
    rx, ry = b[0]-a[0], b[1]-a[1]
    square = rx*rx+ry*ry
    intervals = []
    for c, d in zip(polygon, polygon[1:]+polygon[:1]):
        sx, sy = d[0]-c[0], d[1]-c[1]
        ss = sx*sx+sy*sy
        length = math.sqrt(ss)
        projection = _linear_band(((a[0]-c[0])*sx+(a[1]-c[1])*sy)/ss,
                                  (rx*sx+ry*sy)/ss, 0., 1.)
        strip = _linear_band((sx*(a[1]-c[1])-sy*(a[0]-c[0]))/length,
                             (sx*ry-sy*rx)/length, -tolerance, tolerance)
        if projection and strip:
            lower, upper = max(projection[0], strip[0]), min(projection[1], strip[1])
            if lower <= upper+1e-12:
                intervals.append((lower, upper))
        for endpoint in (c, d):
            ox, oy = a[0]-endpoint[0], a[1]-endpoint[1]
            linear = 2*(ox*rx+oy*ry)
            constant = ox*ox+oy*oy-tolerance*tolerance
            discriminant = linear*linear-4*square*constant
            if discriminant >= -1e-12:
                root = math.sqrt(max(0., discriminant))
                lower, upper = max(0., (-linear-root)/(2*square)), min(1., (-linear+root)/(2*square))
                if lower <= upper+1e-12:
                    intervals.append((lower, upper))
    return sorted(intervals)


def _polygon_outline_violations(outline, polygon, tolerance):
    violations = []
    boundary = list(zip(polygon, polygon[1:]+polygon[:1]))
    for point in outline[:-1]:
        distance = min(_distance_segment(point, a, b) for a, b in boundary)
        if not _inside_polygon(point, polygon) and distance > tolerance+1e-9:
            violations.append({"kind": "outside_vertex", "point": list(point), "distance_mm": distance})
    for index, (a, b) in enumerate(zip(outline, outline[1:])):
        rx, ry = b[0]-a[0], b[1]-a[1]
        square = rx*rx+ry*ry
        params = [0., 1.]
        for c, d in boundary:
            sx, sy, qx, qy = d[0]-c[0], d[1]-c[1], c[0]-a[0], c[1]-a[1]
            denominator = rx*sy-ry*sx
            if abs(denominator) > 1e-12:
                t, u = (qx*sy-qy*sx)/denominator, (qx*ry-qy*rx)/denominator
                if -1e-10 <= t <= 1+1e-10 and -1e-10 <= u <= 1+1e-10:
                    params.append(max(0., min(1., t)))
            elif abs(qx*ry-qy*rx) <= 1e-10:
                for p in (c, d):
                    t = ((p[0]-a[0])*rx+(p[1]-a[1])*ry)/square
                    if 0 <= t <= 1:
                        params.append(t)
        params.sort()
        unique = []
        for value in params:
            if not unique or value-unique[-1] > 1e-10:
                unique.append(value)
        buffers = None
        for lower, upper in zip(unique, unique[1:]):
            midpoint = (lower+upper)/2
            point = [a[0]+rx*midpoint, a[1]+ry*midpoint]
            if _inside_polygon(point, polygon):
                continue
            if buffers is None:
                buffers = _boundary_buffer_intervals(a, b, polygon, tolerance+1e-10)
            cursor = lower
            for start, end in buffers:
                if start > cursor+1e-10:
                    break
                if end >= cursor:
                    cursor = end
                if cursor >= upper-1e-10:
                    break
            if cursor < upper-1e-10:
                violations.append({"kind": "outside_edge", "segment_index": index,
                                   "segment": [list(a), list(b)], "outside_t": [lower, upper],
                                   "sample_point": point})
    return violations


def validate_outline(points):
    """Return a closed, simple, non-degenerate straight polygon."""
    if not isinstance(points, (tuple, list)) or len(points) < 4:
        raise ValidationError("PCB 板框至少需要三个顶点并显式闭合。请在 EDA 中完成直线闭合板框。")
    pts = [_xy(p, "板框") for p in points]
    if not _same(pts[0], pts[-1]):
        raise ValidationError("PCB 板框未闭合。请在 EDA 中连接首尾后保存。")
    pts[-1] = list(pts[0])
    if any(_same(a, b) for a, b in zip(pts, pts[1:])):
        raise ValidationError("PCB 板框包含零长度线段。请清理重复顶点后重试。")
    n = len(pts) - 1
    area2 = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:]))
    if abs(area2) <= 1e-8:
        raise ValidationError("PCB 板框面积为零或退化。请使用有效闭合板框。")
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if _segments_meet(pts[i], pts[i + 1], pts[j], pts[j + 1]):
                raise ValidationError("PCB 板框自交或重叠。请在 EDA 中修复后保存。")
    return pts


def _rectangle(points):
    pts = [_xy(p, "安装范围") for p in points]
    if len(pts) == 5 and _same(pts[0], pts[-1]):
        pts.pop()
    if len(pts) != 4:
        raise ValidationError("本版安装范围只支持四个顶点的轴对齐矩形。请另建闭合矩形图层。")
    xs = sorted(set(round(p[0], 7) for p in pts))
    ys = sorted(set(round(p[1], 7) for p in pts))
    if len(xs) != 2 or len(ys) != 2 or len(set(map(tuple, pts))) != 4:
        raise ValidationError("安装范围不是轴对齐矩形。请用毫米单位绘制闭合矩形，不要旋转范围。")
    for a, b in zip(pts, pts[1:] + pts[:1]):
        if abs(a[0] - b[0]) > 1e-7 and abs(a[1] - b[1]) > 1e-7:
            raise ValidationError("安装范围存在斜边或交叉边。请改为轴对齐的闭合矩形。")
    return pts, [xs[0], ys[0], xs[1], ys[1]]


def read_dxf(path, *, require_holes=True):
    """Read ASCII DXF: INSUNITS=4, LWPOLYLINE rectangles, CIRCLE holes.

    Text/annotation entities are ignored with a warning. Geometric entities
    outside the supported subset are rejected rather than silently skipped.
    """
    source = Path(path)
    if source.suffix.lower() != ".dxf" or not source.is_file():
        raise ValidationError("请选择存在的 .dxf 底板文件。")
    raw = source.read_bytes()
    if len(raw) > 32 * 1024 * 1024:
        raise ValidationError("DXF 超过本版 32 MB 限制。请只导出安装范围与安装孔。")
    if raw.startswith(b"AutoCAD Binary DXF"):
        raise ValidationError("本版不支持二进制 DXF。请另存为 ASCII DXF，单位设为毫米。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("gb18030")
        except UnicodeDecodeError:
            raise ValidationError("DXF 文本编码无法读取。请另存为 UTF-8 ASCII DXF。") from None
    lines = text.splitlines()
    if len(lines) % 2:
        raise ValidationError("DXF 组码不完整。请重新导出 ASCII DXF。")
    pairs = []
    try:
        for i in range(0, len(lines), 2):
            pairs.append((int(lines[i].strip()), lines[i + 1].strip()))
    except ValueError:
        raise ValidationError("DXF 组码无效。请重新导出 ASCII DXF。") from None
    units = None
    section = None
    entities, current = [], None
    for i, (code, value) in enumerate(pairs):
        if code == 0 and value == "SECTION":
            section = pairs[i + 1][1] if i + 1 < len(pairs) and pairs[i + 1][0] == 2 else None
        elif code == 0 and value == "ENDSEC":
            if current is not None:
                entities.append(current)
                current = None
            section = None
        elif section == "HEADER" and code == 9 and value == "$INSUNITS":
            if i + 1 < len(pairs) and pairs[i + 1][0] == 70:
                units = pairs[i + 1][1]
        elif section == "ENTITIES":
            if code == 0:
                if current is not None:
                    entities.append(current)
                current = {"type": value, "groups": []}
            elif current is not None:
                current["groups"].append((code, value))
    if current is not None:
        entities.append(current)
    if units != "4":
        raise ValidationError(f"DXF 单位不是明确的毫米（$INSUNITS={units or '未声明'}）。请设为毫米并按 1:1 重新导出。")
    areas, holes, ignored = [], [], set()
    seen = set()
    for index, entity in enumerate(entities, 1):
        kind, groups = entity["type"], entity["groups"]
        if kind in {"TEXT", "MTEXT", "DIMENSION", "LEADER", "MLEADER", "POINT"}:
            ignored.add(kind)
            continue
        if kind not in {"LWPOLYLINE", "CIRCLE"}:
            raise ValidationError(f"DXF 含未支持的 {kind} 图元。请只导出闭合 LWPOLYLINE 矩形安装范围和 CIRCLE 圆孔；文字标注可保留。")
        def value(code, default=None):
            vals = [v for c, v in groups if c == code]
            if len(vals) > 1:
                raise ValidationError(f"DXF {kind} 含重复组码 {code}。请修复后导出。")
            return vals[0] if vals else default
        layer = value(8, "0")
        handle = value(5, str(index))
        entity_id = f"{kind}:{handle}"
        if entity_id in seen:
            raise ValidationError("DXF 含重复实体编号。请修复 DXF 后重试。")
        seen.add(entity_id)
        for code, default in [(38, 0), (30, 0), (39, 0), (210, 0), (220, 0), (230, 1)]:
            if abs(_number(value(code, default), "DXF 平面") - default) > 1e-8:
                raise ValidationError("DXF 含非 XY 平面或非零 Z 高度。请投影到 Z=0 的 XY 平面后导出。")
        if kind == "CIRCLE":
            radius = _number(value(40), "DXF 圆孔半径")
            if radius <= 0:
                raise ValidationError("DXF 圆孔半径必须大于零。")
            holes.append({"id": entity_id, "layer": layer,
                          "x": _number(value(10), "孔 X"), "y": _number(value(20), "孔 Y"),
                          "diameter": 2 * radius})
        else:
            try:
                flags = int(value(70, "0"))
            except ValueError:
                raise ValidationError("DXF 多段线闭合标记无效。") from None
            if not flags & 1:
                raise ValidationError(f"图层 {layer} 的安装范围未闭合。请闭合 LWPOLYLINE 后导出。")
            if any(abs(_number(v, "多段线宽度")) > 1e-8 for c, v in groups if c in (40, 41, 43)):
                raise ValidationError("DXF 安装范围带有非零线宽。本版按明确的零宽度边界校核，请将多段线宽度设为 0 后导出。")
            if any(abs(_number(v, "多段线凸度")) > 1e-8 for c, v in groups if c == 42):
                raise ValidationError("DXF 安装范围含圆弧凸度。本版仅支持直线矩形，请另建闭合矩形范围。")
            pts, pending_x = [], None
            for c, v in groups:
                if c == 10:
                    if pending_x is not None:
                        raise ValidationError("DXF 多段线顶点缺少 Y 坐标。")
                    pending_x = _number(v, "范围 X")
                elif c == 20:
                    if pending_x is None:
                        raise ValidationError("DXF 多段线顶点缺少 X 坐标。")
                    pts.append([pending_x, _number(v, "范围 Y")])
                    pending_x = None
            if pending_x is not None:
                raise ValidationError("DXF 多段线顶点不完整。")
            declared = value(90)
            if declared is not None and _number(declared, "顶点数") != len(pts):
                raise ValidationError("DXF 多段线顶点数与声明不一致。请重新导出。")
            pts, _ = _rectangle(pts)
            areas.append({"id": entity_id, "layer": layer, "points": pts})
    if not areas:
        raise ValidationError("DXF 中没有可选的闭合矩形安装范围。请另建 LWPOLYLINE 矩形范围图层。")
    if require_holes and not holes:
        raise ValidationError("DXF 中没有 CIRCLE 安装孔。请将安装孔导出为圆图元。")
    return {"areas": areas, "holes": holes, "units": "mm", "source_name": source.name,
            "source_sha256": hashlib.sha256(raw).hexdigest(),
            "warnings": ["未参与校核的标注图元：" + "、".join(sorted(ignored))] if ignored else []}


def transform_point(point, config):
    """Rotate CCW about EDA (0,0), then translate into panel coordinates."""
    x, y = _xy(point)
    rotation = _number(config.get("rotation_deg", 0), "旋转角度")
    if rotation not in (0, 90, 180, 270):
        raise ValidationError("本版轴向只支持逆时针 0°、90°、180°、270°，不支持镜像。")
    transformed = {0: (x, y), 90: (-y, x), 180: (-x, -y), 270: (y, -x)}[rotation]
    return [transformed[0] + _number(config.get("origin_x", 0), "装配原点 X"),
            transformed[1] + _number(config.get("origin_y", 0), "装配原点 Y")]


def _indexed(items, label):
    out = {}
    for item in items:
        if not isinstance(item, dict) or not item.get("id") or item["id"] in out:
            raise ValidationError(f"{label}编号缺失或重复。请重新读取文件。")
        _number(item.get("x"), label + " X")
        _number(item.get("y"), label + " Y")
        if _number(item.get("diameter"), label + "孔径") <= 0:
            raise ValidationError(f"{label}孔径必须大于零。")
        out[item["id"]] = item
    return out


def check_geometry(pcb, panel, config):
    """Check all supplied PCB mounting holes and board against selected area.

    Hole pass criterion is radial centre distance <= user tolerance. Diameters
    are recorded for review, not a screw/clearance fit or strength assessment.
    """
    full_coverage = pcb.get("coverage", {}).get("status") == "complete"
    stl_section = panel.get("format") == "stl-section/1"
    if pcb.get("component_count", 0) and not full_coverage and config.get("independent_holes_confirmed") is not True:
        raise ValidationError("此 PCB 含封装元件。本版不读取封装内部孔。请确认需校核的安装孔均已独立建为 NPTH，并勾选读取范围确认后重试。")
    tolerance = _number(config.get("tolerance_mm"), "孔位容差")
    edge_tolerance = _number(config.get("edge_tolerance_mm", 0.01), "板框数值容差")
    if tolerance < 0 or edge_tolerance < 0:
        raise ValidationError("容差不能为负数。")
    area = next((a for a in panel.get("areas", []) if a["id"] == config.get("area_id")), None)
    if area is None:
        raise ValidationError("请选择底板中明确允许安装的矩形范围。")
    if stl_section:
        area_points = [_xy(p, "STL截面外轮廓") for p in area["points"]]
        if not area_points:
            raise ValidationError("STL截面没有可选的闭合外轮廓。请换一个有效截面。")
        if not _same(area_points[0], area_points[-1]):
            area_points.append(list(area_points[0]))
        area_points = validate_outline(area_points)[:-1]
        bounds = (min(p[0] for p in area_points), min(p[1] for p in area_points),
                  max(p[0] for p in area_points), max(p[1] for p in area_points))
    else:
        area_points, bounds = _rectangle(area["points"])
    outline = [transform_point(p, config) for p in validate_outline(pcb.get("outline"))]
    all_pcb_holes = _indexed(pcb.get("holes", []), "PCB 圆孔候选")
    selected = config.get("selected_hole_ids")
    if selected is not None:
        if (not isinstance(selected, list) or not selected or any(not isinstance(v, str) for v in selected)
                or len(set(selected)) != len(selected) or any(v not in all_pcb_holes for v in selected)):
            raise ValidationError("请明确选取当前原生 PCB 中至少一个不重复的安装孔候选；选取不能引用旧编号。")
        pcb_holes = {ident: all_pcb_holes[ident] for ident in selected}
    else:
        pcb_holes = all_pcb_holes
    panel_holes = _indexed(panel.get("holes", []), "底板安装孔")
    if not pcb_holes:
        raise ValidationError("所选 PCB 没有受支持的非金属化圆形安装孔。请选对 PCB 或在 EDA 中补齐安装孔。")
    pairs = config.get("pairs")
    if not isinstance(pairs, dict) or set(pairs) != set(pcb_holes):
        raise ValidationError("每个 PCB 安装孔都必须显式配对一个底板孔；请补全孔位配对，不使用自动拟合。")
    if len(set(pairs.values())) != len(pairs):
        raise ValidationError("同一个底板孔不能配给多个 PCB 安装孔。请修正孔位配对。")
    if any(pair not in panel_holes for pair in pairs.values()):
        raise ValidationError("配对引用的底板孔不存在。请重新选择孔位。")
    rows = []
    for hole_id, hole in pcb_holes.items():
        target = panel_holes[pairs[hole_id]]
        x, y = transform_point([hole["x"], hole["y"]], config)
        tx, ty = float(target["x"]), float(target["y"])
        dx, dy = x - tx, y - ty
        distance = math.hypot(dx, dy)
        row = {"name": hole.get("name") or hole_id, "pcb_id": hole_id, "panel_id": target["id"],
                     "pcb_x": x, "pcb_y": y, "panel_x": tx, "panel_y": ty,
                     "dx": dx, "dy": dy, "distance": distance,
                     "pcb_diameter": float(hole["diameter"]), "panel_diameter": float(target["diameter"]),
                     "passed": distance <= tolerance + 1e-9}
        if stl_section:
            error = _number(target.get("approximation_mm"), "STL孔位近似裕量")
            if error < 0:
                raise ValidationError("STL孔位近似裕量不能为负数。")
            quality = target.get("quality")
            interval = [max(0., distance-error), distance+error]
            if quality != "fine":
                status, message = "incomplete", "网格圆孔的精度或质量不足，请提高导出精度或使用更合适的截面。"
            elif interval[1] <= tolerance+1e-9:
                status, message = "pass", "在所列网格近似裕量下，选定截面孔位通过。"
            elif interval[0] > tolerance+1e-9:
                status, message = "fail", "考虑所列网格近似裕量后，孔位中心距离仍超出容差。"
            else:
                status, message = "incomplete", "中心距离区间跨越容差边界；请使用更精细的网格，不能判定通过。"
            row.update(status=status, passed=status == "pass", quality=quality,
                       error_budget_mm=error, distance_interval_mm=interval, message=message)
        rows.append(row)
    xs, ys = [p[0] for p in outline], [p[1] for p in outline]
    overrun = {"left": max(0.0, bounds[0] - min(xs)), "right": max(0.0, max(xs) - bounds[2]),
               "bottom": max(0.0, bounds[1] - min(ys)), "top": max(0.0, max(ys) - bounds[3])}
    outline_violations = _polygon_outline_violations(outline, area_points, edge_tolerance) if stl_section else []
    outline_passed = not outline_violations if stl_section else max(overrun.values()) <= edge_tolerance + 1e-9
    result = {"passed": all(r["passed"] for r in rows) and outline_passed,
            "rows": rows, "board_overrun": overrun, "outline_passed": outline_passed,
            "outline": outline, "area": {**area, "points": area_points},
            "config": dict(config), "tolerance_mm": tolerance, "edge_tolerance_mm": edge_tolerance,
            "max_deviation_mm": max(r["distance"] for r in rows),
            "hole_scope": "selected-circular" if full_coverage else "standalone-npth", "component_count": pcb.get("component_count", 0),
            "selected_hole_ids": list(pcb_holes), "excluded_hole_ids": [ident for ident in all_pcb_holes if ident not in pcb_holes],
            "notes": [("只检查明确选取的圆孔；未选取的器件管脚等候选不参与安装孔判定。" if full_coverage else
                       "仅包含独立 NPTH 圆孔；不包含封装内部定位孔、槽孔或金属化孔。"),
                      "孔位按中心距的径向偏差判定。孔径仅列示，未校核螺钉间隙或强度。",
                      "PCB 坐标绕原点逆时针旋转后平移；未采用安装孔自动拟合。",
                      "板框仅与所选矩形允许范围作二维比较；不代表三维装配验收。"]}
    result["status"] = "pass" if result["passed"] else "fail"
    if stl_section:
        unsupported = panel.get("unsupported_features", [])
        if not isinstance(unsupported, list) or any(not isinstance(feature, dict) for feature in unsupported):
            raise ValidationError("STL截面未支持特征清单格式无效。")
        issues = [{"id": feature.get("id", "未命名特征"),
                   "reason": feature.get("reason", "截面内轮廓未受支持，请确认并使用支持的几何。")} for feature in unsupported]
        result.update(outline_violations=outline_violations, mechanical_issues=issues,
                      mechanical_scope="selected-stl-section-and-fitted-round-hole-candidates")
        result["notes"] = ["机械输入来自显式单位和轴向下的STL网格截面；未自动拟合安装孔或推断安装面Z。",
                           "孔位区间包含本次截面圆拟合与弦高的近似裕量；不代表原CAD或实体制造误差界。",
                           "板框仅与明确选择的截面外轮廓作投影比较，不验证材料支承、整体三维干涉或未支持孔型。"]
        if issues or any(row["status"] == "incomplete" for row in rows):
            result["passed"], result["status"] = False, "incomplete"
    if config.get("assembly") is not None:
        from .assembly import check_assembly
        assembly = check_assembly(pcb, config, config["assembly"])
        result["assembly"] = assembly
        result["passed"] = result["passed"] and assembly["passed"]
        result["status"] = ("incomplete" if assembly["status"] == "incomplete" or result["status"] == "incomplete"
                            else "pass" if result["passed"] else "fail")
    return result
