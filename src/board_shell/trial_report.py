"""Portable, script-free and printable readback sheet."""
from __future__ import annotations

import base64
from html import escape

from .trial_render import png
from .trial_wall import SIDE_NAMES
from .stl import BASES

NAMES = {"ring":"单孔环", "strip":"双孔试条", "Y":"三孔 Y 形骨架", "X":"四孔 X 形骨架", "box":"原模型局部试件"}
STATES = {"within":"选中孔位在公差内", "outside":"孔位需复核", "partial":"部分位置未配对", "none":"未对孔"}
SIDES = {"left":"左", "right":"右", "top":"上", "bottom":"下"}


def fmt(value, digits=3):
    return f"{value:.{digits}f}"


def seq(values, sep=" × ", digits=3):
    return sep.join(fmt(v,digits) for v in values)


def _e(text):
    return escape(str(text), quote=True)


def _table(headers, rows):
    return ("<table><thead><tr>"+"".join(f"<th>{_e(h)}</th>" for h in headers)+"</tr></thead><tbody>"+
            "".join("<tr>"+"".join(f"<td>{_e(v)}</td>" for v in row)+"</tr>" for row in rows)+"</tbody></table>")


def _detail(r):
    s = r["settings"]
    if r["mode"] in ("frame", "upright"):
        return (f'环宽 {fmt(s["rim"],2)}　筋宽 {fmt(s["web"],2)}　厚 {fmt(s["thickness"],2)}　'
                f'直径补偿 {s["compensation"]:+.2f} mm。补偿只改变孔径。')
    a = [f"{axis} {fmt(lo)} 至 {fmt(hi)}" for axis, lo, hi in zip("XYZ",s["box"],s["box"][3:])]
    return "　".join(a)+" mm。"+("允许剖开孔。" if s["allow_split"] else "保护识别到的圆孔。")


def view_angles(report):
    if report["mode"] == "upright":
        side = report["upright"]["side"]
        return {"front":205, "back":25, "left":115, "right":295}[side], 38
    return (157, 37) if report["mode"] == "crop" else (13, 56)


def title(report):
    base = NAMES[report["shape"]]
    if report["mode"] == "upright":
        return base+" · "+SIDE_NAMES[report["upright"]["side"]]+" 一体件"
    return base


def report_html(trial, filename):
    r = trial.report
    name = title(r)
    cropped = r["mode"] == "crop"
    angle, elev = view_angles(r)
    view = dict(azimuth=angle, elevation=elev)
    image = base64.b64encode(png(trial.triangles, 1000, 560, padding=32, **view)).decode("ascii")
    source = r["source"]
    basis = BASES[source["axis"] if source else "z"]
    plane = basis["u"]+basis["v"]
    subtitle = (f'原模型 {basis["normal"]} = {fmt(source["level_mm"])} mm　·　{plane} 截面　·　'
                f'导入单位 {source["units"]}' if source else "独立手工点　·　XY 平面")
    selected = "、".join(r["selected"]) or "无完整圆孔"
    missed = "、".join(r["omitted"]) or "无"
    ratio = ""
    if r.get("source_volume_mm3", 0) > 0:
        ratio = f'占源网格体积 {100*r["volume_mm3"]/r["source_volume_mm3"]:.1f}%　·　未估算耗材及工时'
    origin_axes = "XYZ" if r["mode"] != "frame" else plane+" / 厚度"
    pieces = []
    if "upright" in r:
        w = r["upright"]
        pieces.append(f'<h2>一体立板　<small>原开口 {w["opening_count"]} 处　·　减重孔 {w["relief_count"]} 处</small></h2>')
        pieces.append(f'<p>立板高 {fmt(w["height_mm"])} mm，壁厚 {fmt(w["wall_mm"])} mm。'
                      f'连接孔环 {_e("、".join(w["hole_tabs"]))}。打印底面向上 {fmt(w["print_datum_z_mm"])} mm'
                      ' 为装配基准面，窗口相对该面的高度保持不变。</p>')
        if w["post_count"]:
            pieces.append(f'<p>一体支柱 {w["post_count"]} 根，高 {fmt(w["post_height_mm"])} mm。'
                          f'网格回读端面外径范围 {fmt(min(p["diameter_mm"] for p in w["posts"]))} 至 '
                          f'{fmt(max(p["diameter_mm"] for p in w["posts"]))} mm。柱孔同轴贯通，未检查板底元件与支柱的完整干涉。</p>')
        if w["measured_bores"]:
            pieces.append(_table(["立板圆孔","回读中心 X, Y, Z","相对底面高度","原始 Ø","回读 Ø"],
                 [(h["label"],seq(h["measured_xyz_mm"],", "),fmt(h["height_from_floor_mm"]),
                   fmt(h["diameter_mm"]),fmt(h["measured_diameter_mm"],4)) for h in w["measured_bores"]]))
            pieces.append("<h2>底孔至立板孔　<small>底板上表面孔心至立板厚度中面孔心 · mm</small></h2>")
            pieces.append(_table(["测量对","坐标差 X, Y, Z","目标空间距","回读空间距"],
                 [(a["a"]+" — "+a["b"],seq(a["delta_xyz_mm"],", "),fmt(a["target_mm"],4),
                   fmt(a["measured_mm"],4)) for a in w["cross_pairs"]]))
        if w["omitted"]:
            pieces.append("<p>未保留的立板圆孔　"+_e("、".join(w["omitted"]))+"</p>")
    if r["holes"]:
        pieces.append("<h2>底孔直径与中心　<small>源坐标系 "+plane+" · mm</small></h2>")
        pieces.append(_table(["孔号","来源","原孔心 "+plane,"原始 Ø","目标 Ø","回读 Ø","孔心偏差"],
            [(row["label"], "手工" if row["origin"] == "manual" else "识别",
              seq(row["uv_mm"], ", "), fmt(row["diameter_mm"]), fmt(row["target_mm"]),
              fmt(row["measured_diameter_mm"],4), fmt(row["center_error_mm"],6)) for row in r["holes"]]))
    if r["pairs"]:
        pieces.append("<h2>中心距　<small>每一对均由回读孔心重算 · mm</small></h2>")
        pieces.append(_table(["测量对","类型","目标","回读","回读 − 目标","实测留空"],
             [(p["a"]+" — "+p["b"], "对角线" if p["diagonal"] else "中心距", fmt(p["target_mm"],4),
               fmt(p["measured_mm"],4), fmt(p["delta_mm"],6), "____________") for p in r["pairs"]]))
    for key, board in r["boards"].items():
        heading = "单板 PCB" if key=="PCB" else _e(key)+" 版"
        pieces.append(f'<h2>{heading}　{STATES[board["status"]]}'
                      f'<small>　孔心公差 {fmt(board["tolerance_mm"])} mm</small></h2>')
        if board["rows"]:
            pieces.append(_table(["孔号","PCB − 试件 Δ"+basis["u"],"Δ"+basis["v"],"中心偏差","误差裕量","结论"],
                [(h["label"], fmt(h["delta_uv_mm"][0],5), fmt(h["delta_uv_mm"][1],5), fmt(h["distance_mm"],5),
                  fmt(h["margin_mm"],5), "范围内" if h["within"] else "复核") for h in board["rows"]]))
    if r["boards"]:
        pieces.append("<p>沿用已配准的 PCB 坐标。中心偏差加网格裕量与孔位公差比较，不做整体拟合。"
                      "孔径补偿、紧固件与实际配合间隙需要另行确认。</p>")
    if r.get("front"):
        w = r["front"]
        l,b,rr,t = w["measured_mm"]
        pieces.append(f"<h2>前窗净距　<small>回读 {fmt(rr-l)} × {fmt(t-b)} mm　·　单截面</small></h2>")
        pieces.append(_table(["版本","紧侧","实际网格净距","要求","结论"],
            [(k+" 版",SIDES[s["critical"]],fmt(s["gap_mm"],5),fmt(s["required_mm"],5),
              "范围内" if s["within"] else "复核") for k,s in w["boards"].items()]))
    notices = list(r["unverified"]) + ((source or {}).get("notes") or [])
    if any(b["status"]=="outside" for b in r["boards"].values()) or any(
            not row["within"] for row in r.get("front",{}).get("boards",{}).values()):
        pieces.insert(0,'<aside style="background:#ffe7e2;color:#ad1e22"><b>存在超限项</b>　请按下表检查孔心位置或窗口净距。此件仅用于定位问题。</aside>')
    if not r["boards"]:
        notices.append("当前试件未关联 PCB。只核对所选数字几何。")
    if "upright" in r:
        notices.append("单侧直立板与孔环连成一件。减重区不代替原壁做避让判断，切片前检查悬垂与支撑。")
    elif not cropped:
        notices.append("平面骨架只验证孔系。未复制壳壁、支柱、加强筋、元件或 Z 向空间。")
    notices.append("未验证网格完整自交、打印工艺、强度、整机干涉与实际装配。")
    notices.append("STL 按毫米、100% 比例切片。先量打印件，再进行断电试装，记录偏差与方向。")
    proof = ["STL SHA-256　"+r["sha256"]]
    if source:
        proof.append("源文件 SHA-256　"+source["sha256"])
    for k,board in r["boards"].items():
        proof.append(("单板" if k=="PCB" else k+" 版")+" PCB SHA-256　"+board["sha256"])
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} · 局部试打核验单</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#eef3f7;color:#162e44;font:15px/1.7 "Microsoft YaHei UI",sans-serif;font-variant-numeric:tabular-nums}}
main{{max-width:1020px;margin:30px auto;background:white;padding:36px 45px;border-top:6px solid #11776f}}
header{{color:#47647d;letter-spacing:1px}}header b{{color:#096d63;float:right}}
h1{{font-size:30px;margin:16px 0 0}}p,small{{color:#50667a}}p{{margin:4px 0 12px}}h2{{font-size:18px;margin:23px 0 9px;break-after:avoid}}
small{{font-size:13px;font-weight:400}}.hero{{background:#f6f9fc;display:grid;grid-template-columns:46% 1fr;align-items:center;padding:10px 12px;gap:16px;break-inside:avoid}}
img{{width:100%;display:block}}strong{{font-size:19px;display:block}}.selection{{padding:12px 0;border-bottom:1px solid #dce6ed;overflow-wrap:anywhere}}
table{{font-size:14px;border-collapse:collapse;width:100%}}th,td{{padding:8px 10px;text-align:right;border-bottom:1px solid #dce6ed}}
th{{background:#eaf2f6;color:#36556c}}th:first-child,td:first-child{{text-align:left}}tr{{break-inside:avoid}}
aside{{margin-top:22px;background:#fef7e9;border-left:3px solid #c48022;padding:12px 17px;font-size:14px;break-inside:avoid}}
footer{{font-size:12px;overflow-wrap:anywhere;color:#526b7f;margin-top:26px}}
@media(max-width:720px){{main{{padding:16px;margin:0}}.hero{{display:block}}th,td{{padding:5px 3px;font-size:11px;overflow-wrap:anywhere}}header b{{float:none;display:block}}}}
@media print{{body{{background:white;font-size:12px}}main{{margin:0;padding:10px}}th,td{{padding:4px 6px;font-size:12px}}@page{{size:A4;margin:12mm}}}}
</style></head><body><main>
<header>钣金协同工作台　/　板壳校核　/　局部试打 <b>数字回读完成　·　实物待测</b></header>
<h1>{name}</h1><p>{_e(subtitle)}</p>
<div class="hero"><img alt="试件网格轴测图" src="data:image/png;base64,{image}"><div>
<strong>{seq(r["size_mm"])} mm</strong><p>打印外形　·　{_e(filename)}</p>
<strong>{r["volume_mm3"]/1000:.3f} cm³</strong><p>{ratio}</p>
闭合单壳　·　{r["triangles"]} 个三角面<br><small>回读偏差上限 0.001 mm，非打印机精度</small></div></div>
<div class="selection"><b>本次核对　{_e(selected)}</b>　　未纳入　{_e(missed)}<br>
{_e(_detail(r))}<br><small>打印零点相对原坐标 {origin_axes}　{seq(r["origin_mm"], ", ",5)} mm</small></div>
{''.join(pieces)}
<aside><b>验证范围与实物记录</b><br>{'<br>'.join(_e(x) for x in notices)}<br>
材料 __________　层高 __________　实测孔径 __________　试装记录 __________________</aside>
<footer>板壳校核 v{_e(r["version"])}　·　试打核验单　·　仅本地生成<br>{'<br>'.join(_e(x) for x in proof)}</footer>
</main></body></html>"""
