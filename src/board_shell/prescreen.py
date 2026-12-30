"""Local dimension stack. Axis S always points up from the bottom datum."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re

from .core import ValidationError


@dataclass(frozen=True)
class SizeRow:
    height: float
    top: float | None
    bottom: float
    capacity: float
    reason: str
    washer: float = 0.


@dataclass(frozen=True)
class Options:
    low: float
    high: float | None
    rows: list[SizeRow]
    chosen: SizeRow | None


FIELDS = dict(inner="可用内高", thickness="板厚", stack="组件总高", leg="板背突出",
              head="底面至头顶", margin="每侧预留", error="每侧总偏差", stock="基础架高", washers="加装平垫")


def um(value, label, *, positive=False, signed=False):
    """Reject lossy rounding. Integers in micrometres are used for comparisons."""
    s = str(value).strip()
    if not re.fullmatch(r"[-+]?(?:[0-9]{1,5}(?:\.[0-9]{0,3})?|\.[0-9]{1,3})", s):
        raise ValidationError(f"{label}请填毫米数，最多三位小数。")
    v = int(Decimal(s) * 1000)
    if signed and abs(v) <= 50000000:
        return v
    if not (positive <= v <= 5000000):
        limit = "−50000 至 50000" if signed else ("0.001" if positive else "0") + " 至 5000"
        raise ValidationError(f"{label}请填 {limit} mm。")
    return v


def size_label(row):
    h=f"{row.height:g}"
    base=round(row.height-row.washer,3)
    return f"{h} = {base:g} + {row.washer:g}" if row.washer else h


def stacks(values):
    """Enumerate the entered bases as installed or with one extra washer, in microns."""
    bases=inventory(values.get("stock",""),"基础架高")
    raw=values.get("washers","")
    extras=inventory(raw,"可选平垫") if str(raw).strip() else []
    choices={b:0 for b in bases}
    for washer in extras:
        for b in bases:
            if b+washer>5000000:
                raise ValidationError("垫片与基础架高之和不能超过 5000 mm。")
            choices.setdefault(b+washer,washer)
    if len(choices)>100:
        raise ValidationError("合计超过 100 种架高，请缩小基础件或平垫库存范围。")
    return sorted(choices.items())


def size_options(values):
    """Test both clearances at each installed height before selecting stock."""
    reverse = not str(values.get("stack", "")).strip()
    h, t, a, p, b, m, e = (0 if k=="stack" and reverse else
                          um(values.get(k,""), FIELDS[k], positive=k in ("inner","thickness"))
                          for k in ("inner","thickness","stack","leg","head","margin","error"))
    stock = stacks(values)
    lo, hi = p+b+m+e, h-t-a-m-e
    rows = []
    usable = []
    for s,washer in stock:
        if reverse:
            cap = h-t-s-m-e
            reason = "下方不足" if s<lo else "上方不足" if cap<=0 else "待核总高"
            row = SizeRow(s/1000, None, (s-p-b-e)/1000, cap/1000, reason, washer/1000)
            rows.append(row)
            if s>=lo and cap>0:
                usable.append((cap, -s, row))
            continue
        top, bottom = h-t-s-a-e, s-p-b-e
        status = ("两侧不足" if bottom < m and top < m else "下方不足" if bottom < m
                  else "上方不足" if top < m else "可试装")
        row = SizeRow(s/1000, top/1000, bottom/1000, (h-t-s-m-e)/1000, status, washer/1000)
        rows.append(row)
        if lo <= s <= hi:
            usable.append((min(top, bottom), -s, row))
    return Options(lo/1000, None if reverse else hi/1000, rows, max(usable)[-1] if usable else None)




@dataclass(frozen=True)
class Pairing:
    options: Options
    chosen: SizeRow | None
    limit: float | None
    by_height: dict
    max_head: float | None
    min_inner: float | None


def inventory(text, label):
    raw=re.split(r"\s*[,，、;；]\s*|\s+", str(text).strip())
    if not 1<=len(raw)<=20 or "" in raw:
        raise ValidationError(f"{label}需 1 至 20 档，以空格或逗号分隔。")
    return sorted({um(s,label,positive=True) for s in raw})


def pair_options(values, installed=""):
    """Fixed height below the bare sink is excluded from every purchasable height."""
    opts=size_options(values)
    chosen=opts.chosen
    if str(installed).strip():
        height=um(installed,"选用架高",positive=True)/1000
        chosen=next((r for r in opts.rows if r.height==height and r.reason in ("可试装","待核总高")),None)
        if chosen is None:
            raise ValidationError("已选的总架高不在可用范围内，请重新选择。")
    base=values.get("base","")
    sinks=values.get("sinks","")
    fixed=None if not str(base).strip() else um(base,"芯片和导热垫等固定高度")
    if fixed is not None and opts.high is not None and fixed>um(values["stack"],"组件总高"):
        raise ValidationError("固定高度大于组件总高，请确认总高包含芯片和导热垫。")
    items=inventory(sinks,"裸散热片") if str(sinks).strip() else ()
    if items and fixed is None:
        raise ValidationError("填写裸片库存时，请补芯片、导热垫等固定高度。")
    capacities={}
    pairs={}
    for row in opts.rows:
        permitted=fixed is not None and row.height>=opts.low
        cap=round(row.capacity*1000)-fixed if permitted else -1
        if permitted:
            capacities[row.height]=cap/1000
        pairs[row.height]=tuple(h/1000 for h in reversed(items) if h<=cap)
    closest=capacities.get(chosen.height) if chosen else max(capacities.values(),default=None)
    m=um(values["margin"],"每侧预留")+um(values["error"],"每侧总偏差")
    elevation=chosen.height if chosen else opts.high
    cap_head=None if elevation is None else (round(elevation*1000)-m-um(values["leg"],"板背突出"))/1000
    floor=chosen.height if chosen else opts.low
    need=(None if opts.high is None else
          (round(floor*1000)+um(values["stack"],"组件总高")+um(values["thickness"],"板厚")+m)/1000)
    return Pairing(opts,chosen,closest,pairs,cap_head,need)


HEAT_FIELDS=dict(watts="整机发热 W",rise="允许空气温升 K",flow="有效风量 m³/h",
                 point="测点和工况",ambient="环境温度 °C",surface="表面温度 °C")


@dataclass(frozen=True, slots=True)
class Cooling:
    air: dict | None
    point: str
    surface_rise: float | None

    def ventilation(self):
        a=self.air
        if not a:
            return "未做风量估算。"
        q=a["required_m3h"]
        budget=f"所需有效风量 {q:.3f} m³/h。"
        if a["status"]=="unknown":
            return budget+"待量装机后的有效风量。"
        delta=a["margin_m3h"]
        status=f"风量不足 {abs(delta):.3f}" if delta<0 else f"风量余量 {delta:.3f}"
        rise=a["estimated_rise_k"]
        return budget+status+" m³/h。"+(f"空气温升估算 {rise:.2f} K。" if rise is not None else
                                       "风量为零，无法估算温升。")


def cooling(data):
    """Keep a vented air budget independent from a measured point on a closed housing."""
    if not isinstance(data,dict) or set(data)-set(HEAT_FIELDS) or any(
            not isinstance(s,str) or len(s)>64 or not s.isprintable() for s in data.values()):
        raise ValidationError("散热记录字段无效，请使用单行文本。")
    data={k:v.strip() for k,v in data.items() if v.strip()}
    if not data:
        return None

    def num(key):
        value=data.get(key,"")
        if not re.fullmatch(r"[-+]?(?:[0-9]{1,7}(?:\.[0-9]{0,3})?|\.[0-9]{1,3})",value):
            raise ValidationError(f"请补齐{HEAT_FIELDS[key]}，最多三位小数。")
        return float(value)

    budget=None
    if data.keys() & {"watts","rise","flow"}:
        from .retro_options import air
        budget=air(num("watts"),num("rise"),num("flow") if "flow" in data else None)
    site=data.get("point","")
    delta=None
    if data.keys() & {"point","ambient","surface"}:
        if not site:
            raise ValidationError("请填写测点和工况，如上盖中心、固定负载。")
        ambient,surface=num("ambient"),num("surface")
        if not (-273.15<=min(ambient,surface)<=max(ambient,surface)<=2000):
            raise ValidationError("温度超出记录范围，请核对单位和符号。")
        delta=round(surface-ambient,3)
    return Cooling(budget,site,delta)


def surface_change(a,b):
    if (not a or not b or a.surface_rise is None or b.surface_rise is None or a.point!=b.point
            or a.air and b.air and a.air["power_w"]!=b.air["power_w"]):
        return None
    return round(b.surface_rise-a.surface_rise,3)
