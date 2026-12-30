"""Print and measurement handoff for one explicitly selected stock position."""
from __future__ import annotations

import csv
import hashlib
from html import escape
import io
from pathlib import Path
import tempfile

from .core import ValidationError
from .fit_plans import TITLES, strategies
from .input_guard import check_destination
from .retro_export import _digest, _json
from .retro_report import NAMES
from .spacer_compare import compare, export_comparison, seating
from .spacer_report import LOCKED_REASONS, _compact_json


COLUMNS = ["方案编号","组别","序次","工况编号","发热W","机外环境℃","进风℃","出风℃","表面℃",
           "隔套实高mm","壳内最小净距mm","底隙mm","孔位合适","接口对齐","闭盖无挤压","读数稳定"]


def template(identity):
    stream = io.StringIO(newline="")
    out = csv.writer(stream)
    out.writerow(COLUMNS)
    for group in ("A","B"):
        for i in range(1,4):
            out.writerow([identity,group,i]+[""]*(len(COLUMNS)-3))
    return stream.getvalue().encode("utf-8-sig")


def save_selection(source, base, table, height, dest, progress=None, check=None):
    """Never silently export the default size after a manual change."""
    dest = Path(dest).absolute()
    if dest.exists() or dest.is_symlink():
        raise ValidationError("试装目录已存在，请另选新目录。")
    check_destination(dest, [source])
    row = next((r for r in table["rows"] if r["spacer_mm"] == height), None)
    if not row or row["blocked"] or height not in table["parameters"]["spacers"]:
        raise ValidationError("请选择未受阻的库存档位，当前选择不能生成试件。")
    if progress:
        progress(f"正在独立重算 {height:g} mm 隔套和所有关联试件…")
    chosen = compare(source, base, progress=progress, **dict(table["parameters"],spacers=[height]))
    if (chosen.best is None or chosen.report["rows"] != [row] or
            any(chosen.report[k] != table[k] for k in ("baseline","source_sha256","air","required_mm"))):
        raise ValidationError("复算与所选档不同，请重新分析。")
    start = seating(base.report)-base.board.pcb["box"][5]
    plans = strategies(table["rows"], start, base.report["options"].get("hot"))
    tag = "HS-" + hashlib.sha256(_json(chosen.report)).hexdigest()[:14]
    data = dict(identity=tag,physical="pending",chosen_mm=height,plans=plans,comparison=table)
    additions = {"方案对照.json":_json(data), "待测记录.csv":template(tag),
                 "试装与复测.html":page(data, chosen.best).encode("utf8")}
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="kit-",dir=dest.parent) as tmp:
        folder = Path(tmp)/"kit"
        export_comparison(chosen,source,folder)
        for name, raw in additions.items():
            path = folder/name
            path.write_bytes(raw)
            if path.read_bytes()!=raw:
                raise ValidationError("试装资料写入不完整，请核对磁盘。")
        if check is not None:
            check()
        if _digest(source) != table["source_sha256"]:
            raise ValidationError("原壳内容已变化，请重新分析。")
        folder.rename(dest)
    return dest/"试装与复测.html"


def _distance(value,limit):
    digits = 3
    if 0 < abs(value-limit) < .0005:
        return ("&lt; " if value < limit else "&gt; ")+f"{limit:g}"
    return f"{value:.{digits}f}"


def page(data, result):
    table = data["comparison"]
    height = data["chosen_mm"]
    heat, gap = table["air"],table["required_mm"]
    row = next(r for r in table["rows"] if r["spacer_mm"]==height)
    settings = dict(tag=data["identity"],columns=COLUMNS,expected=heat["estimated_rise_k"],
                    rise=heat["rise_k"],gap=gap,height=height,bottom=row["bottom_mm"],power=heat["power_w"])
    def choices():
        for plan in data["plans"]:
            label = "待补" if plan["status"]=="missing" else "受阻"
            if plan["spacer_mm"] is not None:
                label = f"{plan['spacer_mm']:g} mm"
            duplicate = "（同"+TITLES[plan["same_as"]]+"）" if plan["same_as"] else ""
            yield (f'<tr><th>{plan["title"]}</th><td>{label}{duplicate}</td>'
                   f'<td>{escape(plan["reason"])}</td><td>{escape(plan["cost"])}</td></tr>')
    def stock():
        for option in table["rows"]:
            size = option["spacer_mm"]
            status = "、".join(LOCKED_REASONS[x] for x in option["blocked"]) or "可试装"
            capacity = option["sink_cap_mm"]
            room = "待核" if capacity is None else f"{capacity:g}"
            label = "已选" if height==size else status
            yield (f'<tr><th>{size:g}</th><td>{_distance(option["bottom_mm"],gap)}</td>'
                   f'<td>{option["edits"]}</td><td>{room}</td><td>{label}</td></tr>')
    def parts():
        for file in sorted(result.files):
            if not file.endswith(".stl"):
                continue
            count = result.report["seats"]["count"] if file=="spacer.stl" else 1
            yield f'<li><a href="trial/{file}" download>{NAMES[file]} × {count}</a>　{file}</li>'
    return f"""<!doctype html><html lang="zh-CN"><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>合榫 · 试装与复测</title><style>{_STYLE}</style>
<header><b>合榫</b>　试装与复测　<span>{data["identity"]}</span></header><main>
<h1>{escape(table['baseline']['label'])}　/　{height:g} mm 隔套</h1>
<p>本次按 {height:g} mm 重新计算。预留 ≥ {gap:g} mm，预计底隙 {_distance(row["bottom_mm"],gap)} mm，改动 {row["edits"]} 处。
下方按输入条件估算，实物验证待填写。</p>
<a href="trial/换板报告.html">本档试装报告</a>　<a href="compare.html">本档复算条件</a>　<a href="方案对照.json" download>完整库存记录</a>
<h2>01　选型依据</h2><div class="scroll"><table><thead><tr><th>目标</th><th>隔套</th><th>理由</th><th>代价</th></tr></thead>
<tbody>{''.join(choices())}</tbody></table></div>
<details><summary>全部 {len(table["rows"])} 档的尺寸与淘汰原因</summary><div class="scroll"><table>
<tr><th>隔套 mm</th><th>底隙 mm</th><th>改动 / 处</th><th>散热可用高 mm</th><th>状态</th></tr>
{''.join(stock())}</table></div></details>
<h2>02　试打清单</h2><ul>{''.join(parts())}</ul>
<p>切片器中选毫米，按 100% 导入。先试隔套和局部件，再选孔板或带元件占位的试件。分别核对孔距、接口及闭盖净距。
散热片占位块只用来校核空间。打印模型只做断电试装。实测温度使用真实散热件和整机。</p>
<h2>03　实测对照</h2>
<p>总发热 {heat["power_w"]:g} W，输入有效风量 {heat["measured_m3h"]:g} m³/h，
估算空气温升 {heat["estimated_rise_k"]:.2f} K，允许 {heat["rise_k"]:g} K。
没有温度读数时只记录尺寸，空白不能填 0 代替。表面读数不参与空气温升判定。</p>
<div class="tools"><a href="待测记录.csv" download>下载空白表</a>
<label>读入记录 <input id="file" type="file" accept=".csv,text/csv"></label>
<button id="save">保存已填 CSV</button><button id="print">打印或存 PDF</button>
<button id="clear">清空本页</button></div><p id="note" role="status"></p>
<p>B 组填本次试件。A 组仅在有可安全运行的对照样机时填。工况编号应代表相同负载、测点、安装方向和运行时长。按稳定读数记录三次。仅在本页处理，关闭前请保存。</p>
<div id="summary" aria-live="polite"></div><div id="form"></div>
</main><script id="settings" type="application/json">{_compact_json(settings)}</script>
<script>{_TOOL}</script></html>"""


_STYLE = """
body{margin:0;background:#f3f6f9;color:#172635;font:16px/1.6 'Microsoft YaHei UI',sans-serif}
header{background:#15263b;color:white;padding:15px 5%}header span{float:right;font:14px/1.8 Consolas,monospace}
main{max-width:1100px;margin:20px auto;background:white;padding:24px 4%}
h1{font-size:25px;margin:0}h2{font-size:19px;margin:26px 0 10px;border-top:1px solid #c7d1dc;padding-top:18px}
ul{columns:2;padding-left:20px}li{break-inside:avoid;margin:5px 0}a,summary{color:#1255a6;cursor:pointer}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;white-space:nowrap;padding:8px;border-bottom:1px solid #e3e9ef}
th{font-weight:600}thead{background:#eef3f8}details{margin-top:16px}
.scroll{overflow:auto}.tools{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
button,input,select{color:inherit;background:white;font:inherit;border:1px solid #8b9aab;border-radius:4px;padding:5px 8px}
button{cursor:pointer}button:hover{background:#edf4fc}
#note,.warn{color:#972c21}.good{color:#116751}#summary{padding:12px;background:#eef3f8}
#form input,#form select{box-sizing:border-box;width:100%;min-width:58px;max-width:190px}
#form th{font-size:14px}#form table{table-layout:fixed;min-width:620px}#form td{padding:4px}#form th:first-child{width:136px}
@media(max-width:660px){ul{columns:1}main{margin-top:0}header span{font-size:11px}}
@media print{header,main{padding:0;background:white;color:black}body{font-size:12px;background:white}
.tools,details,#note{display:none}.scroll{overflow:visible}h2,table{break-inside:avoid}
#form{break-before:page}#form table{min-width:0}#form th:first-child{width:102px}#form input,#form select{min-width:0;font-size:10px;padding:2px}}
"""

_TOOL = r"""
'use strict';
const S=JSON.parse(document.getElementById('settings').textContent);
const $=id=>document.getElementById(id);
const label=(node,tag,text,cls='')=>{
  const el=document.createElement(tag); el.textContent=text; el.className=cls;
  node.appendChild(el);return el
};
const groups=['A','B'], header=S.columns;
const ids=groups.flatMap(g=>[1,2,3].map(n=>[S.tag,g,String(n)]));
const fields=ids.map(()=>[]);
const N=v=>v===''?null:Number(v);
const mean=a=>a.reduce((sum,x)=>sum+x,0)/a.length;
const fmt=x=>x.toFixed(2);
const message=(text,cls='')=>label($('summary'),'div',text,cls);
function createTable(){
  const box=label($('form'),'div','','scroll'), table=label(box,'table','');
  const head=label(label(table,'thead',''),'tr','');
  for(const h of ['复测项目',...ids.map(v=>v[1]+v[2])])label(head,'th',h);
  const body=label(table,'tbody','');
  for(let i=3;i<header.length;i++){
    const tr=label(body,'tr','');label(tr,'th',header[i]);
    ids.forEach((row,k)=>{
      const el=label(label(tr,'td',''),i>11?'select':'input','');
      el.id='g'+k+'f'+i;el.setAttribute('aria-label',row[1]+row[2]+' '+header[i]);
      if(i>11)for(const value of ['','是','否'])label(el,'option',value||'待填').value=value;
      else{el.maxLength=i===3?36:16;if(i!==3)el.inputMode='decimal'}
      fields[k][i]=el;
      el.addEventListener('input',()=>{revision++;$('note').textContent='';refresh()});
    });
  }
}
function lines(){
  return ids.map((id,k)=>[...id,...fields[k].slice(3).map(el=>el.value.trim())])
}
function check(rows){
  if(rows.length!==ids.length)throw Error('应有 A、B 各三行。请使用本页模板。');
  rows.forEach((row,k)=>{
    if(row.length!==header.length||ids[k].some((v,j)=>row[j]!==v))
      throw Error('方案编号、组别、序次或列数不匹配。请使用本方案的 CSV。');
    for(let j=3;j<row.length;j++){
      const v=row[j];if(!v)continue;
      const invalid=()=>{throw Error(row[1]+row[2]+' 的「'+header[j]+'」无效')};
      if(j===3){
        if(!/^[\p{L}\p{N}][\p{L}\p{N} _./-]{0,35}$/u.test(v))invalid();
      }else if(j>11){if(!['是','否'].includes(v))invalid()}
      else{
        const num=Number(v);
        if(v.length>16||!/^[-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(v)||!Number.isFinite(num))invalid();
        if(j>=5&&j<=8 ? (num < -273.15||num>1000) : j===4?(num<=0||num>100000):
             j===9?(num<=0||num>1000):(num<0||num>10000))invalid();
      }
    }
  })
}
function measure(rows,group){
  const active=rows.filter(row=>row.slice(3).some(Boolean));
  if(!active.length){message(group+' 组待测');return}
  const holes=active.filter(r=>r.slice(12,15).includes('否')||
    [10,11].some(j=>r[j]!==''&&N(r[j])<S.gap));
  const mechanical=active.filter(r=>[9,10,11,12,13,14].every(j=>r[j]!==''));
  if(holes.length)message(group+' 组有 '+holes.length+' 次尺寸或装配未满足，先复查试件','warn');
  else if(mechanical.length)message(group+' 组已记录 '+mechanical.length+'/3 次完整试装，所填项目满足输入预留');
  else message(group+' 组试装记录待补');
  if(group==='B'&&mechanical.length){
    const bottom=Math.min(...mechanical.map(r=>N(r[11])));
    const spacing=Math.max(...mechanical.map(r=>Math.abs(N(r[9])-S.height)));
    message('B 组隔套实高最大偏差 '+spacing.toFixed(3)+' mm，最小底隙 '+bottom.toFixed(3)+
            ' mm，与预计底隙相差 '+(bottom-S.bottom).toFixed(3)+' mm。');
  }
  const filled=active.filter(r=>[3,4,5,6,7].every(j=>r[j]!=='')&&r[15]==='是');
  const inverted=filled.some(r=>N(r[7])<N(r[6]));
  if(inverted){message(group+' 组出风低于进风，请核对测点、工况和读数','warn');return}
  if(filled.length<3){
    message(group+' 组稳定温升记录 '+filled.length+'/3，暂不比较均值');return
  }
  const same=filled.every(r=>r[3]===filled[0][3]&&N(r[4])===N(filled[0][4]));
  if(!same){message(group+' 组工况编号或发热功率不同，请分开记录','warn');return}
  const d=filled.map(r=>N(r[7])-N(r[6])), avg=mean(d), peak=Math.max(...d);
  const bad=peak>S.rise+1e-9;
  const diff=(group==='B'&&N(filled[0][4])===S.power)?'，均值减估算值 '+fmt(avg-S.expected)+' K':
            (group==='B'?'，发热与估算输入不同，跳过估算偏差':'');
  message(group+' 组空气温升均值 '+fmt(avg)+' K，最高 '+fmt(peak)+' K'+diff+
          (bad?'。有读数超过温升限值':'。记录值均在温升限值内'),bad?'warn':'');
  const temps=filled.filter(r=>r[8]!=='').map(r=>N(r[8]));
  if(temps.length)message(group+' 组表面最高 '+fmt(Math.max(...temps))+' ℃，仅供核对测点');
  return {code:filled[0][3],power:N(filled[0][4]),ambient:mean(filled.map(r=>N(r[5]))),avg}
}
function refresh(){
  const rows=lines();$('summary').replaceChildren();
  try{check(rows)}catch(e){message(e.message,'warn');return}
  const a=measure(rows.slice(0,3),'A'), b=measure(rows.slice(3),'B');
  if(!a||!b)return;
  if(a.code!==b.code||a.power!==b.power){message('A、B 工况或发热功率不同，不作差值对照','warn');return}
  message('同编号、同发热功率下，B 减 A 的平均空气温升差为 '+fmt(b.avg-a.avg)+
          ' K，机外环境均温差为 '+fmt(b.ambient-a.ambient)+' K。仅为记录差值，请核对环境与测量条件。');
}
function replace(rows){
  check(rows);
  rows.forEach((r,k)=>r.slice(3).forEach((v,j)=>{fields[k][j+3].value=v}));
  revision++;refresh()
}
let revision=0;
createTable();refresh();
$('file').onchange=async e=>{
  const file=e.target.files[0], start=revision;e.target.value='';if(!file)return;
  try{
    if(file.size>100000)throw Error('记录文件过大，请使用本页的 CSV。');
    const data=(await file.text()).replace(/^\uFEFF/,'').trimEnd();
    const [title,...rows]=data.split(/\r?\n/).map(line=>line.split(',').map(v=>v.trim().replace(/^"([^"]*)"$/,'$1')));
    if(title.join(',')!==header.join(','))throw Error('列名不匹配，请用本页模板并另存为 CSV UTF-8。');
    check(rows);
    if(start!==revision)throw Error('读入期间内容已变化，保留当前输入。');
    if(lines().some(r=>r.slice(3).some(Boolean))&&!confirm('替换本页当前读数？未保存的输入将被替换。'))return;
    replace(rows);$('note').textContent='已核对编号并读入。'
  }catch(e){$('note').textContent=e.message+' 当前读数已保留。'}
};
$('save').onclick=()=>{
  const rows=lines();
  try{check(rows)}catch(e){$('note').textContent=e.message;return}
  const csv='\uFEFF'+[header,...rows].map(r=>r.join(',')).join('\r\n')+'\r\n';
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  a.download='复测-'+S.tag+'.csv';a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),2000);
};
$('clear').onclick=()=>{
  if(confirm('清空当前页的记录？已保存的文件不受影响。')){
    replace(ids.map(r=>[...r,...header.slice(3).map(()=>'')]));$('note').textContent=''
  }
};
$('print').onclick=()=>window.print()
"""
