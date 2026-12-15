"""An offline, print-friendly design decision. No file paths from the source project."""
import base64
from html import escape as esc
from .curve_fit import STATES
from .service import LABEL
from .trial_render import png

ACTIONS = {"same":"几何可沿用","new":"首次试打","reprint":"建议重打","review":"待复核"}
MODES = {"face":"正面直通","tool":"工具量规","extract":"整件抽出"}


def peer_text(row):
    return "、".join(f'{x["board"]} {x["ref"]} {LABEL[x["state"]]}'.strip()
                   for x in row["peer_hits"]) or "未发现阻挡"


def _draw(data):
    x,y,X,Y=data["window_mm"]
    w,h=X-x,Y-y
    scale=min(272/w,162/h)
    def rect(b,style):
        a,c,A,C=b
        return (f'<rect x="{160+(a-(x+X)/2)*scale:.3f}" y="{98+((y+Y)/2-C)*scale:.3f}" '
                f'width="{(A-a)*scale:.3f}" height="{(C-c)*scale:.3f}" {style}/>')
    faces="".join(rect(r["face_mm"],'fill="#1664aa" fill-opacity=".12" stroke="#1761a5"'
                       if r["board"]=="B" else 'fill="#405564" fill-opacity=".08" stroke="#3d5060" stroke-dasharray="4 3"')
                  for r in data["rows"])
    return ('<svg viewBox="0 0 320 214" role="img" aria-label="开口与工作面投影">'+
            rect(data["window_mm"],'fill="white" stroke="#142d45" stroke-width="2"')+faces+
            f'<text x="160" y="203" text-anchor="middle" fill="#264565" font-size="13">{data["axes"]}　{w:.2f} × {h:.2f} mm</text></svg>')


def summary_html(job,saved):
    d=job.report
    data=d["after"]
    s=data["settings"]
    mode="开窗副本" if d["opened"] else "原件检查"
    title="壳壁仍需处理" if any(r["shell"]!="clear" for r in data["rows"]) else (
        "壳壁已让开，邻件待核" if any(r["peer_hits"] for r in data["rows"]) else "直线量规已让开")
    rows=""
    for old,r in zip(d["before"]["rows"],data["rows"],strict=True):
        travel="—" if old["travel_mm"] is None else f'{old["travel_mm"]:.2f}'
        rows+=(f'<tr><td>{r["board"] or "共用"}</td><td>{STATES[r["static"]]}</td>'
               f'<td>{LABEL[old["shell"]]} → {LABEL[r["shell"]]}</td><td>{travel}</td>'
               f'<td>{esc(peer_text(r))}</td><td>{r["required_mm"]:.2f}</td></tr>')
    areas=""
    for z in d["zones"]:
        key=z["key"]
        img=""
        size="—"
        if z["current"]:
            size=" × ".join(f'{a:.2f}' for a in z["current"]["size_mm"])
            picture=base64.b64encode(png(job.trials[key].triangles,width=290,height=176)).decode("ascii")
            img=f'<img width="116" alt="局部三角网格" src="data:image/png;base64,{picture}">'
        link=(f'<a href="trials/{key}/试打核验单.html">核验单</a>　<a href="trials/{key}/source-crop.stl">STL</a>'
              if key in saved else "未导出")
        areas+=(f'<tr><td>{img}</td><td>{key}　{esc(z["label"])}</td><td>{size}</td>'
                f'<td><strong>{ACTIONS[z["action"]]}</strong><br>{esc(z["reason"])}</td><td>{link}</td></tr>')
    notes="B 版包络试移，未修改 EDA 或重新布线" if data["hypothesis"] else "输入位置"
    origin="两版工程复核" if d["review_hashes"] else "已声明包络"
    conditions="仅新件与重打区" if len(saved)<len(d["zones"]) else "全部可用试件"
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline';base-uri 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>联动复核 · {esc(data['ref'])}</title>
<style>body{{margin:auto;max-width:1100px;padding:3vw;color:#142d45;font:15px/1.6 "Microsoft YaHei UI",sans-serif}}
h1{{font-size:26px;margin:12px 0}}h2{{font-size:18px;margin:26px 0 8px}}p,small{{color:#466078}}a{{color:#0e579f}}
svg{{width:275px;max-width:100%;background:#f5f8fb}}header{{display:flex;justify-content:space-between;gap:15px;flex-wrap:wrap;padding-top:10px}}
section{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}}
td,th{{padding:10px 8px;text-align:left;border-bottom:1px solid #dbe3ea}}th{{white-space:nowrap;color:#455e75}}
tr{{break-inside:avoid}}img{{display:block}}small{{overflow-wrap:anywhere}}@media print{{section{{overflow:visible}}table{{font-size:10pt}}}}</style>
<main><strong>钣金协同工作台　／　板壳校核　·　{d['version']}</strong>
<header><div><h1>{esc(data['ref'])}　{title}</h1><p>{origin}　·　{mode}　·　{notes}<br>
{MODES[s['kind']]}　{esc(s['direction'])}　·　B 版沿 {data['axes'][0]} 试移 {s['move_b']:+.3f} mm<br>
静态包络 {data['static_counts'].get('clear',0)} / {sum(data['static_counts'].values())} 项满足　·　切除 {d['removed_mm3']:.2f} mm³</p>
<a href="shell.stl">结果壳体</a>　<a href="window-{data['axes']}.dxf">开口投影参考</a>　<a href="service.json">复算记录</a></div>{_draw(data)}</header>
<h2>操作通道　·　mm</h2><section><table><thead><tr><th>版本</th><th>本体静态</th><th>原壳 → 当前壳</th><th>原壳首触行程</th><th>邻件接触</th><th>窗边预留</th></tr></thead>
<tbody>{rows}</tbody></table></section>
<p>行程从元件工作面沿标定方向向外，预留不足时显示外扩量规的首触。灰色虚线为 A 版或共用件，蓝色为 B 版。开口图只供投影参考。邻件按实际量规检查，不含额外窗边预留。</p>
<h2>试件变更　·　已导出 {len(saved)} 块</h2><section><table><thead><tr><th>试件</th><th>验证区域</th><th>外廓 mm</th><th>处理建议</th><th>文件</th></tr></thead>
<tbody>{areas}</tbody></table></section><p>{conditions}。允许沿用仅指装配位置与三角网格一致。换工艺或配合件需重新确认。</p>
<p>仅所选闭壳、同版及共用的已知包络，直线扫掠。未验证线缆弯曲、旋转、未建模零件、强度、密封、加工和实物装配。</p>
<small>依据 {job.stamp}</small></main></html>"""
