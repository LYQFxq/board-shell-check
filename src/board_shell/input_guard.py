"""Shared read-only boundaries for native reads and local write destinations."""
import json
import math
from pathlib import Path

from .core import ValidationError

ASSOCIATED_DIRS = ("pcb", "sch", "panel", "block", "footprint", "symbol", "device", "library", "libraries")


def read_object(raw, label):
    """Don't accept a last-key-wins edit of a dimension or an infinite coordinate."""
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValidationError(f"{label}字段 {key!r} 重复，请只保留一处有效设置。")
            obj[key] = value
        return obj

    def finite(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValidationError(f"{label}含非有限数字，请检查尺寸和坐标。")
        return value

    try:
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                         parse_float=finite, parse_constant=finite)
    except ValidationError:
        raise
    except (ValueError, RecursionError):
        raise ValidationError(f"{label}需要格式正确的 UTF-8 JSON 对象。") from None
    if not isinstance(obj, dict):
        raise ValidationError(f"{label}最外层必须是 JSON 对象。")
    return obj


def check_destination(target_dir, source_paths, filenames=()):
    """Reject collisions before making even a staging or runtime directory."""
    target = Path(target_dir).resolve()
    destinations = {(target / name).resolve() for name in filenames}
    for value in source_paths:
        if not value:
            continue
        source = Path(value).resolve()
        if source in destinations or source == target:
            raise ValidationError("输出与原始输入文件重名，请选择单独的报告目录。")
        if source.suffix.lower() == ".eprj3" and target.is_relative_to(source.parent):
            parts = target.relative_to(source.parent).parts
            if parts and parts[0].casefold() in ASSOCIATED_DIRS:
                raise ValidationError("输出位置在 EDA 工程关联目录内，请改选工程外的独立目录。")
