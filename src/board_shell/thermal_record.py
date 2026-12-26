"""Stand-alone local readings. No captured measurements modify the simulated plan."""
from __future__ import annotations

from hashlib import sha256
import json


def _identity(r):
    raw=json.dumps(r,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)
    return sha256(raw.encode("utf-8")).hexdigest()


def _number(title,minimum,maximum):
    return (f'<label><span>{title}</span><input data-reading="1" type="number" inputmode="decimal" '
            f'min="{minimum}" max="{maximum}" step="any" placeholder="待填"></label>')


def measurement_log(r):
    if r["decision"] not in ("retain","relieve","frame") or r["board"].get("blank"):
        return ""
    if r.get("contact"):
        d=r["contact"]
        if d["status"] not in ("profile","pad","flat"):
            return ""
        t,lo,hi,_=d["pad"]
        context=dict(plan=_identity(r),kind="contact",t=t,lo=lo,hi=hi,
                     shell=r["before"]["source_sha256"],columns=["normal_thickness_mm","ambient_C","surface_C"])
        caption=(f'以 {t:g} mm 标称垫片计算，压缩率要求 {lo:g}% 至 {hi:g}%。'
                 '按接触面法向填写压合厚度，不能直接抄入竖向预留。温升取表面温度减环境温度。'
                 '表面限值由你根据测点另定，不能用结温限值代替。')
        extra=('<label><span>表面温度上限 °C</span><input id="log-limit" type="number" '
               'min="-273.15" max="1000" inputmode="decimal" step="any" placeholder="自行设定"></label>')
        return _form(context,caption,[("压合厚度 mm",0,10000),("环境温度 °C",-273.15,1000),
                                      ("表面温度 °C",-273.15,1000)],extra)
    if not r.get("readiness") or r["sink"]["status"]!="fits":
        return ""
    context=dict(plan=_identity(r),kind="air",minGap=r["required_mm"],rise=r["air"].get("rise_k"),
                 shell=r["before"]["source_sha256"],columns=["clearance_mm","inlet_C","outlet_C"])
    caption=(f'实测最小净距要求 ≥ {context["minGap"]:g} mm。'
             '温升为出风减进风，和本方案的空气温升限值比较。不能据此判断结温。')
    return _form(context,caption,[("最小净距 mm",0,10000),("进风温度 °C",-273.15,1000),
                                  ("出风温度 °C",-273.15,1000)])


def _form(context,caption,columns,extra=""):
    # Context is limited to enumerated names, numbers, and hex hashes.
    data=json.dumps(context,allow_nan=False,separators=(",",":"))
    readings="".join(_number(*field) for field in columns)
    items="".join(f'<div class="reading" role="group" aria-label="第 {i} 组"><b>0{i}</b>'
                  f'{readings}<output>待填</output></div>' for i in range(1,4))
    return f"""<style>{_STYLE}</style>
<details open id="fit-log"><summary>试装与温升实测　·　方案 {context["plan"][:10]}</summary>
<p>{caption}</p>
<p>断电核对尺寸。打印占位块只供试装，温度填写实际装机的稳定读数。三个记录位用于同一工况的重复核对。原试算结论单独保留。</p>
<div class="fields"><label><span>样件、日期、负载与测点</span><input name="setup" id="log-setup" type="text" maxlength="140" autocomplete="off" placeholder="填写样件编号、实际工况和测点"><span id="print-setup"></span></label>{extra}</div>
{items}
<p id="log-state" role="status">未填写读数</p>
<div class="actions"><button type="button" id="log-save">保存记录 JSON</button>
<button type="button" id="log-open">读入记录</button>
<input id="log-file" hidden type="file" accept=".json,application/json">
<button type="button" id="log-print">打印或存为 PDF</button></div>
<small id="log-msg" role="status"></small>
<small>读数只在本页中处理。关闭前请保存记录，以后用同一方案读入。手填记录仅作对照，不能证明整机合格。</small>
<noscript>当前浏览器未启用脚本，请打印后手工记录。</noscript>
</details><script type="application/json" id="log-context">{data}</script><script>{_SCRIPT}</script>"""


_STYLE=r"""
#fit-log{border-block:1px solid #a9bfd2;margin:26px 0;padding:16px 0;color:#172d42}
#fit-log :is(input,button){box-sizing:border-box;min-height:38px;font:inherit;font-size:15px;border:1px solid #93abc1;background:#fff;color:#163e6c;padding:6px 10px;border-radius:3px}
#fit-log input{width:100%;min-width:0;color:#172635;font-variant-numeric:tabular-nums}
#fit-log button{cursor:pointer;font-weight:600}
#fit-log button:first-of-type{color:#fff;background:#155fba;border-color:#155fba}
#fit-log button:hover{background:#e8f0f8;color:#153758}
#fit-log :focus-visible{outline:3px solid #286abb;outline-offset:2px}
#fit-log summary{font-weight:700;font-size:18px;cursor:pointer}
#fit-log .fields{display:flex;align-items:end;gap:12px;margin:12px 0 16px;flex-wrap:wrap}
#fit-log .fields label{flex:1;min-width:140px}
#fit-log .fields label:first-child{flex:4;min-width:min(100%,260px)}
#fit-log label span{display:block;font-size:14px;margin-bottom:4px;color:#334d63}
#fit-log .reading{display:grid;grid-template-columns:35px repeat(3,minmax(0,1fr)) minmax(140px,1.6fr);gap:14px;align-items:center;padding:12px 0;border-top:1px solid #c9d6e0}
#fit-log .reading output{font-size:14px;line-height:1.5}
#fit-log .actions{display:flex;gap:10px;flex-wrap:wrap}
#fit-log .issue{color:#a62c24;font-weight:600}
#fit-log .waiting{color:#835207}
#fit-log p{margin:10px 0}
#fit-log #log-msg{min-height:1.3em;margin:6px 0 0;display:block}
@media(max-width:800px){
 #fit-log .reading{grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
 #fit-log .reading b,#fit-log .reading output{grid-column:1/-1}
 #fit-log .reading label{display:flex;flex-direction:column;justify-content:space-between;height:100%}
 #fit-log input{padding:6px 4px;font-size:16px}
 #fit-log label span{font-size:13px}
}
@media print{
 #fit-log{break-inside:avoid}
 #fit-log .actions,#fit-log #log-msg{display:none}
 #fit-log .reading{padding:4px 0;grid-template-columns:28px repeat(3,minmax(0,1fr)) minmax(100px,1fr)}
 #fit-log .reading b,#fit-log .reading output{grid-column:auto}
 #fit-log input{min-height:20px;border:0;border-bottom:1px solid #999}
 #fit-log .fields{margin:5px 0}#fit-log input[name=setup]{display:none}
 #fit-log #print-setup{display:block}
}
@media screen{#fit-log #print-setup{display:none}}
"""


_SCRIPT=r"""
(function () {
"use strict";
const el = id => document.getElementById(id);
const box = el("fit-log");
const p = JSON.parse(el("log-context").textContent);
const rows = Array.from(box.querySelectorAll(".reading"));
const setup=el("log-setup"), limit=el("log-limit"), msg=el("log-msg"), state=el("log-state");
const fields=Array.from(box.querySelectorAll("input[data-reading]"));
const touching = p.kind==="contact";
const EPS=1e-8;
const version="board-shell/thermal-log-1";
let dirty=false, revision=0;
const read=f=> f===null || f.value.trim()==="" || !f.validity.valid ? null : Number(f.value);
function calc(){
 const maxC=read(limit);
 let issues=0,complete=0,badInput=false;
 const values=[],gaps=[];
 rows.forEach((row,index)=>{
   const group=fields.slice(index*3,index*3+3);
   const [g,a,b]=group.map(read), note=row.querySelector("output");
   const alerts=[], facts=[];
   if(group.some(f=>!f.validity.valid)){
     alerts.push("请复核读数范围");badInput=true;
   }
   if(g!==null){
     if(touching){
       const pct=100*(1-g/p.t);
       facts.push("压缩 "+pct.toFixed(2)+"%");
       if(pct<p.lo-EPS || pct>p.hi+EPS)alerts.push("压缩超出范围");
     }else if(g<p.minGap-EPS){alerts.push("壳内净距不足");}
     gaps.push(g);
   }
   if(a!==null && b!==null){
     const delta=b-a;
     facts.push("温升 "+delta.toFixed(2)+" K");
     if(delta< -EPS)alerts.push("温差为负，请核对测点");
     if(!touching && p.rise!==null && delta>p.rise+EPS)alerts.push("空气温升超限");
     values.push(delta);
   }
   if(touching && b!==null && maxC!==null && b>maxC+EPS)alerts.push("表面温度超限");
   if([g,a,b].every(v=>v!==null))complete++;
   else facts.push("待填");
   if(alerts.length)issues++;
   note.textContent=alerts.concat(facts).join(" · ");
   note.className=alerts.length?"issue":"";
 });
 if(limit && !limit.validity.valid)badInput=true;
 const parts=[];
 if(badInput)parts.push("请修正无效或超范围的数值");
 if(issues)parts.push(issues+" 组读数需复核");
 if(complete<3)parts.push("已填 "+complete+" / 3 组");
 if(!setup.value.trim())parts.push("待填样件和工况");
 if(touching && maxC===null)parts.push("未设表面温度上限，暂不比较");
 if(!touching && p.rise===null)parts.push("未指定空气温升要求");
 if(!parts.length)parts.push("三组记录均在填写的限值内，仍需复核测点和工况");
 if(values.length)parts.push("最大温升 "+Math.max(...values).toFixed(2)+" K");
 if(!touching && gaps.length)parts.push("最小净距 "+Math.min(...gaps).toFixed(3)+" mm");
 state.textContent=parts.join("　/　");
 state.className=issues || badInput?"issue":"waiting";
 el("print-setup").textContent=setup.value || "待填";
 return !badInput;
}
function say(s,bad=false){msg.textContent=s;msg.className=bad?"issue":"";}
function changed(){dirty=true;revision++;say("当前读数还没保存。");calc();}
[setup,...fields,...(limit?[limit]:[])].forEach(f=>f.addEventListener("input",changed));
function save(){
 if(!calc()){say("请修正无效读数后保存。",true);return;}
 const data={schema:version,plan:p.plan,context:p,setup:setup.value,maxSurfaceC:read(limit),
   readings:rows.map((_,i)=>fields.slice(3*i,3*i+3).map(read)),saved:new Date().toISOString()};
 const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
 const a=document.createElement("a");
 a.href=url;a.download="温升记录-"+p.plan.slice(0,10)+".json";document.body.append(a);a.click();a.remove();
 setTimeout(()=>URL.revokeObjectURL(url),30000);
 dirty=false;say("已请求下载 JSON。关闭前请确认文件已保存。");
}
function fail(s){throw new Error(s);}
function parse(data){
 if(!data || data.schema!==version)fail("请选择由此报告保存的温升记录。");
 if(data.plan!==p.plan || JSON.stringify(data.context)!==JSON.stringify(p))fail("记录属于其他方案或条件不符，保留当前读数。");
 if(typeof data.setup!=="string" || data.setup.length>140 || /[\u0000-\u001f]/.test(data.setup) ||
   !Array.isArray(data.readings)||data.readings.length!==3 ||
   !data.readings.every(r=>Array.isArray(r)&&r.length===3))fail("记录格式不正确。");
 const nums=data.readings.flat();
 const valid=(n,f)=>n===null || Number.isFinite(n) && f && n>=Number(f.min) && n<=Number(f.max);
 if(!valid(data.maxSurfaceC,limit)||!nums.every((n,i)=>valid(n,fields[i])))fail("记录包含无效或越界读数。");
 return nums;
}
const open=el("log-file");
async function restore(){
 const file=open.files[0],at=revision;open.value="";
 if(!file)return;
 try{
  if(file.size>32768)fail("记录文件过大。");
  const txt=await file.text();
  let data;
  try{data=JSON.parse(txt);}catch(_){fail("无法解析记录文件。");}
  const nums=parse(data);
  if(at!==revision)fail("读入期间数据发生变化，请重试。");
  if(dirty && !confirm("当前读数尚未保存，确定从文件替换吗？"))return;
  fields.forEach((f,i)=>f.value=nums[i]===null?"":String(nums[i]));
  setup.value=data.setup;
  if(limit)limit.value=data.maxSurfaceC===null?"":String(data.maxSurfaceC);
  dirty=false;revision++;calc();say("已读入同一方案的记录并重新计算。");
 }catch(e){say(e.message || "读入失败，当前读数保留。",true);}
}
el("log-save").onclick=save;
el("log-open").onclick=()=>open.click();
el("log-print").onclick=()=>window.print();
open.addEventListener("change",restore);
window.addEventListener("beforeprint",()=>{box.open=true;calc();});
calc();
})();
"""
