"""Present existing outline evidence without inventing a penetration metric."""
from __future__ import annotations


KIND_NAMES = {"outside_edge": "边段越界", "outside_vertex": "顶点越界", "bbox_overrun": "矩形边界越界"}
SIDE_NAMES = {"left": "左", "right": "右", "bottom": "下", "top": "上"}


def outline_items(result):
    """Keep polygon evidence verbatim; expose actual rectangle overruns too."""
    items = [dict(item) for item in result.get("outline_violations", [])]
    if items or result.get("outline_passed") is not False:
        return items
    tolerance = result.get("edge_tolerance_mm", .01)
    outline = result.get("outline", [])
    for side, value in result.get("board_overrun", {}).items():
        if value <= tolerance or side not in SIDE_NAMES:
            continue
        item = {"kind": "bbox_overrun", "side": side, "overrun_mm": value}
        if outline:
            axis = 0 if side in ("left", "right") else 1
            extreme = (min if side in ("left", "bottom") else max)(point[axis] for point in outline)
            points = [point for point in outline[:-1] if abs(point[axis] - extreme) < 1e-8]
            if points:
                item["point"] = [sum(point[i] for point in points) / len(points) for i in (0, 1)]
        items.append(item)
    return items


def point_text(point):
    return f"({point[0]:.4f}, {point[1]:.4f})" if point is not None else "—"


def outline_row(index, item):
    edge = f'边段 {item["segment_index"] + 1}' if "segment_index" in item else SIDE_NAMES.get(item.get("side"), "顶点")
    return (f"B{index + 1}", KIND_NAMES.get(item.get("kind"), item.get("kind", "未知")), edge,
            point_text(item.get("point", item.get("sample_point"))))


def outline_detail(index, item, basis):
    kind = item.get("kind", "unknown")
    point = item.get("point", item.get("sample_point"))
    location = "采样点" if "sample_point" in item else "定位点"
    unmeasured = "distance_mm" not in item and "overrun_mm" not in item
    text = f'B{index + 1} · {KIND_NAMES.get(kind, kind)}'
    if unmeasured:
        text += ' · 越界深度未计算'
    text += f'\n{location} {point_text(point)} mm ({kind})'
    if "segment_index" in item:
        text += f' · 边段 {item["segment_index"] + 1} [segment_index={item["segment_index"]}]'
    details = []
    if item.get("segment"):
        a, b = item["segment"]
        details.append(f"边段 {point_text(a)} → {point_text(b)} mm")
    if "outside_t" in item:
        a, b = item["outside_t"]
        details.append(f"外侧区间 t=[{a:.4f}, {b:.4f}]")
    if "distance_mm" in item:
        details.append(f'该顶点至允许轮廓最近距离 {item["distance_mm"]:.4f} mm（二维）')
    elif "overrun_mm" in item:
        details.append(f'已计算{SIDE_NAMES.get(item.get("side"), "")}侧越界 {item["overrun_mm"]:.4f} mm')
    else:
        details.append("采样点用于定位，不代表最深点")
    text += "\n" + "；".join(details) + "。"
    text += "\n依据：" + basis + "。请核对凹口/允许轮廓、原点与轴向，修改后重新检查。"
    return text


def segment_part(item):
    """Interpolate the actual outside portion of a measured edge, if present."""
    line=item.get("segment")
    bounds=item.get("outside_t")
    if line and bounds:
        a,b=line
        return [[u+(v-u)*t for u,v in zip(a,b)] for t in bounds]
    return line
