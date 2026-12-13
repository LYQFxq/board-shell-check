"""Restricted, reproducible 2.5D height and side-opening checks in millimetres.

Component XY, orientation and side come from the native EDA read. Installed
heights and connector envelopes are explicit, sourced mechanical inputs. This
does not claim general 3D collision, screw fit, cable paths or electrical tests.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

from .core import ValidationError, _number, _xy, _rectangle, transform_point
from .input_guard import read_object


def _positive(value, label, zero=False):
    number = _number(value, label)
    if number < 0 or (not zero and number == 0):
        raise ValidationError(f"{label}必须{'非负' if zero else '大于零'}。")
    return number


def _interval(value, label):
    values = _xy(value, label)
    if values[0] > values[1]:
        raise ValidationError(f"{label}的最小值不能大于最大值。")
    return values


def _axis(value, label):
    vector = _xy(value, label)
    if tuple(vector) not in ((1., 0.), (-1., 0.), (0., 1.), (0., -1.)):
        raise ValidationError(f"{label}须为 XY 平面的一个正交单位轴。")
    return vector


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _rotate(point, degrees):
    angle = math.radians(_number(degrees, "元件旋转"))
    x, y = _xy(point)
    return [x * math.cos(angle) - y * math.sin(angle), x * math.sin(angle) + y * math.cos(angle)]


def _source_valid(source):
    return (isinstance(source, dict) and source.get("kind") in ("datasheet", "assembly_spec", "measurement")
            and isinstance(source.get("title"), str) and bool(source["title"].strip()))


def load_assembly_file(path):
    """Read JSON and its local side-panel DXFs; embed geometry for offline replay."""
    from .core import read_dxf
    source = Path(path).resolve()
    if source.suffix.lower() != ".json" or not source.is_file():
        raise ValidationError("请选择存在的装配参数 JSON 文件。")
    with source.open("rb") as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValidationError("装配参数文件过大，请使用独立样件配置。")
    data = read_object(raw, "装配参数")
    if not isinstance(data, dict) or data.get("schema") != "board-shell-assembly/1" or data.get("units") != "mm":
        raise ValidationError("装配参数需要 schema=board-shell-assembly/1，units=mm。")
    files = {source.name: hashlib.sha256(raw).hexdigest()}
    walls = data.get("walls")
    if not isinstance(walls, list) or not walls:
        raise ValidationError("请明确设置侧板基准和对应的开孔 DXF。")
    for wall in walls:
        if not isinstance(wall, dict):
            raise ValidationError("每个侧板必须是包含明确基准与开孔文件的对象。")
        relative = wall.get("openings_dxf")
        if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ":" in relative:
            raise ValidationError("侧板 DXF 必须使用装配 JSON 同目录下的相对文件名。")
        unresolved = source.parent / relative
        if unresolved.is_symlink():
            raise ValidationError("侧板 DXF 不能为符号链接，请保存普通独立文件。")
        candidate = unresolved.resolve()
        try:
            candidate.relative_to(source.parent)
        except ValueError:
            raise ValidationError("侧板 DXF 不能指向装配目录之外。") from None
        if candidate.suffix.casefold() != ".dxf" or candidate.is_symlink() or not candidate.is_file():
            raise ValidationError("侧板 DXF 缺失或为符号链接，请保存普通独立文件。")
        panel = read_dxf(candidate, require_holes=False)
        wall["openings"] = panel["areas"]
        files[candidate.relative_to(source.parent).as_posix()] = panel["source_sha256"]
    data["source_name"], data["source_files"] = source.name, files
    return data


def assembly_matches_snapshot(path, data):
    try:
        return load_assembly_file(path)["source_files"] == data["source_files"]
    except (OSError, ValueError, KeyError):
        return False


def _components(pcb):
    result = {}
    for component in pcb.get("components", []):
        ref = component.get("ref")
        if not isinstance(ref, str) or not ref.strip() or ref in result:
            raise ValidationError("原生 PCB 元件位号为空或重复，无法可靠绑定机械尺寸；请修复后保存。")
        result[ref] = component
    return result


def check_assembly(pcb, config, assembly):
    if assembly.get("schema") != "board-shell-assembly/1" or assembly.get("units") != "mm":
        raise ValidationError("装配检查仅支持毫米 board-shell-assembly/1 参数。")
    stack_input = assembly.get("stack", {})
    if not isinstance(stack_input, dict):
        raise ValidationError("装配堆叠尺寸须为明确的参数对象。")
    required_stack = ("base_z_mm", "standoff_mm", "pcb_thickness_mm", "lid_inner_z_mm",
                      "required_top_clearance_mm", "required_bottom_clearance_mm")
    missing_stack = [key for key in required_stack if stack_input.get(key) is None]
    if missing_stack:
        return {"status": "incomplete", "passed": False, "height_rows": [], "port_rows": [],
                "stack": {}, "missing": missing_stack, "notes": ["装配堆叠尺寸缺失，请补齐后重新检查。"]}
    stack = {key: _number(stack_input[key], key) for key in required_stack}
    for key in ("standoff_mm", "pcb_thickness_mm"):
        _positive(stack[key], key)
    for key in ("required_top_clearance_mm", "required_bottom_clearance_mm"):
        _positive(stack[key], key, zero=True)
    bottom = stack["base_z_mm"] + stack["standoff_mm"]
    top = bottom + stack["pcb_thickness_mm"]
    if stack["lid_inner_z_mm"] <= stack["base_z_mm"]:
        raise ValidationError("盖板内表面必须高于底板基准。")
    stack.update(pcb_bottom_z_mm=bottom, pcb_top_z_mm=top)
    stack_passed = top <= stack["lid_inner_z_mm"] and bottom >= stack["base_z_mm"]
    components = _components(pcb)
    profiles = assembly.get("component_profiles", {})
    if not isinstance(profiles, dict):
        raise ValidationError("component_profiles 必须按原生元件位号保存机械参数。")
    height_rows = []
    for ref, component in components.items():
        profile = profiles.get(ref)
        missing = []
        if not isinstance(profile, dict):
            profile, missing = {}, ["component_profile"]
        if profile.get("max_height_mm") is None:
            missing.append("max_height_mm")
        if not _source_valid(profile.get("source")):
            missing.append("source")
        side = component.get("side")
        if side is None:
            side = {1: "top", 2: "bottom"}.get(component.get("layer"))
        if side not in {"top", "bottom"}:
            missing.append("native_component_side")
        if profile.get("side") is not None and profile["side"] != side:
            missing.append("component_side_mismatch")
        expected_footprint = profile.get("footprint_id")
        if expected_footprint and expected_footprint != component.get("footprint_id"):
            missing.append("footprint_profile_mismatch")
        row = {"ref": ref, "component_id": component.get("id"), "side": side,
               "source": profile.get("source"), "missing": missing}
        if missing:
            row.update(status="incomplete", passed=False, message="缺少或不匹配的安装高度依据；请补齐后重检。")
        else:
            height = _positive(profile["max_height_mm"], f"{ref}最大安装高度", zero=True)
            z_min, z_max = (top, top + height) if side == "top" else (bottom - height, bottom)
            clearance = stack["lid_inner_z_mm"] - z_max if side == "top" else z_min - stack["base_z_mm"]
            required = stack["required_top_clearance_mm"] if side == "top" else stack["required_bottom_clearance_mm"]
            passed = clearance + 1e-8 >= required
            row.update(max_height_mm=height, z_min_mm=z_min, z_max_mm=z_max, clearance_mm=clearance,
                       required_clearance_mm=required, shortfall_mm=max(0., required - clearance),
                       actual_collision_mm=max(0., -clearance), status="pass" if passed else "fail", passed=passed,
                       message="高度间隙通过" if passed else "器件包络与盖板/底板的间隙不足")
        height_rows.append(row)
    unknown_profiles = sorted(set(profiles) - set(components))
    for ref in unknown_profiles:
        height_rows.append({"ref": ref, "status": "incomplete", "passed": False,
                            "missing": ["native_component"], "message": "机械参数引用的位号未在当前 PCB 中找到。"})
    if not components:
        height_rows.append({"ref": "—", "status": "incomplete", "passed": False,
                            "missing": ["native_components"], "message": "当前读取没有原生元件数据，不能判定元件高度。"})
    walls = {}
    wall_inputs = assembly.get("walls", [])
    if not isinstance(wall_inputs, list):
        raise ValidationError("侧板基准需要保存为列表。")
    for wall in wall_inputs:
        if not isinstance(wall, dict):
            raise ValidationError("每个侧板基准必须是参数对象。")
        ident = wall.get("id")
        if not isinstance(ident, str) or not ident.strip() or ident in walls:
            raise ValidationError("侧板基准 id 缺失或重复。")
        origin = _xy(wall.get("anchor_xy_mm"), "侧板原点")
        normal = _axis(wall.get("outward_xy"), "侧板外法向")
        u_axis = _axis(wall.get("u_axis_xy"), "侧板U轴")
        if abs(_dot(normal, u_axis)) > 1e-8:
            raise ValidationError("侧板U轴须与外法向垂直。")
        walls[ident] = {**wall, "anchor_xy_mm": origin, "outward_xy": normal, "u_axis_xy": u_axis}
    ports = assembly.get("ports")
    if not isinstance(ports, list) or not ports:
        port_rows = [{"id": "—", "status": "incomplete", "passed": False,
                      "missing": ["ports"], "message": "请指定需要校核的接口、侧板与机械包络。"}]
    else:
        if any(not isinstance(port, dict) for port in ports):
            raise ValidationError("每个接口必须是包含原生位号与投影包络的参数对象。")
        ids = [port.get("id") or port.get("component_ref") for port in ports]
        if any(not isinstance(k, str) or not k.strip() for k in ids) or len(set(ids)) != len(ids):
            raise ValidationError("接口编号不能为空或重复。同一器件的多个开口须分别指定 id。")
        port_rows = [_check_port(port, components, profiles, walls, top, config) for port in ports]
    inconsistent = {p["ref"] for p in port_rows if "port_height_mismatch" in p.get("missing", ())}
    for row in height_rows:
        if row["ref"] in inconsistent and row["status"] == "pass":
            # Do not propagate an understated component height to local obstacle checks.
            row.update(status="incomplete", passed=False, missing=["port_height_mismatch"],
                       message="接口超出顶面元件的高度包络，请核对安装高度和接口 Z 范围。")
    statuses = [r["status"] for r in height_rows + port_rows]
    extra = {}
    if "obstacles" in assembly:
        from .obstacles import check_obstacles
        obstacles = check_obstacles(pcb, config, assembly["obstacles"],
                                    components, profiles, height_rows, stack)
        extra["obstacle_check"] = obstacles
        statuses.append(obstacles["status"])
    if not stack_passed:
        statuses.append("fail")
    # Unknown information always prevents a complete pass, even alongside a known collision.
    status = "incomplete" if "incomplete" in statuses else "fail" if "fail" in statuses else "pass"
    return {**extra, "status": status, "passed": status == "pass", "height_rows": height_rows,
            "port_rows": port_rows, "stack": stack, "stack_passed": stack_passed,
            "notes": ["器件高度是明确的安装包络输入，位置和姿态来自本次原生 PCB；缺值不按零处理。",
                      "侧板检查为正交矩形包络的U-Z投影与凹入深度，不验证插拔路径、线缆弯曲、工具可达或一般三维干涉。"]}


def _is_wall_outline(layer):
    return isinstance(layer, str) and layer.strip().casefold() in {
        "wall_outline", "plate_outline", "outline", "外框", "侧板外框", "侧板外轮廓"}


def _opening_bounds(wall, layer):
    """A closed cutout is distinct from the side-wall perimeter."""
    openings = wall.get("openings", [])
    if _is_wall_outline(layer):
        return None, "opening_is_outline", "侧板外框不能充当开口。请选择端子对应的独立开口层。"
    if not isinstance(layer, str) or not layer.strip():
        return None, "opening_layer", "请输入明确的侧板开口图层名。"
    matches = [a for a in openings if str(a.get("layer","")).strip().casefold() == layer.strip().casefold()]
    if len(matches) != 1:
        return None, "unique_opening_layer", "侧板 DXF 需有且只有一个指定图层的矩形开口。"
    chosen = matches[0]
    _, bounds = _rectangle(chosen["points"])
    for other in openings:
        if other is chosen:
            continue
        _, outer = _rectangle(other["points"])
        if (bounds[0] <= outer[0] and bounds[1] <= outer[1] and
                bounds[2] >= outer[2] and bounds[3] >= outer[3]):
            return None, "opening_is_outline", "所选矩形包住了其他轮廓，可能是外框。请核对实际开口层。"
        if _is_wall_outline(other.get("layer")) and not (
                outer[0] < bounds[0] and outer[1] < bounds[1] and
                outer[2] > bounds[2] and outer[3] > bounds[3]):
            return None, "opening_outside_wall", "开口未完整落在侧板内。触边豁口需另行复核。"
    return (chosen["id"], bounds), None, None


def _check_port(port, components, profiles, walls, board_top, config):
    ident = port.get("id") or port.get("component_ref") or "未命名接口"
    ref, wall_id = port.get("component_ref"), port.get("wall_id")
    row = {"id": ident, "ref": ref, "wall_id": wall_id, "source": port.get("source")}
    component = components.get(ref) if isinstance(ref, str) else None
    wall = walls.get(wall_id) if isinstance(wall_id, str) else None
    missing = []
    if not component:
        missing.append("native_component")
    else:
        profile = profiles.get(ref)
        for spec in (port, profile if isinstance(profile, dict) else {}):
            if spec.get("footprint_id") and spec["footprint_id"] != component.get("footprint_id"):
                missing.append("footprint_profile_mismatch")
                break
    if not wall:
        missing.append("wall")
    if not _source_valid(port.get("source")):
        missing.append("envelope_source")
    for field in ("datum_local_xy_mm", "outward_local_xy", "u_axis_local_xy", "u_limits_mm",
                  "z_limits_mm", "opening_layer", "required_clearance_mm", "recess_limits_mm"):
        if port.get(field) is None:
            missing.append(field)
    if missing:
        return {**row, "status": "incomplete", "passed": False, "missing": missing,
                "message": "接口原生对象、侧板或尺寸依据缺失，请补齐。"}
    side = component.get("side") or {1: "top", 2: "bottom"}.get(component.get("layer"))
    if side != "top":
        return {**row, "status": "incomplete", "passed": False, "missing": ["supported_top_side"],
                "message": "本版侧板投影仅支持顶面器件，底面镜像需要单独适配。"}
    angle = component.get("rotation_deg", component.get("rotation"))
    if angle is None:
        return {**row, "status": "incomplete", "passed": False, "missing": ["native_rotation"], "message": "缺少原生元件姿态。"}
    angle = _number(angle, "原生元件旋转")
    origin = [_number(component.get("x"), "元件X"), _number(component.get("y"), "元件Y")]
    datum = _rotate(port["datum_local_xy_mm"], angle)
    front = transform_point([origin[0] + datum[0], origin[1] + datum[1]], config)
    board_angle = _number(config.get("rotation_deg", 0), "装配旋转")
    normal = _rotate(_axis(port["outward_local_xy"], "接口朝向"), angle + board_angle)
    span_axis = _rotate(_axis(port["u_axis_local_xy"], "接口宽度轴"), angle + board_angle)
    if abs(_dot(normal, span_axis)) > 1e-8:
        raise ValidationError("接口朝向和宽度轴必须相互垂直。")
    u_min, u_max = _interval(port["u_limits_mm"], "接口宽度范围")
    z_min, z_max = _interval(port["z_limits_mm"], "接口相对PCB顶面的Z范围")
    if u_min == u_max or z_min == z_max:
        raise ValidationError("接口投影包络须有非零宽度和高度。")
    height = profile.get("max_height_mm") if isinstance(profile, dict) else None
    if z_min < -1e-8 or (height is not None and z_max > _number(height, "元件高度") + 1e-8):
        return {**row, "status": "incomplete", "passed": False, "missing": ["port_height_mismatch"],
                "message": f"{ref} 接口 Z 范围 {z_min:g} 至 {z_max:g} mm 超出顶面元件包络。请核对接口基准与最大安装高度。"}
    u_values = [_dot([front[0] + span_axis[0] * u - wall["anchor_xy_mm"][0],
                      front[1] + span_axis[1] * u - wall["anchor_xy_mm"][1]], wall["u_axis_xy"]) for u in (u_min, u_max)]
    envelope = [min(u_values), board_top + z_min, max(u_values), board_top + z_max]
    selected, missing_key, message = _opening_bounds(wall, port["opening_layer"])
    if not selected:
        return {**row, "status": "incomplete", "passed": False, "missing": [missing_key], "message": message}
    opening_id, opening = selected
    margins = {"left": envelope[0] - opening[0], "right": opening[2] - envelope[2],
               "bottom": envelope[1] - opening[1], "top": opening[3] - envelope[3]}
    required = _positive(port["required_clearance_mm"], "开口净余量", zero=True)
    recess = -_dot([front[0] - wall["anchor_xy_mm"][0], front[1] - wall["anchor_xy_mm"][1]], wall["outward_xy"])
    recess_min, recess_max = _interval(port["recess_limits_mm"], "接口凹入范围")
    orientation_passed = _dot(normal, wall["outward_xy"]) >= 1. - 1e-7
    recess_passed = recess_min - 1e-8 <= recess <= recess_max + 1e-8
    fit_passed = min(margins.values()) + 1e-8 >= required
    passed = orientation_passed and recess_passed and fit_passed
    return {**row, "status": "pass" if passed else "fail", "passed": passed, "envelope_uz_mm": envelope,
            "opening_uz_mm": opening, "opening_id": opening_id, "margins_mm": margins,
            "required_clearance_mm": required, "recess_mm": recess, "recess_limits_mm": [recess_min, recess_max],
            "orientation_passed": orientation_passed, "recess_passed": recess_passed, "fit_passed": fit_passed,
            "front_xy_mm": front, "message": "接口包络投影通过" if passed else "开口包络、接口朝向或凹入深度不符合设置"}
