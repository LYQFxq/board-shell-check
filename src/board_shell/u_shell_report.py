"""A self-contained printable drawing note. Only numbers are drawn into the SVG."""
from html import escape


def mm(value):
    return f"{value:.3f}".rstrip("0").rstrip(".")


def dims(values):
    return " × ".join(mm(v) for v in values)


def render(data):
    src, checks, inputs = data["source"], data["checks"], data["settings"]
    source = ("离线样板 · " + src["demo"]) if src["demo"] else "原生读取 · "+src["source_name"]
    w, d = data["flat_mm"]
    x1,x2 = data["bend_x_mm"]
    scale = min(700/w, 310/d)
    a,b = scale*w, scale*d
    holes = "".join(f'<circle cx="{x*scale}" cy="{b-y*scale}" r="{h["diameter_mm"]*scale/2}"/>'
                    for h in data["holes"] for x,y in [h["flat_xy_mm"]])
    rows = []
    for h in data["holes"]:
        coords = [h["diameter_mm"], *h["formed_xy_mm"], *h["flat_xy_mm"]]
        cells = "".join(f"<td>{n:.3f}</td>" for n in coords)
        rows.append(f'<tr><td>{escape(h["name"])}</td>{cells}</tr>')
    warnings = escape(src["scope_notice"])
    settings = f'板边余量 {mm(inputs["gap"])}　外高 {mm(inputs["height"])}　板厚 {mm(inputs["thickness"])}　内 R {mm(inputs["radius"])}　K {mm(inputs["k"])}'
    section = checks["section_z_mm"]
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>U 形底壳 · 尺寸复核</title>
<style>
*{{box-sizing:border-box}}body{{max-width:940px;margin:24px auto;padding:0 24px;color:#172635;font:15px/1.65 'Microsoft YaHei UI',sans-serif;overflow-wrap:anywhere}}
header,section{{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center}}
h1{{font-size:24px;margin:0}}h2{{font-size:17px;margin:12px 0 4px}}p{{margin:6px 0}}
svg{{display:block;max-width:100%;max-height:300px;margin:12px auto}}section{{border-block:1px solid #c7d1dc;padding:10px 0;font-weight:bold}}
table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
td,th{{text-align:right;border-bottom:1px solid #d9e1e8;padding:5px}}td:first-child,th:first-child{{text-align:left}}
small{{color:#435366}}aside{{background:#f5f7fa;padding:12px;margin:14px 0;border-left:3px solid #865309}}
@media print{{body{{margin:0;padding:0;font-size:11pt}}svg{{max-height:58mm}}tr,aside,section{{break-inside:avoid}}}}
@media(max-width:560px){{body{{padding:0 10px;font-size:14px}}table{{font-size:12px}}td,th{{padding:3px 1px}}}}
</style>
<header><h1>U 形底壳 · 尺寸复核</h1><span>板壳校核 {escape(data['version'])}　/　单位 mm</span></header>
<p>{escape(source)}　·　PCB {escape(src["pcb_id"])}　·　逆时针 {inputs["rotation"]}°</p>
<section><span>板框　{dims(data["board_mm"])}</span><span>成形外尺寸　{dims(data["outside_mm"])}</span><span>展开　{dims((w,d))}</span></section>
<p>{settings}</p>
<svg viewBox="0 0 760 350" width="760" role="img" aria-label="展开轮廓与两条上折中心线，示意比例随显示尺寸变化">
<g transform="translate({(760-a)/2} {(350-b)/2})" stroke="#172635" stroke-width="1.4" fill="none">
<rect width="{a}" height="{b}"/>{holes}
<path d="M{x1*scale} 0V{b}M{x2*scale} 0V{b}" stroke="#155fba" stroke-dasharray="7 5"/>
<path d="M-10 {b}H10M0 {b-10}v20" stroke="#155fba"/>
</g></svg>
<p>两侧向上折 90°，蓝色虚线为中心线。展开左下角起算，X = {x1:.3f}、{x2:.3f}。每折弧长 {data['allowance_mm']:.3f}，直边 {data['leg_mm']:.3f}。</p>
<h2>安装孔坐标</h2>
<small>成形与展开分别取外包框左下角，向右为 +X，向上为 +Y。表格取三位小数，模型使用未取整数据。</small>
<table><thead><tr><th>孔号</th><th>直径</th><th>成形 X</th><th>成形 Y</th><th>展开 X</th><th>展开 Y</th></tr></thead><tbody>{''.join(rows)}</tbody></table>
<h2>导出回读</h2>
<p>已逐孔核对 {len(rows)} 个孔。展开 DXF 与 PCB 的最大孔心偏差为 {checks['flat']['max_delta_mm']:.6f} mm。成形 STL 在 Z = {section:.6f} mm 截面的最大拟合孔心偏差为 {checks['formed']['max_delta_mm']:.6f} mm。</p>
<small>STL 为单一闭合网格，{checks['triangle_count']} 个三角面。截面校核计入网格近似裕量，0.02 mm 仅用于本次数字模型复核。未验证三维自交或贯穿孔精度。</small>
<aside>仅作结构试算，不能直接下料。孔径沿用 PCB。未校核 {src['component_count']} 个元件的包络、接口、上盖、铜柱与紧固件。材料、刀具及展开补偿须另行确认。{warnings}</aside>
<p>flat.dxf 仅含外框与圆孔。fold-guide.dxf 的 BEND_UP 图层只作定位，请勿切割。tray.stl 按毫米导入。</p>
<small>EDA {escape(src['eda_version'])}　·　工程指纹 {escape(src['source_sha256'])}</small>
</html>"""
