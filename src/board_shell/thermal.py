"""Steady, single-path bulk-air design estimates. No CFD or junction temperature inference."""
from __future__ import annotations

import csv
from math import isfinite, ceil, floor
from pathlib import Path

from .core import ValidationError
from .module_library import fields, val, pressure_curve

RHO, CP = 1.20, 1007.0
# Viledon P 15, published chart 02-CC-085-July-2013-EN p.2.
# Digitized pressure in Pa at 0.5 ... 2.5 m/s, step 0.1. Rated points use table values.
FILTERS = {
    "none": ("不加滤棉", 0, 0, ()),
    "150": ("P15 / 150 S", 8, 2., (4.7,6.1,7.7,9.4,10.8,12.4,14,15.8,17.2,19,20.8,
                                22.5,24.3,26,27.8,30,31.6,33.3,35.4,37.4,39.5)),
    "350": ("P15 / 350 S", 14, 1.5, (8.2,9.9,11.7,13.7,15.8,17.8,20,22.2,24.6,26.9,30,
                                   32.2,34.8,37.4,40,43,46.2,49.1,52.5,55.8,59.3)),
    "500": ("P15 / 500 S", 20, 1., (13.2,16.1,19.1,22.4,25.7,30,33,37.1,41.2,45.3,50,
                                  54.5,59.3,64.3,69.4,74.8,80.4,86.5,93,100,108.5)),
}
FLAGS = {"short": "风量不足", "estimate": "估算有余量", "outside": "超出数据范围", "opening":"开孔面积不足",
         "border": "接近温升上限", "missing": "缺少风扇曲线", "extrapolated":"低速段待测"}
METHOD = "single-path-1"


def read_fan_csv(path, free):
    """Consume numbers only. Do not put personal file paths into the exported design."""
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValidationError("曲线文件超过 64 KiB，请保留至多 256 个数据点。")
        rows = csv.reader(raw.decode("utf-8-sig").splitlines(), strict=True)
        if next(rows, None) != ["flow_m3h","pressure_pa"]:
            raise ValidationError("CSV 表头应为 flow_m3h,pressure_pa，请核对 m³/h 与 Pa。")
        return pressure_curve([r for r in rows if r], free)
    except (csv.Error, UnicodeError) as exc:
        raise ValidationError("请使用英文逗号分隔的 UTF-8 风扇曲线 CSV。") from exc


def parameters(raw, dual):
    bounds = {
        "ambient_c": ("进风温度 °C", -40, 85),
        "area_mm2": ("滤棉有效迎风面积 mm²", 1, 1e7),
        "factor": ("滤棉压降倍率", 1, 10),
        "ref_m3h": ("参考风量 m³/h", .01, 1e6),
        "loss_pa": ("内腔与进出风口压降 Pa", 0, 1e5),
    }
    if dual:
        bounds.update(watts_b=("B 版热负荷 W", .01, 100000),
                      loss_pa_b=("B 版其余压降 Pa", 0, 1e5))
    fields(raw, (*bounds, "media", "speed_pct"))
    media = raw.get("media")
    if not isinstance(media, str) or media not in FILTERS:
        raise ValidationError("请选择滤棉型号或不加滤棉。")
    result = {k: val(raw.get(k), *spec) for k,spec in bounds.items()}
    if media == "none" and result["factor"] != 1:
        raise ValidationError("没有滤棉时请把压降倍率设为 1。")
    # The base curve is kept intact. 100 means the curve as supplied, not a PWM command.
    speed = val(raw.get("speed_pct", 100), "转速比 %（相对原曲线）", 1, 100)
    return dict(result, media=media, speed_pct=speed)


def interp(points, x):
    """Piecewise linear, no extrapolation."""
    if not isfinite(x) or not points[0][0] <= x <= points[-1][0]:
        return None
    for (u,y),(v,z) in zip(points, points[1:]):
        if x <= v:
            return y + (x-u)/(v-u)*(z-y)
    return points[-1][1]


def media_curve(sys):
    values = FILTERS[sys["media"]][3]
    # Include the physical zero. A result in 0..0.5 m/s is labelled separately.
    return [(0.,0.)]+[((j+5)/10, p*sys["factor"]) for j,p in enumerate(values)] if values else []


def at_speed(curve, percent):
    """Fan similarity at corresponding points, same fan, density and flow regime."""
    r = percent / 100.
    return [[q*r, p*r*r] for q,p in curve]


def _speed_limit(base, spec, row):
    """Minimum *idealised* speed ratio for the required flow at this inlet.

    Use the actual pressure required at the target, not the previously found
    operating point. Do not size beyond the published range of filter data.
    """
    q = row["required_m3h"]
    pa = row["loss_pa"]*(q/spec["ref_m3h"])**2
    if spec["media"] != "none":
        v = q/(.0036*spec["area_mm2"])
        if not .5 <= v <= 2.5:
            return None, "range"
        pa += interp(media_curve(spec),v)
    if q > base[-1][0] or interp(base,q) < pa:
        return None, "insufficient"
    lo,hi = q/base[-1][0],1.
    for _ in range(48):
        r = (lo+hi)/2.
        available = r*r*interp(base,min(base[-1][0],q/r))
        if available >= pa:
            hi = r
        else:
            lo = r
    return 100.*hi, "estimated"


def speed_advice(row):
    if row["speed_limit"] == "range":
        return "目标面速超出资料"
    if row["speed_limit"] == "insufficient":
        return "原曲线也达不到目标"
    # Round the suggestion up, so entering it does not drop just below the target.
    return f'目标转速比 ≥ {max(1,ceil(row["min_speed_pct"]*10-1e-9)/10):g}%'


def upper_limit(number):
    """Upper bounds shown for re-entry must never be rounded above the exact value."""
    return f"{floor(number*100)/100:.2f}"


def _one(curve, sys, watts, rise, loss, key):
    heat = watts*3600/(RHO*CP)
    target = heat/rise
    ref, area = sys["ref_m3h"], sys["area_mm2"]
    medium = media_curve(sys)
    scale = .0036*area   # m³/h per m/s
    limit = min(curve[-1][0], scale*2.5) if medium else curve[-1][0]
    def airpath(q):
        other = loss*(q/ref)**2
        # limit is enforced by the caller. Guard only the final floating-point ulp.
        filt = interp(medium, min(2.5,q/scale)) if medium else 0.
        return other + filt

    # An actionable design inverse. Filter size here does not include screens, frames or bypass.
    available = interp(curve,target)
    budget = None if available is None else available-loss*(target/ref)**2
    at_target = interp(medium,target/scale) if medium and target/scale>=.5 else (None if medium else 0.)
    allowed = None if at_target is None or available is None else (available-at_target)*(ref/target)**2
    minimum = None
    sizing = "without_filter"
    if budget is None or budget < 0 or (medium and budget == 0):
        sizing = "change_path"
    elif medium:
        if budget < medium[1][1]:
            sizing = "below_curve"
        else:
            v = interp([(p,u) for u,p in medium],min(budget,medium[-1][1]))
            minimum = target/(.0036*v)
            sizing = "range_limit" if budget >= medium[-1][1] else "estimate"
    # Plot at all measured breakpoints and on a regular grid. Never extend the data domain.
    abscissae = sorted({i/48*limit for i in range(49)}
                       | {v*scale for v,_ in medium if v*scale <= limit})
    result = dict(board=key, watts=watts, loss_pa=loss, required_m3h=target,
                  pressure_budget_pa=budget, min_area_mm2=minimum, sizing=sizing, max_ref_loss_pa=allowed,
                  resistance=[[q,airpath(q)] for q in abscissae],
                  flow_m3h=None, pressure_pa=None, filter_pa=None, path_pa=None, velocity_ms=None,
                  rise_k=None, exhaust_c=None, margin_k=None, max_watts=None, over_rated=False)
    if interp(curve,limit) > airpath(limit)+1e-10:
        return dict(result,status="outside")
    lo,hi = 0.,limit
    for _ in range(65):
        q = (lo+hi)/2
        if interp(curve,q) > airpath(q):
            lo = q
        else:
            hi = q
    q = (lo+hi)/2
    v = q/scale if medium else None
    path = loss*(q/ref)**2
    pa = airpath(q)
    dt = heat/q
    margin = rise-dt
    status = "short" if margin < -1e-8 else ("border" if margin < .5 else "estimate")
    if medium and v < .5-1e-8:
        status = "extrapolated"
    return dict(result, status=status, flow_m3h=q, pressure_pa=pa, path_pa=path,
                filter_pa=pa-path, velocity_ms=v, rise_k=dt, exhaust_c=sys["ambient_c"]+dt,
                margin_k=margin, max_watts=q*rise*RHO*CP/3600,
                over_rated=bool(medium and v > FILTERS[sys["media"]][2]+1e-8))


def estimate(part, sys, watts, rise, dual, opening=None):
    spec = parameters(sys, dual)
    if opening is not None and spec["media"]!="none" and spec["area_mm2"]>opening+1e-7:
        return dict(method=METHOD,settings=spec,status="opening",cases=[],opening_mm2=opening)
    base = part.get("pq")
    if not base:
        return dict(method=METHOD, settings=spec, status="missing", cases=[])
    curve = at_speed(base,spec["speed_pct"])
    cases = [_one(curve,spec,watts,rise,spec["loss_pa"],"A" if dual else "单机")]
    if dual:
        cases.append(_one(curve,spec,spec["watts_b"],rise,spec["loss_pa_b"],"B"))
    compare_pct = 85. if spec["speed_pct"] == 100 else 100.
    other = at_speed(base, compare_pct)
    for row in cases:
        row["min_speed_pct"],row["speed_limit"] = _speed_limit(base,spec,row)
        alt = _one(other,spec,row["watts"],rise,row["loss_pa"],row["board"])
        row["comparison"] = dict(speed_pct=compare_pct, status=alt["status"],
                                 flow_m3h=alt["flow_m3h"], rise_k=alt["rise_k"])
    status = next(s for s in ("short","outside","extrapolated","border","estimate")
                  if any(row["status"] == s for row in cases))
    affected=[r["board"] for r in cases if spec["speed_pct"]==100
              and r["status"] in ("estimate","border") and r["comparison"]["status"]=="short"]
    return dict(method=METHOD, settings=spec, status=status, cases=cases,opening_mm2=opening,
                slow_risk=bool(affected),slow_boards=affected,
                rho_kg_m3=RHO, cp_j_kg_k=CP, curve=curve, source=part["pq_source"],
                media=FILTERS[spec["media"]][0], media_curve=media_curve(spec),
                limitations="各版单风扇独立估算。滤棉按直贴、等面速并联进风，假定无旁通。其余压降随风量平方变化。"
                            "投影与压降独立，未计风道旁通、回流和局部温度。仍需量风量、温升和热点。")


def advice(row):
    if row["sizing"] == "change_path":
        if row["pressure_budget_pa"] is None:
            return "目标超出自由风量，需减载或换风扇"
        return "先降其余风阻、减载或换风扇"
    if row["sizing"] == "below_curve":
        return "所需面速低于图线，需补测"
    if row["sizing"] == "without_filter":
        return "无滤棉，复测其余压降"
    label = "图线内至少" if row["sizing"] == "range_limit" else "估算至少"
    return f'{label} {ceil(row["min_area_mm2"])} mm²'


def loss_advice(row):
    limit=row["max_ref_loss_pa"]
    if limit is None:
        return "目标点超出曲线"
    if limit<0:
        return "仅滤棉已超压降预算"
    return f"其余参考压降上限 {upper_limit(limit)} Pa"


def comparison(data,rise):
    """Only compare the same effective area, fouling factor, load and other losses."""
    if not data["cases"] or data["settings"]["media"]=="none":
        return {}
    result={}
    for key in ("150","350","500"):
        sys=dict(data["settings"],media=key)
        group=[_one(data["curve"],sys,r["watts"],rise,r["loss_pa"],r["board"]) for r in data["cases"]]
        result[key]={r["board"]:r["rise_k"] if r["status"] not in ("extrapolated","outside") else None for r in group}
    return result
