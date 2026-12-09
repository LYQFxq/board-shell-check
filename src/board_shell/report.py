"""Self-contained HTML and machine-readable JSON, without private source paths."""
import hashlib
import html
import json
from datetime import datetime
from pathlib import Path


def export_report(target_dir, pcb, panel, config, result, source_info=None):
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    sources = {}
    for label, value in (source_info or {}).items():
        path = Path(str(value))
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
    clean_pcb = {k: pcb[k] for k in ("pcb_id", "name", "holes", "outline", "eda_version", "pcbs", "warnings", "component_count", "scope", "hole_scope", "source_sha256", "source_files") if k in pcb}
    clean_panel = {k: panel[k] for k in ("areas", "holes", "units") if k in panel}
    payload = {"schema": "board-shell-check/report-1", "software": "钣金协同工作台 · 板壳校核 0.1.0",
               "created_local": datetime.now().astimezone().isoformat(timespec="seconds"),
               "scope": "2D直线板框、毫米矩形安装范围、独立圆形非金属化安装孔；封装内孔覆盖范围以读取警告为准。不验证实体装配或电气性能",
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
    settings = json.dumps(config, ensure_ascii=False, indent=2)
    warnings = "；".join(pcb.get("warnings", []) + panel.get("warnings", []))
    evidence = json.dumps(sources, ensure_ascii=False, indent=2)
    overrun = result.get("board_overrun", {})
    edges = " / ".join(f"{k}: {float(v):.4f} mm" for k, v in overrun.items())
    hp = target / "检查报告.html"
    hp.write_text(f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>板壳校核检查报告</title>
<style>body{{font:15px "Microsoft YaHei",sans-serif;color:#20262b;background:#f5f6f7;margin:32px auto;max-width:1120px;padding:0 24px}}header{{border-bottom:2px solid #252b30;padding-bottom:20px}}h1{{font-size:26px}}h2{{font-size:18px;margin-top:30px}}p{{line-height:1.7}}.status{{font-size:24px;color:{'#247b50' if passed else '#bd3038'}}}svg{{background:white;max-height:440px;width:100%;border:1px solid #dce0e3}}table{{width:100%;border-collapse:collapse;background:white;font-variant-numeric:tabular-nums}}th,td{{padding:12px 8px;text-align:right;border-bottom:1px solid #e1e4e7;font-size:13px}}th:first-child,td:first-child{{text-align:left}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:18px;font-size:12px}}footer{{color:#5f666d;margin:28px 0}}@media print{{body{{background:white;margin:0;max-width:none}}}}</style>
<header>钣金协同工作台 · 板壳校核 <small>0.1.0 本地预览版</small><h1>PCB 与底板装配校核报告</h1>
<p class="status">{'检查通过' if passed else '发现装配偏差'}</p><p>{esc(payload['created_local'])} · {esc(pcb.get('pcb_id',''))}</p></header>
<h2>叠图 · 毫米坐标</h2>{svg}<p>蓝色：变换后的 PCB；灰色：DXF 安装范围与底板孔；红色：超差孔中心及连线。</p>
<p>{esc(payload['scope'])}</p><p>{esc(warnings)}</p>
<h2>安装孔中心偏差</h2><p>判定：欧氏中心距离 ≤ {esc(config.get('tolerance_mm', 0.3))} mm。原点与旋转由用户显式设定，不进行多孔自动拟合。此值是检查参数，须按实际图纸设定。孔径列示供核对，孔径配合不参与本版通过判定。</p>
<table><thead><tr>{''.join('<th>'+x+'</th>' for x in ['孔','PCB X','PCB Y','底板 X','底板 Y','ΔX','ΔY','距离','PCB Ø','底板 Ø','判定'])}</tr></thead><tbody>{table}</tbody></table>
<h2>板框与允许安装范围</h2><p>{esc(edges)}</p><p>边界容差：{esc(config.get('edge_tolerance_mm', 0.01))} mm。单位均为 mm。</p>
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
