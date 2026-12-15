"""Write fresh, independently replayable print trials into new directories only."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile

from .core import ValidationError
from .input_guard import read_object, check_destination
from .stl import read_stl
from .trial import Hole
from .trial_link import design, verify
from .trial_report import report_html


def _repeat(part, r):
    if r.get("schema") != "board-shell/trial-1":
        raise ValidationError("请选择本工具导出的 trial.json。")
    try:
        if r["mode"] == "crop":
            trial = design(part, "crop", **r["settings"])
        else:
            manual = [Hole(h["label"], *h["uv_mm"], h["diameter_mm"])
                      for h in r["holes"] if h["origin"] == "manual"]
            trial = design(part, r["mode"], r["selected"], manual, **r["settings"])
    except (TypeError, KeyError, IndexError) as exc:
        raise ValidationError("试打参数不完整或与本版不符，请重新生成。") from exc
    from .replay_guard import same_geometry
    if not same_geometry(trial.report,r):
        raise ValidationError("重算的试件、参数或关联证据不一致，未沿用旧结果。")
    return trial


def replay(part, metadata):
    path = Path(metadata)
    if path.stat().st_size > 4*1024**2:
        raise ValidationError("试打记录过大。")
    return _repeat(part, read_object(path.read_bytes(), "试打记录"))


def save(part, trial, destination, guard=None):
    target = Path(destination).absolute()
    sources = [part.path] if part else []
    if part and part.reference:
        sources.extend(path for path,_ in part.reference.files)
        if part.reference.project:
            sources.append(part.reference.project[0])
    check_destination(target, sources)
    if os.path.lexists(target):
        raise ValidationError("请指定全新的输出目录，未替换已有试件。")
    if guard:
        guard()
    if hashlib.sha256(trial.data).hexdigest() != trial.report["sha256"]:
        raise ValidationError("试件预览数据已改变，请重新生成。")
    fresh = _repeat(part, trial.report)
    r = fresh.report
    prefix = "upright-" if r["mode"] == "upright" else "skeleton-"
    filename = "source-crop.stl" if r["mode"] == "crop" else prefix+r["shape"]+".stl"
    names = dict(stl=filename, json="trial.json", html="试打核验单.html")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".trial-", dir=target.parent) as td:
        staging = Path(td)/"result"
        staging.mkdir()
        (staging/filename).write_bytes(fresh.data)
        actual = read_stl(staging/filename, "mm")
        if actual["source_sha256"] != r["sha256"] or actual["quality"]["status"] != "topology-clean":
            raise ValidationError("落盘 STL 与预览不一致，请检查存储位置。")
        (staging/names["json"]).write_text(json.dumps(r, indent=2, ensure_ascii=False, allow_nan=False), "utf-8")
        (staging/names["html"]).write_text(report_html(fresh, filename), "utf-8")
        verify(part)
        if guard:
            guard()
        if os.path.lexists(target):
            raise ValidationError("输出目录已存在，未替换已有试件。")
        staging.rename(target)
    return {key:target/name for key,name in names.items()}
