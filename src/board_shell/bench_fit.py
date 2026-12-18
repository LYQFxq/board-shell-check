"""Three independent refits. Nominal model data never count as observations."""
from copy import deepcopy
from math import isclose
from pathlib import Path
import unicodedata

from .core import ValidationError
from .input_guard import read_object
from .module_library import val
from .service_project import fingerprint

EDGES = ("左", "右", "下", "上")
ACTIONS = ("wire", "drive", "return")
RESULTS = {"": "未试", "yes": "顺利", "no": "受阻"}
HEAD = ("batch", "material", "gauge")
NAMES = ("批次 / 样件号", "材料", "量具")
LEGACY = ["X0 配 A", "X0 配 B", "X2 配 B", "X2 配 A", "X1 配 B", "X1 配 A", "G29 / C4", "G26 / C4"]


def blank():
    return dict(batch="", material="", gauge="", boards={k: dict(
        error="", note="", seated=False, readings=[[""]*4 for _ in range(3)],
        actions={a: "" for a in ACTIONS}) for k in "AB"})


def _fields(data, names):
    if not isinstance(data, dict) or set(data) != set(names):
        raise ValidationError("实测记录的字段不完整或含未知项。")


def _text(x, n=80):
    if not isinstance(x, str) or len(x) > n or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in x):
        raise ValidationError(f"记录需为不超过 {n} 字的单行文字。")
    return x.strip()


def _matrix(m, columns):
    if not (isinstance(m, list) and len(m) == 3 and
            all(isinstance(row, list) and len(row) == columns for row in m)):
        raise ValidationError("需保留三次独立定位的完整读数栏。")
    return [[_text(x, 24) for x in row] for row in m]


def _bounds(values, error, target):
    lo, hi = round(min(values)-error, 9), round(max(values)+error, 9)
    state = "满足" if lo >= target else "不足" if hi < target else "待复测"
    return dict(state=state, low=lo, high=hi)


def inspect(report, form):
    """Keep raw readings editable, with a separate conservative assessment."""
    _fields(form, blank())
    _fields(form["boards"], "AB")
    missing = [label for k, label in zip(HEAD, NAMES) if not _text(form[k])]
    results = {}
    for k, entry in form["boards"].items():
        _fields(entry, blank()["boards"][k])
        _fields(entry["actions"], ACTIONS)
        if not isinstance(entry["seated"], bool) or any(_text(v, 3) not in RESULTS or v != v.strip()
                                                      for v in entry["actions"].values()):
            raise ValidationError("请明确定位及各项操作试配状态。")
        _text(entry["note"], 160)
        err = _text(entry["error"], 24)
        error = val(err, "合成误差上限 E", .000001, 120) if err else None
        rows = _matrix(entry["readings"], 4)
        minima = []
        for row in rows:
            nums = [val(x, f"{k} 版投影余量", -10000, 10000) for x in row if x]
            minima.append(min(nums) if len(nums) == 4 else None)
        data = dict(minima=minima, state="未测", reason="每次重新定位后填写四边余量")
        if any(any(row) for row in rows):
            need = (["三次读数"] if None in minima else []) + missing
            need += [] if error else ["误差 E"]
            need += [] if entry["seated"] else ["定位确认"]
            if need:
                data.update(state="待补", reason="、".join(need))
            else:
                data.update(_bounds(minima, error, report["required"]), reason="含误差 E 的最小余量范围")
        acts = entry["actions"]
        data["trial"] = ("受阻" if "no" in acts.values() else "未试" if not any(acts.values())
                         else "待补" if "" in acts.values() or missing or not entry["seated"]
                         else "待核尺寸" if not report["settings"]["confirmed"] else "已试顺利")
        results[k] = data
    return results


def operation_key(report):
    settings = {k: v for k, v in report["settings"].items()
                if k != "confirmed" and (not k.startswith("rib_") or report["settings"]["rib"])}
    return fingerprint([report["basis"], settings])


def rebase(previous, current, form):
    """Carry only applicable observations. Never transfer across another board/shell."""
    if previous["basis"] != current["basis"] or previous["trial_sha256"] != current["trial_sha256"]:
        return blank()
    result = deepcopy(form)
    if operation_key(previous) != operation_key(current):
        for e in result["boards"].values():
            e["actions"] = {a: "" for a in ACTIONS}
    return result


def legacy_reference(path, report):
    """Compare like-sized X1/X2 windows only. No shared fixture identity."""
    p = Path(path)
    if p.stat().st_size > 128*1024:
        raise ValidationError("旧表文件过大。")
    d = read_object(p.read_bytes(), "0.9.1 离线记录")
    _fields(d, ("schema", "fields", "names", "model"))
    if (d["schema"] != "bsc-fit-091/1" or d["names"] != LEGACY
            or not isinstance(d["fields"], list) or len(d["fields"]) != 3
            or not isinstance(d["model"], list) or len(d["model"]) != 8):
        raise ValidationError("请选择 0.9.1 离线表导出的原始 JSON。")
    match = next((i for i, w in [(2, [33.96, 7.6, 49.12, 25.4]), (4, [34.26, 7.6, 48.82, 25.4])]
                  if all(isclose(a, b, abs_tol=1e-6) for a, b in zip(w, report["window"]))), None)
    if match is None:
        raise ValidationError("当前前窗尺寸与 X1、X2 均不同，不能引用旧表。")
    lines = ["旧骨架对照 · 仅供参考，未写入本次试件", " / ".join(_text(x, 160) or "未填" for x in d["fields"])]
    for i in (match+1, match):
        row = d["model"][i]
        _fields(row, ("gate", "err", "photo", "num", "measures"))
        values = []
        for r in _matrix(row["measures"], 9):
            if not all(r):
                continue
            a, b, c, l, u, z1, z2, z3, z4 = [val(x, "骨架读数", 0, 120) for x in r]
            if not (a <= 10 and b < c <= 80 and l < u <= 84 and 0 < z1 < z2 < 40 and 0 < z3 < z4 < 40):
                raise ValidationError("旧骨架读数的基准、上下或左右顺序不符。")
            values.append(min(a+b-l, u-a-c, z3-z1, z2-z4))
        label = "未确认定位" if row["gate"] != "yes" else "读数未齐"
        if len(values) == 3 and row["gate"] == "yes" and _text(row["err"], 24):
            bounds = _bounds(values, val(row["err"], "误差 E", .000001, 120), report["required"])
            label = f'{bounds["low"]:.3f} 至 {bounds["high"]:.3f} mm'
        lines.append(f"{LEGACY[i]}    {len(values)}/3    {label}")
    return "\n".join(lines)
