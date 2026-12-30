"""Generate separate cold-fitting gauges. No model is a production component."""
from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import math
import os
from tempfile import TemporaryDirectory

from .assembly_choices import GOALS, changed_job, plan_job
from .core import ValidationError
from .precheck_report import _paper
from .retro_print import circle, solid
from .reuse_sheet import job_bytes, load_job
from .input_guard import read_object
from .joint_plan import Travel
from .plan_guard import audit_changes
from .plan_report import page
from .trial_pack import template
from .stl import mesh_issue, read_stl, slice_stl


def _maps(trial, choice):
    thickness = float(trial.dims["thickness"])
    x0, y0 = map(min, zip(*trial.plate.outline))
    edge = [(x-x0, y-y0) for x, y in trial.plate.outline]
    bores = [(x-x0, y-y0, d) for x, y, d in trial.plate.holes]
    bores.extend((s.x-x0, s.y-y0, s.d) for s in trial.spots if not s.mounted)
    if (len(bores) > 24 or min((d for x, y, d in bores), default=1.) < .4 or
            max(max(x, y) for x, y in edge) > 400):
        raise ValidationError("试片限长宽 400 mm、24 个孔且孔径至少 0.4 mm。请按纸样分区复量。")
    if not all(.4 <= value <= 100 for value in (thickness, choice["height_mm"], choice["stack_mm"])):
        raise ValidationError("板厚、总架高或组件总高超出试块范围 0.4 至 100 mm。")
    yield "support-map", [edge]+[circle(*t) for t in bores], thickness, bores
    yield "spacer-gauge", [[(0, 0), (12, 0), (12, 12), (0, 12)]], choice["height_mm"], ()
    yield "stack-gauge", [[(0, 0), (16, 0), (16, 10), (0, 10)]], choice["stack_mm"], ()


def _gauges(trial, choice, parent):
    files = {}
    with TemporaryDirectory(dir=parent) as check:
        for name, rings, height, bores in _maps(trial, choice):
            blob = solid(rings, height)
            path = Path(check)/(name+".stl")
            path.write_bytes(blob)
            mesh = read_stl(path, "mm")
            problem = mesh_issue(mesh["quality"])
            if problem or abs(mesh["bounds_mm"]["max"][2] - height) > .001:
                raise ValidationError(problem or "试件高度回读不符。")
            if bores:
                holes = slice_stl(mesh, "z", height/2)["holes"]
                if len(bores) != len(holes) or any(not any(
                        math.dist((a, b), (h["x"], h["y"])) < .01 and abs(d-h["diameter"]) < .01
                        for h in holes) for a, b, d in bores):
                    raise ValidationError("试片截面孔位或孔径与输入不符，请按纸样复量。")
            files[path.name] = blob
    return files


def _build(job, travels, parent, *, goal, other_height, sealed):
    if goal not in GOALS:
        raise ValidationError("请选择少改动、留余量或散热片空间。")
    files = {"原始预检.json": job_bytes(job)}
    result = plan_job(job, travels, other_height=other_height, sealed=sealed)
    choice = next((r for r in result["choices"] if r["goal"] == goal), None)
    result.update(selected=goal, gauge_note="", physical="pending", changes_review=None)
    if choice and result["can_export_gauge"]:
        if sealed or result["blockers"] or result["missing"]:
            raise ValidationError("改动复核未通过。工况不支持导出试件。")
        files["试装预检.json"] = job_bytes(changed_job(job, choice))
        with TemporaryDirectory(dir=parent) as folder:
            # Re-read the exact bytes that will go to the operator, including
            # their individual record checksums. A failed review publishes nothing.
            for filename, blob in files.items():
                (Path(folder)/filename).write_bytes(blob)
            original = load_job(Path(folder)/"原始预检.json")
            trial = load_job(Path(folder)/"试装预检.json")
        if original != job:
            raise ValidationError("改动复核未通过。原始预检在计算期间发生变化。")
        result["changes_review"] = audit_changes(original, trial, choice, travels, other_height)
        paper = _paper(trial)
        if paper:
            files["支点纸样.html"] = paper
        try:
            files.update(_gauges(trial, choice, parent))
        except ValidationError as e:
            result["gauge_note"] = str(e)
            result["can_export_gauge"] = False
    inputs = dict(goal=goal, other_height=other_height, sealed=sealed,
                  travels=[asdict(t) for t in travels])
    result["identity"] = plan_id(files["原始预检.json"], inputs)
    if result["can_export_gauge"]:
        files["待测记录.csv"] = template(result["identity"])
    files["方案对比.html"] = page(job, result, files)
    hashes = {name: sha256(blob).hexdigest() for name, blob in files.items()}
    files["plan.json"] = _dump(dict(schema="hesun-plan/1", inputs=inputs, result=result, files=hashes))
    return result, files


def plan_id(record_bytes, inputs):
    """Same identifier for the gauge pack, the insertion study and the temperature sheet."""
    return "HS-" + sha256(record_bytes + _dump(inputs)).hexdigest()[:16].upper()


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      indent=2).encode("utf-8")


def _ordinary(folder, name, maximum):
    path = folder/name
    if path.is_symlink() or not path.is_file() or path.stat().st_size > maximum:
        raise ValidationError(f"{name} 缺失、过大或为外部链接。")
    return path


def replay_plan(folder):
    """Recompute from the original snapshot. Never follow filenames from a report."""
    folder = Path(folder).resolve(strict=True)
    try:
        data = read_object(_ordinary(folder, "plan.json", 600000).read_bytes(), "方案记录")
        if data.get("schema") != "hesun-plan/1":
            raise ValidationError("请选择本版的方案对比目录。")
        raw = data["inputs"]
        if not isinstance(raw["travels"], list) or len(raw["travels"]) > 2:
            raise ValidationError("复算行程数量不符。")
        travels = tuple(Travel(**t) for t in raw["travels"])
        job = load_job(_ordinary(folder, "原始预检.json", 12000000))
        with TemporaryDirectory() as tmp:
            result, files = _build(job, travels, Path(tmp), goal=raw["goal"],
                                   other_height=raw["other_height"], sealed=raw["sealed"])
        for name, blob in files.items():
            if _ordinary(folder, name, len(blob)).read_bytes() != blob:
                raise ValidationError(f"{name} 与原始输入复算结果不符，请重新导出。")
        if any(f.name not in files and (f.suffix.lower() == ".stl" or
               f.name in ("试装预检.json", "支点纸样.html")) for f in folder.iterdir()):
            raise ValidationError("当前目录混有其他试件，请隔离保管后再复核。")
        return result
    except ValidationError:
        raise
    except (KeyError, TypeError, OverflowError, ValueError, RecursionError) as err:
        raise ValidationError("复核记录有误，请从原始输入重新导出。") from err


def export_plan(job, travels, folder, *, goal="margin", other_height=None, sealed=False):
    dest = Path(folder)
    if os.path.lexists(dest):
        raise ValidationError("目标已存在，请选择新目录，原有试装资料保持不变。")
    parent = dest.parent.resolve(strict=True)
    with TemporaryDirectory(dir=parent, prefix="hesun-plan-") as name:
        stage = Path(name)/"data"
        stage.mkdir()
        result, files = _build(job, travels, stage, goal=goal, other_height=other_height, sealed=sealed)
        for key, blob in files.items():
            (stage/key).write_bytes(blob)
        if os.path.lexists(dest):
            raise ValidationError("目标已被占用，请改选新目录。")
        stage.rename(dest)
    return result
