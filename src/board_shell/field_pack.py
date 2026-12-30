"""Append-only, independently replayable checks. Never write to an input directory."""
from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .core import ValidationError
from .field_check import case_bytes, evaluate, read_case
from .field_drawing import trim_dxf
from .field_report import path_page, temperature_page
from .temperature_compare import read_sheet, sheet_bytes, compare_rises
from .input_guard import read_object
from .insertion import inspect_path, trial_trim


def _dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, indent=2).encode("utf-8")


def _path_files(case, adopt):
    source = case_bytes(case)
    case = read_case(source)
    result = evaluate(case, adopt)
    files = {"装入输入.json": source}
    changed = None
    if adopt is not None:
        if (result["before"]["status"] != "blocked" or result["before"]["missing"] or
                not result["after"] or result["after"]["status"] != "clear"):
            raise ValidationError("只可另存已解决所列阻挡、资料齐全的单端试改。原件未动。")
        trial = trial_trim(case.scene, case.limit, adopt)
        revised = tuple(replace(b, source="试算退让，按原尺寸复量") if b.name == case.limit.name
                        else b for b in trial.boxes)
        changed = replace(case, limit=None, scene=replace(trial, boxes=revised))
        output = case_bytes(changed)
        checked = read_case(output)
        if checked != changed or inspect_path(checked.scene) != result["after"]:
            raise ValidationError("试改尺寸与回读结果不符。")
        files["试改输入.json"] = output
        files["局部退让.dxf"] = trim_dxf(case, checked, adopt)
    files["装入复查.html"] = path_page(case, result, changed)
    files["复算.json"] = _dump(dict(schema="hesun-field/1", kind="path", adopt=adopt, result=result))
    return result, files


def _file(folder, name, size):
    path = folder/name
    if (not path.is_file() or path.is_symlink() or
            getattr(path.lstat(), "st_file_attributes", 0) & 0x400 or path.stat().st_size > size):
        raise ValidationError(f"{name} 缺失、过大或为外部链接。")
    return path.read_bytes()


def _verify(folder, files):
    for name, value in files.items():
        if _file(folder, name, len(value)) != value:
            raise ValidationError(f"{name} 与输入复算结果不一致。请保留原文件，另建目录导出。")
    if any(p.name not in files and (p.name in ("试改输入.json", "装入输入.json", "温升记录.csv")
                                    or p.suffix.lower() in (".dxf", ".stl", ".html")) for p in folder.iterdir()):
        raise ValidationError("此目录混入了另一份图纸或报告，请隔离保存后再复核。")


def replay(folder):
    folder = Path(folder)
    try:
        data = read_object(_file(folder, "复算.json", 6_000_000), "复算记录")
        if data.get("schema") != "hesun-field/1":
            raise ValidationError("请选择合榫的试装复查或温升对照目录。")
        if data.get("kind") == "path":
            case = read_case(_file(folder, "装入输入.json", 256_000))
            result, files = _path_files(case, data.get("adopt"))
        elif data.get("kind") == "temperature":
            protocol, rows = read_sheet(_file(folder, "温升记录.csv", 65536))
            protocol = replace(protocol, confirmed=data.get("confirmed"))
            result, files = _heat_files(protocol, rows)
        else:
            raise ValidationError("不认识此复算记录。")
        _verify(folder, files)
        return result
    except OSError as exc:
        raise ValidationError("报告读取失败，请检查目录和文件。") from exc


def _publish(dest, result, files):
    path = Path(dest)
    if os.path.lexists(path):
        raise ValidationError("该位置已有资料，请另选尚不存在的目录。")
    parent = path.parent.resolve(strict=True)
    with TemporaryDirectory(dir=parent, prefix="hesun-field-") as folder:
        staged = Path(folder) / "data"
        staged.mkdir()
        for name, value in files.items():
            (staged/name).write_bytes(value)
        if replay(staged) != result or os.path.lexists(path):
            raise ValidationError("复算不符或目标已被占用，未覆盖文件。")
        staged.rename(path)
    return result


def export_path(case, dest, *, adopt=None):
    return _publish(dest, *_path_files(case, adopt))


def _heat_files(protocol, readings):
    rows = tuple(readings)
    result = compare_rises(protocol, rows)
    files = {"温升记录.csv": sheet_bytes(protocol, rows),
             "温升对照.html": temperature_page(protocol, rows, result),
             "复算.json": _dump(dict(schema="hesun-field/1", kind="temperature",
                                    confirmed=protocol.confirmed, result=result))}
    return result, files


def export_temperatures(protocol, readings, dest):
    return _publish(dest, *_heat_files(protocol, readings))
