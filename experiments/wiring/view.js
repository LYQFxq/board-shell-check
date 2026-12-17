'use strict'
;(()=>{
  const $=id=>document.getElementById(id)
  const S=globalThis.CableScene, W=globalThis.Wire
  const n=x=>x==null?'—':x.toFixed(2)
  const mm=x=>x==null?'—':n(x)+' mm'
  const presets={
    original:{},reverse:{exit:'left'},
    press:{exit:'left',stock:110,via:'upper',rib:3},
    shared:{exit:'left',stock:120,extras:'staggered'},
    limit:{exit:'left',stock:120,extras:'staggered',offset:23,shortfall:1,oversize:.2,drift:.3},
    ribbon:{exit:'left',kind:'flat',radius:2,stock:110}
  }
  let result=null, reference=null, extremes=null, revision=0, opened=0
  const policy=()=>({fixedX:$('fixedX').checked})
  // A temporary mode must not erase the fields it disables. Read the form
  // before changing just the requested value. Only active fields enter analysis.
  function amend(fields){fill({...read(),...fields})}
  function preset(spec){extremes=null;$('fixedX').checked=true;fill(spec)}
  function feedback(message,failed=false){
    const el=$('reopenNote')
    el.hidden=!message;el.dataset.error=failed?'yes':'no';el.textContent=message
  }
  function baseline(){
    $('pinRecord').disabled=!result
    $('baseline').hidden=!reference
    if(!reference)return
    const old=reference.study.selected, os=reference.study.spec, next=result?.selected
    const badge=p=>routeName[p.id]+' · '+code[p.status]
    $('baseCaption').textContent='对照　'+os.stock+' mm 线'+
      (os.exit==='left'&&os.kind==='round'?'，避让 '+os.offset+' mm':'')+'　'+badge(old)
    const display=v=>v==null?'—':Math.abs(v)<.1&&v!==0?v.toFixed(3):n(v)
    const diff=(label,x,y)=>label+' '+display(x)+' → '+display(y)+' mm'
    $('changes').textContent=next?[badge(next),diff('线长余量',old.balance,next.balance),
      diff('净空余量',old.worst?.margin,next.worst?.margin)].join('　'):'参数待修正，暂停比较。'
  }
  function returnTo(ref){
    extremes=null
    $('fixedX').checked=ref.fixedX
    fill(ref.study.spec)
    if(result?.spec.kind==='round'&&result.spec.exit==='left')compare(result.spec)
  }
  async function reopen(file){
    if(!file)return
    const ticket=++opened,was=revision
    feedback('正在用本地双板数据重新计算…')
    try{
      if(!file.size||file.size>2097152)throw Error('请使用 2 MB 以内的完整走线记录。')
      const raw=await file.text()
      if(ticket!==opened||was!==revision)return
      let doc
      try{doc=JSON.parse(raw.replace(/^\uFEFF/,''))}catch{throw Error('文件并非完整的 JSON 复核记录。当前方案未变。')}
      const study=W.recheck(S,doc)
      reference={study,fixedX:doc.fixedX??false}
      returnTo(reference)
      feedback('本地复算与记录一致，已设为对照。修改左侧参数即可比较余量。')
    }catch(err){
      if(was===revision&&ticket===opened)feedback(err.message||'无法读取记录。当前方案未变。',true)
    }
  }
  function read() {
    const o={}
    for(const k of Object.keys(W.defaults)){
      const el=$(k)
      o[k]=el.type==='number'?el.valueAsNumber:el.value
    }
    return o
  }
  function fill(s) {
    for(const [k,v] of Object.entries({...W.defaults,...s}))$(k).value=v
    render()
  }
  const routeName={straight:'右侧直连',upper:'后侧绕行',lower:'前侧绕行',fold:'竖向回折'}
  const code={ready:'满足',gap:'净空不足',interference:'干涉',short:'线长不足',bend:'转弯受限'}
  const refs={'A-UNDER':'A 版背面件','B-UNDER':'B 版背面件','LID-RIB':'底盖压筋',PCB:'PCB 下表面',LENS:'镜头安装片',
    BOTTOM:'底盖内表面',LID:'顶盖','X-':'左侧壁','X+':'右侧壁','Y-':'前壁','Y+':'后壁','J1-ACCESS':'接口通道'}
  const ref=x=>refs[x]||x
  const safe=x=>String(x).replace(/[&<>"']/g,k=>'&#'+k.charCodeAt(0)+';')
  function diagram(r){
    const a=r.selected, flat=r.plane==='xz', s=r.spec, b=S.camera.box
    $('view').textContent=flat?'排线剖面 · XZ':'底盖俯视 · XY'
    $('routeTag').textContent=routeName[a.id]+'  /  '+(flat?'宽 8 mm':'Z = 3.50 mm')
    const k=6.35, X=x=>340+(x-60)*k, Y=y=>flat ? 258-y*k : 232-(y-50)*k
    const xy=v=>X(v[0])+','+Y(v[1])
    const ink='#304960', grey='#71859b', blue='#1365bd', red='#b32835'
    let g=''
    function rect(x,y,w,h,fill,line='none',rad=0){
      g+='<rect x="'+x+'" y="'+y+'" width="'+w+'" height="'+h+'" rx="'+rad+'" fill="'+fill+'" stroke="'+line+'" stroke-width="1.6"/>'
    }
    function label(x,y,s,fill=ink,anchor='middle',size=17,weight=550){
      g+='<text x="'+x+'" y="'+y+'" fill="'+fill+'" font-size="'+size+'" font-weight="'+weight+'" text-anchor="'+anchor+'">'+safe(s)+'</text>'
    }
    function line(x,y,u,v,stroke=grey,w=1.5){
      g+='<path d="M'+x+' '+y+'L'+u+' '+v+'" stroke="'+stroke+'" fill="none" stroke-width="'+w+'"/>'
    }
    function circle(x,y,d,fill,stroke,w=1.7){
      g+='<circle cx="'+x+'" cy="'+y+'" r="'+d+'" stroke="'+stroke+'" fill="'+fill+'" stroke-width="'+w+'"/>'
    }
    function project(shape,fill,stroke,rad=0){
      const i=flat?2:1
      rect(X(shape[0]),Y(shape[3+i]),k*(shape[3]-shape[0]),k*(shape[i+3]-shape[i]),fill,stroke,rad)
    }
    if(!flat){
      project(S.shell,'#fff','#8da2b5',8)
      const pcb=S.fixed.find(o=>o.ref==='PCB')
      project(pcb.box,'#f1f5f8','#c5d4df',4)
      for(const obj of S.fixed.filter(q=>q.ref.endsWith('-POST'))){
        const [x,y,d]=obj.disk
        circle(X(x),Y(y),d*k/2,'#d9e3ea','#8297ac')
        circle(X(x),Y(y),1.6*k,'#fff','#91a6b8')
      }
      project(b,'#dae5ee','#718ca6',4)
      for(const [x,y,d] of S.camera.holes)circle(X(x),Y(y),k*d/2,'#fff','#8099ae')
      const [u,v,d]=S.camera.cuts[0]
      circle(X(u),Y(v),k*d/2,'#fff','#6c859b')
      circle(X(u),Y(v),k*(d/2-1),'#eff5f9','#9aafc1')
      line(X(u)-11,Y(v),X(u)+11,Y(v));line(X(u),Y(v)-11,X(u),Y(v)+11)
      label(340,294,'镜头安装片   44 × 26',ink,'middle',17,600)
      label(X(60),20,'后侧',ink)
      label(X(60),458,'前侧  ·  接口方向',ink)
      for(const item of r.additions){
        const z=item.box, x=X((z[0]+z[3])/2), y=Y((z[1]+z[4])/2)
        const risk=a.conflicts?.some(c=>c.ref===item.ref)
        project(z,risk?'#f7d1d4':'#cad4e0',risk?red:'#73879e',3)
        const sy=z[1]>50?-1:1
        line(x,y+14*sy,x,y+39*sy,risk?red:grey)
        label(x,y+49*sy+6,item.board?item.board+' 版':'压筋',risk?red:ink,'middle',17,600)
      }
    }else{
      const board=S.fixed.find(o=>o.ref==='PCB').box
      project(board,'#a5b9ca','#6d8497')
      project(b,'#d6e1e9',grey,2)
      line(X(18),Y(0),X(102),Y(0),ink,3)
      label(X(60),Y(3.5)+6,'镜头安装片',ink,'middle',17)
      label(X(60),Y(9.6)-18,'两版 PCB  ·  下表面 Z = '+n(board[2])+' mm')
      const rib=s.exit==='left'
      label(340,36,rib?'保持宽度方向，沿高度翻折':'右出直连，无翻折',ink,'middle',22,650)
      label(340,66,rib?'出线口与固定夹等高，先回折 180°，再降回原高':'有效线长以两端约束点为界',ink,'middle',16)
      if(rib){
        const z=3.5+2*s.radius,mid=7.5, Z=x=>361+(mid-x)*42
        rect(168,Z(8)-12,157,12,'#93aabd')
        rect(168,Z(7),157,14,'#d6e1e9')
        if(z-s.thickness/2>6.3&&z+s.thickness/2<8.7){
          rect(174,Z(z+s.thickness/2),145,s.thickness*42,blue)
        }
        label(62,367,'间隙放大',ink,'start',17)
        label(345,346,'板与安装片间距  '+mm(r.slot.available),ink,'start',17)
        label(345,378,'含两侧净空需要  '+mm(r.slot.needed),red,'start',17)
        label(340,435,'回折会改变接触面方向，还需确认两端连接器。',ink,'middle',16)
      }else{
        label(340,366,'宽度为 8 mm，排线表面按给定厚度检查。',ink)
      }
    }
    const origin=[s.exit==='left'?b[0]:b[3], flat?r.clip[2]:r.clip[1]]
    const goal=[r.clip[0],origin[1]]
    const path=parts=>'M'+xy(parts[0].a)+parts.map(p=>p.type==='arc'?
      'A'+[k*p.r,k*p.r,0,0,p.turn<0?1:0].join(' ')+' '+xy(p.b):'L'+xy(p.b)).join('')
    for(const p of r.routes.filter(o=>o!==a&&o.parts.length)){
      g+='<path d="'+path(p.parts)+'" fill="none" stroke="#91a5b7" stroke-width="3" stroke-dasharray="8 6"/>'
    }
    if(a.parts.length){
      const thick=Math.max(3,k*(flat?s.thickness:s.diameter+s.oversize))
      if(s.drift)for(const sign of [-1,1]){
        const d=sign*k*s.drift
        g+='<path d="'+path(a.parts.slice(3,6))+'" transform="translate(0 '+d+')" fill="none" stroke="'+blue+'" stroke-opacity=".25" stroke-width="'+thick+'" stroke-linecap="round"/>'
      }
      g+='<path d="'+path(a.parts)+'" fill="none" stroke="'+blue+'" stroke-width="'+thick+'" stroke-linecap="round" stroke-linejoin="round"/>'
      if(a.parts.length>1&&!flat) {
        const y1=Y(50+(a.id==='upper'?1:-1)*s.offset),y2=Y(50)
        const x=X(19.7)
        line(x,y1,x,y2,grey,1.4)
        for(const y of [y1,y2])line(x-5,y,x+5,y,grey,1.4)
        label(x-10,(y1+y2)/2+6,n(s.offset),ink,'end',15)
      }
      for (const c of a.conflicts.filter((c,i,v)=>!i||c.ref!==v[i-1].ref)) {
        const x=X(c.at[0]),y=Y(c.at[flat?2:1])
        if(flat){
          const dir=c.ref==='LENS'?1:-1
          line(x,y,x+dir*11,y+dir*14,red,2.1)
          circle(x,y,3.3,'white',red,1.8)
        }else{
          circle(x,y,10,'#fff',red,2.6)
          line(x-4,y-4,x+4,y+4,red,2.5);line(x-4,y+4,x+4,y-4,red,2.5)
        }
      }
    }
    circle(X(origin[0]),Y(origin[1]),7,'white',blue,3)
    rect(X(goal[0])-5,Y(goal[1])-10,10,20,ink,'white',1.5)
    const side=s.exit==='left'?-1:1,faceX=X(origin[0])
    if(!flat){
      line(faceX,Y(origin[1])-8,faceX-side*19,204,ink)
      label(faceX-side*25,207,'出线',ink,side<0?'start':'end',16)
      line(X(goal[0])+6,Y(goal[1]),X(goal[0])+20,Y(goal[1]),ink)
      label(X(goal[0])+23,Y(goal[1])+6,'线夹',ink,'start',16)
    } else {
      line(faceX,Y(origin[1])+10,faceX,278,blue)
      label(faceX,297,'出线口',ink,'middle',16)
      label(X(goal[0]),Y(goal[1])+39,'线夹',ink,'middle',16)
    }
    $('plot').innerHTML='<svg viewBox="0 0 680 470" role="img" aria-label="'+safe($('view').textContent+'，'+routeName[a.id]+'，'+code[a.status])+'">'+g+'</svg>'
    $('legend').innerHTML=(!a.parts.length?'<span>转角无解，已撤下路线</span>':'<span><i class="new"></i>所选线路</span>'+
      (r.routes.length>1?'<span><i class="faint"></i>备选线路</span>':'')+
      (a.conflicts.length?'<span><i class="alarm"></i>冲突位置</span>':''))
  }
  function button(parent,id,text,run) {
    const b=document.createElement('button')
    b.type='button';b.id=id;b.textContent=text;b.onclick=run;parent.append(b)
  }
  const dec=v=>v==null?'—':Math.abs(v)<1e-8?'0.00':Math.abs(v)<.005?(v<0?'−<0.005':'<0.005'):n(v)
  const gapText=c=>(c.inside?'≤ ':'')+dec(c.gap)
  function decide(r){
    const s=r.spec,p=r.selected,w=p.worst,panel=$('conclusion')
    const fallback=r.routes.find(t=>t!==p&&t.status==='ready')
    let msg, note
    if(p.status==='bend'){
      msg='转弯空间不足'
      note='中心半径 '+mm(s.radius)+' 超出当前导向允许的 '+mm(p.maxRadius)+'。两端各留至少 1 mm 直线。'
    }else if(r.split){
      msg='两版不能共用这条路线'
      note='A 版只可走'+routeName[r.available.A[0]].slice(0,2)+'，B 版只可走'+routeName[r.available.B[0]].slice(0,2)+'。可以比较其他避让距离。'
    }else if(p.status==='interference'||p.status==='gap'){
      msg=ref(w.ref)+(p.status==='gap'?'净空不足':'发生干涉')
      note=(w.inside?'中心线已进入障碍包络。':w.gap<0?'线路与该处重叠 '+mm(-w.gap)+'。':'此处净距 '+mm(w.gap)+'，要求 '+mm(w.req)+'。')
      if(fallback)note+='另一侧可以避开。'
      if(r.slot)note+='板下只有 '+mm(r.slot.available)+'，线厚加两面净空需要 '+mm(r.slot.needed)+'。'
      if(p.balance<0)note+='线长也不足。'
    }else if(p.status==='short'){
      msg='原线还差 '+mm(-p.balance)
      note=r.minimum>s.stock-s.shortfall?'即使沿直线连接，含预留也至少要 '+mm(r.minimum)+'。按当前路线应另选更长的线。':
        '沿选定路径的有效长度不足。可调整导向或试用更长的线。'
    }else{
      msg='两版可共用'+(p.id==='straight'?'原路线':p.id==='fold'?'回折路线':routeName[p.id].slice(0,2)+'路线')
      note='扣除预留后还剩 '+mm(p.balance)+'。'+(p.balance<1?'线长余量小于 1 mm，试装前复查接头公差。':'仍需确认接头、固定方式和余线收纳。')
    }
    panel.dataset.state=p.status;panel.textContent=msg
    $('note').textContent=note
    $('limitNote').hidden=!p.nominal
    if(p.nominal){
      const a=p.nominal
      $('limitNote').textContent='标称'+code[a.status]+'　→　极限'+code[p.status]+
        (a.balance==null?'':'　·　线长余量 '+n(a.balance)+' → '+n(p.balance)+' mm')+
        (a.gap==null?'':'　·　净距 '+n(a.gap)+' → '+n(w?.gap)+' mm')
      $('limitNote').dataset.state=p.status
    }
    const rows=[[s.shortfall?'最短可用线长':'原线有效长度',mm(s.stock-s.shortfall)],[s.drift?'最长中心线':'中心线长度',mm(p.length)],
      ['安装预留',mm(s.reserve)],['所需有效长度',mm(p.required)],
      ['最小净距',w?safe(ref(w.ref))+'　'+gapText(w)+' mm':'—']]
    $('facts').innerHTML=rows.map(([k,v])=>'<dt>'+k+'</dt><dd>'+v+'</dd>').join('')
    const a=$('actions');a.replaceChildren();$('optionsResult').replaceChildren()
    if(fallback)button(a,'other','改走'+routeName[fallback.id].slice(0,2),()=>amend({via:fallback.id}))
    if(p.balance!=null&&p.balance<0&&p.required+s.shortfall<=500){
      const len=Math.ceil((p.required+s.shortfall)/5)*5
      button(a,'longer','试换 '+len+' mm 线',()=>amend({stock:len}))
    }
    if(s.kind==='round'&&s.exit==='left')button(a,'compare','比选导向',()=>compare(s))
    if(p.nominal)button(a,'nominal','只查标称',()=>{
      const {shortfall,drift,oversize}=read();extremes={shortfall,drift,oversize}
      amend({shortfall:0,drift:0,oversize:0})
    })
    else if(extremes)button(a,'restoreTolerance','恢复极限尺寸',()=>{const keep=extremes;extremes=null;amend(keep)})
    if(s.exit==='left' && !fallback && p.status!=='short' && p.status!=='bend')
      button(a,'switchExit','试改回右出',()=>amend({exit:'right'}))
    if(s.exit==='right')button(a,'switchExit','试换到左侧',()=>amend({exit:'left'}))
  }

  function compare(s){
    const o=$('optionsResult')
    const coarse=W.compare(S,s,1,policy()), v=W.compare(S,s,.1,policy())
    o.replaceChildren()
    $('window').hidden=false
    const list=$('ladder')
    list.replaceChildren()
    const bins=[]
    for(const q of v.rows){
      const last=bins.at(-1)
      if(last&&last.status===q.status)last.end=q.offset
      else bins.push({start:q.offset,end:q.offset,status:q.status})
    }
    const line=document.createElement('div')
    for(const bin of bins){
      const b=document.createElement('span')
      b.style.flex=String(Math.round((bin.end-bin.start)*10)+1)
      b.dataset.state=bin.status
      line.append(b)
    }
    $('ranges').replaceChildren(line)
    for(const bin of bins){
      const item=document.createElement('span')
      item.textContent=(bin.start===bin.end?bin.start:bin.start+'–'+bin.end)+' mm　'+code[bin.status]
      item.dataset.state=bin.status; list.append(item)
    }
    const lead='整数档 '+coarse.feasible+' / '+coarse.tested+' 可用，细分后 '+v.feasible+' / '+v.tested+' 可用。'
    const rule=policy().fixedX?'右导向 X 锁定在 '+mm(s.guideX)+'。':
      v.rows[0].guideX===s.guideX?'右导向 X 无需调整。':'比选将右导向 X 从 '+n(s.guideX)+' 改为 '+mm(v.rows[0].guideX)+'，选用后生效。'
    $('rangeNote').textContent=lead+rule+'只查离散档位。手选方向保留，自动模式每档择一侧。'
    if(!v.feasible){
      o.textContent=lead+(s.radius>95-s.guideX&&policy().fixedX?
        '已固定右导向 X。请核对末端直线，允许移位时可取消固定再比选。':'请复查固定夹位置、障碍与线长。')
      return
    }
    const a=v.shortest,b=v.balanced
    const move=p=>{amend({offset:p.offset,guideX:p.guideX});compare(readActive())}
    o.textContent=lead+(v.feasible===1?'仅 ':'建议试 ')+mm(b.offset)+'，右导向 X 为 '+mm(b.guideX)+'。净空余量 '+mm(b.margin)+'，线长余量 '+mm(b.balance)+'。'+
      (b.score<.1?'余量不足 0.1 mm，请核实实物或加长线束。':'')
    const d=document.createElement('div');o.append(d)
    button(d,'balanced','用 '+n(b.offset)+' mm 方案',()=>move(b))
    if(a.offset!==b.offset)button(d,'shortest','最短路线 · '+n(a.offset)+' mm',()=>move(a))
  }

  function table(head,rows){
    const cell=(v,i,tag)=>'<'+tag+' class="'+(head[i].startsWith('#')?'num':'')+'"'+
      (tag==='td'?' data-name="'+head[i].replace('#','')+'"':'')+'>'+v+'</'+tag+'>'
    return '<table><thead><tr>'+head.map((v,i)=>cell(v.replace('#',''),i,'th')).join('')+
      '</tr></thead><tbody>'+rows.map(r=>'<tr class="'+(r.active?'active':'')+'">'+
      r.items.map((v,i)=>cell(v,i,'td')).join('')+'</tr>').join('')+'</tbody></table>'
  }
  function compareRows(r){
    const rows=r.routes.map(o=>{
      const board=id=>{
        const z=o.boards?.find(b=>b.board===id)
        if(!z)return '弯曲受限'
        const v=z.worst
        return '<b data-state="'+z.status+'">'+code[z.status]+'</b>'+
          (v.margin < -1e-9?' · '+safe(ref(v.ref)):'')
      }
      const btn=r.routes.length>1?'<button data-direction="'+o.id+'" aria-pressed="'+(o===r.selected)+'">'+routeName[o.id]+'</button>':routeName[o.id]
      return {active:r.selected===o,items:[btn,board('A'),board('B'),o.worst?gapText(o.worst):'—',dec(o.balance)]}
    })
    $('paths').innerHTML=table(['路线','A 版','B 版','#最小净距','#线长余量'],rows)
    $('compareHint').textContent='共用 '+r.available.common.length+' / '+r.routes.length+' 条　·　净距要求 '+mm(S.gap)
    $('reason').textContent=r.plane==='xy'?'净距为线束表面到障碍的最小距离，负值表示重叠。选中一条路线可单独查看。':
      '扁排线保持宽度方向，仅作竖向翻折。画面中的翻面、接头方向和折弯半径还需用料号资料确认。'
    for (const el of $('paths').querySelectorAll('button'))el.onclick=()=>amend({via:el.dataset.direction})
  }

  function evidence(){
    const names={A00:'原始安装片',A01:'仅调换孔顺序',A02:'安装片转半圈',A03:'窗心右移 0.25',C00:'右侧出口',C01:'背出高 0.60',C02:'背出高 1.20',C03:'左侧出口',C04:'移窗并背出 0.60'}
    const rows=Object.entries(S.cases).map(([k,v])=>({items:[k+' · '+names[k],
      v.same_holes?'孔位相同':'有变动',String(v.changes),n(v.movement[0]),
      v.passed?'通过':'<b class="bad">A / B 净距 '+dec(v.issues[0].actual)+' mm</b>']}))
    $('history').innerHTML='<p>用 '+safe(S.version)+' 复算安装片与出线口占位。编号变化和加工孔位分开看。这里的“通过”只覆盖排布条件。</p>'+
      table(['工况','四孔位置','#编号变化数','#窗心 ΔX','排布结果'],rows)+
      '<p>背出高度是安装片顶面以上的占位厚度。0.60 mm 留下 0.40 mm 净空，1.20 mm 会重叠 0.20 mm。两者都未计整根线的去向。</p>'
    $('method').innerHTML='<p>同一外壳、两个 PCB 复核快照。安装片中心在 (60, 50)，出线口取左右侧中点，夹点在 (96, 50, 3.5)。本页所有长度均为毫米。夹点和出线口均为假设，未扣接头尺寸。圆线与扁排线使用独立的出线假设。</p>'+
      '<p>圆线中心线高度 3.50。左导向 X 为 29，右导向可以调整。避让距离是路线距 Y = 50 的距离。后侧取正、前侧取负。转弯使用给定半径的圆弧。只比较这两条候选线，不代表所有可能走法。</p>'+
      '<p>比选按 15 至 25 mm 每 0.1 mm 试算，保留线长、半径与手动选侧。默认固定右导向 X。取消固定后，必要时在比选中左移右导向，为末端留出 1 mm 直线。先在每档比较净空，再从满足项里选最短线和较均衡方案。均衡方案使线长余量与净空余量中的较小值最大。</p>'+
      '<p>输入偏差后用最短有效线长、最大外径和最长路径核对。两个内弯和横段沿 Y 同步平移，按扫过的连续范围查净距。长度与净距的最不利位置可以不同。图示标称中心线，浅色表示移动范围。导向 X、出线口、半径和夹点固定。</p>'+
      '<p>扁排线宽 8，沿 XZ 面绕宽度轴弯折。左出时先直出 4，再折返越过安装片，X = 85 处起做两段反向圆角回到夹点高度。检查翻面净空用厚度的一半膨胀中心线，圆柱取外接框。结果不能代替接触面方向和允许弯曲半径确认。</p>'+
      '<p>36 个固定检查对象来自 A/B 复核，另含风扇、按键和按键预留。自动选择按两版中较小的净空余量排序。首段离开安装片处豁免本体连接，后续全部检查。中心线进入实体时只给有符号净距上界。线长按负偏差，圆线按最大外径。两段均随导向移动，长度上限增加两倍偏差量。最小净距复核整个导向偏差区间，可能与最长路径不在同一位置。判定前不舍入。</p>'+
      '<p>附加背面件自 PCB 下表面向下 4，A 版靠后、B 版靠前。底盖压筋从 Z = 0 向上。这里只评估合盖终态的静态包络。线材公差、接插件插拔、松弛和动态压线都需另查。</p>'
  }
  function readActive(){
    const s=read()
    for(const k of Object.keys(s))if($(k).disabled)s[k]=W.defaults[k]
    return s
  }
  function render(){
    revision++;feedback('')
    const s=read(), flat=s.kind==='flat', right=s.exit==='right'
    const disabled = new Set(flat?['diameter','guideX','offset','via']:['thickness'])
    if(right)for(const name of ['radius','via','guideX','offset'])disabled.add(name)
    if(flat||right)disabled.add('drift')
    if(flat)disabled.add('oversize')
    $('odRow').hidden=flat
    $('dyRow').hidden=flat||right
    $('window').hidden=true
    for(const key of Object.keys(W.defaults)){
      $(key).disabled=disabled.has(key)
      if(disabled.has(key))s[key]=W.defaults[key]
    }
    $('guide').hidden=flat||right
    $('dRow').hidden=flat
    $('tRow').hidden=!flat
    $('rRow').hidden=right
    result=null
    $('save').disabled=true;$('copyPlan').disabled=true
    $('output').hidden=true
    for (const b of document.querySelectorAll('[data-preset]')) {
      const match={...W.defaults,...presets[b.dataset.preset]}
      b.setAttribute('aria-pressed',String(Object.keys(match).every(k=>match[k]===s[k])))
    }
    for(const k of Object.keys(W.limits))$(k).setAttribute('aria-invalid',String(!Number.isFinite(s[k])||s[k]<W.limits[k][0]||s[k]>W.limits[k][1]))
    try{
      const r=W.analyze(S,s)
      decide(r);diagram(r);compareRows(r)
      $('copyPlan').disabled=!W.canReturn(r)
      $('handoff').textContent=s.kind==='flat'?'翻折含接触面方向，请用复核记录。':
        s.rib||s.extras!=='none'?'模拟增件无法完整回传，请用复核记录。':
        r.selected.status==='ready'?'在工作台重新打开，复核保守占位。':'满足净距、弯曲和线长后可导出。'
      result=r
      $('output').hidden=false;$('save').disabled=false
      $('formError').hidden=true;$('error').hidden=true
    }catch(e) {
      $('formError').hidden=false;$('error').hidden=false
      $('formError').textContent=$('error').textContent=e.message
    }
    baseline()
  }
  function drawer(open) {
    document.body.classList.toggle('adjusting',open)
    $('parameters').setAttribute('aria-expanded',String(open))
    document.querySelector('main').inert=open
    document.querySelector('header').inert=open
    if(open)$('closePanel').focus()
    else if(innerWidth<=1020)$('parameters').focus()
  }
  function save(){
    if(!result)return
    const scene=W.record(S,result.spec,policy())
    download(scene,'镜头走线_'+result.spec.kind+'_'+result.selected.id+'.json')
  }
  function download(scene,name){
    const link=document.createElement('a')
    const tmp=URL.createObjectURL(new Blob([JSON.stringify(scene,null,2)],{type:'application/json'}))
    link.href=tmp;link.download=name
    document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(tmp),5000)
  }
  try {
    if(!S||!W)throw Error('试验数据或计算脚本缺失，请使用完整目录。')
    for(const [key,[a,b]] of Object.entries(W.limits)){
      const el=$(key);el.min=a;el.max=b;el.title=W.labels[key]+' · '+a+' 至 '+b+' mm'
    }
    $('meta').textContent='A / B 共壳　·　毫米　·　离线试验'
    $('parameters').onclick=()=>drawer(true)
    $('closePanel').onclick=()=>drawer(false)
    document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('adjusting'))drawer(false)})
    document.addEventListener('click',e=>{if(e.target===document.body&&document.body.classList.contains('adjusting'))drawer(false)})
    window.addEventListener('resize',()=>{if(innerWidth>1020&&document.body.classList.contains('adjusting'))drawer(false)})
    for(const b of document.querySelectorAll('[data-preset]'))b.onclick=()=>preset(presets[b.dataset.preset])
    $('params').oninput=e=>{
      const t=e.target
      if(['shortfall','drift','oversize'].includes(t.id))extremes=null
      if(t.id==='kind')$('radius').value=t.value==='flat'?2:5
      for(const k of ['diameter','radius','thickness','offset','guideX','oversize','drift']){
        if($(k).closest('[hidden]')&&!Number.isFinite($(k).valueAsNumber))$(k).value=W.defaults[k]
      }
      render()
    }
    $('params').onsubmit=e=>e.preventDefault()
    $('reset').onclick=()=>preset(presets.reverse)
    $('openRecord').onclick=()=>$('loadRecord').click()
    $('loadRecord').onchange=e=>{const file=e.target.files[0];e.target.value='';reopen(file)}
    $('pinRecord').onclick=()=>{if(result){reference={study:result,...policy()};feedback('');baseline()}}
    $('goBack').onclick=()=>{if(reference)returnTo(reference)}
    $('forget').onclick=()=>{reference=null;feedback('');baseline()}
    $('mark').src=globalThis.CableBrand
    $('save').onclick=save
    $('copyPlan').onclick=()=>{
      if(result&&W.canReturn(result)){
        const plan=W.layoutCopy(S,result.spec)
        download(plan,'走线排布_'+result.selected.id+'.json')
      }
    }
    evidence()
    fill(presets.reverse)
  }catch(e){
    $('meta').textContent='试验页未就绪'
    $('error').hidden=false;$('error').textContent=e.message
    $('save').disabled=true
  }
})()
