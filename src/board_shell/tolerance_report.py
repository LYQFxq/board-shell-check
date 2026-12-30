"""Add the locked-cover geometry limits to the offline inventory report."""
from __future__ import annotations

from html import escape
import math

from .curve_fit import STATES


def inward(window):
    # Round both ends toward the interior. Sub-nanometre allowance only for
    # floating-point noise at exact three-decimal constraints.
    lower = math.ceil(window["min_mm"]*1000-1e-8)/1000
    upper = math.floor(window["max_mm"]*1000+1e-8)/1000
    if lower > upper:
        return "区间过窄，千分位无可选值"
    if lower == upper:
        return f"{lower:.3f} mm（临界）"
    return f"{lower:.3f} – {upper:.3f} mm"


def selection_hint(report):
    """Quote the same band as the chosen stock and the as-built orientation."""
    bands = report["ranges"]
    h = report["selected_mm"]
    if not bands:
        return "未得到可用几何区间"
    if h is None:
        if len(bands) > 1:
            return f"有 {len(bands)} 段几何区间，可在报告中分方向查看"
        band = bands[0]
    else:
        row = next(r for r in report["rows"] if r["spacer_mm"] == h)
        band = next((w for w in bands if w["rotation"] == row["sink_rotation"]
                     and w["min_mm"]-1e-9 <= h <= w["max_mm"]+1e-9), None)
        if band is None:
            return "请先核对该档的高度区间与方向"
    prefix = "" if band["rotation"] is None else f'{band["rotation"]}° '
    return "几何区间 "+prefix+inward(band)


def _ref(name):
    return escape({"sink": "散热片", "floor": "底盖", "stock": "隔套范围"}.get(name, name))


def _angle(value):
    return "板件" if value is None else f"散热片 {value}°"


def summary(report):
    p = report["parameters"]
    t = p["tolerance"]
    ranges = report["ranges"]
    notes = [escape(item) for item in report["notes"]]
    angles = {w["rotation"] for w in ranges}
    size = report["baseline"]["options"].get("sink_size")
    if size:
        for angle in ([0, 90] if size[0] != size[1] else [0]):
            if angle not in angles:
                notes.append(f"{angle}° 未得到可用区间。")
    lines = []
    for win in ranges:
        bounds = f'下限受{_ref(win["low_ref"])}限制，上限受{_ref(win["high_ref"])}限制'
        lines.append(f'<div class="band"><b>{_angle(win["rotation"])}</b>'
                     f'<strong>{inward(win)}</strong><span>{bounds}</span></div>')
    if not ranges:
        lines.append('<p class="error">当前尺寸没有得到可用的高度区间。请先核实热源、板框与原壳间隙。</p>')
    alt = report.get("alternative")
    if alt:
        lines.append(f'<p class="alternative"><b>保留 {alt["spacer_mm"]:g} mm 隔套</b>　'
                     f'改试同底面、总高 {alt["height_mm"]:g} mm 的散热片，旋转 {alt["rotation"]}°。'
                     f'组合偏差下壳面间隙 {alt["clearance_mm"]:.3f} mm，底隙 {alt["bottom_mm"]:.3f} mm。'
                     '已按新尺寸复算，尚未生成替换试件。换型后需重新测温。</p>')
    sink = f'，散热片叠高 +{t["sink"]:g}' if size else ""
    w = report["rows"][0]["worst"]
    return f"""<section class="sheet windows">
<div class="line"><h2>锁定原壳 · 隔套标称高度</h2><span>几何反算　/　mm</span></div>
{"".join(lines)}
<p>{" ".join(notes)}</p>
<p>隔套实高 ±{t["height"]:g}，定位 X ±{t["x"]:g}、Y ±{t["y"]:g}{sink}。每面预留 {report["required_mm"]:g}。
最不利孔位偏差 {w["offset_mm"]:.4f}，对孔上限 {w["offset_limit_mm"]:g}。</p>
<p class="subtle">上下限向内取至 0.001 mm。区间只看板、器件和已指定的散热片与壳体之间的空间。新高度须加入库存复算，另核对孔、隔套、风量和试件。可对比的方向按各档实际试装结果显示。</p>
</section>"""


def mm(value, required):
    if value is None:
        return "待核"
    if abs(value-required) < .0005 and abs(value-required) > 1e-9:
        return ("&lt; " if value < required else "&gt; ")+f"{required:g}"
    return f"{value:.3f}"


def nearest(row, gap):
    item = row["worst"]["closest"]
    value = (mm(item["margin_mm"], gap) if item["margin_mm"] is not None
             else escape(STATES[item["state"]]))
    return f'{escape(item["ref"])}　{value}'


def limiting_point(row):
    """Only mark a measured surface point. A probe inside solid is not a witness."""
    worst = row["worst"]
    part = worst["closest"]
    candidates = [(part["ref"], part.get("witness_mm"), part["margin_mm"], part["state"])]
    if worst.get("sink_point"):
        candidates.append(("散热片", worst["sink_point"], worst["sink_mm"], worst["sink_state"]))
    measured = [(ref, point, margin) for ref, point, margin, state in candidates
                if point and state not in ("unknown", "inside")]
    if not measured:
        return None, None, None
    return min(measured, key=lambda item: item[2] if item[2] is not None else -1.)


def pin_layer(report, xy, initial):
    """Project the selected clearance witness onto the fixed board coordinates."""
    parts = []
    for i, row in enumerate(report["rows"]):
        ref, point, margin = limiting_point(row)
        if not point:
            continue
        x, y = xy(*point[:2])
        color = "#ac3415" if margin is None or margin < report["required_mm"]-1e-7 else "#087363"
        footprint = ""
        if row.get("profile"):
            a, b, _, u, v, _ = row["profile"]["box"]
            left, top = xy(a, v)
            right, bottom = xy(u, b)
            footprint = (f'<rect class="sink-footprint" x="{left-x:.4f}" y="{top-y:.4f}" '
                         f'width="{right-left:.4f}" height="{bottom-top:.4f}" fill="none" '
                         f'stroke="#84521a" stroke-width="1.45" stroke-dasharray="5 3" '
                         f'vector-effect="non-scaling-stroke"><title>散热片标称投影</title></rect>')
        focus = " active-pin" if row is initial else ""
        parts.append(f'<g class="pin{focus}" data-pin="{i}" data-x="{x:.5f}" data-y="{y:.5f}" '
                     f'transform="translate({x:.5f},{y:.5f})">'
                     f'<title>{escape(ref)} · 壳面坐标 {point[0]:.3f}, {point[1]:.3f}, {point[2]:.3f} mm</title>'
                     f'{footprint}<circle r="6" fill="white" fill-opacity=".72" stroke="white" stroke-width="4"/>'
                     f'<circle r="6" fill="none" stroke="{color}" stroke-width="1.8"/>'
                     f'<path d="M-10 0H-3M3 0H10M0 -10V-3M0 3V10" stroke="{color}" stroke-width="1.5"/>'
                     f'<circle r="1.4" fill="{color}"/></g>')
    return "".join(parts)


def explanation(row, gap, has_sink):
    worst = row["worst"]
    board = nearest(row, gap)
    text = [f"组合偏差下，最近板件 {board}"]
    if has_sink:
        sink = worst["sink_mm"]
        label = mm(sink, gap)
        text.append(f"散热片至壳体 {label}")
        if sink is not None and sink < gap-1e-7:
            text.append(f"比预留少 {gap-sink:.4f} mm")
    ref, where, _ = limiting_point(row)
    extra = ""
    if where:
        point = "，".join(f"{v:.3f}" for v in where)
        extra = f'<p class="subtle">{escape(ref)} 对应的壳面坐标（mm）　{point}</p>'
    return '<p><strong>'+"　·　".join(text)+'</strong></p>'+extra


def cells(row, gap, index, has_sink):
    worst = row["worst"]
    sink = mm(worst["sink_mm"], gap) if has_sink else "未指定"
    angle = row["sink_rotation"]
    direction = f"{angle}°" if angle is not None else "—"
    return f"""<td data-key="标称底隙">{mm(row["nominal_bottom_mm"], gap)}</td>
<td data-key="最小底隙" data-bottom="{index}">{mm(row["bottom_mm"], gap)}</td>
<td data-key="最小板壳间隙">{nearest(row, gap)}</td>
<td data-key="散热片间隙">{sink}</td><td data-key="方向">{direction}</td>"""


CSS = """
.pin:not(.active-pin){display:none}
footer details{overflow-wrap:anywhere}
.windows+.work .line{flex-wrap:wrap;gap:6px}
.windows+.work .tools{display:flex;gap:6px}
.windows+.work .legend span:first-child:before{border:2px solid #9a431e;background:none;border-radius:50%}
.windows+.work .legend span+span:before{display:none}
.windows{margin-bottom:16px;border-top:3px solid #2261a3}
.windows p{margin-top:5px;overflow-wrap:anywhere}
.windows p:empty{display:none}
.alternative{color:#144d46;background:#ecf7f5;padding:9px 12px}
.band{display:flex;flex-wrap:wrap;gap:5px 22px;align-items:baseline;margin:9px 0}
.band strong{font-size:21px;letter-spacing:.01em;color:#124f96}
.band span{color:#425668;overflow-wrap:anywhere}
"""


def section_data(report, row):
    """Use the stock row's nominal pose and color the sink by its worst clearance."""
    profile = row["profile"]
    blocked = {"sink", "sink_tolerance"}.intersection(row["blocked"])
    return dict(thermal_section=dict(report["section"], parts=profile["parts"]),
                sink=dict(profile, status="short" if blocked else "fits", height_mm=None,
                          requested_mm=report["baseline"]["options"]["sink_size"]))


def section(report, row):
    """Draw the same physical section as the desktop, with a 3D clearance label."""
    from .cooling_section import project
    profile = row["profile"]
    scene = section_data(report, row)
    parts, edges, _ = project(scene,404,272,14,38)
    near = row["worst"]
    danger = "sink" in row["blocked"] or "sink_tolerance" in row["blocked"]
    shade = "#ac3415" if danger else "#116751"
    value = mm(near["sink_mm"],report["required_mm"])
    label = f"散热片至壳体　{value} mm" if near["sink_mm"] is not None else "散热片预留待核"
    result = [f'<svg viewBox="0 0 404 272" tabindex="0" role="img" aria-label="热源剖面　{row["spacer_mm"]:g} mm">',
              f'<text x="202" y="21" font-size="14" fill="{shade}" font-weight="600" text-anchor="middle">{label}</text>']
    for index, (name, color, x, y, u, v) in enumerate(parts):
        if index == len(parts)-1:
            color = shade
        result.append(f'<rect x="{x:.3f}" y="{y:.3f}" width="{u-x:.3f}" height="{v-y:.3f}" '
                      f'fill="{color}" opacity=".94"><title>{escape(name)}</title></rect>')
        if name==profile["ref"] and u-x >= 7*len(name)+4 and v-y>14:
            result.append(f'<text x="{(x+u)/2:.2f}" y="{(y+v)/2+4:.2f}" text-anchor="middle" '
                          f'font-size="11" fill="#fff">{escape(name)}</text>')
    path="".join(f'M{a:.2f},{b:.2f}L{c:.2f},{d:.2f}' for a,b,c,d in edges)
    result.append(f'<path d="{path}" stroke="#203951" stroke-width="1.9" fill="none" stroke-linecap="round"/>')
    result.append(f'<text x="202" y="256" text-anchor="middle" font-size="12" fill="#526477">'
                  f'标称剖面　X = {report["section"]["x"]:.3f} mm</text></svg>')
    return "".join(result)


PIN_UPDATE = """    let measured=false;
    for (const pin of document.querySelectorAll('[data-pin]')){
        const on=Number(pin.dataset.pin)===i;
        pin.classList.toggle('active-pin',on);
        measured=measured||on;
    }
    $('locate').disabled=!measured;
"""

CAMERAS = """
// The plan is in XY. The thermal section is in YZ and must keep its own camera.
function camera(svgs){
    let zoom=1,x=0,y=0,drag=null;
    function render(){
        for (const el of svgs) el.setAttribute('viewBox',[x,y,404/zoom,272/zoom].join(' '));
    }
    function fit(){zoom=1;x=y=0;drag=null;render()}
__EVENTS__
    function locate(pin){
        zoom=3;
        x=Number(pin.dataset.x)-202/zoom;
        y=Number(pin.dataset.y)-136/zoom;
        drag=null;
        render();
        svgs[0].focus({preventScroll:true});
    }
    return {fit,locate};
}
const plan=camera([document.querySelector('.drawings>figure svg')]);
const candidates=camera([...document.querySelectorAll('#plans svg')]);
$('fit').onclick=()=>{plan.fit();candidates.fit()};
$('locate').onclick=()=>{
    const pin=document.querySelector('.pin.active-pin');
    if(!pin)return;
    plan.locate(pin);
    pin.closest('figure').scrollIntoView({block:'nearest'});
};
"""
