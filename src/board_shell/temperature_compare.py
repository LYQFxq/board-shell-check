"""Paired, ambient-corrected observations. Never infer a result from a missing reading."""
from __future__ import annotations

import csv
from dataclasses import astuple, dataclass, replace
import io
from decimal import Decimal
import re

from .core import ValidationError


@dataclass(frozen=True)
class Protocol:
    identity: str
    sealed: bool = False
    ambient_band: str = ""
    accuracy: str = ""
    confirmed: bool = False
    sample: bool = False
    air_limit: str = ""
    design_w: str = ""


@dataclass(frozen=True)
class Reading:
    # The first 15 fields map to the original 0.15.1 form after its plan number.
    group: str
    run: str
    condition: str = ""
    power: str = ""
    ambient: str = ""
    inlet: str = ""
    outlet: str = ""
    surface: str = ""
    spacer: str = ""
    clearance: str = ""
    bottom: str = ""
    holes: str = ""
    aligned: str = ""
    closed: str = ""
    stable: str = ""
    point: str = ""
    minutes: str = ""
    attitude: str = ""
    unit: str = ""

    @property
    def label(self):
        return self.group + self.run


KEYS = tuple((g, i) for g in ("A", "B") for i in ("1", "2", "3"))


def blank_rows():
    return tuple(Reading(g, i) for g, i in KEYS)


def _num(value, label, low, high, *, positive=False):
    if value == "":
        return None
    if not isinstance(value, str) or not re.fullmatch(r"-?(?:[0-9]{1,7}(?:\.[0-9]{0,6})?|\.[0-9]{1,6})", value):
        raise ValidationError(f"{label} 请填普通数字，最多六位小数。未知项留空。")
    x = Decimal(value)
    if not low <= x <= high or (positive and x <= 0):
        raise ValidationError(f"{label} 超出范围，请核对数值、正负和单位。")
    return x


def _metric(values, error):
    a, b = values[:3], values[3:]
    delta = [y - x for x, y in zip(a, b)]
    # B and A each subtract two readings. Worst case for four absolute errors.
    bound = 4*error if error is not None else None
    if min(delta) < 0 < max(delta):
        verdict = "mixed"
    elif bound is None:
        verdict = "readings"
    elif max(delta) < -bound:
        verdict = "lower"
    elif min(delta) > bound:
        verdict = "higher"
    else:
        verdict = "uncertain"
    return dict(mean_a_k=float(sum(a)/3), mean_b_k=float(sum(b)/3),
                mean_delta_k=float(sum(delta)/3), differences_k=list(map(float, delta)),
                peak_a_k=float(max(a)), peak_b_k=float(max(b)), values_k=list(map(float, values)),
                verdict=verdict, error_bound_k=None if bound is None else float(bound))


TEXT = {"unit": "样机", "condition": "工况", "attitude": "安装方向", "point": "表面测点"}
FLAGS = {"stable": "读数稳定", "closed": "闭盖无挤压", "aligned": "接口对齐", "holes": "孔位合适"}
NUMERIC = {"power": ("发热 W", 0, 100000), "minutes": ("时长 min", 0, 100000),
           "spacer": ("隔套高", 0, 1000), "clearance": ("最小净距", 0, 10000),
           "bottom": ("底隙", 0, 10000)}
for _key, _tag in (("ambient", "环境"), ("surface", "表面"), ("inlet", "进风"), ("outlet", "出风")):
    NUMERIC[_key] = (_tag + " ℃", Decimal("-273.15"), 1000)


def _validate(protocol, readings):
    if (not isinstance(protocol, Protocol) or not isinstance(protocol.identity, str)
            or not re.fullmatch(r"HS-(?:[A-F0-9]{16}|[a-f0-9]{14})", protocol.identity)
            or not all(type(v) is bool for v in (protocol.sample, protocol.sealed, protocol.confirmed))):
        raise ValidationError("方案编号或复测设置无效。")
    rows = list(readings)
    if len(rows) != 6 or not all(isinstance(r, Reading) and (r.group, r.run) in KEYS for r in rows):
        raise ValidationError("需要 A1 到 B3 六行固定编号。")
    rows.sort(key=lambda row: row.label)
    if [(r.group, r.run) for r in rows] != list(KEYS):
        raise ValidationError("请保留 A、B 两组各 1～3 次读数，不能重复序次。")
    values = []
    for row in rows:
        for key, label in TEXT.items():
            value = getattr(row, key)
            if (not isinstance(value, str) or not value.isprintable() or len(value) > 48
                    or value.strip() != value or value.startswith(("=", "+", "-", "@"))):
                raise ValidationError(f"{row.label} {label}限 48 字。请去掉公式前缀、首尾空格或换行。")
        for key, label in FLAGS.items():
            if getattr(row, key) not in ("", "是", "否"):
                raise ValidationError(f"{row.label} {label}请选是、否或留空。")
        values.append({key: _num(getattr(row, key), row.label+" "+label, low, high,
                                 positive=key in ("power", "minutes", "spacer"))
                       for key, (label, low, high) in NUMERIC.items()})
    return rows, values


def _matched(rows, values, band, confirmed):
    pending, flags = [], []
    if not confirmed:
        pending.append("确认同一板壳、负载、测量方法，每轮独立复测")
    if band is None:
        pending.append("填写允许的环境温度跨度")
    for k, label in (("unit", "样机"), ("condition", "工况"), ("power", "发热"),
                     ("attitude", "安装方向"), ("minutes", "时长")):
        group = [getattr(r, k) if k in TEXT else v[k] for r, v in zip(rows, values)]
        missing = "、".join(r.label for r, x in zip(rows, group) if not x)
        if missing:
            pending.append(missing + " 缺" + label)
        if len({x for x in group if x}) > 1:
            first = next(i for i, x in enumerate(group) if x)
            other = "、".join(r.label for r, x in zip(rows, group) if x and x != group[first])
            flags.append(f"{other} 的{label}与 {rows[first].label} 不同")
    room = [(v["ambient"], r.label) for r, v in zip(rows, values) if v["ambient"] is not None]
    missing = "、".join(r.label for r, v in zip(rows, values) if v["ambient"] is None)
    if missing:
        pending.append(missing+" 缺环境温度")
    spread = max(room)[0] - min(room)[0] if len(room) >= 2 else None
    if spread is not None and band is not None and spread > band:
        flags.append(f"{min(room)[1]} 至 {max(room)[1]} 环境相差 {spread:f} ℃，超过允许的 {band:f} ℃")
    for r in rows:
        if not r.stable:
            pending.append(f"{r.label} 未确认稳定")
        for key, name in FLAGS.items():
            if getattr(r, key) == "否":
                flags.append(f"{r.label} 的「{name}」为否，先复查")
    return pending, flags, spread


def _series(rows, values, a, b, label, shared_ok, error):
    raw, flags, pending = [], [], []
    for row, v in zip(rows, values):
        if v[a] is None or v[b] is None or (a == "surface" and not row.point):
            pending.append(row.label)
            raw.append(None)
        else:
            delta = v[a] - v[b]
            raw.append(delta)
            if delta < 0:
                flags.append(f"{row.label} {label}为负，请核对测点和读数")
    if a == "surface" and len({r.point for r in rows if r.point}) > 1:
        flags.append("、".join(r.label for r in rows if r.point != rows[0].point)+" 表面测点不同")
    if pending:
        pending = ["、".join(pending) + " 缺" + ("表面测点或温度" if a == "surface" else "进风或出风温度")]
    series = _metric(raw, error) if shared_ok and not (pending or flags) else None
    return series, [None if v is None else float(v) for v in raw], flags, pending


def compare_rises(protocol, readings):
    rows, values = _validate(protocol, readings)
    error = _num(protocol.accuracy, "单次测温误差 ±℃", 0, 100, positive=True)
    band = _num(protocol.ambient_band, "允许的环境跨度 ℃", 0, 100)
    _, limit, design = _design_key(protocol)
    pending, flags, spread = _matched(rows, values, band, protocol.confirmed)
    shared_ok = not pending and not flags
    warnings = []
    if design is not None and any(v["power"] not in (None, design) for v in values):
        warnings.append("记录发热与设计功率不同，未套用原方案的空气温升目标。")
        limit = None
    have_air = any(r.inlet or r.outlet for r in rows)
    have_surface = any(r.surface or r.point for r in rows)
    series = dict(surface=None, air=None)
    raw = dict(surface=[None]*6, air=[None]*6)
    channels = []
    if protocol.sealed or have_surface or not have_air:
        channels.append(("surface", "surface", "ambient", "表面温升"))
    if not protocol.sealed and have_air:
        channels.append(("air", "outlet", "inlet", "空气温升"))
    if protocol.sealed and have_air:
        warnings.append("密闭盒仅比较表面温升，保留进出风原始值但未用于判定。")
    for key, a, b, title in channels:
        series[key], raw[key], problems, lacks = _series(rows, values, a, b, title, shared_ok, error)
        flags.extend(problems)
        pending.extend(lacks)
    if series["air"]:
        air = series["air"]
        air["limit_k"] = None if limit is None else float(limit)
        air["above_limit"] = [r.label for r, v in zip(rows, values)
                              if limit is not None and v["outlet"]-v["inlet"] > limit]
        if air["above_limit"]:
            warnings.append("、".join(air["above_limit"]) + " 空气温升超过输入目标。")
    if any(series.values()):
        status = "partial" if pending or flags else "compared"
    else:
        status = "recheck" if flags else "pending"
    return dict(identity=protocol.identity, **series, raw_k=raw, reasons=flags+pending,
                warnings=warnings, ambient_span_c=None if spread is None else float(spread),
                status=status, sample=protocol.sample, production_ready=False)


EXTRA = ["表面测点", "时长min", "安装方向", "样机编号"]
META = ["壳体", "允许环境跨度℃", "单次误差±℃", "记录类型", "空气温升目标K", "方案发热W"]


def sheet_bytes(protocol, readings):
    from .trial_pack import COLUMNS
    # CSV is an editable transport, never evidence that a human approved the setup.
    readings = tuple(readings)
    compare_rises(protocol, readings)
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(COLUMNS + EXTRA + META)
    tail = ["密闭" if protocol.sealed else "通风", protocol.ambient_band, protocol.accuracy,
            "模拟" if protocol.sample else "用户填写", protocol.air_limit, protocol.design_w]
    for row in sorted(readings, key=lambda r: r.label):
        writer.writerow([protocol.identity, *astuple(row), *tail])
    return out.getvalue().encode("utf-8-sig")


def _design_key(protocol):
    # Spreadsheets may rewrite "18.00" as "18". Compare exact decimals, not
    # rounded floats, and never equate an absent target with an entered one.
    return (protocol.sealed,
            _num(protocol.air_limit, "允许的进出风温升 K", 0, 1000, positive=True),
            _num(protocol.design_w, "方案功率 W", 0, 100000, positive=True))


def read_sheet(raw, expected=None):
    """Load either generation. Cross-check all identities before changing the form."""
    from .trial_pack import COLUMNS
    if len(raw) > 65536:
        raise ValidationError("温升表超过 64 KiB，请使用六行 CSV。")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = raw.decode("gb18030")
        except UnicodeDecodeError as exc:
            raise ValidationError("请另存为 CSV UTF-8。") from exc
    try:
        data = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as exc:
        raise ValidationError("CSV 引号或分隔符不正确，请检查原表。") from exc
    if (len(data) != 7 or data[0] not in (COLUMNS, COLUMNS+EXTRA+META)
            or any(len(r) != len(data[0]) for r in data[1:])):
        raise ValidationError("请保留原表头和 A、B 各三行，每列以逗号分隔。")
    identity = data[1][0]
    if any(row[0] != identity for row in data[1:]) or (expected and identity != expected.identity):
        raise ValidationError("方案编号不符。请核对六行是否都来自当前方案。")
    if data[0] == COLUMNS:
        protocol = replace(expected, confirmed=False) if expected else Protocol(identity)
        cells = [Reading(*r[1:]) for r in data[1:]]
    else:
        meta = data[1][-len(META):]
        shell, span, error, label, target, watts = meta
        if (shell not in ("密闭", "通风") or label not in ("模拟", "用户填写")
                or any(row[-len(META):] != meta for row in data[1:])):
            raise ValidationError("六行的壳体、仪表、工况目标或模拟标记不一致。")
        protocol = Protocol(identity, shell == "密闭", span, error, False, label == "模拟", target, watts)
        if expected and _design_key(expected) != _design_key(protocol):
            raise ValidationError("壳体或原方案的功率、温升目标不符。请重新导出空白表。")
        cells = [Reading(*r[1:-len(META)]) for r in data[1:]]
    compare_rises(protocol, cells)
    return protocol, tuple(sorted(cells, key=lambda r: r.label))
