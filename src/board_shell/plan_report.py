"""Offline assembly comparison and paired cold-fit and temperature logs."""
from __future__ import annotations

from .assembly_choices import GOALS
from .precheck_report import _e, _num, _projection, _table
from .spacer_report import _compact_json
from .trial_pack import COLUMNS, _TOOL, _STYLE

STATUS = {"trial_only": "可做断电试装", "measure": "还要补量", "blocked": "当前条件受阻"}
AXIS = {"right": "向右", "left": "向左", "up": "向上", "down": "向下", "all": "四向"}
REASONS = {
    "travel": "允许行程内没有满足净距的组合。核对碰撞项、头径和可调整的支点。",
    "stack": "库存中没有同时留足上下间隙的组合。",
    "airflow": "装机有效风量不足。请复核风道、阻力和实测风量。",
    "plane_coverage": "板背资料不全。补核阻焊开窗、焊锡和背面器件。",
    "pending_hole": "可用位置仍涉及待核孔。请确认孔口和支撑面。",
    "dimensions": "请在卡尺选件中补齐内高、组件总高及支撑尺寸。",
    "power_rise": "请补发热功率与允许空气温升，再核装机有效风量。",
    "sealed_test": "密闭外壳需复核传热路径并实测，未套用通风公式。",
    "effective_flow": "请补量装机有效风量，不能填风扇标称值。",
}


def move_text(c):
    return "、".join(f'{m["ref"]} {AXIS[m["direction"]]} {m["shift_mm"]:g}'
                    for m in c["moves"]) or "保持原位"


def reasons(r):
    notes = [REASONS[key] for key in r["blockers"] + r["missing"]]
    if "stack" in r["blockers"]:
        a = r["axial"]
        extra = a["stock_inner_add_mm"]
        if extra is None:
            notes.append(f'需架高至少 {a["minimum_mm"]:g} mm。仅抬高上盖仍无解。')
        else:
            notes.append(f'理论内高还差 {a["minimum_inner_add_mm"]:g} mm。按库存 '
                         f'{a["rescue_height_mm"]:g} mm，内高还差 {extra:g} mm。')
    if r.get("gauge_note"):
        notes.append("试件未生成。" + r["gauge_note"])
    return notes


def _variants(r, job):
    if not r["choices"]:
        return ""
    rows = []
    for c in r["choices"]:
        label = GOALS[c["goal"]] + ("（本次）" if r["selected"] == c["goal"] else "")
        h = f'{c["height_mm"]:g}'
        if c["washer_mm"]:
            h += f' = {c["base_spacer_mm"]:g} + {c["washer_mm"]:g}'
        sink = "沿用" if c["sink_mm"] is None else f'{c["sink_mm"]:g}'
        rows.append((label, move_text(c), h, sink, f'{c["stack_mm"]:g}',
                     f'{c["top_mm"]:g} / {c["bottom_mm"]:g}',
                     f'{c["weakest_mm"]:+.4f} · {c["limited_by"]}'))
    text = _table(("调整目标", "支点移动", "架高", "裸片", "总高", "顶隙 / 底隙", "最小余量与位置"), rows)
    p = r["positions"]
    text += (f'<p>共检查 {p["tested"]} 组支点位置，{p["usable"]} 组满足已读投影。'
             f'共检查 {r["axial"]["combinations"]} 组高度，{r["axial"]["usable"]} 组满足上下间隙。'
             '两者在同一个已知限高范围内独立计算。支点附近的局部加强筋和接插件需另核。</p>')
    text += (f'<p>顶隙和底隙已扣单侧偏差 {_e(job.dims["error"])} mm。最小余量还扣除了平面预留 '
             f'{job.extra:g} mm 或上下预留 {_e(job.dims["margin"])} mm。接近零时请重点复量。</p>')
    if r["other_height_mm"] is None:
        text += "<p>未确认其他最高件，本次只沿用原组件。</p>"
    else:
        text += (f'<p>固定部分 {_e(job.dims["base"])} mm，其他最高件 {r["other_height_mm"]:g} mm。'
                 '组件总高取两者中更高的一侧，即固定部分加裸片与其他最高件的较大值。'
                 '散热片空间只比较能装入的高度，换片后须重新验证热阻、接触和实际风量。</p>')
    if not r["known_height"]:
        text += "<p>未指定原架高，少改动排序只计支点和换片。</p>"
    selected = next(c for c in r["choices"] if c["goal"] == r["selected"])
    locations = [(m["ref"], f'{m["x_mm"]:.3f}', f'{m["y_mm"]:.3f}') for m in selected["moves"]]
    if locations:
        text += _table(("移动支点", "新中心 X", "新中心 Y"), locations)
    return text


def _air(heat):
    parts = ["<h2>通风与温升</h2>"]
    if heat["nominal"]:
        rows = []
        for title, info in (("当前", heat["nominal"]), ("功耗翻倍", heat["doubled"])):
            if not info:
                continue
            delta = info.get("margin_m3h")
            k = info.get("estimated_rise_k")
            rows.append((title, f'{info["power_w"]:g}', f'{info["required_m3h"]:.3f}',
                         _num(info.get("measured_m3h")), "待量" if delta is None else f"{delta:+.3f}",
                         "无法估算" if k is None else f"{k:.2f}"))
        parts.append(_table(("工况", "发热 W", "所需 m³/h", "给定 m³/h", "余缺 m³/h", "空气温升 K"), rows))
        parts.append(f'<p>按允许空气温升 {heat["nominal"]["rise_k"]:g} K、给定有效风量不变试算。'
                     '翻倍工况只作对照。结果不代表芯片结温或真实散热效果。</p>')
        if heat["capacity_w"] is not None:
            parts.append(f'<p>同一风量和温升下，空气带走的热量按模型折算为 {heat["capacity_w"]:.2f} W。</p>')
    if heat["surface_rise_k"] is not None:
        parts.append(f'<p>原始记录　{_e(heat["point"])}　表面温升 {heat["surface_rise_k"]:g} K。'
                     '未移作试装后的测量值。</p>')
    return "".join(parts)


def _record(r, job):
    air = r["heat"]["nominal"]
    c = next(row for row in r["choices"] if row["goal"] == r["selected"])
    settings = dict(tag=r["identity"], columns=COLUMNS, expected=air["estimated_rise_k"],
                    rise=air["rise_k"], gap=float(job.dims["margin"]), height=c["height_mm"],
                    bottom=c["bottom_mm"], power=air["power_w"])
    return f"""<h2>断电试装与温升复测</h2>
<p>先检查孔位、接口和闭盖。表中隔套实高按含垫片的总架高填写，壳内最小净距和底隙按上下预留核对。
移除试块后再用真实散热件和整机测温。A 为原装对照，B 为新方案。保持负载、测点、安装方向和时长一致，使用同一工况编号。
每组记录三次稳定读数。未知项留空，关闭此页前另存 CSV。</p>
<div class="tools"><a href="待测记录.csv" download>空白记录</a>
<label>读入记录 <input id="file" type="file" accept=".csv,text/csv"></label>
<button id="save">保存已填 CSV</button><button id="print">打印或存 PDF</button>
<button id="clear">清空本页</button></div><p id="note" role="status"></p>
<div id="summary" aria-live="polite"></div><div id="form"></div>
<script id="settings" type="application/json">{_compact_json(settings)}</script><script>{_TOOL}</script>"""


def page(job, r, files):
    status = STATUS[r["status"]] if not r["gauge_note"] else "仅供复量"
    text = [f'<h1>{_e(job.shell)}　{status}</h1>',
            f'<p>{GOALS[r["selected"]]}　尺寸单位 mm。只作几何与空气换热预检，实物未验收。</p>']
    text += ['<p class="warn">'+_e(msg)+'</p>' for msg in reasons(r)]
    if r["choices"]:
        text += ["<h2>同一套库存的三种选法</h2>", _variants(r, job)]
    text += [_air(r["heat"]), "<details><summary>查看调整前的支点和数据来源</summary>",
             _projection(job), "</details>"]
    if r["can_export_gauge"]:
        text += ['<h2>试装文件</h2><p>按毫米和 100% 比例导入切片器。'
                 '<a href="support-map.stl" download>定位试片</a>保留原孔和板边，自由支点按头径开观察孔，同心支点沿用原孔。'
                 '<a href="spacer-gauge.stl" download>架高量块</a>底面 12 × 12，'
                 '<a href="stack-gauge.stl" download>组件量块</a>底面 16 × 10。'
                 '量块只模拟高度。试片只供断电对照，禁止按观察孔钻孔。</p>']
    if "支点纸样.html" in files:
        text.append('<p><a href="支点纸样.html">打开原尺寸纸样</a>　先量 50 mm 校准线。</p>')
    text += ['<p><a href="原始预检.json" download>原始预检</a>　<a href="plan.json" download>计算记录</a>']
    if "试装预检.json" in files:
        text += ['　<a href="试装预检.json" download>试装预检</a>　已清除原工况风量与温度，请用新数据复量。']
    text += ["</p>"]
    if "待测记录.csv" in files:
        text.append(_record(r, job))
    body = "".join(text)
    css = """.wrap{overflow-x:auto}a{overflow-wrap:anywhere;text-underline-offset:3px}
    h1,details,p,summary{overflow-wrap:anywhere}a:focus-visible,button:focus-visible,input:focus-visible,
    summary:focus-visible{outline:3px solid #155fba;outline-offset:3px}
    ::selection{background:#d2e6ff;color:#172635}#form{overflow:auto}
    @media(max-width:700px){main{margin:0;padding:16px}header{padding:12px}header span{float:none;display:block}
    h1{font-size:21px}.tools input{max-width:95%}body{font-size:15px}}"""
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>合榫 · 方案对比</title><style>{_STYLE}{css}</style>'
            f'<header><b>合榫</b>　方案对比 <span>{r["identity"]}</span></header>'
            f'<main>{body}</main></html>').encode("utf8")
