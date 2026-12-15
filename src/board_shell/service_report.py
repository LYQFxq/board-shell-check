"""An offline, print-friendly design decision. No file paths from the source project."""
import base64
from html import escape as esc
from .curve_fit import STATES
from .service import LABEL
from .trial_render import png

ACTIONS = {"same":"几何可沿用","new":"首次试打","reprint":"建议重打","review":"待复核"}
MODES = {"face":"正面直通","tool":"工具量规","extract":"整件抽出"}


def body_text(row):
    info=[]
    for conflict in row["body_conflicts"]:
        name=conflict["ref"]
        values=conflict["overlap_mm"]
        info.append(name+(" 贴面待核" if conflict["state"]=="touch"
                          else " 包络重叠 "+" × ".join(f"{v:.3f}" for v in values)+" mm"))
    if row["mounting"] in ("overhang","outside"):
        info.append("超出板外廓" if row["mounting"]=="overhang" else "与板框投影分离")
    return "、".join(info)


def verdict(data):
    rows=data["rows"]
    if any(c["state"]=="blocked" for row in rows for c in row["body_conflicts"]):
        return "本体与邻件干涉"
    if any(r["static"]!="clear" for r in rows):
        return "本体与壳待核"
    if any(body_text(r) for r in rows):
        return "本体位置待核"
    if any(r["shell"]=="blocked" for r in rows):
        return "通道受阻"
    if any(r["shell"]!="clear" for r in rows):
        return "壳壁余量待核"
    if any(h["state"]=="blocked" for r in rows for h in r["peer_hits"]):
        return "邻件挡住通道"
    return "壳壁已让开，邻件待核" if any(r["peer_hits"] for r in rows) else "直线通道已让开"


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


def _trace(trace):
    if trace is None:
        return ""
    samples=trace["samples"]
    colors={"clear":"#238271","blocked":"#b3414a","hit":"#b3414a","inside":"#b3414a",
            "tight":"#ba6e1c","touch":"#ba6e1c"}
    tracks=[]
    refs=sorted({k for row in samples for k in row["conflicts"]})
    for key,name in (("original","旧参考窗"),("reference","共壳方案窗"),("static","本体与壳"),("shell","通道与壳"),
                     ("body","本体与邻件"),("peer","通道与邻件"),("overall","当前壳综合")):
        runs=trace["runs"][key]
        if runs is None:
            continue
        cells=[]
        for r in samples:
            color=colors.get(r[key],"#8897a6")
            value=f'{r["delta"]:+g} mm　'+STATES.get(r[key],LABEL.get(r[key],"待核"))
            if key in ("original","reference") and r[key+"_margin"] is not None:
                value+=f'　余量 {r[key+"_margin"]:.8f} mm'
            if key in ("body","peer"):
                value+="　"+"、".join(r["conflicts" if key=="body" else "peers"])
            cells.append(f'<span title="{esc(value)}" style="background:{color};flex:1"></span>')
        text="、".join(f"{a:+g} 至 {b:+g}" if a!=b else f"{a:+g}" for a,b in runs) or "无满足点"
        tracks.append(f'<tr><td>{name}</td><td><div class="bar">{"".join(cells)}</div></td><td>{text}</td></tr>')
    cells="".join(tracks)
    conflicts=("本体与邻件有交叠或贴面，涉及 "+esc("、".join(refs))+"。") if refs else ""
    return f"""<h2>固定当前壳体　·　B 版试移</h2>
<p>相对工程位置沿 {trace['axis']} 方向，{samples[0]['delta']:+g} 至 {samples[-1]['delta']:+g} mm，共 {len(samples)} 个位置。{conflicts}
<a href="sweep.json">查看逐档数值</a></p>
<section><table><thead><tr><th>条件</th><th>绿为满足，橙为贴面或预留不足，红为干涉，灰为待核</th><th>满足的采样点 mm</th></tr></thead>
<tbody>{cells}</tbody></table></section>
<p>每格为一个采样点，悬停查看该档结果。仅固定当前壳体，无连续区间保证。参考窗单独作投影对比，综合行不计这两项。A 版仍须单独核对。</p>"""


def _assembly(job):
    from .service_view import scene,projection,render
    data=job.report["after"]
    index=next((i for i,r in enumerate(data["rows"]) if r["board"]=="B"),0)
    model=scene(job.proposal.window if job.proposal else job.study,data,index)
    camera=projection(model,700,456,20,28,1.53)
    payload=base64.b64encode(render(model,camera,"xray")).decode("ascii")
    name=model.board+" 版" if model.board else "共用"
    return f'<figure><img alt="装配预览" src="data:image/png;base64,{payload}"><figcaption>{name}装配预览　蓝色为 {esc(model.ref)}</figcaption></figure>'


def summary_html(job,saved,trace=None):
    d=job.report
    data=d["after"]
    s=data["settings"]
    mode="开窗副本" if d["opened"] else "原件检查"
    title=verdict(data)
    rows=""
    for old,r in zip(d["before"]["rows"],data["rows"],strict=True):
        travel="—" if old["travel_mm"] is None else f'{old["travel_mm"]:.2f}'
        rows+=(f'<tr><td>{r["board"] or "共用"}</td><td>{STATES[r["static"]]}</td>'
               f'<td>{LABEL[old["shell"]]} → {LABEL[r["shell"]]}</td><td>{travel}</td>'
               f'<td>{esc(body_text(r)) or "—"}</td><td>{esc(peer_text(r))}</td><td>{r["required_mm"]:.2f}</td></tr>')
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
figure{{margin:0;width:326px;max-width:100%;text-align:center}}figure img{{width:100%}}figcaption{{font-size:13px;color:#264565}}
header>div{{flex:1;min-width:min(360px,100%)}}h1{{font-size:26px;margin:12px 0}}h2{{font-size:18px;margin:26px 0 8px}}p,small{{color:#466078}}a{{color:#0e579f}}
svg{{width:275px;max-width:100%;background:#f5f8fb}}header{{display:flex;justify-content:space-between;gap:15px;flex-wrap:wrap;padding-top:10px}}
section{{overflow:auto}}table{{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}}
td,th{{padding:10px 8px;text-align:left;border-bottom:1px solid #dbe3ea}}th{{white-space:nowrap;color:#455e75}}
.bar{{display:flex;gap:1px;height:17px;min-width:248px;print-color-adjust:exact}}.bar span:hover{{outline:1px solid #15283e}}
tr{{break-inside:avoid}}img{{display:block}}small{{overflow-wrap:anywhere}}@media print{{section{{overflow:visible}}table{{font-size:10pt}}}}</style>
<main><strong>钣金协同工作台　／　板壳校核　·　{d['version']}　　几何复核　·　尚未实物验证</strong>
<header><div><h1>{esc(data['ref'])}　{title}</h1><p>{origin}　·　{mode}　·　{notes}<br>
{MODES[s['kind']]}　{esc(s['direction'])}　·　B 版沿 {data['axes'][0]} 试移 {s['move_b']:+.3f} mm<br>
静态包络对壳 {data['static_counts'].get('clear',0)} / {sum(data['static_counts'].values())} 项满足　·　切除 {d['removed_mm3']:.2f} mm³</p>
<a href="shell.stl">结果壳体</a>　<a href="window-{data['axes']}.dxf">开口投影参考</a>　<a href="service.json">复算记录</a></div>{_assembly(job)}{_draw(data)}</header>
<h2>操作通道　·　mm</h2><section><table><thead><tr><th>版本</th><th>本体静态</th><th>原壳 → 当前壳</th><th>原壳首触行程</th><th>本体与邻件 · XYZ</th><th>量规与邻件</th><th>窗边预留</th></tr></thead>
<tbody>{rows}</tbody></table></section>
<p>行程从元件工作面沿标定方向向外，预留不足时显示外扩量规的首触。灰色虚线为 A 版或共用件，蓝色为 B 版。开口图只供投影参考。邻件按实际量规检查，不含额外窗边预留。器件间检查基于轴对齐包络，板边只按 XY 外廓范围提示，不推断引脚安装或布线。</p>
{_trace(trace)}<h2>试件变更　·　已导出 {len(saved)} 块</h2><section><table><thead><tr><th>试件</th><th>验证区域</th><th>外廓 mm</th><th>处理建议</th><th>文件</th></tr></thead>
<tbody>{areas}</tbody></table></section><p>{conditions}。{"已根据开口自动选择局部范围。" if d["auto_zone"] else "使用指定的区域范围。"}允许沿用仅指装配位置与三角网格一致。换工艺或配合件需重新确认。</p>
<p>仅所选闭壳、同版及共用的已知包络，直线扫掠。未验证线缆弯曲、旋转、未建模零件、强度、密封、加工和实物装配。</p>
<small>依据 {job.stamp}</small></main></html>"""
