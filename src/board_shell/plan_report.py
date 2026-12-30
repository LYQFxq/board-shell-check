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
    index = next(i for i, c in enumerate(r["choices"]) if c["goal"] == r["selected"])
    text = '<div class="variants">'+_table(("调整目标", "支点移动", "架高", "裸片", "总高", "顶隙 / 底隙",
                                          "最小余量与位置"), rows, selected=index)+'</div>'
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
    if locations and not r.get("changes_review"):
        text += _table(("移动支点", "新中心 X", "新中心 Y"), locations)
    return text


def _draw_move(job, step, review):
    """Two local orthographic crops with the same viewBox and only measured marks."""
    item = next(p for p in job.spots if p.ref == step["ref"])
    ox, oy = step["from_mm"]
    nx, ny = step["to_mm"]
    cx, cy = (ox+nx)/2, (oy+ny)/2
    r = item.d/2
    scope = r + job.offset + job.extra
    h = max(5., (2*scope + step["shift_mm"])*1.65)
    w = 2.4*h
    x0, y0 = cx-w/2, -cy-h/2
    caption = (f'{_e(item.ref)}　{AXIS[step["direction"]]} {step["shift_mm"]:g} mm')
    rim = " ".join(f"{x},{-y}" for x,y in job.plate.outline)
    plane = [f'<polygon points="{rim}" fill="#e1f0eb" stroke="#356758" stroke-width="{h/160}"/>']
    for x,y,d in job.plate.holes:
        if abs(x-cx) <= (w+d)/2 and abs(y-cy) <= (h+d)/2:
            plane.append(f'<circle cx="{x}" cy="{-y}" r="{d/2}" fill="white" stroke="#155fba" stroke-width="{h/200}"/>')
    visible = [mark for mark in job.plate.marks if abs(mark.x-cx)<=w/2+mark.u+mark.r
               and abs(mark.y-cy)<=h/2+mark.v+mark.r]
    sparse = len(visible)>200
    if sparse:
        names = (step["before_nearest"], step["after_nearest"])
        visible = sorted((m for m in visible if m.ref in names), key=lambda m:m.distance(cx,cy))[:120]
    for mark in visible:
        a, b = mark.u+mark.r, mark.v+mark.r
        fill = "#865309" if mark.kind=="待核孔" else "#526477"
        plane.append(f'<rect x="{mark.x-a}" y="{-mark.y-b}" width="{2*a}" height="{2*b}" '
                     f'rx="{mark.r}" fill="{fill}"><title>{_e(mark.ref)}</title></rect>')
    def image(after):
        x, y = (nx,ny) if after else (ox,oy)
        title = "试装" if after else "原位"
        prefix = "after" if after else "before"
        nearest = step[prefix+"_nearest"]
        gap = step[prefix+"_gap_mm"]
        ink = "#116751" if gap > 1e-10 and gap+1e-10 >= job.extra else "#ad2935"
        text = f'{title}　最近 {_e(nearest)}　净距 {gap:+.3f} mm'
        fig = [f'<figure><svg role="img" aria-label="{caption} {text}" viewBox="{x0} {y0} {w} {h}" '
               f'xmlns="http://www.w3.org/2000/svg">', *plane]
        for s in job.spots:
            if s.ref == item.ref:
                continue
            moved = next((m for m in review["moved"] if s.ref == m["ref"]), None)
            a,b = moved["to_mm"] if after and moved else (s.x,s.y)
            fig.append(f'<circle cx="{a}" cy="{-b}" r="{s.d/2}" fill="#9fb6ca" fill-opacity=".6"/>')
        fig += [f'<circle cx="{x}" cy="{-y}" r="{scope}" fill="none" stroke="{ink}" '
                f'stroke-width="{h/190}" stroke-dasharray="{h/50} {h/70}"/>',
                f'<circle class="fixture" cx="{x}" cy="{-y}" r="{r}" fill="{ink}" fill-opacity=".14" '
                f'stroke="{ink}" stroke-width="{h/90}"/>',
                f'<path d="M{x-r/4} {-y}h{r/2}M{x} {-y-r/4}v{r/2}" fill="none" stroke="{ink}" '
                f'stroke-width="{h/105}"/></svg><figcaption style="color:{ink}">{text}</figcaption></figure>']
        return "".join(fig)
    note = "　标记密集，仅绘与最近项同名的局部标记。" if sparse else ""
    return (f'<section class="comparison"><h2>{caption}</h2><div class="pair">{image(False)}{image(True)}</div>'
            f'<p>同尺度正面投影，实圈为头径，虚线含径向偏差与平面预留。负净距表示投影重叠。{note}</p></section>')


def _review(record):
    if not record:
        return ""
    b = record["board"]
    fixed = "、".join(record["fixed"]) or "无"
    text = (f'<h2>改动复核</h2><p>已回读原始和试装记录。板框、{b["holes"]} 个安装孔、'
            f'{b["marks"]} 处板背标记及来源均未改变。位置保持不变的支点为 {_e(fixed)}。</p>')
    if record["moved"]:
        rows = []
        for step in record["moved"]:
            old, new = step["from_mm"], step["to_mm"]
            rows.append((step["ref"], f'{old[0]:g}, {old[1]:g}', f'{new[0]:g}, {new[1]:g}',
                         f'{AXIS[step["direction"]]} {step["shift_mm"]:g} / {step["maximum_mm"]:g}',
                         f'{step["before_nearest"]} {step["before_gap_mm"]:+.3f}',
                         f'{step["after_nearest"]} {step["after_gap_mm"]:+.3f}'))
        text += _table(("支点", "原中心 X, Y", "试装 X, Y", "位移 / 允许值",
                        "原最近项与净距", "新最近项与净距"), rows)
    text += (f'<p>总架高 {_num(record["height_before_mm"])} → {_num(record["height_after_mm"])} mm，'
             f'组件总高 {_num(record["stack_before_mm"])} → {_num(record["stack_after_mm"])} mm。')
    if record["other_limits_height"]:
        text += '其他元件已高于新散热组件，试装记录不再按散热片反推总高。'
    text += '功率与允许温升保持不变，装机风量与表面温度需重新测量。</p>'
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


def _layers(job, result):
    """Illustrate layer rounding. Actual toolpath and print height remain unknown."""
    from .prescreen import um
    choice = next(c for c in result["choices"] if c["goal"] == result["selected"])
    parts = (("定位试片", job.dims["thickness"]), ("架高量块", choice["height_mm"]),
             ("组件量块", choice["stack_mm"]))
    lines = []
    for label, value in parts:
        h = um(value, label, positive=True)
        layers, remainder = divmod(h, 200)
        size = f"{label} {h/1000:g} mm"
        if not remainder:
            lines.append(f"<li>{size}，共 {layers} 层。</li>")
            continue
        warning = ("量块偏矮会高估上方空间。" if label == "组件量块" else
                   "层数取整会改变试装间隙。")
        fine = f"首层与后续层均为 0.1 mm 时恰为 {h//100} 层。" if not h % 100 else ""
        lines.append(f'<li class="warn">{size} 无法整层表示。{layers} 层为 {layers/5:g} mm，'
                     f'{layers+1} 层为 {(layers+1)/5:g} mm。{warning}{fine}</li>')
    return ("<h3>等层高预查</h3><p>以首层与后续层均为 0.2 mm、试件平放为例。</p><ul>"
            + "".join(lines) + "</ul><p>实际层高与层数请看切片预览。打印后用卡尺复量，"
            "偏差接近预留时不能凭量块判断能否装下。</p>")


def page(job, r, files):
    status = STATUS[r["status"]] if not r["gauge_note"] else "仅供复量"
    source = "演示数据，风量为假设。" if job.plate.source == "演示板" else ""
    text = [f'<h1>{_e(job.shell)}　{status}</h1>',
            f'<p>{source}{GOALS[r["selected"]]}　尺寸单位 mm。只作几何与空气换热预检，实物未验收。</p>']
    text += ['<p class="warn">'+_e(msg)+'</p>' for msg in reasons(r)]
    if r.get("changes_review"):
        review = r["changes_review"]
        text.extend(_draw_move(job, move, review) for move in review["moved"])
    text.append('<p class="swipe">表格可左右滑动，首列固定。</p>')
    if r["choices"]:
        text += ["<h2>同一套库存的三种选法</h2>", _variants(r, job)]
    text += [_review(r.get("changes_review")), _air(r["heat"]), "<details><summary>查看调整前的支点和数据来源</summary>",
             _projection(job), "</details>"]
    if r["can_export_gauge"]:
        text += ['<h2>试装文件</h2><p>按毫米和 100% 比例导入切片器。'
                 '<a href="support-map.stl" download>定位试片</a>保留原孔和板边，自由支点按头径开观察孔，同心支点沿用原孔。'
                 '<a href="spacer-gauge.stl" download>架高量块</a>底面 12 × 12，'
                 '<a href="stack-gauge.stl" download>组件量块</a>底面 16 × 10。'
                 '量块只模拟高度。试片只供断电对照，禁止按观察孔钻孔。</p>']
        text.append(_layers(job, r))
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
    .tools label{display:flex;align-items:center;gap:6px;min-width:0;max-width:100%;flex-wrap:wrap}
    .tools input{max-width:100%;min-width:0;box-sizing:border-box}
    .comparison{break-inside:avoid}.pair{display:grid;gap:18px;grid-template-columns:repeat(2,minmax(0,1fr))}
    figure{margin:0;min-width:0}svg{display:block;width:100%;height:auto;background:#f5f7fa}
    figcaption{font-weight:600;font-variant-numeric:tabular-nums;margin-top:7px;overflow-wrap:anywhere}
    .comparison p{color:#526477;margin:7px 0 0;font-size:14px}
    .wrap:focus-visible,.scroll:focus-visible{outline:2px solid #155fba}
    .variants tbody tr.chosen{color:#1255a6;background:#eaf2fc;font-weight:600}
    .swipe{display:none}
    @media screen and (max-width:850px){
    .swipe{display:block;color:#1255a6;font-size:14px;margin:14px 0}
    .swipe+h2{margin-top:12px}
    .wrap tr>:first-child,.scroll tr>:first-child{position:sticky;left:0;background:white;box-shadow:1px 0 #d5e0ed}
    .wrap thead tr>:first-child,.scroll thead tr>:first-child{background:#eef3f8}
    .variants tbody tr.chosen>:first-child{background:#eaf2fc}
    .wrap table{font-size:14px}#form input,#form select{font-size:16px}}
    @media print{.pair{gap:10px}.comparison p{font-size:11px}table{font-size:11px}th,td{padding:5px}
    .wrap{overflow:visible}h2{break-after:avoid}.tools{display:none}svg{print-color-adjust:exact}}
    @media(max-width:700px){main{margin:0;padding:16px}header{padding:12px}header span{float:none;display:block;font-size:13px}
    h1{font-size:21px}.pair{grid-template-columns:1fr;gap:10px}
    .tools{gap:10px}.tools label{width:100%}.tools input{width:100%}body{font-size:15px}}"""
    return (f'<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>合榫 · 方案对比</title><style>{_STYLE}{css}</style>'
            f'<header><b>合榫</b>　方案对比 <span>{r["identity"]}</span></header>'
            f'<main>{body}</main></html>').encode("utf8")
