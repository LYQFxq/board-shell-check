"""Read a self-contained reference and compare results in a single mounting frame.

A report is untrusted local data. Never follow paths or start software named in
it. Only copy explicit registration after binding it to live input identities.
"""
from copy import deepcopy
import hashlib
from pathlib import Path
import re

from .core import ValidationError, check_geometry
from .input_guard import read_object
from .ui_outline import outline_items

DISPLAY_STATUS = {"pass": "通过", "fail": "不通过", "incomplete": "待补充"}
MAX_REPORT = 32 * 1024 * 1024
PARAMS = ("origin_x", "origin_y", "rotation_deg", "tolerance_mm", "edge_tolerance_mm")
DEFAULTS = dict(origin_x=0, origin_y=0, rotation_deg=0, edge_tolerance_mm=.01)


def load_reference(path):
    """Read data only. Recompute before accepting any saved status or measure."""
    path = Path(path)
    with path.open("rb") as stream:
        raw = stream.read(MAX_REPORT + 1)
    if len(raw) > MAX_REPORT:
        raise ValidationError("参考报告超过 32 MB，请选用本工具导出的单份检查结果 JSON。")
    doc = read_object(raw, "参考报告")
    if (doc.get("schema") != "board-shell-check/report-2"
            or not all(isinstance(doc.get(k), dict) for k in ("pcb", "panel", "config", "result"))):
        raise ValidationError("请选报告目录中的“检查结果.json”，不要选择装配参数或配对文件。")
    try:
        pcb, panel, config = doc["pcb"], doc["panel"], doc["config"]
        if (not isinstance(pcb.get("pcb_id"),str) or not pcb["pcb_id"].strip()
                or len(pcb["outline"]) > 4096 or len(panel["areas"]) > 512):
            raise ValidationError("缺少板号或参考轮廓过大，请用当前版本重新导出。")
        if any(len(a["points"]) > 4096 for a in panel["areas"]):
            raise ValidationError("参考轮廓超出可复核范围。")
        candidate_scope(pcb)
        _validate_reference_panel(panel)
        fresh = check_geometry(pcb, panel, config)
        if fresh != doc["result"]:
            raise ValidationError("报告复算与原结论不一致。请用当前版本重新检查并导出原工况。")
        # Check that all addresses can be used for matching before retaining data.
        metrics(fresh, pcb)
        # Ignore arbitrary saved links, executable paths, and presentation text.
        return {"pcb": pcb, "panel": panel, "result": fresh,
                "sha256": hashlib.sha256(raw).hexdigest(), "filename": path.name,
                "created_local": str(doc.get("created_local", ""))[:25]}
    except ValidationError:
        raise
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError, RecursionError):
        raise ValidationError("无法复算此参考报告，请使用完整的当前版本检查结果。") from None


def _validate_reference_panel(panel):
    if not re.fullmatch("[a-fA-F0-9]{64}", str(panel.get("source_sha256", ""))):
        raise ValidationError("基准缺少有效机械输入指纹，请重新导出。")
    if panel.get("format") != "stl-section/1":
        return
    meta = panel.get("mesh_metadata")
    if (not isinstance(meta, dict) or not all(key in meta for key in (
            "declared_units", "scale_to_mm", "axis", "basis", "level_mm", "max_chord_error_mm"))):
        raise ValidationError("基准缺少完整 STL 单位、截面或精度记录，请重新导出。")
    quality = meta.get("quality")
    if (not isinstance(quality, dict) or quality.get("status") != "topology-clean"
            or type(quality.get("connected_surface_shells")) is not int or quality["connected_surface_shells"] != 1):
        raise ValidationError("缺少 STL 单壳质量记录，不能作为本次基准。")


def candidate_scope(pcb):
    """One candidate identity policy for live rereads and saved references."""
    fields = ("name", "origin", "metallized", "source_kind", "component_id",
              "component_ref", "pad_number", "footprint_id", "local_id")
    holes = pcb.get("holes", [])
    if not isinstance(holes, list) or any(not isinstance(h,dict) or not isinstance(h.get("id"), str)
            or not h["id"].strip() for h in holes):
        raise ValidationError("安装孔候选缺少唯一标识，请重新读取。")
    result = {h["id"]:tuple(h.get(k) for k in fields) for h in holes}
    if len(result) != len(holes):
        raise ValidationError("安装孔编号重复，请核对当前 PCB。")
    default = pcb.get("default_selected_hole_ids", list(result))
    if (not isinstance(default, list) or any(not isinstance(k,str) or k not in result for k in default)
            or len(default) != len(set(default))):
        raise ValidationError("默认安装孔清单与候选不符，请重新读取或导出。")
    return result, set(default), (pcb.get("coverage") or {}).get("status")


def registration(reference, pcb, panel):
    """Return just datum, tolerance and pairs. Coordinate changes are allowed."""
    if not pcb or not panel:
        raise ValidationError("先选当前工程和机械输入，读取 PCB 孔位后再套用。")
    old, base, saved = reference["pcb"], reference["panel"], reference["result"]
    if not pcb.get("pcb_id") or old["pcb_id"] != pcb["pcb_id"]:
        raise ValidationError("PCB 唯一编号不同，无法套用或直接比较。")
    if candidate_scope(old) != candidate_scope(pcb):
        raise ValidationError("孔候选的身份或分类已改变，请重新确认检查范围和配对。")
    if not base.get("source_sha256") or base.get("source_sha256") != panel.get("source_sha256"):
        raise ValidationError("底板或模型文件指纹不同，不能按旧编号配对或直接比较。")
    if (base.get("format") != panel.get("format") or base["areas"] != panel["areas"]
            or base["holes"] != panel["holes"]):
        raise ValidationError("允许范围或机械孔位有变，请重新确认配对。")
    if base.get("format") == "stl-section/1":
        _validate_reference_panel(base)
        _validate_reference_panel(panel)
        for field in ("declared_units", "axis", "level_mm", "max_chord_error_mm", "basis"):
            if base["mesh_metadata"].get(field) != panel["mesh_metadata"].get(field):
                raise ValidationError("STL 单位、截面或精度门限不同，请重新确认。")
    config = saved["config"]
    return {**{k: config.get(k, DEFAULTS.get(k)) for k in PARAMS},
            "pairs": deepcopy(config["pairs"]), "area_id":config["area_id"],
            "selected_hole_ids": list(saved["selected_hole_ids"])}


def _state(row):
    return row.get("status", "pass" if row.get("passed") else "fail")


def _fmt(value):
    return "—" if value is None else f"{value:.4f}"


def scope_summary(result):
    """One consistent checks-in-scope summary for the desktop and exported report."""
    rows = result.get("rows", [])
    hole_pass = sum(_state(row)=="pass" for row in rows)
    outline = "通过" if result.get("outline_passed") is True else "不通过" if result.get("outline_passed") is False else "未判定"
    assembly = result.get("assembly")
    if assembly:
        def group(rows):
            statuses = {r.get("status") for r in rows}
            return "不通过" if "fail" in statuses else "通过" if statuses=={"pass"} else "资料不足"
        height = group(assembly.get("height_rows", [])) if assembly.get("stack_passed", True) else "不通过"
        ports = group(assembly.get("port_rows", []))
        local = assembly.get("obstacle_check")
        declared=bool(((result.get("config") or {}).get("assembly") or {}).get("obstacles"))
        obs=group(local["rows"]) if local else "资料不足" if declared else "未判断"
        scope = f"高度 {height}    ·    接口 {ports}    ·    局部 {obs}"
    else:
        scope = "装配净空 未配置 / 未判断"
    return f"孔位 {hole_pass}/{len(rows)} 通过    ·    板框 {outline}    ·    {scope}"


def stack_metric(assembly):
    stack = assembly.get("stack", {})
    if assembly.get("missing") or "pcb_top_z_mm" not in stack:
        return "incomplete", None, "堆叠参数缺失，请补齐板厚、支柱和盖板尺寸。"
    top, lid = stack["pcb_top_z_mm"], stack["lid_inner_z_mm"]
    gap = lid - top
    return ("pass" if assembly["stack_passed"] else "fail", gap,
            f"板顶 Z {top:.3f} mm    盖内 Z {lid:.3f} mm    板顶余量 {gap:+.3f} mm")


def metrics(result, pcb=None):
    """Address each reading by identity, keep its row index for click-to-locate."""
    records = {}

    def add(kind, key, index, label, status, value=None, *, note="", criterion=None, signature=None, identity=None):
        records[(kind, key)] = {"locate": (kind, index), "label": label, "status": status, "value": value,
                                "note": note, "criterion": criterion, "signature": signature, "identity":identity}

    for i, row in enumerate(result["rows"]):
        add("hole", row["pcb_id"], i, f'{row["name"]} · 中心距', _state(row), row["distance"],
            note=f'ΔX {_fmt(row["dx"])}   ΔY {_fmt(row["dy"])}', criterion=result["tolerance_mm"],
            signature=(row["dx"], row["dy"], row.get("distance_interval_mm")))
    marks = outline_items(result)
    add("outline", "outline", 0, "板框", "pass" if result["outline_passed"] else "fail",
        note=f"越界 {len(marks)} 项", criterion=result["edge_tolerance_mm"], signature=marks)
    for i, issue in enumerate(result.get("mechanical_issues", [])):
        add("model", (issue.get("id"), i), i, "未支持的截面特征", "incomplete", note=issue.get("reason",""))
    assembly = result.get("assembly", {})
    if assembly:
        state, gap, note = stack_metric(assembly)
        add("stack", "stack", 0, "板顶到盖内面", state, gap, note=note)
    components = {c.get("ref"):(c.get("id"),c.get("footprint_id"),c.get("side"),c.get("layer"))
                  for c in (pcb or {}).get("components", [])}
    params = result.get("config", {}).get("assembly") or {}
    # Missing dimensions can stop the engine before it needs the connector list.
    # An incomplete result must remain navigable even with a malformed field.
    raw_ports = params.get("ports")
    ports = {}
    if isinstance(raw_ports, list):
        for p in raw_ports:
            if isinstance(p, dict):
                key = p.get("id") or p.get("component_ref")
                if isinstance(key, str):
                    ports[key] = p
    obstacles = {o["id"]:o for o in assembly.get("obstacle_check",{}).get("obstacles",[])}
    for i, row in enumerate(assembly.get("height_rows", [])):
        add("height", row["ref"], i, row["ref"]+" · 高度净距", _state(row), row.get("clearance_mm"),
            identity=(components.get(row["ref"]), row.get("component_id"), row.get("side")),
            note=row.get("message",""), criterion=row.get("required_clearance_mm"))
    for i, row in enumerate(assembly.get("port_rows", [])):
        port = ports.get(row["id"],{})
        ref = row.get("ref") if isinstance(row.get("ref"), str) else None
        add("port", row["id"], i, row["id"]+" · 开口最小余量", _state(row),
            min(row.get("margins_mm", {}).values(), default=None),
            identity=(ref,components.get(ref),row.get("wall_id"),port.get("opening_layer")),
            note=row.get("message", ""), criterion=(row.get("required_clearance_mm"), row.get("recess_limits_mm")),
            signature=(row.get("margins_mm"), row.get("recess_mm"), row.get("orientation_passed")))
    for i, row in enumerate(assembly.get("obstacle_check", {}).get("rows", [])):
        note = row["message"]
        if row["kind"] in ("interference", "keepout"):
            note += f' · Z 重叠 {_fmt(row["z_overlap_mm"])}'
        add("obstacle", (row["obstacle_id"], row["target_id"]), i,
            row["obstacle_id"] + " × " + row["ref"] + " · 净距", _state(row), row.get("clearance_mm"),
            identity=(obstacles[row["obstacle_id"]]["kind"],
                      components.get(row["ref"]) if row["target_id"]!="board" else "board"),
            note=note, criterion=row.get("required_clearance_mm"), signature=(row["kind"], row.get("z_overlap_mm")))
    return records


def issues(result):
    """Failures first, then unknowns. Never let missing data hide a known conflict."""
    if not result:
        return []
    rows = []
    for item in metrics(result).values():
        if item["status"] != "pass":
            if item["locate"][0] == "outline" and result.get("outline_violations"):
                rows.extend({**item, "locate": ("outline", i), "label":f"板框 B{i+1}"}
                            for i, _ in enumerate(result["outline_violations"]))
            else:
                rows.append(item)
    return sorted(rows, key=lambda r:r["status"] == "incomplete")


def compare_results(reference, pcb, panel, result):
    setup = registration(reference, pcb, panel)
    current = result["config"]
    if any(float(setup[k]) != float(current.get(k, DEFAULTS.get(k))) for k in PARAMS):
        raise ValidationError("装配原点、旋转或容差不一致，不能把基准改变当作设计变化。")
    if (setup["area_id"] != current["area_id"] or setup["pairs"] != current["pairs"]
            or set(setup["selected_hole_ids"]) != set(result["selected_hole_ids"])):
        raise ValidationError("安装范围、选检孔或配对不同，请先统一检查对象。")
    before, after = metrics(reference["result"], reference["pcb"]), metrics(result, pcb)
    records = []
    counts = dict(new_failures=0, resolved=0, changed=0, changed_scope=0)
    for key in dict.fromkeys([*after, *before]):
        a, b = before.get(key), after.get(key)
        delta = None
        if not a or not b:
            change = "新增检查" if b else "本次未查"
            counts["changed_scope"] += 1
        else:
            if a["value"] is not None and b["value"] is not None:
                delta = b["value"] - a["value"]
            if a["identity"] != b["identity"]:
                change, delta = "对象变化", None
                counts["changed_scope"] += 1
            elif a["criterion"] != b["criterion"]:
                change = "要求变化"
                counts["changed_scope"] += 1
            elif a["status"] == "pass" and b["status"] == "fail":
                change = "新增不通过"
                counts["new_failures"] += 1
            elif a["status"] == "fail" and b["status"] == "pass":
                change = "已消除"
                counts["resolved"] += 1
            elif a["status"] != b["status"]:
                change = "判定变化"
            elif (key[0] == "obstacle" and a["status"] == "fail"
                  and a["signature"][0] != b["signature"][0]):
                change = {"clearance":"仍缺净距", "interference":"转为干涉", "keepout":"转为侵入"}.get(
                    b["signature"][0], "类型改变")
            elif (delta is not None and abs(delta) > 1e-8) or a["signature"] != b["signature"]:
                change = "数值变化"
            else:
                change = "不变"
        counts["changed"] += change != "不变"
        records.append({"label":(b or a)["label"], "before":a, "after":b, "change":change,
                        "delta_mm":delta, "changed":change!="不变", "locate":b["locate"] if b else None})
    def priority(row):
        now = (row["after"] or {}).get("status")
        earlier = (row["before"] or {}).get("status")
        return (not row["changed"], now != "fail", now != "incomplete", earlier != "fail", earlier != "incomplete")

    return {"counts": counts, "rows": sorted(records, key=priority)}
