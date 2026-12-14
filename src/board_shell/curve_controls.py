"""Selection, fixed-scale orbit and report text. All labels assigned as text nodes."""
CONTROLS=r"""
function node(p,t,s,c=''){const e=document.createElement(t);e.textContent=s;if(c)e.className=c;p.append(e);return e}
$('name').textContent=doc.source+'  ·  第 '+doc.part+' 件';
$('subtitle').textContent=doc.triangles.toLocaleString('zh-CN')+' 面　/　'+dims.map(x=>fmt(x,1)).join(' × ')+' mm　/　每面预留 '+fmt(doc.required_mm)+' mm';
for(const v of states)if(doc.counts[v]){let tag=node($('tabs'),'span',doc.labels[v],v);node(tag,'b',doc.counts[v])}
doc.warnings.forEach(note=>node($('notes'),'li',note));
$('sources').textContent='版本 '+doc.version+'　·　输入单位 '+doc.declared_units+'　·　XYZ 平移 '+doc.shift_mm.join(' / ')+' mm　·　'+(doc.source_mode==='review'?'关联两版复核':'手动尺寸')+'　·　源文件 SHA-256 '+doc.source_sha256;
function list(){
 $('list').replaceChildren();const source=rows.filter(r=>!$('only').checked||r.state!=='clear');
 for(const r of source){
  const el=node($('list'),'button','','unit '+r.state),ref=node(el,'span','','ref');
  if(r.board)node(ref,'span',r.board,'mark');ref.append(document.createTextNode(r.ref));
  node(el,'span',doc.labels[r.state],'pill');node(el,'span',fmt(r.margin_mm,3));
  el.onclick=()=>choose(r);el.dataset.row=rows.indexOf(r);el.setAttribute('aria-pressed',r===selected?'true':'false');
 }
 if(!source.length)node($('list'),'p','当前没有需处理的包络。','summary');
 return source
}
$('only').onchange=()=>{const subset=list();if(subset.length&&!subset.includes(selected))choose(subset[0])};
function choose(r){
 selected=r;
 for(const el of document.querySelectorAll('.unit'))el.setAttribute('aria-pressed',rows[+el.dataset.row]===r?'true':'false');
 const name=$('focus');name.className='title '+r.state;name.textContent=label(r);
 node(name,'span',doc.labels[r.state],'state');$('metrics').replaceChildren();
 for(const [title,num] of [['单面余量 mm',r.margin_mm],['上方首触 Z',r.roof_z_mm],['顶面差值 mm',r.roof_delta_mm]]){
  const el=node($('metrics'),'span',title);node(el,'b',fmt(num,3))
 }
 const w=r.witness_mm;
 $('detail').textContent=(w?'定位点 ('+w.map(x=>fmt(x,3)).join(', ')+') mm':'未取得可靠定位点')+
 '　·　包络 '+r.box.slice(0,3).map((x,i)=>'XYZ'[i]+' '+fmt(x)+' ～ '+fmt(r.box[i+3])).join('　')+
 (r.state==='inside'?'　·　定位于包络中心。':r.state==='hit'?'　·　顶面差值按当前足迹计算，侧向干涉仍需复核。':'');
 if(origin!==mid)focusRegion();else draw()
}
function focusRegion(){origin=hit();const size=Math.max(...selected.box.slice(0,3).map((x,i)=>selected.box[i+3]-x));zoom=Math.max(1.4,Math.min(10,span/(size*3.5)));draw()}
function reset(){origin=mid;zoom=1;yaw=defaultYaw;pitch=.43;draw()}
function orient(){yaw=[1.17,defaultYaw,-.19][k];pitch=k===2?1.26:.43}
function view(which){
 mode=gl?which:'line';for(const i of ['solid','cut','line'])$(i).classList.toggle('active',i===mode);draw()
}
$('axis').onchange=()=>{k=+$('axis').value;orient();view(mode==='solid'?'cut':mode)};
for(const i of ['solid','cut','line'])$(i).onclick=()=>view(i);
$('near').onclick=()=>{if(mode==='solid')view('cut');focusRegion()};$('reset').onclick=()=>{k=1;$('axis').value='1';reset();view('cut')};
canvas.onpointerdown=e=>{drag=[e.clientX,e.clientY,yaw,pitch];canvas.setPointerCapture(e.pointerId)};
canvas.onpointermove=e=>{if(drag && mode!=='line'){yaw=drag[2]+(e.clientX-drag[0])*.009;pitch=Math.max(-1.54,Math.min(1.54,drag[3]+(e.clientY-drag[1])*.009));draw()}};
canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>{drag=null};canvas.ondblclick=reset;
canvas.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.4,Math.min(18,zoom*(e.deltaY<0?1.12:1/1.12)));draw()},{passive:false});
try{gl=makeGL()}catch(_){gl=null}
if(!gl){mode='line';$('solid').disabled=$('cut').disabled=true;$('viewtitle').textContent='正剖面 · 3D 不可用'}
list();choose(rows[0]);view(mode);window.addEventListener('resize',draw)
"""
