"""Self-contained comparison sheet, with read-only engineering views and air sensitivity."""
from __future__ import annotations

from html import escape
import json

from .retrofit import DECISIONS
from .thermal import CP, RHO

REASONS = dict(floor="底盖间隙不足", budget="改动超限", shell="板壳不满足",
               seat="隔套或柱端不合适", parts="试件不齐", sink="散热片装不下",
               hot="热源待核", module="附件未找到空位", air_short="风量不足",
               air_unknown="缺有效风量", air_missing="热量待核")


LOCKED_REASONS = dict(REASONS,board_tolerance="板壳预留不足",sink_tolerance="散热片预留不足",
                      registration="偏移后无法对孔",stock_limit="超出隔套试算范围")


def number(value, digits=2):
    if value is None:
        return "—"
    return f"{float(value):.{digits}f}"


def reading(value, limit):
    if value is None:
        return "—"
    # Never make a sub-limit value look adequate because of the number of digits.
    if 0 < abs(value-limit) < .005:
        sign = "&lt;" if value < limit else "&gt;"
        return f'{number(value,5)} <small>{sign} {limit:g}</small>'
    return number(value)


def drawing(b, changes, closest, name, *, pins=None):
    """Plan view. Compare both poses at the same scale and origin, keep text upright."""
    items=b["board"]["items"]
    x0,y0,_,x1,y1,_=items[0]["box"]
    rim=items[0].get("outline_mm") or [[x0,y0],[x1,y0],[x1,y1],[x0,y1]]
    scale=min(358/(x1-x0),230/(y1-y0))
    def xy(x,y):
        return 202+(x-(x1+x0)/2)*scale,136-(y-(y1+y0)/2)*scale
    points=" ".join("%.3f,%.3f"%xy(*v) for v in rim)
    parts=[f'<svg viewBox="0 0 404 272" tabindex="0" role="img" aria-label="{escape(name)}">',
           f'<polygon points="{points}" fill="#e5eff4" stroke="#446685" stroke-width="1.4"/>']
    near=closest and closest["ref"]
    for item in items[1:]:
        a,y,_,d,v,_=item["box"]
        left,top=xy(a,v)
        w,h=(d-a)*scale,(v-y)*scale
        ref=escape(item["ref"])
        fill,stroke=("#155fba","#0f4f9a") if item["ref"]==near else ("#b5cbd9","#68869d")
        parts.append(f'<rect x="{left:.3f}" y="{top:.3f}" width="{w:.3f}" height="{h:.3f}" '
                     f'fill="{fill}" stroke="{stroke}" stroke-width=".8"><title>{ref}</title></rect>')
        if w>=len(item["ref"])*7+3 and h>=14:
            ink="#fff" if item["ref"]==near else "#193049"
            parts.append(f'<text x="{left+w/2:.2f}" y="{top+h/2+4:.2f}" fill="{ink}" '
                         f'font-size="11" text-anchor="middle">{ref}</text>')
    for a,y,d in b["board"]["holes"]:
        x,k=xy(a,y)
        parts.append(f'<circle cx="{x:.2f}" cy="{k:.2f}" r="{d*scale/2:.2f}" fill="white" stroke="#42637c"/>')
    for row in changes:
        x,y=xy(*row["center_mm"])
        radius=max(10,scale*row.get("original_radius_mm",2))
        text=("柱" if row["kind"]=="boss" else "筋")+" · "+" / ".join(row["refs"])
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius:.2f}" fill="none" '
                     f'stroke="#b54914" stroke-width="2.6"><title>{escape(text)}</title></circle>')
    if pins:
        parts.append(pins(xy))
    return "".join(parts)+"</svg>"


def risk(row, gap):
    c=row["closest"]
    if not c:
        return "—"
    return escape(c["ref"])+"　"+reading(c["margin_mm"],gap)


def detail(row):
    lines=[]
    for change in row["changes"]:
        x,y=change["center_mm"]
        refs=escape("、".join(change["refs"]))
        parts=[]
        if change.get("neck_mm") is not None:
            parts.append(f'柱颈半径 {change["original_radius_mm"]:.2f} → {change["neck_mm"]:.2f} mm')
        if change["new_z_mm"]!=change["original_z_mm"]:
            parts.append(f'端面 Z {change["original_z_mm"]:.2f} → {change["new_z_mm"]:.2f} mm')
        lines.append(f'<li>{refs} 旁，中心 ({x:.2f}, {y:.2f})，{"，".join(parts)}</li>')
    if not lines:
        return '<p>'+escape(DECISIONS[row["decision"]])+'</p>'
    return '<ul>'+"".join(lines)+'</ul>'


def _compact_json(data):
    return json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).replace(
        "<",r"\u003c").replace(">",r"\u003e").replace("&",r"\u0026")


def html(r, *, standalone=False):
    b,p,a,rows=r["baseline"],r["parameters"],r["air"],r["rows"]
    selected=r["selected_mm"]
    gap=r["required_mm"]
    chosen=next((v for v in rows if v["spacer_mm"]==selected),None)
    example=chosen or min(rows,key=lambda v:(len(v["blocked"]),v["edits"],v["removed_mm3"]))
    linked=(not standalone and chosen)
    caption=f"建议试装 {selected:g} mm 隔套" if chosen else "没有满足全部条件的隔套"
    locked = "tolerance" in p
    reasons = LOCKED_REASONS if locked else REASONS
    if locked:
        from . import tolerance_report as limits
    info=dict(params=p,rho=RHO,cp=CP,reasons=reasons,required=gap,
              rows=[{k:row[k] for k in ("spacer_mm","edits","removed_mm3","blocked","lowest_z_mm")} for row in rows])
    if locked and r.get("alternative"):
        info["suggested"]=r["alternative"]["spacer_mm"]
        example=next(row for row in rows if row["spacer_mm"]==info["suggested"])
    heading=escape(b["label"])
    source=escape(b["source"])
    original=number(b["removed_mm3"],1)
    flow=number(p["flow"]) if p["flow"] is not None else "待补"
    allow=b["options"]["allow"] and not locked
    condition="允许局部避让" if allow else "原壳不改"
    hot=escape(b["options"]["hot"] or "未指定")
    sink=b["options"].get("sink_size")
    sink_label=(" × ".join(f"{n:g}" for n in sink)+" mm") if sink else "未指定实物，仅查空间"
    intro=f"固定孔位，比较 {len(rows)} 档候选高度。先筛预留和风量，再选改动少、去料少的方案。"
    sheet="筋柱改动"
    target=b["closest"]
    key='<span>橙圈标出改动</span><span>蓝色为最近包络</span>'
    heat="输入底盖最高点或新的热负荷，看哪一档仍能试装。"
    columns='<th>底盖间隙</th><th>最近包络与间隙</th><th>散热可用高</th>\n<th>改动</th><th>去料 mm³</th>'
    controls='<button type="button" id="fit">全图</button>'
    pins=None
    if locked:
        def pins(xy):
            return limits.pin_layer(r,xy,example)
        controls=f'<div class="tools"><button type="button" id="locate">定位壳面</button>{controls}</div>'
        key='<span>十字为当前档的壳面点</span><span>蓝色为最近板件</span>'
        intro=f"比较 {len(rows)} 档库存，按隔套实高、定位和散热片叠高的组合偏差复核。"
        sheet="标称板位与偏差复核"
        if r.get("section"):
            target={"ref":b["options"]["hot"]}
            sheet="热源位置与试装剖面"
            key='<span>十字为当前档的壳面点</span><span>虚框为散热片，深蓝为热源</span>'
        heat="底盖与原壳已锁定。改变热负荷和风量，查看哪一档仍满足条件。"
        columns='<th>标称底隙</th><th>最小底隙</th><th>最小板壳间隙</th><th>散热片间隙</th><th>方向</th>'
    original_caption="板面 XY 投影" if locked else f'{b["edits"]} 处　{original} mm³'
    out=[f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{heading} · 隔套对比</title><style>{CSS}{limits.CSS if locked else ""}</style></head>
<body><header><div><strong>板壳校核</strong><span>外壳与散热　/　隔套对比</span>
<span class="badge">试装与温升未实测</span></div></header>
<main>
<section class="summary"><div><p class="meta">{heading}　·　{source}</p>
<h1 id="verdict" aria-live="polite">{caption}</h1>
<p id="why">{intro}</p></div>''']
    if linked:
        out.append(f'<a class="primary" id="trial" href="trial/换板报告.html">查看 {selected:g} mm 试装方案与试件</a>')
    out.append(f'''</section>{limits.summary(r) if locked else ""}
<div class="work">
<section class="sheet"><div class="line"><h2>{sheet}</h2>{controls}</div>
<div class="drawings">
<figure><figcaption><strong>原板位</strong><span>{original_caption}</span></figcaption>
{drawing(b,b["changes"],target,"原板位改动",pins=pins)}</figure>
<div id="plans">''')
    for i,row in enumerate(rows):
        h=row["spacer_mm"]
        shown="" if row is example else " hidden"
        if locked and row.get("profile"):
            sub=f'散热片 {row["sink_rotation"]}°'
            picture=limits.section(r,row)
        else:
            sub=f'{row["edits"]} 处　{number(row["removed_mm3"],1)} mm³'
            picture=drawing(b,row["changes"],row["worst"]["closest"] if locked else row["closest"],f"隔套 {h:g} mm 改动")
        out.append(f'''<figure data-plan="{i}"{shown}><figcaption><strong>隔套 {h:g} mm</strong>
<span>{sub}</span></figcaption>
{picture}</figure>''')
    out.append(f'''</div></div><div class="legend">{key}
<small>滚轮向前放大 · Shift 微调 · 中键平移 · 双击中键全图</small></div>''')
    for i,row in enumerate(rows):
        shown="" if row is example else " hidden"
        delta=b["removed_mm3"]-row["removed_mm3"]
        savings=(f'，比原板位少去料 {delta:.1f} mm³' if delta>.05 and
                 row["decision"] in ("relieve","retain") and b["decision"] in ("relieve","retain")
                 and not p["reserve"] else "")
        old=row["before"]
        new=row["closest"]
        before=(number(old["margin_mm"])+" → " if not locked and old and new and old["ref"]==new["ref"] else "")
        hint=(f'最近包络 {escape(new["ref"])}　{before}{reading(new["margin_mm"],gap)} mm' if new else "最近间隙待核")
        rotation=row["sink_rotation"]
        out.append(f'''<div data-plan="{i}" class="detail"{shown}>
<p><strong>{"标称 · " if locked else ""}{hint}</strong>{savings}</p>{limits.explanation(row,gap,sink) if locked else detail(row)}
<p class="subtle">最低点 {escape(row["lowest"])}，离底盖 <span data-bottom="{i}">{reading(row["bottom_mm"],gap)}</span> mm。
{"散热片旋转 "+str(rotation)+"°。" if rotation is not None else ""}</p></div>''')
    out.append(f'''</section>
<section class="sheet heat"><h2>装配与风量试算</h2>
<p>{heat}</p>
<div class="fields">
<label for="floor">底盖最高点 Z <span>mm</span></label><input id="floor"{" disabled" if locked else ""} type="number" value="{p["floor_z"]}" min="-10000" max="10000" step="any">
<label for="power">整机发热 <span>W</span></label><input id="power" type="number" value="{p["power"]}" step="any" min="0.01" max="100000">
<label for="rise">允许空气温升 <span>K</span></label><input id="rise" type="number" value="{p["rise"]}" step="any" min=".1" max="150">
<label for="flow">有效风量 <span>m³/h</span></label><input id="flow" type="number" value="{p["flow"] if p["flow"] is not None else ""}" placeholder="待补" step="any" min="0" max="1000000">
<label for="limit">最多改动 <span>处</span></label><input id="limit" type="number" min="0" max="10000" step="1" value="{p["max_edits"]}" {"" if allow else "disabled"}></div>
<div class="actions"><button id="double">功率翻倍</button><button id="fill">代入所需风量</button><button id="reset">还原</button></div>
<p id="air" role="status">所需有效风量 ≥ {a["minimum_rounded_up_m3h"]:.2f} m³/h</p>
<p class="subtle" id="hint">仅估算空气温升，芯片温度和风道阻力仍需实测。</p></section></div>
<section class="sheet list"><div class="line"><h2>逐档校核</h2><span>单击高度看图　·　尺寸单位 mm</span></div>
<p>每面至少 {gap:g} mm（已加 {p["reserve"]:g}）　·　柱端 Z {b["z_mm"]:g}　·　底盖最高点 Z <span id="datum">{p["floor_z"]:g}</span>　·　{condition}</p>
<table><thead><tr><th>隔套高度</th>{columns}<th>校核结果</th></tr></thead><tbody>''')
    for i,v in enumerate(rows):
        state="、".join(reasons[k] for k in v["blocked"]) or ("建议试装" if v is chosen else "可选")
        measurements=limits.cells(v,gap,i,sink) if locked else f'''<td data-key="底盖间隙" data-bottom="{i}">{reading(v["bottom_mm"],gap)}</td><td data-key="最近包络与间隙">{risk(v,gap)}</td>
<td data-key="散热可用高">{number(v["sink_cap_mm"],1)}</td><td data-key="改动">{v["edits"]} 处</td>
<td data-key="去料 mm³">{number(v["removed_mm3"],1)}</td>'''
        out.append(f'''<tr data-row="{i}"><th scope="row"><button aria-pressed="{"true" if v is example else "false"}">{v["spacer_mm"]:g} mm</button></th>
{measurements}<td data-key="校核结果" class="state">{state}</td></tr>''')
    out.append(f'''</tbody></table></section>
<footer><h2>原始条件与试装边界</h2>
<p>原底盖 Z {p["floor_z"]:g} mm，整机 {p["power"]:g} W，允许空气温升 {p["rise"]:g} K，有效风量 {flow} m³/h，最多改 {p["max_edits"]} 处。热源 {hot}，散热片 {sink_label}。</p>
<p>固定原板 XY 和方向，库存隔套替代原 Z。按底盖最高平面、器件包络和原壳网格估算，不代表实际最短距离。请复测背面焊脚、连接器、螺钉、筋柱强度、打印公差与带载温升。</p>
<p>空气显热估算 Q = 3600 P / (ρ cₚ ΔT)，ρ = {RHO:g} kg/m³，cₚ = {CP:g} J/(kg·K)。需求向上显示至 0.01 m³/h，间隙按原值比较。额定风量不能代替装机有效风量。</p>
<details><summary>原壳指纹与输入说明</summary><code>SHA-256　{r["source_sha256"]}</code>
{"".join("<p>"+escape(note)+"</p>" for note in b["board"]["notes"])}</details></footer></main>
<script type="application/json" id="record">{_compact_json(info)}</script><script>{_script(locked)}</script></body></html>''')
    return "".join(out)


CSS = """
*{box-sizing:border-box}
:root{font:14px/1.55 "Segoe UI","Microsoft YaHei UI",sans-serif;color:#172635;background:#eef1f5;font-variant-numeric:tabular-nums}
body,h1,h2,p,figure,ul{margin:0}
header{background:#15263b;color:white}
header div,main{width:min(1248px,96%);margin:auto}
header div,.summary,.line,figcaption,.legend,.actions{display:flex;align-items:center;gap:12px}
header div{min-height:58px}
header strong{font-size:18px}
header span{color:#d3e2f4}
.badge{margin-left:auto;color:#fff1c9}
main{padding-bottom:26px}
.summary,.line,figcaption{justify-content:space-between}
.summary{padding:22px 2px;gap:18px}
h1{font-size:26px;line-height:1.34;margin:4px 0}
h2{font-size:17px}
.meta,.line span,.subtle,small,footer,.heat>p,.list>p,figcaption span{color:#526477}
.meta{overflow-wrap:anywhere}
a,button,input{font:inherit}
button,input,a{border-radius:5px;padding:6px 11px;margin:0}
button,a.primary{cursor:pointer;font-weight:600}
button,input{color:inherit;border:1px solid #b5c5d3;background:white}
button:hover{border-color:#155fba;color:#155fba;background:#f1f6fd}
button:focus-visible,input:focus-visible,a:focus-visible,summary:focus-visible{outline:3px solid #2381d9;outline-offset:3px}
button:disabled{cursor:default;color:#667688;background:#f5f7fa}
a.primary,button[aria-pressed=true]{text-decoration:none;color:white;background:#155fba;border-color:#155fba;white-space:nowrap}
a.primary{padding:10px 16px}
a.primary:hover,button[aria-pressed=true]:hover{background:#104e9d}
.work{display:grid;align-items:start;grid-template-columns:minmax(0,1fr) 364px;gap:16px}
.sheet{background:white;border:1px solid #d9e2eb;border-radius:9px;padding:18px 20px;min-width:0}
.drawings{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;margin:12px 0}
figcaption{margin-bottom:6px;flex-wrap:wrap;gap:4px;font-size:13px}
figure{min-width:0}
svg{width:100%;display:block;user-select:none;cursor:crosshair}
svg text{font-weight:600}
.legend{font-size:13px;flex-wrap:wrap;gap:4px 14px}
.legend span{display:inline-flex;gap:5px;align-items:center}
.legend span:before{content:"";width:9px;height:9px;border:2px solid #b54914;border-radius:50%}
.legend span+span:before{background:#155fba;border:none;border-radius:1px;width:11px;height:11px}
.legend small{margin-left:auto;font-size:12px}
.detail{padding-top:12px;margin-top:12px;border-top:1px solid #e3e9ef}
.detail ul{padding-left:18px}
.detail p,.detail li{overflow-wrap:anywhere;margin-top:4px}
.heat>p,.list>p{margin:7px 0 12px}
.fields{display:grid;grid-template-columns:1fr minmax(80px,116px);gap:9px 12px;align-items:center}
label span{color:#526477;margin-left:4px}
input{width:100%;text-align:right}
.actions{flex-wrap:wrap;gap:6px;margin:14px 0}
.actions button{font-size:13px;padding:7px 9px}
.heat #air{margin:16px 0 8px;font-weight:600;color:#116751;border-top:1px solid #e3e9ef;padding-top:12px}
.heat #hint{font-size:13px;margin-bottom:0}
#air.error,.error,.state.no{color:#a33317}
.list{margin-top:16px}
table{width:100%;border-collapse:collapse}
th,td{padding:8px 12px;text-align:right;border-bottom:1px solid #e3e9ef}
thead th{color:#526477;background:#f5f7fa;font-weight:500}
th:first-child,th:last-child,td:last-child{text-align:left}
tbody tr{cursor:pointer}
tbody tr:hover{background:#f5f8fb}
tbody tr.active{background:#edf5ff}
tbody button{min-width:83px}
.state{font-weight:600;color:#116751}
td small{font-size:12px;color:#ad2935}
footer{margin:20px 2px;font-size:13px;max-width:96ch}
footer h2{font-size:15px;color:#172635}
footer p,details{margin-top:7px}
summary{cursor:pointer;color:#155fba}
code{overflow-wrap:anywhere}
[hidden]{display:none!important}
@media(max-width:1030px){
.work{grid-template-columns:minmax(0,1fr) 313px}
.sheet{padding:14px}
th,td{padding:8px}
.actions button{font-size:12px;padding:6px}
}
@media(max-width:880px){
.work{grid-template-columns:1fr}
header div,main{width:calc(100% - 34px)}
.summary{flex-wrap:wrap}
.heat .fields{grid-template-columns:auto 100px auto 100px}
thead{display:none}
table,tbody{display:block}
tbody{display:grid;grid-template-columns:1fr 1fr;gap:12px}
tbody tr{display:block;border:1px solid #d9e2eb;padding:12px;border-radius:6px}
tbody td,tbody th{display:flex;justify-content:space-between;border:0;padding:3px;gap:6px}
td:before{content:attr(data-key);color:#526477;font-weight:400}
}
@media(max-width:610px){
h1{font-size:22px}
header .badge{display:none}
header div{gap:10px;flex-wrap:wrap}
header strong{font-size:16px}
header span,.line span{font-size:12px}
.summary{padding:15px 0}
.heat .fields{grid-template-columns:1fr 104px}
.drawings{gap:8px}
figcaption{display:grid;gap:1px}
figcaption span,.legend{font-size:12px}
.legend small{display:none}
tbody{grid-template-columns:1fr}
.actions button{font-size:13px;padding:7px}
}
@media print{
body,:root{background:white;color:black}
header,.actions,#fit,#trial,.legend small{display:none}
main{width:100%;padding:0}
.summary{padding:10px 0}
.work{display:block}
.sheet{break-inside:avoid;padding:10px;border:none}
.heat .fields{grid-template-columns:1fr 100px 1fr 100px}
table{display:table}thead{display:table-header-group}tbody{display:table-row-group}
tbody tr{display:table-row}tbody td,tbody th{display:table-cell}
th,td{padding:5px}td:before{content:none}
tbody button{color:black!important;background:white!important;padding:0;min-width:50px;border:0}
}
"""


JS = """
'use strict';
const $=id=>document.getElementById(id);
const record=JSON.parse($('record').textContent);
const {rows,params:p,reasons,required}=record;
const table=[...document.querySelectorAll('[data-row]')];
const controls=['floor','power','rise','flow','limit'].map($);
const n=id=>$(id).valueAsNumber;
const indices=rows.map((row,i)=>i);
function show(i){
    table.forEach((el,j)=>{
        el.querySelector('button').setAttribute('aria-pressed',String(i===j));
        el.classList.toggle('active',i===j);
    });
__PICK__    document.querySelectorAll('[data-plan]').forEach(el=>el.hidden=+el.dataset.plan!==i);
}
table.forEach((el,i)=>el.addEventListener('click',()=>{
    show(i);
    const group=$('plans').closest('section');
    if(group.getBoundingClientRect().top<0)group.scrollIntoView({block:'start'});
}));
const need=()=>3600*n('power')/(record.rho*record.cp*n('rise'));
const rounded=()=>Math.ceil(need()*100)/100;
function update(){
    const empty=$('flow').value==='';
    const invalid=controls.some(el=>el.validity.badInput||!el.validity.valid||
        (el.value===''&&el.id!=='flow'));
    const missing=empty||n('flow')<need();
    const original=!invalid&&n('floor')===p.floor_z&&n('power')===p.power&&n('rise')===p.rise&&
        (empty?null:n('flow'))===p.flow&&n('limit')===p.max_edits;
    const floor=n('floor');
    $('datum').textContent=Number.isFinite(floor)?String(floor):'待补';
    document.querySelectorAll('[data-bottom]').forEach(el=>{
        const v=rows[+el.dataset.bottom].lowest_z_mm-floor;
        el.textContent=!Number.isFinite(v)?'—':Math.abs(v-required)<.005&&v!==required?
            v.toFixed(5)+(v<required?' < ':' > ')+required:v.toFixed(2);
        el.classList.toggle('error',v<required);
    });
    const issues=rows.map(row=>{
        const list=row.blocked.filter(k=>k!=='budget'&&k!=='floor'&&!k.startsWith('air_')).map(k=>reasons[k]);
        if(invalid)list.push('请核对输入');
        else{
            if(row.lowest_z_mm-floor<required)list.push(reasons.floor);
            if(row.edits>n('limit'))list.push(reasons.budget);
            if(missing)list.push(empty?reasons.air_unknown:reasons.air_short);
        }
        return list;
    });
    const order=indices.filter(i=>!issues[i].length).sort((i,j)=>
        rows[i].edits-rows[j].edits||rows[i].removed_mm3-rows[j].removed_mm3||
        rows[i].spacer_mm-rows[j].spacer_mm);
    const best=order[0];
    table.forEach((el,i)=>{
        const state=el.querySelector('.state');
        state.classList.toggle('no',!!issues[i].length);
        state.textContent=issues[i].join('、')||(best===i?(original?'建议试装':'试算首选'):'可选');
    });
    $('fill').disabled=invalid;
    $('double').disabled=invalid||n('power')>50000;
    $('air').classList.toggle('error',invalid||missing);
    $('air').textContent=invalid?'请核对取值范围，处数要填整数。':
        (empty?'有效风量未知':missing?'有效风量不足':'风量估算满足')+'，需要至少 '+rounded().toFixed(2)+' m³/h';
    const rise=invalid||empty||n('flow')===0?'':'空气温升约 '+(need()*n('rise')/n('flow')).toFixed(2)+' K。';
    $('hint').textContent=rise+'整机空气估算，芯片温度与风道阻力仍需实测。';
    if($('trial'))$('trial').hidden=!original;
    $('verdict').classList.toggle('error',best===undefined);
    $('verdict').textContent=(original?'':'试算 · ')+(invalid?'输入未完成':
        best===undefined?'没有满足全部条件的隔套':(original?'建议试装 ':'首选 ')+rows[best].spacer_mm+' mm 隔套');
    const prefix=original?'':'试算未生成新文件。还原后可查看原结果。';
__RANK_MESSAGE__
    $('why').textContent=prefix+msg;
    show(best===undefined?indices.slice().sort((i,j)=>issues[i].length-issues[j].length||rows[i].edits-rows[j].edits||
        rows[i].removed_mm3-rows[j].removed_mm3)[0]:best);
}
controls.forEach(el=>el.addEventListener('input',update));
$('fill').onclick=()=>{$('flow').value=rounded();update()};
$('double').onclick=()=>{$('power').value=n('power')*2;update()};
$('reset').onclick=()=>{controls.forEach(el=>el.value=el.defaultValue);update()};
update();
"""


PAIRED_CAMERA = """
// The same model-space transform on both plans. No pan/zoom edits the report.
const svgs=[...document.querySelectorAll('.drawings svg')];
let zoom=1,x=0,y=0,drag=null;
function render(){
    svgs.forEach(el=>el.setAttribute('viewBox',[x,y,404/zoom,272/zoom].join(' ')));
}
function fit(){zoom=1;x=y=0;drag=null;render()}
$('fit').onclick=fit;
"""


MOUSE = """let last=null;
for(const s of svgs){
    s.addEventListener('wheel',e=>{
        const delta=e.deltaY||(e.shiftKey?e.deltaX:0);
        if(!delta||e.ctrlKey||drag)return;
        e.preventDefault();
        s.focus({preventScroll:true});
        const bounds=s.getBoundingClientRect();
        const amount=e.deltaMode===0?Math.min(1,Math.abs(delta)/100):1;
        const factor=Math.pow(e.shiftKey?1.05:1.25,-Math.sign(delta)*amount);
        const next=Math.max(.15,Math.min(32,zoom*factor));
        x+=(e.clientX-bounds.left)*404/bounds.width*(1/zoom-1/next);
        y+=(e.clientY-bounds.top)*272/bounds.height*(1/zoom-1/next);
        zoom=next;render();
    },{passive:false});
    s.onkeydown=e=>{
        if(e.key.toLowerCase()==='f'&&!e.ctrlKey&&!e.altKey&&!e.metaKey){
            e.preventDefault();fit();
        }
    };
    s.onpointerdown=e=>{
        if(e.button!==1)return;
        e.preventDefault();
        s.focus({preventScroll:true});
        if(last&&e.timeStamp-last.time<410&&Math.hypot(last.x-e.clientX,last.y-e.clientY)<5){
            last=null;fit();return;
        }
        drag={id:e.pointerId,a:e.clientX,b:e.clientY,x,y};
        s.setPointerCapture(e.pointerId);
    };
    s.onpointermove=e=>{
        if(!drag||e.pointerId!==drag.id)return;
        const b=s.getBoundingClientRect();
        x=drag.x-(e.clientX-drag.a)*404/(b.width*zoom);
        y=drag.y-(e.clientY-drag.b)*272/(b.height*zoom);
        render();
    };
    s.onpointerup=e=>{
        if(!drag||e.pointerId!==drag.id)return;
        last=Math.hypot(e.clientX-drag.a,e.clientY-drag.b)<4?{x:e.clientX,y:e.clientY,time:e.timeStamp}:null;
        drag=null;
    };
    s.onpointercancel=s.onlostpointercapture=()=>{drag=null};
    s.onauxclick=e=>{if(e.button===1)e.preventDefault()};
}
"""

def _script(locked):
    msg = """    const msg=best===undefined?'逐档查看排除原因。':order.length+' 档符合输入条件，先选改动少、再选去料少的方案。';"""
    if locked:
        msg = """    const msg=best===undefined?'逐档查看排除原因。高度区间只表示几何条件。':order.length+' 档符合输入条件。优先保留更大的底盖间隙。';"""
        msg += """
    const alt=document.querySelector('.alternative');
    if(alt)alt.hidden=!original;"""
    script=JS.replace("__RANK_MESSAGE__",msg)
    if not locked:
        return script.replace("__PICK__","")+PAIRED_CAMERA+MOUSE
    from . import tolerance_report as limits
    script=script.replace("__PICK__",limits.PIN_UPDATE)
    script=script.replace("issues[i].length-issues[j].length",
                              "Number(rows[j].spacer_mm===record.suggested)-Number(rows[i].spacer_mm===record.suggested)||issues[i].length-issues[j].length")
    script=script.replace("if(row.lowest_z_mm-floor<required)","if(row.blocked.includes('floor'))")
    script=script.replace("v<required);","v<required-1e-9);").replace("v.toFixed(2);","v.toFixed(3);")
    script=script.replace("v!==required?","Math.abs(v-required)>1e-9?")
    return script + limits.CAMERAS.replace("__EVENTS__",MOUSE)
