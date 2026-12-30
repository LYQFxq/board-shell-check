"""Print-friendly local field reports with accessible text next to the geometry."""
from __future__ import annotations

from .field_drawing import projection
from .insertion import FACES, GROUPS, STAGES
from .precheck_report import _e, _page, _table

PATH_STATUS = {"clear": "所列包络可通过", "pending": "资料待补", "blocked": "路径受阻"}
MISSING = {"board": "随板件范围", "fixed": "壳内固定件范围", "lid": "盖内凸起范围",
           "top": "随板件未对应方案总高", "rear": "随板件未对应板背突出", "stroke": "起点行程不足"}
STYLE = """
:root{color-scheme:light;scrollbar-color:#8496a9 #f4f6fa}
body{font-variant-numeric:tabular-nums;padding:30px;line-height:1.65}
h1{font-size:23px}h2{color:#172635;font-size:18px;margin-top:28px}
h3{font-size:16px;margin:14px 0 6px}p{overflow-wrap:anywhere}
.wrap{overscroll-behavior-x:contain;scrollbar-color:#8496a9 #f4f6fa}
th,td{text-align:right;padding:7px 10px;font-variant-numeric:tabular-nums}
th{font-size:13px;color:#405672;background:transparent;border-bottom:1px solid #8fa2b5}
td:first-child,th:first-child{text-align:left}td:first-child{max-width:20em}
a{color:#155fba}a:focus-visible{outline:2px solid #155fba;outline-offset:2px}
::selection{background:#cde3ff;color:#15263b}
.lead{font-size:20px;font-weight:600;line-height:1.45;margin:16px 0 6px}
.meta,.muted,figcaption{font-size:14px;color:#41596c}
.meta{border-bottom:1px solid #c5d0db;padding:0 0 10px}
.warn{color:#865309}.bad{color:#ad2935}.ok{color:#116751}
.pair{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
figure{margin:0;break-inside:avoid}svg{width:100%;display:block}figcaption{margin:5px 0 10px}
section{break-inside:avoid}h3{break-after:avoid}
@media(max-width:660px){.pair{grid-template-columns:1fr}body{padding:15px}td{min-width:5em}
h1{font-size:21px}.lead{font-size:18px}th,td{padding:6px 8px}}
@media print{body{padding:0;font-size:10pt}.pair{grid-template-columns:repeat(2,minmax(0,1fr))}
td,th{font-size:8.5pt;min-width:0;padding:3px 5px;white-space:normal}
.lead{font-size:13pt}h2{margin-top:12pt}.meta,.muted,figcaption{font-size:9pt}.wrap{overflow:visible}
h1,h2,h3,.lead{break-after:avoid}a[download]{display:none}}
"""


def mm(n):
    return "—" if n is None else f"{n:.3f}"


def _intro(identity, sample, title):
    kind = "演示假设，非实测" if sample else "用户输入，尚未独立验证"
    return f'<p class="meta">{_e(title)}　{_e(identity)}　{kind}</p>'


def _lead(text, style):
    return f'<p class="lead {style}">{_e(text)}</p>'


def short_result(step):
    contact = step["first_contact"]
    if contact:
        return (f'下降 {mm(contact["contact_mm"])} mm 时，{contact["moving"]} 接触{contact["fixed"]}，'
                f'距就位还差 {mm(contact["remaining_mm"])} mm')
    if step["issues"]:
        row = step["issues"][0]
        return (f'{row["moving"]} 与{row["fixed"]} 从 {mm(row["reserve_at_mm"])} mm 处开始侵入预留，'
                f'最小净距 {mm(row["min_gap_mm"])} mm')
    c = step["closest"]
    return f'所列对象最小净距 {mm(c["min_gap_mm"])} mm，位于{c["moving"]}与{c["fixed"]}之间'


def missing_text(before):
    parts = [MISSING.get(s, "请补尺寸"+s) for s in before["missing"]]
    if "stroke" in before["missing"]:
        parts.append(f'起点行程至少 {mm(before["required_stroke_mm"])} mm')
    return "、".join(parts)


def _show_stage(s, stage, step):
    selected = step["first_contact"] or next(iter(step["issues"]), None)
    ref = selected or step["closest"]
    t = ref["contact_mm"] if ref["contact_mm"] is not None else ref["reserve_at_mm"]
    t = t if t is not None else 0.
    a = "首次接触" if step["first_contact"] else "预留边界" if selected else "起点"
    page = ["<section>", "<h2>"+STAGES[stage]+"</h2>",
            f'<p>{_e(short_result(step))}。</p>', '<div class="pair">']
    for pos, title, focus in ((t, a, selected), (s.stroke, "假定已到终点", None)):
        image = projection(s, stage, pos, focus)
        page.append(f'<figure>{image}<figcaption>{title}　已下降 {mm(pos)} mm</figcaption></figure>')
    page.append("</div></section>")
    if step["issues"]:
        page.append(_table(("运动件 / 对象", "预留边界 mm", "首触 mm", "接触末端 mm", "全程最小 mm", "终点净距 mm"),
                           ((f'{r["moving"]} / {r["fixed"]}', mm(r["reserve_at_mm"]),
                             mm(r["contact_mm"]), mm(r["exit_mm"]), mm(r["min_gap_mm"]), mm(r["end_gap_mm"]))
                            for r in step["issues"])))
    return "".join(page)


def path_page(case, result, changed=None):
    before, s = result["before"], case.scene
    status = before["status"]
    heading = PATH_STATUS[status]
    if status == "blocked" and before["final_clear"]:
        heading = "终点净距够，途中仍受阻"
    parts = [_intro(case.identity, case.sample, case.title),
             _lead(heading, {"clear":"ok","blocked":"bad","pending":"warn"}[status])]
    if before["missing"]:
        parts.append('<p class="warn">待补　'+_e(missing_text(before))+'</p>')
    for note in case.notes:
        parts.append('<p class="warn">'+_e(note)+'</p>')
    parts.append(f'<p>沿 −Z 依次装板、合盖。两步各下降 {mm(s.stroke)} mm，净距要求 {mm(s.clearance)} mm。'
                 '前一步若受阻，后一步仅假定板已就位。零间距含接触或重叠。</p>')
    parts.append('<p class="muted">下图为 XZ 投影，绿色为板及随板件，灰色为固定件，蓝色为随盖件。'
                 '投影重叠还要核对 Y 方向，计算使用实际板框和三轴尺寸。</p>')
    for stage in STAGES:
        parts.append(_show_stage(s, stage, before["stages"][stage]))
    parts.append("<h2>允许的改动</h2>")
    if case.limit:
        limit = case.limit
        parts.append(f'<p>{_e(limit.name)}　仅从 {FACES[limit.face]} 缩短，最多 {mm(limit.max_mm)} mm，'
                     f'至少保留 {mm(limit.keep_mm)} mm。其余对象锁定。</p>')
        if result["suggested_mm"] is not None:
            parts.append(f'<p>按 0.001 mm 递增，首次满足所列条件的缩短量为 {mm(result["suggested_mm"])} mm。'
                         '只代表几何边界，未校核受力、最小壁厚及工艺偏差。</p>')
        elif status == "blocked":
            parts.append('<p>当前许可或资料不足，未得到可行的单端退让方案。</p>')
    else:
        parts.append('<p>未指定可缩短的端面。未改动任何尺寸。</p>')
    if changed:
        i = next(i for i,b in enumerate(s.boxes) if b.name == case.limit.name)
        original, new = s.boxes[i], changed.scene.boxes[i]
        k = "d"+case.limit.face[0]
        parts.append(_lead(f'另存试改　{new.name} 缩短 {mm(result["selected_mm"])} mm', "ok"))
        parts.append(f'<p>该轴长度由 {mm(getattr(original,k))} 变为 {mm(getattr(new,k))} mm。'
                     '原始图纸未改写。<a href="局部退让.dxf" download>局部退让 DXF</a>　'
                     '<a href="试改输入.json" download>试改输入</a></p>')
        for stage in STAGES:
            parts.append(f'<p>试改后 · {STAGES[stage]}　{_e(short_result(result["after"]["stages"][stage]))}。</p>')
        parts.append(_table(("位置", "最小 X", "最小 Y", "最小 Z", "长 X", "宽 Y", "高 Z"),
                            ([desc, *(mm(getattr(b,k)) for k in ("x","y","z","dx","dy","dz"))]
                             for desc,b in (("改前",original),("试改",new)))))
    parts.append("<h2>尺寸依据</h2>")
    parts.append(f'<p>坐标按板图正面，X 向右、Y 向上，壳内底面 Z 为 0。架高 {mm(s.height)} mm，'
                 f'板厚 {mm(s.thickness)} mm，内高 {mm(s.inner)} mm。表内为就位坐标，单位 mm。</p>')
    parts.append(_table(("包络", "所属", "X", "Y", "Z", "长", "宽", "高", "来源"),
                        ([b.name,GROUPS[b.group],*(mm(getattr(b,k)) for k in ("x","y","z","dx","dy","dz")),
                          b.source or "待补"] for b in s.boxes)))
    parts.append('<p class="muted">PCB 按实心外框，底面和上盖内平面按水平面，其余仅查列出的长方体。'
                 '未建模的侧壁、支柱、孔槽、卡扣变形、线束、旋转装配及强度均需另核。'
                 '不能依此直接加工。<a href="装入输入.json" download>装入输入</a></p>')
    return _page("合榫　装入与合盖复查", "".join(parts), STYLE)


RISE_STATUS = {"pending": "还缺读数或条件", "recheck": "需复查", "partial": "仅部分可比",
               "compared": "三轮可比"}
VERDICTS = {"lower": "三轮均降低且超过读数误差界限", "higher": "三轮均升高且超过读数误差界限",
            "mixed": "三轮有升有降", "uncertain": "至少一轮未超过读数误差界限",
            "readings": "未填仪表误差，仅列读数差"}
CHANNELS = {"surface": "表面温升", "air": "空气温升"}


def signed(n):
    return f"{n:+.2f}" if abs(n) >= .005 else ("0.00" if n == 0 else f"{n:+.6f}")


def _rise_plot(series):
    # Absolute zero is meaningful here. Use one scale for both groups and all pairs.
    values = series["values_k"]
    unit = max(max(values), 1.)
    out = ['<div class="plot" aria-hidden="true">']
    for i in range(3):
        out.append('<div><strong>第 '+str(i+1)+' 轮</strong>')
        for g,k in (("A", i), ("B", i+3)):
            out.append(f'<p>{g}<i style="width:{values[k]/unit*65:.4f}%"></i>{values[k]:.2f}</p>')
        out.append('</div>')
    return "".join(out)+"</div>"


def _value(x):
    return "—" if x is None or x == "" else str(x)


def temperature_page(protocol, rows, data):
    rows = sorted(rows, key=lambda r: r.label)
    mode = "密闭盒" if protocol.sealed else "通风盒"
    parts = [_intro(protocol.identity, protocol.sample, mode+" · "+RISE_STATUS[data["status"]]),
             "<p>A 为改造前，B 为改造后。各组独立测三轮，按序次配对。差值为 B 减 A，负值表示降低。</p>"]
    for text in data["warnings"] + data["reasons"]:
        parts.append('<p class="warn">'+_e(text)+'</p>')
    for key, title in CHANNELS.items():
        series = data[key]
        if not series:
            continue
        parts.append("<section>")
        value = series["mean_delta_k"]
        parts.append(_lead(f"{title}平均变化 {signed(value)} K",
                           {"lower":"ok", "higher":"bad"}.get(series["verdict"], "warn")))
        relation = "表面减机外环境" if key == "surface" else "出风减进风"
        parts.append(f'<p>{VERDICTS[series["verdict"]]}。按{relation}计算，单位 K。</p>')
        parts.append(_rise_plot(series))
        values = series["values_k"]
        lines = [(str(i+1), f"{values[i]:.2f}", f"{values[i+3]:.2f}", signed(delta))
                 for i,delta in enumerate(series["differences_k"])]
        lines.append(("均值", f'{series["mean_a_k"]:.2f}', f'{series["mean_b_k"]:.2f}', signed(value)))
        lines.append(("最高", f'{series["peak_a_k"]:.2f}', f'{series["peak_b_k"]:.2f}', "—"))
        parts.append(_table(("轮次", "改前 A", "改后 B", "变化"), lines))
        if key == "air" and series["limit_k"] is not None:
            parts.append(f'<p>输入的空气温升目标为 {series["limit_k"]:g} K。请逐轮核对。</p>')
        parts.append("</section>")
    if not (data["surface"] or data["air"]):
        parts.append(_lead("暂不计算改前改后差值", "warn"))
    parts.append("<h2>共同条件与仪表</h2>")
    span = data["ambient_span_c"]
    actual = "待填" if span is None else f"{span:.2f} ℃"
    band = f"{protocol.ambient_band} ℃" if protocol.ambient_band else "待填"
    confirmation = "已勾选" if protocol.confirmed else "待确认"
    parts.append(f"<p>环境温度最高与最低相差 {actual}，允许 {band}。同板同壳、同负载、同测量方法及独立复测{confirmation}。</p>")
    if protocol.accuracy:
        parts.append(f"<p>单次温度读数误差按 ±{protocol.accuracy} ℃ 填写。每轮温升差含四个读数，"
                     f"保守误差界限为 ±{4*float(protocol.accuracy):g} K。未计测点重复定位、负载波动等误差。</p>")
    parts.append("<h2>每轮原始读数</h2>")
    parts.append(_table(("序次", "样机", "工况", "发热 W", "方向", "时长 min", "表面测点", "稳定"),
                        ([r.label, *map(_value, (r.unit, r.condition, r.power, r.attitude, r.minutes,
                                                 r.point, r.stable))] for r in rows)))
    parts.append(_table(("序次", "环境 ℃", "表面 ℃", "表面温升 K", "进风 ℃", "出风 ℃", "空气温升 K"),
                        ([r.label, *map(_value, (r.ambient, r.surface, data["raw_k"]["surface"][i],
                                                 r.inlet, r.outlet, data["raw_k"]["air"][i]))]
                         for i,r in enumerate(rows))))
    if any((r.holes or r.aligned or r.closed or r.spacer or r.clearance or r.bottom) for r in rows):
        parts.append("<h2>随表记录的断电试装</h2>")
        parts.append(_table(("序次", "隔套 mm", "净距 mm", "底隙 mm", "孔位合适", "接口对齐", "闭盖无挤压"),
                            ([r.label, *map(_value, (r.spacer, r.clearance, r.bottom,
                                                     r.holes, r.aligned, r.closed))] for r in rows)))
    parts.append('<p class="muted">横杠表示未提供或不适用。稳定与测点由记录人确认，'
                 '本报告不能证明达到稳态或芯片结温合格。密闭盒不按风量模型评价。'
                 '<a href="温升记录.csv" download>温升记录 CSV</a></p>')
    extra = """
.plot{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;font-size:14px;margin:18px 0}
.plot i{display:inline-block;height:9px;background:#677e94;margin:0 8px 1px}
.plot p+p i{background:#155fba}.plot p{white-space:nowrap}
@media(max-width:760px){.plot{grid-template-columns:1fr;gap:6px}}
@media print{.plot{display:none}}
"""
    return _page("合榫　改造前后温升对照", "".join(parts), STYLE+extra)
