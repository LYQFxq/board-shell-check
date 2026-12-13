"""Self-contained HTML and machine-readable JSON, without private source paths."""
import hashlib
import html
import json
import re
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


def _is_stl(panel):
    return panel.get("format") == "stl-section/1"


_ABSOLUTE_PATH = re.compile(
    # A code and a drive can be adjacent (refD:\...). Don't read the s:// in https:// as a drive.
    r"[A-Za-z]:(?:\\|/(?!/))|(?<![A-Za-z0-9])[A-Za-z]://|\\\\[^\\\s]+[\\/]|"
    r"(?<!:)//[^/\s]+/|file:/{1,3}|(?<![A-Za-z0-9/])/(?:Users|home|tmp|mnt|private|opt|var|srv|Volumes)/|"
    r"(?:^|[\s=「（(])/(?![/\s])[^/\\\s]+/",
    re.I)


def _safe_metadata(value, *, identifier_map=False):
    """Keep bounded summary data, never mesh triangle arrays or local paths."""
    if isinstance(value, dict):
        return {key: _safe_metadata(item, identifier_map=key in {"pairs", "component_profiles"} and not identifier_map)
                for key, item in value.items()
                if not (isinstance(key, str) and _ABSOLUTE_PATH.search(key))
                and (identifier_map or key not in {"triangles", "vertices", "faces", "raw_data", "raw_bytes", "source_path", "file_path", "path", "work_path"}
                     or key in {"triangles", "vertices", "faces"} and isinstance(item, int))}
    if isinstance(value, (tuple, list)):
        return [_safe_metadata(item) for item in value]
    if isinstance(value, str) and _ABSOLUTE_PATH.search(value):
        return "[已省略本机绝对路径]"
    return value


def _clean_panel(panel):
    keys = ("areas", "holes", "units", "source_sha256")
    clean = {key: panel[key] for key in keys if key in panel}
    if _is_stl(panel):
        clean.update(format=panel["format"])
        for key in ("source_sha256", "warnings"):
            if key in panel:
                clean[key] = _safe_metadata(panel[key])
        if panel.get("source_name"):
            clean["source_name"] = Path(str(panel["source_name"])).name
        metadata = panel.get("mesh_metadata", {})
        clean["mesh_metadata"] = _safe_metadata({key: metadata[key] for key in
            ("source_format", "declared_units", "scale_to_mm", "bounds_mm", "counts", "quality", "axis", "level_mm", "basis", "max_chord_error_mm", "observed_max_chord_error_mm", "numerical_tolerance_mm", "section_loop_count", "section_segment_count", "scope", "source_geometry_error_mm", "through_holes_verified") if key in metadata})
        clean["unsupported_features"] = [_safe_metadata({key: feature[key] for key in ("id", "reason", "points") if key in feature})
                                         for feature in panel.get("unsupported_features", [])]
    return clean


def _hole_status(row):
    return row.get("status", "pass" if row["passed"] else "fail")


def _hole_label(row):
    return {"pass": "通过", "fail": "超差", "incomplete": "信息不完整"}.get(_hole_status(row), "信息不完整")


def _hole_color(row):
    return {"pass": "#276b99", "fail": "#c5303b", "incomplete": "#9a6619"}.get(_hole_status(row), "#9a6619")


def _stl_sections(panel, result):
    if not _is_stl(panel):
        return "", "", ""
    esc = lambda value: html.escape(str(value))
    metadata = panel.get("mesh_metadata", {})
    basis = metadata.get("basis", {})
    bounds = metadata.get("bounds_mm", {})
    section = ("法向=" + str(basis.get("normal", "未知")) + "，U=" + str(basis.get("u", "未知")) + "，V=" + str(basis.get("v", "未知")))
    provenance = f'''<section id="stl-provenance"><h2>STL 来源与选定截面</h2>
<p>源文件：{esc(panel.get('source_name', '未提供文件名'))}；SHA256：{esc(panel.get('source_sha256', '未提供'))}。</p>
<p>声明源单位：{esc(metadata.get('declared_units', '未知'))}；换算到毫米的倍率：{esc(metadata.get('scale_to_mm', '未知'))}。
截面轴：{esc(metadata.get('axis', '未知'))}；选定平面位置：{esc(_number(metadata.get('level_mm'), 4))} mm；{esc(section)}。</p>
<p>网格毫米包围范围 min={esc(json.dumps(bounds.get('min'), ensure_ascii=False))}，max={esc(json.dumps(bounds.get('max'), ensure_ascii=False))}。
原 CAD / 实物几何误差：{esc('未知，不能按零处理' if metadata.get('source_geometry_error_mm') is None else _number(metadata['source_geometry_error_mm'], 6)+' mm')}。</p>
<p>用户设置的截面近似量上限：{esc(_number(metadata.get('max_chord_error_mm'), 6))} mm；本截面圆候选实得最大弦差：{esc(_number(metadata.get('observed_max_chord_error_mm'), 6))} mm。
孔近似量由该孔径向拟合残差、实得弦差及数值裕量组成；fine仅表示针对网格的近似量满足设置上限。</p>
<p>只检查所选网格截面与声明的二维安装关系。拟合圆、弦差和误差预算针对输入网格，不还原 CAD 圆，不保证制造精度；未验证孔贯穿、未选截面或完整三维干涉。</p>
<pre data-role="stl-mesh-metadata">{esc(json.dumps(metadata, ensure_ascii=False, indent=2))}</pre></section>'''
    target_holes = {hole['id']: hole for hole in panel.get('holes', [])}
    detail_rows = []
    for row in result.get('rows', []):
        hole = target_holes.get(row.get('panel_id'), {})
        interval = row.get('distance_interval_mm')
        interval_text = "未知" if not isinstance(interval, list) or len(interval) != 2 else f"[{_number(interval[0], 6)}, {_number(interval[1], 6)}]"
        detail_rows.append([row.get('name', row.get('pcb_id', '')), row.get('quality', hole.get('quality', '未知')),
                            _number(hole.get('approximation_mm'), 6), _number(row.get('error_budget_mm'), 6),
                            interval_text, _number(hole.get('fit_residual_mm'), 6), _number(hole.get('max_chord_error_mm'), 6),
                            _state(_hole_status(row)) + (' · '+str(row['message']) if row.get('message') else '')])
    precision = '<section id="stl-hole-precision"><h2>STL 孔位近似与判定裕量 · mm</h2><p>中心距离 d 的判定区间为 [max(0, d−e), d+e]，e 为目标截面孔的误差预算。粗网格、未解析特征或区间跨越容差时不能判为通过。孔径为截面拟合结果，仅列示供核对。</p>' + _table(
        ['孔', '网格质量', '孔近似量', '误差预算 e', '中心距区间', '拟合残差', '弦差量', '判定 / 说明'], detail_rows) + '</section>'
    issues = []
    for item in result.get('mechanical_issues', []):
        issues.append('未支持机械特征：'+str(item.get('id', ''))+' · '+str(item.get('reason', '')))
    for item in result.get('outline_violations', []):
        issues.append('板框越出实际截面边界：'+json.dumps(item, ensure_ascii=False, sort_keys=True))
    if issues:
        outline = '<section id="stl-outline-issues"><h3>实际截面边界与未支持项</h3><ul>' + ''.join('<li>'+esc(item)+'</li>' for item in issues) + '</ul></section>'
    else:
        outline = '<p>实际截面简单多边形边界未检出越出项；本结论限于所选截面。</p>'
    return provenance, precision, outline


def _obstacle_sections(assembly):
    check = assembly.get("obstacle_check")
    if not check:
        return '<p>局部障碍未判断。仅有支柱高度不能确定每根支柱的实体位置。</p>'
    labels = {"solid": "实体", "keepout": "禁区"}
    table = _table(["障碍", "对象", "平面净距", "竖向净距", "高度方向重叠", "最小净距", "要求", "判定"], [
        [r["obstacle_id"], r["ref"],
         *[_number(r.get(k)) for k in ("xy_gap_mm", "z_gap_mm", "z_overlap_mm", "clearance_mm",
                                        "required_clearance_mm")], r["message"]] for r in check["rows"]])
    description = []
    for ob in check["obstacles"]:
        low, high = ob["z_range_mm"]
        basis = ob.get("source") or {}
        title = basis.get("title", "缺尺寸依据") if isinstance(basis, dict) else "缺尺寸依据"
        description.append(f'{ob["id"]} · {labels[ob["kind"]]} · Z={low:g} 至 {high:g} mm · {title}')
    return f'''<section id="local-obstacles"><h2>局部障碍与包络 · mm</h2>
<p>已知不通过 {check["failed_count"]} 项，资料不足 {check["incomplete_count"]} 项。{html.escape(check["scope"])}</p>
<p>{html.escape(" ｜ ".join(description))}</p>
<p>最小净距由平面和竖向净距合成。只有平面内部相交且高度方向重叠，才标为包络干涉或侵入禁区。
表中高度方向重叠只表示 Z 区间交集长度，不代表最小移出距离。净距不足与实际重叠分列。</p>
{table}</section>'''


def _assembly_sections(result):
    assembly = result.get("assembly")
    if not assembly:
        return "<p>本次只检查二维孔位与板框。高度、接口和局部障碍均未判断。</p>"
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
         _state(r["status"]) + (" · " + r.get("message", "") + " · " + ", ".join(r["missing"]) if r.get("missing") else "")] for r in ports])
    sources = _table(["对象", "尺寸依据", "说明"], [[r.get("ref", r.get("id", "—")),
        r.get("source", {}).get("title", "未提供") if isinstance(r.get("source"), dict) else "未提供",
        r.get("source", {}).get("notes", "") if isinstance(r.get("source"), dict) else ""] for r in heights + ports])
    stack = assembly.get("stack", {})
    stack_info = (f'板底 Z={_number(stack["pcb_bottom_z_mm"])}，板顶 Z={_number(stack["pcb_top_z_mm"])}，'
                  f'盖板内面 Z={_number(stack["lid_inner_z_mm"])} mm。' +
                  ("板厚层通过。" if assembly.get("stack_passed") else "板厚层不通过。")) if stack else "堆叠尺寸缺失。"
    return f'''{_obstacle_sections(assembly)}
<h2>元件高度与盖板间隙 · mm</h2><p>{esc(stack_info)}安装包络高是有来源的显式输入，XY与姿态来自原生PCB。未提供的高度不会按零计算。</p>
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
    from .input_guard import check_destination
    from .report_delivery import publish_report_pair, REPORT_NAMES
    check_destination(target_dir, (source_info or {}).values(), REPORT_NAMES.values())
    return publish_report_pair(target_dir, lambda stage: _write_report_files(
        stage, pcb, panel, config, result, source_info))


def _write_report_files(target_dir, pcb, panel, config, result, source_info=None):
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    # Shareable copies only: profile provenance and arbitrary nested metadata can
    # contain local paths even when bridge session fields have been omitted.
    pcb, panel, config, result = [_safe_metadata(value) for value in (pcb, panel, config, result)]
    sources = {}
    for label, value in (source_info or {}).items():
        path = Path(str(value))
        if label in {"assembly", "assembly_json"} and config.get("assembly", {}).get("source_files"):
            sources[label] = {"filename": path.name, "files": config["assembly"]["source_files"]}
            continue
        if path.suffix.lower() in {".dxf", ".stl"} and panel.get("source_sha256"):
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
    clean_panel = _safe_metadata(_clean_panel(panel))
    sources = _safe_metadata(sources)
    is_stl = _is_stl(clean_panel)
    scope = ("所选STL网格截面、毫米简单多边形安装范围、明确勾选的圆孔；按截面孔近似误差预算判定，不推断原CAD或制造精度。可选元件安装高度及正交侧板开孔包络投影，不验证电气性能或实体装配" if is_stl else
             "直线板框、毫米矩形安装范围、明确勾选的圆孔；封装孔覆盖见coverage。可选元件安装高度及正交侧板开孔包络投影。尺寸依据为显式机械参数，不验证电气性能或实体装配")
    if result.get("assembly", {}).get("obstacle_check"):
        scope += "。包含已声明的局部静态包络，未扣除板孔与内槽，不检查安装路径或任意三维实体。"
    payload = {"schema": "board-shell-check/report-2", "software": "钣金协同工作台 · 板壳校核 " + __version__,
               "created_local": datetime.now().astimezone().isoformat(timespec="seconds"),
               "scope": scope,
               "sources": sources, "pcb": clean_pcb, "panel": clean_panel, "config": config, "result": result}
    jp = target / "检查结果.json"
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), "utf-8")
    esc = lambda s: html.escape(str(s))
    rows = result.get("rows", [])
    table = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in [
        r.get("name", r.get("pcb_id", "")), f'{r["pcb_x"]:.4f}', f'{r["pcb_y"]:.4f}',
        f'{r["panel_x"]:.4f}', f'{r["panel_y"]:.4f}', f'{r["dx"]:+.4f}', f'{r["dy"]:+.4f}',
        f'{r["distance"]:.4f}', f'{r["pcb_diameter"]:.3f}', f'{r["panel_diameter"]:.3f}',
        _hole_label(r)]) + "</tr>" for r in rows)
    svg = _svg(pcb, panel, config, result)
    passed = result["passed"]
    status = result.get("status", "pass" if passed else "fail")
    status_color = "#247b50" if passed else "#9a6619" if status == "incomplete" else "#bd3038"
    settings = json.dumps(config, ensure_ascii=False, indent=2)
    warnings = "；".join(pcb.get("warnings", []) + clean_panel.get("warnings", panel.get("warnings", [])))
    evidence = json.dumps(sources, ensure_ascii=False, indent=2)
    overrun = result.get("board_overrun", {})
    edges = " / ".join(f"{k}: {float(v):.4f} mm" for k, v in overrun.items())
    stl_provenance, stl_precision, stl_outline = _stl_sections(clean_panel, result)
    if not is_stl and result.get("outline_violations"):
        stl_outline = '<ul>' + ''.join(
            f'<li>B{i} · 顶点 ({p["point"][0]:.5f}, {p["point"][1]:.5f}) 至允许范围最近距离 {p["distance_mm"]:.6f} mm</li>'
            for i, p in enumerate(result["outline_violations"], 1)) + '</ul>'
    outline_status = "通过" if result.get("outline_passed") else "不通过"
    obstacle = (result.get("assembly") or {}).get("obstacle_check")
    local_result = _state(obstacle["status"]) if obstacle else "未判断"
    scope_line = (f'孔位通过 {sum(row["passed"] for row in rows)}/{len(rows)}  ·  板框{outline_status}'
                  f'  ·  局部障碍{local_result}')
    legend = ("蓝色：变换后的PCB；灰色：所选STL截面与拟合圆孔；红色：确定超差；琥珀色：孔位/网格精度信息不足。" if is_stl else
              "蓝色：变换后的 PCB；灰色：DXF 安装范围与底板孔；红色：超差孔中心及连线。")
    criterion = ("STL判定需结合下列中心距区间和网格质量；仅针对该输入网格及所选截面。" if is_stl else "")
    hp = target / "检查报告.html"
    hp.write_text(f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>板壳校核检查报告</title>
<style>body{{font:15px "Microsoft YaHei",sans-serif;color:#20262b;background:#f5f6f7;margin:32px auto;max-width:1120px;padding:0 24px}}header{{border-bottom:2px solid #252b30;padding-bottom:20px}}h1{{font-size:26px}}h2{{font-size:18px;margin-top:30px}}p{{line-height:1.7}}.status{{font-size:24px;color:{status_color}}}svg{{background:white;max-height:440px;width:100%;border:1px solid #dce0e3}}table{{width:100%;border-collapse:collapse;background:white;font-variant-numeric:tabular-nums}}th,td{{padding:12px 8px;text-align:right;border-bottom:1px solid #e1e4e7;font-size:13px}}th:first-child,td:first-child{{text-align:left}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:18px;font-size:12px}}footer{{color:#5f666d;margin:28px 0}}@media print{{body{{background:white;margin:0;max-width:none}}}}</style>
<header>钣金协同工作台 · 板壳校核 <small>{esc(__version__)} 本地预览版</small><h1>PCB 与机壳装配校核报告</h1>
<p class="status">{esc(_state(status))}</p><p>{esc(scope_line)}</p><p>{esc(payload['created_local'])} · {esc(pcb.get('pcb_id',''))}</p></header>
<h2>叠图 · 毫米坐标</h2>{svg}<p>{esc(legend)}</p>
<p>{esc(payload['scope'])}</p><p>{esc(warnings)}</p>
{stl_provenance}<h2>安装孔中心偏差</h2><p>判定：欧氏中心距离 ≤ {esc(config.get('tolerance_mm', 0.3))} mm。{esc(criterion)}原点与旋转由用户显式设定，不进行多孔自动拟合。此值是检查参数，须按实际图纸设定。孔径列示供核对，孔径配合不参与本版通过判定。</p>
<table><thead><tr>{''.join('<th>'+x+'</th>' for x in ['孔','PCB X','PCB Y','底板 X','底板 Y','ΔX','ΔY','距离','PCB Ø','底板 Ø','判定'])}</tr></thead><tbody>{table}</tbody></table>
{stl_precision}<h2>板框与允许安装范围 · {outline_status}</h2><p>{esc(edges)}</p><p>上列四向数值为外包越界参考。以板框外侧点到允许范围的最近欧氏距离判定，边界容差为 {esc(config.get('edge_tolerance_mm', 0.01))} mm。</p>{stl_outline}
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
        color = _hole_color(row)
        items.append(f'<circle cx="{row["pcb_x"]}" cy="{-row["pcb_y"]}" r="{row["pcb_diameter"]/2}" fill="none" stroke="{color}" stroke-width=".22"/>')
        items.append(f'<line x1="{row["panel_x"]}" y1="{-row["panel_y"]}" x2="{row["pcb_x"]}" y2="{-row["pcb_y"]}" stroke="{color}" stroke-width=".3"/>')
        items.append(f'<text x="{row["pcb_x"]+2.2}" y="{-row["pcb_y"]-1.2}" fill="{color}" font-family="sans-serif" font-size="1.7">{html.escape(row["name"])}</text>')
    items.append("</svg>")
    return "".join(items)
