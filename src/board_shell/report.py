"""Self-contained HTML and machine-readable JSON, without private source paths."""
import hashlib
import html
import json
from datetime import datetime
from pathlib import Path
from . import __version__


def _state(status):
    return {"pass": "检查通过", "fail": "发现装配偏差", "incomplete": "信息不完整，无法判定通过"}.get(status, status)


def _number(value, digits=3):
    return "—" if value is None else f"{float(value):.{digits}f}"


def _table(headers, rows):
    esc = lambda value: html.escape(str(value))
    return '<table><thead><tr>' + ''.join('<th>'+esc(v)+'</th>' for v in headers) + '</tr></thead><tbody>' + ''.join(
        '<tr>' + ''.join('<td>'+esc(v)+'</td>' for v in row) + '</tr>' for row in rows) + '</tbody></table>'


def _assembly_sections(result):
    assembly = result.get("assembly")
    if not assembly:
        return ""
    esc = lambda value: html.escape(str(value))
    heights = assembly.get("height_rows", [])
    ports = assembly.get("port_rows", [])
    height_table = _table(["位号", "面", "安装包络高", "Z最低", "Z最高", "实际净距", "所需净距", "碰撞量", "判定 / 缺项"], [
        [r.get("ref", "—"), r.get("side", "—"), *[_number(r.get(key)) for key in
         ("max_height_mm", "z_min_mm", "z_max_mm", "clearance_mm", "required_clearance_mm", "actual_collision_mm")],
         _state(r["status"]) + (" · " + ", ".join(r["missing"]) if r.get("missing") else "")] for r in heights])
    port_table = _table(["接口", "侧板", "左余量", "右余量", "下余量", "上余量", "凹入深度", "朝向", "判定 / 缺项"], [
        [r.get("ref", r.get("id", "—")), r.get("wall_id", "—"),
         *[_number(r.get("margins_mm", {}).get(key)) for key in ("left", "right", "bottom", "top")],
         _number(r.get("recess_mm")), "通过" if r.get("orientation_passed") else "—" if r.get("status")=="incomplete" else "不符",
         _state(r["status"]) + (" · " + ", ".join(r["missing"]) if r.get("missing") else "")] for r in ports])
    sources = _table(["对象", "尺寸依据", "说明"], [[r.get("ref", r.get("id", "—")),
        r.get("source", {}).get("title", "未提供") if isinstance(r.get("source"), dict) else "未提供",
        r.get("source", {}).get("notes", "") if isinstance(r.get("source"), dict) else ""] for r in heights + ports])
    return f'''<h2>元件高度与盖板间隙 · mm</h2><p>{esc(_state(assembly['status']))}。安装包络高是有来源的显式输入，XY与姿态来自原生PCB；未提供的高度不会按零计算。</p>
{_height_svg(assembly)}{height_table}<h2>侧板接口开孔 · U-Z投影 / mm</h2>
<p>正余量表示开孔向包络之外的余量；负值表示越出开孔。还须同时满足所需余量、朝向和凹入深度设置。</p>
{''.join(_port_svg(r) for r in ports)}{port_table}<h2>机械输入依据</h2>{sources}
<p>{esc('；'.join(assembly.get('notes', [])))}</p>'''


def _height_svg(assembly):
    stack = assembly.get("stack", {})
    heights = [r for r in assembly.get("height_rows", []) if "z_max_mm" in r]
    if not heights or "lid_inner_z_mm" not in stack:
        return '<p>没有足够的尺寸生成高度投影。</p>'
    values = [stack["base_z_mm"], stack["lid_inner_z_mm"]] + [r[k] for r in heights for k in ("z_min_mm", "z_max_mm")]
    z0, z1 = min(values)-3, max(values)+4
    width = max(80, len(heights)*10 + 12)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {-z1} {width} {z1-z0}" role="img" aria-label="元件安装高度与盖板间隙图">']
    for key, color, label in (("base_z_mm", "#68727a", "底板"), ("pcb_top_z_mm", "#276b99", "PCB顶面"), ("lid_inner_z_mm", "#68727a", "盖板内面")):
        z = stack[key]
        out.append(f'<line x1="1" y1="{-z}" x2="{width-1}" y2="{-z}" stroke="{color}" stroke-width=".18"/><text x="1" y="{-z-.5}" font-size="1.8">{label} Z={z:.2f}</text>')
    for index, row in enumerate(heights):
        x, color = 8+index*10, "#2d7a56" if row["passed"] else "#bd3038"
        out.append(f'<rect x="{x}" y="{-row["z_max_mm"]}" width="6" height="{row["z_max_mm"]-row["z_min_mm"]}" fill="{color}" fill-opacity=".25" stroke="{color}" stroke-width=".18"/><text x="{x}" y="{-z0-1}" font-size="1.8">{html.escape(row["ref"])}</text>')
    return ''.join(out)+'</svg>'


def _port_svg(row):
    if "envelope_uz_mm" not in row or "opening_uz_mm" not in row:
        return '<p>'+html.escape(str(row.get("id", "接口")))+'：信息不足，未绘制投影。</p>'
    envelope, opening = row["envelope_uz_mm"], row["opening_uz_mm"]
    u0, z0, u1, z1 = min(envelope[0],opening[0])-3,min(envelope[1],opening[1])-3,max(envelope[2],opening[2])+3,max(envelope[3],opening[3])+3
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{u0} {-z1} {u1-u0} {z1-z0}" role="img" aria-label="接口与侧板开孔投影">']
    for rect, color, fill in ((opening,"#808890","#f4f5f6"),(envelope,"#276b99" if row["passed"] else "#bd3038","none")):
        out.append(f'<rect x="{rect[0]}" y="{-rect[3]}" width="{rect[2]-rect[0]}" height="{rect[3]-rect[1]}" fill="{fill}" stroke="{color}" stroke-width=".18"/>')
    out.append(f'<text x="{u0+1}" y="{-z0-1}" font-size="1.4">{html.escape(str(row.get("ref",row["id"])))} · 灰色开口 / 彩色接口包络</text></svg>')
    return ''.join(out)


def export_report(target_dir, pcb, panel, config, result, source_info=None):
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    sources = {}
    for label, value in (source_info or {}).items():
        path = Path(str(value))
        if label in {"assembly", "assembly_json"} and config.get("assembly", {}).get("source_files"):
            sources[label] = {"filename": path.name, "files": config["assembly"]["source_files"]}
            continue
        if path.suffix.lower() == ".dxf" and panel.get("source_sha256"):
            sources[label] = {"filename": path.name, "sha256": panel["source_sha256"]}
            continue
        if path.suffix.lower() == ".eprj3" and pcb.get("source_files"):
            sources[label] = {"filename": path.name, "snapshot_sha256": pcb.get("source_sha256"),
                              "files": pcb["source_files"]}
            continue
        if path.is_file():
            sources[label] = {"filename": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            if path.suffix.lower() == ".eprj3":
                sources[label]["associated_pcb_sha256"] = {
                    p.relative_to(path.parent).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in sorted((path.parent / "pcb").glob("*.epcb2"))}
        else:
            sources[label] = {"filename": path.name}
    # CLI bridge contains its session/work paths; only geometric and version fields belong in a shareable report.
    clean_pcb = {k: pcb[k] for k in ("pcb_id", "name", "holes", "outline", "eda_version", "pcbs", "warnings", "component_count", "components", "pins", "coverage", "default_selected_hole_ids", "scope", "hole_scope", "source_sha256", "source_files") if k in pcb}
    clean_panel = {k: panel[k] for k in ("areas", "holes", "units") if k in panel}
    payload = {"schema": "board-shell-check/report-2", "software": "钣金协同工作台 · 板壳校核 " + __version__,
               "created_local": datetime.now().astimezone().isoformat(timespec="seconds"),
               "scope": "直线板框、毫米矩形安装范围、明确勾选的圆孔；封装孔覆盖见coverage。可选元件安装高度及正交侧板开孔包络投影。尺寸依据为显式机械参数，不验证电气性能或实体装配",
               "sources": sources, "pcb": clean_pcb, "panel": clean_panel, "config": config, "result": result}
    jp = target / "检查结果.json"
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")
    esc = lambda s: html.escape(str(s))
    rows = result.get("rows", [])
    table = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in [
        r.get("name", r.get("pcb_id", "")), f'{r["pcb_x"]:.4f}', f'{r["pcb_y"]:.4f}',
        f'{r["panel_x"]:.4f}', f'{r["panel_y"]:.4f}', f'{r["dx"]:+.4f}', f'{r["dy"]:+.4f}',
        f'{r["distance"]:.4f}', f'{r["pcb_diameter"]:.3f}', f'{r["panel_diameter"]:.3f}',
        "通过" if r["passed"] else "超差"]) + "</tr>" for r in rows)
    svg = _svg(pcb, panel, config, result)
    passed = result["passed"]
    status = result.get("status", "pass" if passed else "fail")
    status_color = "#247b50" if passed else "#9a6619" if status == "incomplete" else "#bd3038"
    settings = json.dumps(config, ensure_ascii=False, indent=2)
    warnings = "；".join(pcb.get("warnings", []) + panel.get("warnings", []))
    evidence = json.dumps(sources, ensure_ascii=False, indent=2)
    overrun = result.get("board_overrun", {})
    edges = " / ".join(f"{k}: {float(v):.4f} mm" for k, v in overrun.items())
    hp = target / "检查报告.html"
    hp.write_text(f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>板壳校核检查报告</title>
<style>body{{font:15px "Microsoft YaHei",sans-serif;color:#20262b;background:#f5f6f7;margin:32px auto;max-width:1120px;padding:0 24px}}header{{border-bottom:2px solid #252b30;padding-bottom:20px}}h1{{font-size:26px}}h2{{font-size:18px;margin-top:30px}}p{{line-height:1.7}}.status{{font-size:24px;color:{status_color}}}svg{{background:white;max-height:440px;width:100%;border:1px solid #dce0e3}}table{{width:100%;border-collapse:collapse;background:white;font-variant-numeric:tabular-nums}}th,td{{padding:12px 8px;text-align:right;border-bottom:1px solid #e1e4e7;font-size:13px}}th:first-child,td:first-child{{text-align:left}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:18px;font-size:12px}}footer{{color:#5f666d;margin:28px 0}}@media print{{body{{background:white;margin:0;max-width:none}}}}</style>
<header>钣金协同工作台 · 板壳校核 <small>{esc(__version__)} 本地预览版</small><h1>PCB 与机壳装配校核报告</h1>
<p class="status">{esc(_state(status))}</p><p>{esc(payload['created_local'])} · {esc(pcb.get('pcb_id',''))}</p></header>
<h2>叠图 · 毫米坐标</h2>{svg}<p>蓝色：变换后的 PCB；灰色：DXF 安装范围与底板孔；红色：超差孔中心及连线。</p>
<p>{esc(payload['scope'])}</p><p>{esc(warnings)}</p>
<h2>安装孔中心偏差</h2><p>判定：欧氏中心距离 ≤ {esc(config.get('tolerance_mm', 0.3))} mm。原点与旋转由用户显式设定，不进行多孔自动拟合。此值是检查参数，须按实际图纸设定。孔径列示供核对，孔径配合不参与本版通过判定。</p>
<table><thead><tr>{''.join('<th>'+x+'</th>' for x in ['孔','PCB X','PCB Y','底板 X','底板 Y','ΔX','ΔY','距离','PCB Ø','底板 Ø','判定'])}</tr></thead><tbody>{table}</tbody></table>
<h2>板框与允许安装范围</h2><p>{esc(edges)}</p><p>边界容差：{esc(config.get('edge_tolerance_mm', 0.01))} mm。单位均为 mm。</p>
{_assembly_sections(result)}
<h2>复算参数</h2><pre>{esc(settings)}</pre><h2>输入文件指纹</h2><pre>{esc(evidence)}</pre>
<footer>{esc(payload['scope'])}。报告只代表所列文件和参数的计算结果；物理打样与异机兼容未验证。完整坐标、原始板框与判定数据见同目录“检查结果.json”。</footer></html>''', "utf-8")
    return {"html": str(hp), "json": str(jp)}


def _svg(pcb, panel, config, result):
    from .core import transform_point
    outline = [transform_point(p, config) for p in pcb["outline"]]
    area = next(a for a in panel["areas"] if a["id"] == config["area_id"])
    pts = outline + area["points"] + [[h["x"], h["y"]] for h in panel["holes"]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, y0, w, h = min(xs)-5, min(ys)-5, max(xs)-min(xs)+10, max(ys)-min(ys)+10
    xy = lambda p: f"{float(p[0]):.5f},{-float(p[1]):.5f}"
    items = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {-y0-h} {w} {h}">',
             f'<polygon points="{" ".join(map(xy,area["points"]))}" fill="#f4f5f6" stroke="#848d94" stroke-width=".18"/>',
             f'<polygon points="{" ".join(map(xy,outline))}" fill="#e7f0f8" fill-opacity=".6" stroke="#276b99" stroke-width=".24"/>']
    for hole in panel["holes"]:
        items.append(f'<circle cx="{hole["x"]}" cy="{-hole["y"]}" r="{hole["diameter"]/2}" fill="white" stroke="#808890" stroke-width=".16"/>')
    for row in result["rows"]:
        color = "#276b99" if row["passed"] else "#c5303b"
        items.append(f'<circle cx="{row["pcb_x"]}" cy="{-row["pcb_y"]}" r="{row["pcb_diameter"]/2}" fill="none" stroke="{color}" stroke-width=".22"/>')
        items.append(f'<line x1="{row["panel_x"]}" y1="{-row["panel_y"]}" x2="{row["pcb_x"]}" y2="{-row["pcb_y"]}" stroke="{color}" stroke-width=".3"/>')
        items.append(f'<text x="{row["pcb_x"]+2.2}" y="{-row["pcb_y"]-1.2}" fill="{color}" font-family="sans-serif" font-size="1.7">{html.escape(row["name"])}</text>')
    items.append("</svg>")
    return "".join(items)
