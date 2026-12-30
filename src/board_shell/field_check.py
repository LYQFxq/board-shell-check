"""Bind field checks to a chosen stack without importing sample geometry into user work."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
import re

from .input_guard import read_object

from .assembly_choices import GOALS, demo_job, plan_job
from .core import ValidationError
from .insertion import Box, Limit, Setup, find_trim, inspect_path, trial_trim
from .plan_pack import plan_id
from .prescreen import um
from .reuse_sheet import job_bytes
from .temperature_compare import Protocol, Reading


@dataclass(frozen=True)
class Case:
    identity: str
    title: str
    scene: Setup
    limit: Limit | None = None
    sample: bool = False
    notes: tuple = ()


def linked_case(request, result, goal):
    job, moves, other, sealed = request
    choice = next((r for r in result["choices"] if r["goal"] == goal), None)
    if not choice or not job.plate or goal not in GOALS:
        raise ValidationError("请先选择有架高和总高的方案，或用实量尺寸单独检查。")
    inputs = dict(goal=goal, other_height=other, sealed=sealed, travels=[asdict(t) for t in moves])
    identity = plan_id(job_bytes(job), inputs)
    d = job.dims
    clearance = (um(d["margin"], "预留") + um(d["error"], "偏差")) / 1000
    stroke = max(1., round(float(d["inner"]) + float(d["leg"]) + clearance + 2, 3))
    scene = Setup(job.plate.outline, choice["height_mm"], float(d["thickness"]), float(d["inner"]),
                  stroke, clearance, top_mm=choice["stack_mm"], rear_mm=float(d["leg"]))
    protocol = Protocol(identity, sealed=sealed, air_limit="" if sealed else job.thermal.get("rise", ""),
                        design_w=job.thermal.get("watts", ""))
    notes = []
    if not job.plate.complete:
        notes.append("原板图资料不全，板背和孔口仍需核实。")
    if result["blockers"] or result["missing"]:
        notes.append("原方案有阻断或补量项，局部路径结论不能撤销原限制。")
    return Case(identity, job.shell + " · " + GOALS[goal], scene, notes=tuple(notes)), protocol


def demo_case(goal="margin", *, sealed=False):
    job, moves, other = demo_job()
    plan = plan_job(job, moves, other_height=other, sealed=sealed)
    case, protocol = linked_case((job, moves, other, sealed), plan, goal)
    s = case.scene
    # Exercise geometry is intentionally separate from the measurements.
    components = (Box("左筋", "fixed", -4., 10., 15., 5.2, 6., 2., "演示假设"),
                  Box("限高组件", "board", 23., 23., round(s.height+s.thickness, 3),
                      18., 10., s.top_mm, "演示假设"),
                  Box("板背引脚", "board", 28., 18., round(s.height-s.rear_mm, 3),
                      4., 3., s.rear_mm, "演示假设"),
                  Box("盖内筋", "lid", 50., 38., 21., 5., 7., 6.3, "演示假设"))
    scene = replace(s, stroke=32., boxes=components, checked=("board", "fixed", "lid"))
    return replace(case, scene=scene, sample=True, limit=Limit("左筋", "x+", 2.5, 3.)), protocol


def demo_lid_case():
    """Separate practice part: the lip touches the connector for just 0.325 mm."""
    title = "合盖练习 · 折边碰接口"
    boxes = (Box("折边", "lid", 68., 12., 5., 6., 6., .2, "演示假设"),
             Box("J1", "board", 65., 12., 9.177, 5., 6., .125, "演示假设"),
             Box("接口座", "board", 61., 12., 7.6, 5., 6., 1.577, "演示假设"),
             Box("盖侧壁", "lid", 73., 12., 5.2, 1., 6., 22.1, "演示假设"))
    scene = Setup(((0., 0.), (66., 0.), (66., 56.), (0., 56.)), 6., 1.6, 27.3, 30., .7,
                  boxes, ("board", "fixed", "lid"))
    code = plan_id(title.encode("utf-8"), dict(example=asdict(scene)))
    return Case(code, title, scene, Limit("折边", "x-", 3., 3.), sample=True,
                notes=("点「就位」看终点，再点「定位首触」检查合盖中途。此例只演示几何干涉。",))


def demo_readings(protocol):
    """Only called on explicit request. These six temperatures are arithmetic examples."""
    p = replace(protocol, sample=True, confirmed=True, accuracy="0.5", ambient_band="2")
    rows = tuple(Reading(group=key[0], run=key[1], condition="固定负载", power=p.design_w or "18",
                         ambient=room, surface=skin, stable="是", point="上盖中心",
                         minutes="40", attitude="水平", unit="演示盒",
                         inlet="" if p.sealed else "27", outlet="" if p.sealed else outlet)
                 for key, room, skin, outlet in (("A1", "23", "41", "39"), ("A2", "24", "44", "40"),
                                                  ("A3", "23", "42", "38"), ("B1", "24", "37", "35"),
                                                  ("B2", "24", "38", "38"), ("B3", "25", "37", "34")))
    return p, rows


def evaluate(case, amount=None):
    before = inspect_path(case.scene)
    suggested = find_trim(case.scene, case.limit)
    selected = suggested if amount is None else amount
    alternative = trial_trim(case.scene, case.limit, selected) if selected is not None else None
    after = inspect_path(alternative) if alternative else None
    return dict(identity=case.identity, sample=case.sample, before=before, suggested_mm=suggested,
                selected_mm=selected, after=after, production_ready=False)


def manual_case(title, width, depth, height, thickness, inner, clearance, *, plate=None,
                top=None, rear=None):
    """Start from calipers alone, or keep the actual asymmetric board outline."""
    if plate is None:
        if not all(type(x) in (float, int) and .001 <= x <= 5000 for x in (width, depth)):
            raise ValidationError("矩形板的实际宽、深限 0.001 至 5000 mm。")
        points = ((0., 0.), (width, 0.), (width, depth), (0., depth))
    else:
        points = plate.outline
    stroke = round(inner + (rear or 0) + clearance + 3, 3)
    initial = Setup(points, height, thickness, inner, stroke, clearance, top_mm=top, rear_mm=rear)
    inspect_path(initial)
    notes = (("沿用所读板框，架高与筋位为另填尺寸。" if plate else
              "手量矩形板，不含缺口、孔槽和板背焊盘资料。"),)
    code = plan_id(title.encode("utf-8"), dict(measured=asdict(initial)))
    return Case(code, title, initial, notes=notes)


def case_bytes(case):
    if (not isinstance(case, Case) or type(case.sample) is not bool
            or not isinstance(case.identity, str) or not re.fullmatch(r"HS-[0-9A-F]{16}", case.identity)
            or not isinstance(case.title, str) or not case.title.strip() or len(case.title)>96
            or not case.title.isprintable() or len(case.notes)>8 or any(
                not isinstance(n, str) or not n.isprintable() or len(n)>200 for n in case.notes)):
        raise ValidationError("请核对装入记录的名称、编号、说明与演示标记。")
    inspect_path(case.scene)
    if case.limit is not None:
        trial_trim(case.scene, case.limit, .001)
    return json.dumps(dict(schema="hesun-insertion/1", **asdict(case)),
                      ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2).encode("utf-8")


def read_case(raw):
    """Only the measurements and the explicit editable end are read, never a prior conclusion."""
    if len(raw) > 256_000:
        raise ValidationError("装入记录大于 256 KB，请选择装入输入 JSON。")
    data = read_object(raw, "装入记录")
    try:
        if data.pop("schema") != "hesun-insertion/1":
            raise ValidationError("请选择合榫的装入输入记录。")
        src = data.pop("scene")
        for key in ("outline", "boxes", "checked"):
            if not isinstance(src[key], list):
                raise ValidationError("请核对板框、包络和三项确认。")
        if not isinstance(data["notes"], list) or any(not isinstance(p, list) for p in src["outline"]):
            raise ValidationError("板框坐标或复核说明格式有误。")
        outline = tuple(tuple(p) for p in src.pop("outline"))
        boxes = tuple(Box(**b) for b in src.pop("boxes"))
        scene = Setup(outline=outline, boxes=boxes, checked=tuple(src.pop("checked")), **src)
        limit = data.pop("limit")
        case = Case(**data, scene=scene, limit=None if limit is None else Limit(**limit))
        case = replace(case, notes=tuple(case.notes))
        case_bytes(case)
        return case
    except ValidationError:
        raise
    except (KeyError, TypeError, AttributeError, OverflowError, ValueError, RecursionError) as exc:
        raise ValidationError("装入记录的字段或单位有误，请使用完整的合榫装入输入 JSON。") from exc
