"""Presentation only. Links are fixed local anchors and text is escaped after redaction."""
from __future__ import annotations

from html import escape
import math

from .review import issues
from .ui_outline import outline_items, outline_row, segment_part, SIDE_NAMES


def measurement(value, digits=3, sign=False):
    if value is None:
        return "—"
    n = float(value)
    if not math.isfinite(n):
        return "—"
    fmt = ("+" if sign else "") + f".{digits}f"
    if n and abs(n) < .5 * 10 ** (-digits):
        return format(n, ("+" if sign else "") + ".4g")
    return format(n, fmt)


def _label(atom):
    return escape(str(atom), quote=True)


def outline_overlay(result):
    """World coordinates, in the same Y-up frame and units as the plan."""
    output = []
    for index, item in enumerate(outline_items(result),1):
        point = item.get("point") or item.get("sample_point")
        if not point:
            continue
        x, y = point[0], -point[1]
        part = segment_part(item)
        output.append(f'<g data-mark="B{index}" stroke="#b92339"><title>板框 B{index} · '
                      f'定位 ({x:.4f}, {-y:.4f}) mm</title>')
        if part:
            (u,v), (s,t) = part
            output.append(f'<path d="M {u:.5f} {-v:.5f} L {s:.5f} {-t:.5f}" stroke-width=".65" fill="none"/>')
        output.append(f'<path d="M {x:.5f} {y-1:.5f} l 1 1 -1 1 -1 -1 z" fill="#b92339" stroke="white" stroke-width=".18"/></g>')
    return "".join(output)


def local_ranges(check):
    """Two intervals on one scale. Missing target heights never become zero-height bars."""
    complete = [r for r in check["rows"] if r.get("clearance_mm") is not None and
                r.get("required_clearance_mm") is not None and r["status"]!="incomplete"]
    if not complete:
        return ""
    row = next((r for r in complete if r["status"]=="fail"), None)
    if not row:
        row = min(complete, key=lambda r:r["clearance_mm"]-r["required_clearance_mm"])
    target = next((x for x in check["targets"] if x["id"]==row["target_id"]),None)
    obstacle = next((x for x in check["obstacles"] if x["id"]==row["obstacle_id"]),None)
    if not target or not obstacle or not target.get("z_range_mm"):
        return ""
    lower,upper=target["z_range_mm"]
    start,end=obstacle["z_range_mm"]
    origin=min(lower,start)
    span=max(upper,end)-origin
    if span<=0:
        return ""

    def span_style(lo,hi):
        return f'left:{(lo-origin)/span*100:.6f}%;width:{(hi-lo)/span*100:.6f}%'

    def bar(ref,layer,lo,hi):
        return (f'<div class="barline" data-layer="{layer}" data-z="{lo:.6f},{hi:.6f}">'
                f'<b>{_label(ref)}</b><div class="track"><i style="{span_style(lo,hi)}"></i></div>'
                f'<span>{measurement(lo)} – {measurement(hi)} mm</span></div>')

    overlap = row.get("z_overlap_mm",0)
    band=""
    caption = "平面投影重合" if row.get("xy_overlap") else "平面净距 "+measurement(row.get("xy_gap_mm"))+" mm"
    if overlap>0 and row.get("xy_overlap"):
        band=(f'<div class="common" data-z-overlap="{overlap:.6f}"><i '
              f'style="{span_style(max(lower,start),min(upper,end))}"></i></div>')
        caption+="　·　Z 重叠 "+measurement(overlap)+" mm"
    else:
        caption+="　·　最小净距 "+measurement(row["clearance_mm"])+" mm"
    pair=_label(row["obstacle_id"]+" × "+row["ref"])
    return (f'<figure class="intervals" data-local-pair="{pair}"><figcaption><b>{pair}　·　Z 高度区间</b>'
            f'<span>{_label(caption)}</span></figcaption><div class="slab">'
            +bar(row["ref"],"target",lower,upper)+bar(row["obstacle_id"],"obstacle",start,end)+band
            +'</div></figure>')


def _findings_line(issue, result, marks):
    kind, i = issue["locate"]
    a = result.get("assembly") or {}
    if kind == "hole":
        row = result["rows"][i]
        delta = "ΔX " + measurement(row["dx"], 4, True) + "  ΔY " + measurement(row["dy"], 4, True)
        separation = f'中心距 {measurement(row["distance"],4)} mm'
        interval = row.get("distance_interval_mm")
        if interval and len(interval)==2:
            separation = "区间 " + " – ".join(measurement(x, 5) for x in interval) + " mm"
        return "holes", str(row["name"])+" · 孔位", (
            f'{delta} mm　{separation}　容差 {measurement(result["tolerance_mm"],4)} mm')
    if kind == "outline":
        if i >= len(marks):
            return "outline", issue["label"], issue["note"]
        mark = marks[i]
        _, mode, side, point = outline_row(i,mark)
        extra = ""
        if mark.get("overrun_mm") is not None:
            extra = "　超出 "+measurement(mark["overrun_mm"], 4)+" mm"
        elif mark.get("distance_mm") is not None:
            extra = "　该点到边界 "+measurement(mark["distance_mm"],5)+" mm"
        return "outline", f"板框 B{i+1}", f"{mode} · {side}　定位 {point} mm{extra}"
    if kind == "model":
        row = result["mechanical_issues"][i]
        return "outline", "截面 · " + str(row.get("id",i+1)), row.get("reason") or "需核对机械特征"
    if kind == "obstacle":
        row = a["obstacle_check"]["rows"][i]
        text = row.get("message", "")
        if row["kind"] in ("interference","keepout"):
            text += f'　Z 重叠 {measurement(row["z_overlap_mm"])} mm'
        elif row.get("clearance_mm") is not None:
            text += f'　净距 {measurement(row["clearance_mm"])} mm'
        limit = row.get("required_clearance_mm")
        if limit is not None:
            text += f'　净距要求 {measurement(limit)} mm'
        if row["kind"] == "clearance" and row.get("shortfall_mm",0) > 0:
            text += f'　还差 {measurement(row["shortfall_mm"])} mm'
        return "local-obstacles", f'{row["obstacle_id"]} × {row["ref"]}', text
    if kind == "height":
        row = a["height_rows"][i]
        text = row.get("message", "")
        if row.get("actual_collision_mm",0) > 0:
            text += f'　冲突量 {measurement(row["actual_collision_mm"])} mm'
        elif row.get("clearance_mm") is not None:
            text += f'　实际 {measurement(row["clearance_mm"])} mm'
        if row.get("required_clearance_mm") is not None:
            text += f'　要求 {measurement(row["required_clearance_mm"])} mm'
        return "heights", f'{row["ref"]} · 高度', text or "需补充安装高度及尺寸依据"
    if kind == "port":
        row = a["port_rows"][i]
        margins = row.get("margins_mm") or {}
        text = row.get("message", "")
        if margins:
            side = min(margins,key=margins.get)
            text += f'　{SIDE_NAMES.get(side,side)}侧余量 {measurement(margins[side],3,True)} mm'
        if row.get("orientation_passed") is False and row["status"] != "incomplete":
            text += "　朝向不符"
        return "ports", f'{row.get("ref") or row["id"]} · 接口', text or "请核对接口资料"
    return "heights", "装配堆叠", issue["note"]


def _best_local(assembly):
    rows = assembly.get("obstacle_check",{}).get("rows",[])
    visible = [r for r in rows if r.get("clearance_mm") is not None and
               r.get("required_clearance_mm") is not None]
    if not visible:
        return ""
    row = min(visible, key=lambda r:r["clearance_mm"]-r["required_clearance_mm"])
    item = f'{row["obstacle_id"]} × {row["ref"]}'
    reading = (f'净距 {measurement(row["clearance_mm"])} mm　'
               f'要求 {measurement(row["required_clearance_mm"])} mm')
    return (f'<a class="reading good" href="#local-obstacles"><b>{_label(item)}</b>'
            f'<span>局部余量最小　{_label(reading)}</span><em>查看明细 ↓</em></a>')


def report_header(version, payload, summary, verdict):
    result = payload["result"]
    a = result.get("assembly") or {}
    status = result["status"]
    finding_list = issues(result)
    marks = outline_items(result)
    failed = sum(r["status"]=="fail" for r in finding_list)
    pending = len(finding_list)-failed
    fragments = []
    for item in finding_list:
        anchor,title,message = _findings_line(item, result, marks)
        group, index = item["locate"]
        state,caption = ("bad","不通过") if item["status"]=="fail" else ("pending","待核对")
        fragments.append(
            f'<a class="reading {state}" data-finding="{group}-{int(index)}" href="#{anchor}">'
            f'<b>{_label(title)}</b><span>{_label(message)}</span><em>{caption} ↓</em></a>')
    if not finding_list and status=="pass":
        nearest = _best_local(a)
        if nearest:
            fragments.append(nearest)
    scope = ("仅二维　·　未检查高度、接口与局部障碍" if not a else
             "本次检查范围　·　仅按给定投影、高度及装配基准复核" if a.get("obstacle_check") else
             "本次检查范围　·　孔位、板框及装配输入，未判断局部障碍")
    if a.get("missing"):
        scope = "装配资料不足　·　先补齐堆叠，再判断相关净距"
    nav = [("overlay","叠图"), ("holes","孔位"), ("outline","板框")]
    if payload["panel"].get("format") == "stl-section/1":
        nav.append(("stl-hole-precision","截面精度"))
    if a.get("obstacle_check"):
        nav.append(("local-obstacles","局部干涉"))
    if a:
        nav.extend([("heights","装配高度"),("ports","侧板接口")])
    nav.extend([("settings","复算参数"),("source-files","输入指纹")])
    links = "".join(f'<a href="#{anchor}">{caption}</a>' for anchor,caption in nav)
    when = payload["created_local"].replace("T"," ",1)
    pcb_id = payload["pcb"].get("pcb_id") or "未提供编号"
    return f'''<header id="top">
<div class="brand"><strong>钣金协同工作台　·　板壳校核</strong><small>v{_label(version)}　/　本地预览</small></div>
<div class="panel">
<div class="line"><h1>PCB 与机壳装配校核报告</h1><small>{_label(when)}　·　PCB {_label(pcb_id)}</small></div>
<div class="line"><p class="status">{_label(verdict)}</p>
<div class="counts"><b class="{'bad' if failed else ''}">已知问题 {failed}</b>
<b class="{'pending' if pending else ''}">待补充 {pending}</b></div></div>
<p class="summary">{_label(summary)}</p><p class="scope">{_label(scope)}</p>
<div class="findings">{''.join(fragments)}</div>
<nav aria-label="跳到报告章节">{links}</nav></div></header>'''


def scroll_table(content):
    return ('<div class="scroll-table" role="region" aria-label="数据表格，可横向滚动" tabindex="0">'
            +content+"</div>")


def stylesheet(status_color):
    return """:root{--ink:#142d45;--muted:#50687e;--blue:#1365bd;--rule:#d8e2ed;--red:#b32436;--green:#086952;--amber:#855305;--status:VAR_STATUS}
*{box-sizing:border-box}body{margin:0;background:#edf2f7;color:var(--ink);font:15px/1.62 "Microsoft YaHei UI","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
html{scroll-padding-top:20px}h1,h2,h3,p,pre{margin:0}p{color:var(--muted);margin:9px 0;overflow-wrap:anywhere}h1{font-size:24px;line-height:1.4}h2{font-size:20px;line-height:1.45;margin:32px 0 12px;border-top:1px solid var(--rule);padding-top:22px}h3{font-size:17px;margin-top:15px}li{overflow-wrap:anywhere}
header,main,footer{max-width:1220px;margin:0 auto}header{margin-top:22px}main,.panel{background:white;padding:22px 32px}main{padding-top:12px;padding-bottom:30px}main>h2:first-child{margin-top:0;border:0;padding-top:4px}.panel{border-bottom:2px solid #e6edf4}footer{padding:18px 4px 36px;font-size:14px;color:var(--muted)}
.brand,.line,.counts,nav{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 16px}.brand{background:#112c46;color:white;padding:14px 32px;font-size:17px}.brand small{font-size:14px;color:#cfdfef}
.line small{font-size:13px;color:var(--muted);overflow-wrap:anywhere}.line+.line{margin-top:15px}.status{color:var(--status);font-weight:700;font-size:25px;margin:0}.counts{font-size:15px;color:var(--muted)}.summary{font-weight:bold;color:var(--ink)}.scope{font-size:14px;margin:4px 0}
.bad{color:var(--red)}.pending{color:var(--amber)}.good{color:var(--green)}
.findings:empty{display:none}.findings{margin:16px 0;max-height:310px;overflow:auto}.reading{display:grid;grid-template-columns:minmax(150px,24%) 1fr auto;gap:4px 22px;border-left:4px solid;align-items:center;padding:11px 16px;text-decoration:none;overflow-wrap:anywhere}.reading+.reading{margin-top:5px}.reading b{font-size:16px}.reading em{font-style:normal;font-weight:bold;white-space:nowrap}.reading span{color:var(--ink)}.reading.bad{background:#fff0f0}.reading.pending{background:#fff5dc}.reading.good{background:#e8f7f1}
a{color:var(--blue);text-underline-offset:3px}a:hover{text-decoration:underline}a:focus-visible,.scroll-table:focus-visible{outline:2px solid var(--blue);outline-offset:-2px}nav{justify-content:flex-start;gap:8px 18px;margin-top:18px}nav a{text-decoration:none;font-weight:bold}h2:target,section:target>h2{background:#e7f1ff;color:#0d56a2}
svg{background:#f9fbfe;max-height:405px;width:100%;border:1px solid var(--rule);display:block;margin-top:15px}
.scroll-table{margin:14px 0;overflow-x:auto;border:1px solid var(--rule)}
table{width:100%;border-collapse:collapse;background:#fff}th,td{padding:10px 12px;text-align:right;border-bottom:1px solid #e6edf4;font-size:14px;vertical-align:top;max-width:38em;overflow-wrap:break-word}th{background:#eaf1f8;color:#2f4d67;white-space:nowrap}td{min-width:5em}tr:nth-child(even) td{background:#f7fafe}td:first-child,th:first-child{text-align:left;min-width:5.5em}
tr:hover td{background:#eef6ff}tr:last-child td{border-bottom:0}tr.problem td:last-child{color:var(--red);font-weight:bold}tr.missing td:last-child{color:var(--amber);font-weight:bold}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f8fb;padding:16px;font:13px/1.55 Consolas,monospace;color:#294962}footer a{display:block;margin-top:10px;font-weight:bold}
.intervals{background:#f3f7fb;border:1px solid var(--rule);margin:14px 0;padding:16px 22px;break-inside:avoid}.intervals figcaption{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;margin-bottom:16px;gap:10px}.slab{--start:18%;--end:24%;position:relative}.barline{display:grid;grid-template-columns:var(--start) 1fr var(--end);align-items:center;min-height:36px}.barline span{text-align:right}.barline b{overflow-wrap:anywhere}.track{background:#dce5ec;height:11px;position:relative}.track i,.common i{display:block;position:absolute;height:100%;background:#1365bd;print-color-adjust:exact}.barline[data-layer=obstacle] i{background:#556b82}.common{position:absolute;inset:5px var(--end) 5px var(--start);pointer-events:none}.common i{background:repeating-linear-gradient(-45deg,#b4223877 0 3px,#ffb1b477 3px 6px);border-inline:1px solid #b42238}
@media(max-width:870px){.barline{font-size:13px}.slab{--start:16%;--end:33%}.intervals{padding:12px}}
@media(max-width:566px){.barline{grid-template-columns:1fr 2fr;gap:5px 0;padding-block:8px}.barline span{grid-column:2;grid-row:1}.barline .track{grid-column:1/-1;grid-row:2}.common{display:none}}
@media(max-width:800px){header{margin-top:0}.brand,main,.panel,footer{padding:16px}h1{font-size:21px}.status{font-size:22px}.line+.line{margin-top:8px}.brand{font-size:15px}.counts{font-size:14px}.reading{grid-template-columns:1fr auto;gap:4px 12px;padding:10px 12px}.reading span{grid-column:1/-1;grid-row:2;font-size:14px}.reading b{font-size:15px}h2{font-size:18px}nav{gap:8px 13px;font-size:14px}th:first-child,td:first-child{position:sticky;left:0;background:#eff5fb;max-width:9em;overflow-wrap:anywhere}}
@media print{body{background:white;color:#142d45;font-size:10pt}.panel,main,.brand,footer{padding:0;max-width:none}header{margin-top:0}.brand,.brand small{background:white;color:var(--ink)}.brand{border-bottom:1px solid var(--rule);padding-bottom:6px;margin-bottom:8px}nav,footer a,.reading em{display:none}.reading{grid-template-columns:1fr 3fr}.reading span{grid-column:auto;grid-row:auto}.findings,.scroll-table{max-height:none;overflow:visible}h2,h3{break-after:avoid}svg{max-height:255px;break-inside:avoid}tr,.reading{break-inside:avoid}thead{display:table-header-group}th,td,td:first-child,th:first-child{position:static;font-size:8pt;padding:4px 3px;white-space:normal;overflow-wrap:anywhere;min-width:0}pre{font-size:8pt;background:white;padding:0}table{table-layout:fixed}footer{margin-top:15px}}
""".replace("VAR_STATUS",status_color)
