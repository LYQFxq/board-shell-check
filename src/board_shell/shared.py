"""Single-port, front-facing joint design. No native writes, fitting or pad relocation."""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from math import cos, hypot, isfinite, radians, sin

from .assembly import check_assembly, _is_wall_outline
from .core import ValidationError, _number, _rectangle

LOCKS = {"free": "两边可调", "left": "左边固定", "center": "中心固定",
         "translate": "只平移", "fixed": "原窗固定"}
EPS = 1e-8


def _snap(value, *, up):
    """Round the dimension outwards to the 0.01 mm drawing grid."""
    v = Decimal(str(round(value, 10)))
    return float(v.quantize(Decimal("0.01"), rounding=ROUND_CEILING if up else ROUND_FLOOR))


def _range_and_offset(center, low, high):
    if low > high + EPS:
        return None, None
    return [round(low, 8), round(high, 8)], round(min(max(center, low), high)-center, 8)


def _measure(pcb, registration, model, ref, required):
    info = check_assembly(pcb, registration, model)
    rows = info.get("port_rows", [])
    if len(rows) != 1 or rows[0]["status"] == "incomplete":
        detail = rows[0].get("message", "") if rows else ""
        raise ValidationError("前窗与端口资料不足，请核对墙面、位号和安装高度。" + detail)
    row = rows[0]
    part = next(item for item in pcb["components"] if item["ref"] == ref)
    x, y = part["x"], part["y"]
    m = row["margins_mm"]
    limits = row["recess_limits_mm"]
    r = row["recess_mm"]
    xr, dx = _range_and_offset(x, x - m["left"] + required, x + m["right"] - required)
    yr, dy = _range_and_offset(y, y + limits[0] - r, y + limits[1] - r)
    height_ok = min(m["top"], m["bottom"]) + EPS >= required
    if not row["orientation_passed"] or not height_ok:
        xr = yr = dx = dy = None
    return {"port": row, "anchor": [x, y], "anchor_x_range": xr, "anchor_y_range": yr,
            "return_dx": dx, "return_dy": dy, "height_ok": height_ok}


def _proposals(old, low, high):
    left, _, right, _ = old
    # A centered opening may contract, too. Round towards more coverage in either case.
    growth = _snap(max(high-right, left-low), up=True)
    # Shift by the smallest magnitude on a 0.01 mm grid, retaining the original width.
    min_shift, max_shift = _snap(high-right, up=True), _snap(low-left, up=False)
    delta = min(max(0., min_shift), max_shift)
    return {"free": (_snap(low, up=False), _snap(high, up=True)),
            "left": (left, _snap(high, up=True)),
            "center": (left-growth, right+growth),
            "translate": (left+delta, right+delta),
            "fixed": (left, right)}


def _solutions(boards, old, wall, low, high, width_limit, edge):
    rim = [_rectangle(a["points"])[1] for a in wall["openings"] if _is_wall_outline(a["layer"])]
    if len(rim) != 1 or len(wall["openings"]) != 2:
        raise ValidationError("本版共壳仅支持一个前壁外框和一个矩形开口。")
    xl, zb, xr, zt = rim[0]
    labels = {"orientation": "端子未朝向前壁", "recess": "前端凹入超出允许范围", "height": "上下净距不足"}
    blocked = [key + " 版" + labels[item] for key, b in boards.items() for item in b["blockers"]]
    result = {}
    for lock, (left, right) in _proposals(old, low, high).items():
        left, right = round(left, 10), round(right, 10)
        width = round(right-left, 10)
        reasons = list(blocked)
        if not reasons:
            if low+EPS < left or high > right+EPS or width <= 0:
                reasons.append(LOCKS[lock] + "无法覆盖两版端子及左右净距。")
            if min(left-xl, xr-right, old[1]-zb, zt-old[3]) < edge-EPS:
                reasons.append(f"开口与前壁边界的留边小于 {edge:g} mm。")
            if width_limit is not None and width > width_limit+EPS:
                reasons.append(f"所需宽度 {width:g} mm 大于上限 {width_limit:g} mm。")
        result[lock] = {"name": LOCKS[lock], "feasible": not reasons, "reasons": reasons,
                        "window": None if reasons else [left, old[1], right, old[3]],
                        "width_mm": None if blocked or width <= 0 else width,
                        "center_shift_mm": None if reasons else round((left+right-old[0]-old[2])/2, 8)}
    return result


def solve_windows(a, b, registration, assembly, *, reserve=0.2, max_width=None, edge=1.0):
    """Intersect PCB placement constraints, then solve the inverse shared-opening problem."""
    model = deepcopy(assembly)
    reserve = _number(reserve, "单侧附加预留")
    if reserve < 0:
        raise ValidationError("单侧附加预留不能小于零。")
    if len(model.get("ports", [])) != 1 or len(model.get("walls", [])) != 1:
        raise ValidationError("请选择一个端口和一个前壁。")
    wall, port = model["walls"][0], model["ports"][0]
    if (wall.get("outward_xy") != [0, -1] or wall.get("u_axis_xy") != [1, 0] or
            wall.get("anchor_xy_mm", [None])[0] != 0 or registration.get("rotation_deg") != 0):
        raise ValidationError("共壳计算只支持前壁向 -Y、U 沿 X、U 原点为 0，板轴与壳体同向。")
    base = _number(port.get("required_clearance_mm"), "前窗单侧基础要求")
    if base < 0 or not isfinite(base + reserve):
        raise ValidationError("请核对端口净距。")
    required = port["required_clearance_mm"] = round(base + reserve, 10)
    ref = port["component_ref"]
    boards = {k: _measure(pcb, registration, model, ref, required) for k, pcb in (("A", a), ("B", b))}
    rows = [board["port"] for board in boards.values()]
    old = rows[0]["opening_uz_mm"]
    low = min(r["envelope_uz_mm"][0] for r in rows) - required
    high = max(r["envelope_uz_mm"][2] for r in rows) + required
    for board in boards.values():
        port_row = board["port"]
        board["blockers"] = [code for code, ok in (("orientation", port_row["orientation_passed"]),
                               ("recess", port_row["recess_passed"]), ("height", board["height_ok"])) if not ok]
    edge = _number(edge, "最小留边")
    if edge <= 0:
        raise ValidationError("请设置正的前壁最小留边。")
    if max_width is not None:
        max_width = _number(max_width, "最大宽度")
        if max_width <= 0:
            raise ValidationError("最大宽度须为正数，或留空。")
    solutions = _solutions(boards, old, wall, low, high, max_width, edge)
    return {"ref": ref, "base_mm": base, "reserve_mm": reserve, "required_mm": required,
            "edge_mm": edge, "max_width_mm": max_width, "original": old, "boards": boards,
            "solutions": solutions}


def _index(items, field, label):
    mapping = {}
    for item in items:
        key = item.get(field)
        if not isinstance(key, str) or not key.strip() or key in mapping:
            raise ValidationError(label+"标识缺失或重复，无法可靠比较。")
        mapping[key] = item
    return mapping


def _pin_delta(a, b):
    first = _index(a["pins"], "id", "引脚")
    second = _index(b["pins"], "id", "引脚")
    fields = ("pad_number", "net", "metallized", "diameter", "hole_type", "local_id")
    preserved = first.keys() == second.keys()
    moved = []
    for key in sorted(first.keys() & second.keys()):
        pin, other = first[key], second[key]
        if any(pin.get(f) != other.get(f) for f in fields):
            preserved = False
        if any(pin.get(f) != other.get(f) for f in ("x", "y", "hole_center_x", "hole_center_y")):
            moved.append(str(pin["pad_number"]))
    return preserved, sorted(moved)


def _follows(first,second,old,new):
    """Detect inconsistent pin/hole motion despite stable names in a reused footprint.

    The native fixture's pin coordinates are coarser than its placement coordinates.
    This 5 µm comparison applies to identity checks only, never to clearances.
    """
    angle = radians(new["rotation"]-old["rotation"])
    x,y = first["x"]-old["x"], first["y"]-old["y"]
    return hypot(new["x"]+cos(angle)*x-sin(angle)*y-second["x"],
                 new["y"]+sin(angle)*x+cos(angle)*y-second["y"]) <= .005


def design_changes(a, b, ref):
    """Conservatively restrict automatic manufacture of a coupon to a single placement ECO."""
    left, right = (_index(p["components"], "ref", "位号") for p in (a,b))
    holes = [_index(p["holes"], "id", "孔") for p in (a,b)]
    issues, changes = [], []
    if a.get("pcb_id") != b.get("pcb_id"):
        issues.append("板标识不同，请重新建立同源版本关系。")
    if any(p.get("coverage", {}).get("status") != "complete" for p in (a,b)):
        issues.append("候选孔或元件覆盖不完整。")
    outline_kept = a["outline"] == b["outline"]
    if not outline_kept:
        issues.append("板框或起点发生变化，请核对装配基准。")
    unchanged = 0
    pins_ok = left.keys() == right.keys()
    for tag in sorted(left.keys() | right.keys()):
        if tag not in left or tag not in right:
            change = "新增" if tag in right else "移除"
            issues.append(f"{change}位号 {tag}，需重新绑定装配尺寸。")
            continue
        old, new = left[tag], right[tag]
        keep, pins = _pin_delta(old, new)
        pins_ok &= keep
        if not keep:
            issues.append(tag+" 的引脚、孔型或网络发生变化。")
        elif tag == ref:
            targets = _index(new["pins"],"id","引脚")
            if any(not _follows(p,targets[p["id"]],old,new) for p in old["pins"]):
                issues.append(tag+" 的引脚未随动，请检查封装的局部坐标。")
        if any(old.get(k) != new.get(k) for k in ("id", "footprint_id", "layer", "side")):
            issues.append(tag+" 的原生标识、封装或板面发生变化。")
        delta = [(new[k]-old[k]) for k in ("x","y")]
        angle = (new["rotation"] - old["rotation"] + 180) % 360 - 180
        if pins or angle or any(delta):
            changes.append({"ref": tag, "dx_mm": delta[0], "dy_mm": delta[1], "angle_deg": angle,
                            "moved_pins": pins})
            if tag != ref:
                issues.append(tag+" 也有放置变化，本次仅自动处理 "+ref+"。")
        elif keep and old.get("id") == new.get("id") and old.get("footprint_id") == new.get("footprint_id"):
            unchanged += 1
    if ref not in left or ref not in right:
        issues.append("缺少目标端口位号。")
    elif not any(c["ref"] == ref and any((c["dx_mm"],c["dy_mm"],c["angle_deg"])) for c in changes):
        issues.append(ref+" 未检测到放置变化，请核对两份工程和改版。")
    ids = set(a.get("default_selected_hole_ids", []))
    if not ids or ids != set(b.get("default_selected_hole_ids", [])):
        issues.append("默认安装孔集合变化。")
    mounts_kept = sum(key in holes[0] and holes[0][key] == holes[1].get(key) for key in ids)
    if mounts_kept != len(ids):
        issues.append("安装孔的位置、直径或身份变化，原基准不能沿用。")
    if holes[0].keys() != holes[1].keys():
        issues.append("候选孔身份变化。")
    for key in holes[0].keys() & holes[1].keys():
        first, second = holes[0][key], holes[1][key]
        if first == second and first.get("component_ref") != ref:
            continue
        if (first.get("component_ref") != ref or second.get("component_ref") != ref or
                any(first.get(k) != second.get(k) for k in ("component_id","pad_number","net","diameter","metallized"))):
            issues.append(f"候选孔 {first.get('name',key)} 不能仅归因于端口放置。")
        elif ref in left and ref in right and not _follows(first,second,left[ref],right[ref]):
            issues.append(f"候选孔 {first.get('name',key)} 未随动，请核对关联孔。")
    return {"supported": not issues, "issues": issues, "changed": changes,
            "outline_kept": outline_kept, "mounts_kept": mounts_kept, "pins_preserved": pins_ok,
            "unchanged_parts": unchanged, "part_count": len(left),
            "pin_count": sum(len(v["pins"]) for v in left.values())}
