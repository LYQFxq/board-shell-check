/* Offline, millimetre-scale camera harness study. No DOM, file or network access. */
;(function (scope) {
  'use strict'
  const EPS = 1e-9, PI = Math.PI, H = PI / 2
  const defaults = {kind:'round', exit:'right', stock:30, reserve:6, radius:5, via:'auto', diameter:2,
    rib:0, thickness:0.3, extras:'none', guideX:90, offset:18, shortfall:0, oversize:0, drift:0}

  function segment(a,b) {
    return {type:'line', a,b, length:Math.hypot(b[0]-a[0], b[1]-a[1])}
  }

  function arc(c,r,angle,turn) {
    const at = t => [c[0]+r*Math.cos(t), c[1]+r*Math.sin(t)]
    return {type:'arc', a:at(angle), b:at(angle+turn), c,r,angle,turn,length:r*Math.abs(turn)}
  }

  // Replace each square corner with a tangent circular bend, retaining the endpoints.
  function guideRoute(knots,r) {
    const parts = []
    let from = knots[0]
    for (let i=1; i<knots.length-1; i++) {
      const a=knots[i-1], b=knots[i], c=knots[i+1]
      const u=b.map((v,k)=>Math.sign(v-a[k])), v=c.map((x,k)=>Math.sign(x-b[k]))
      const enter=b.map((x,k)=>x-r*u[k]), center=enter.map((x,k)=>x+r*v[k])
      const bend=arc(center,r,Math.atan2(-v[1],-v[0]),H*(u[0]*v[1]-u[1]*v[0]))
      parts.push(segment(from,enter),bend)
      from = bend.b
    }
    parts.push(segment(from,knots.at(-1)))
    return parts
  }

  function measure(id,parts,spec) {
    const length=parts.reduce((s,p)=>s+p.length,0)+2*spec.drift, required=length+spec.reserve
    const balance=spec.stock-spec.shortfall-required
    return {id,parts,length,required,balance,status:balance < -EPS ? 'short':'ready'}
  }

  function rejectedBend(id,maxRadius) {
    return {id,status:'bend',maxRadius,parts:[],length:null,required:null,balance:null}
  }

  // A width-8 ribbon turns about its width axis only. First a 180° return, then
  // two opposing quarter bends restore the original height and exit tangent.
  function ribbon(scene,spec,clip) {
    const [x0,,,x1]=scene.camera.box, [xc,,z]=clip
    if(spec.exit==='right')return measure('straight',[segment([x1,z],[xc,z])],spec)
    const r=spec.radius, l=x0-4, b=x1+3, top=z+2*r
    const maxRadius=(xc-b-1)/2
    if(r>maxRadius+EPS)return rejectedBend('fold',maxRadius)
    return {...measure('fold',[
      segment([x0,z],[l,z]),arc([l,z+r],r,-H,-PI),
      segment([l,top],[b,top]),arc([b,z+r],r,H,-H),
      arc([b+2*r,z+r],r,PI,H),segment([b+2*r,z],[xc,z])
    ],spec),maxRadius}
  }
  const clamp=(x,a,b)=>Math.max(a,Math.min(b,x))
  const outside=(x,a,b)=>Math.max(a-x,0,x-b)
  function point(p,t) {
    return p.type==='arc'
      ? [p.c[0]+p.r*Math.cos(p.angle+t*p.turn),p.c[1]+p.r*Math.sin(p.angle+t*p.turn)]
      : p.a.map((x,i)=>x+t*(p.b[i]-x))
  }

  // Exact external distance in the route plane. Between a rectangle's four support
  // lines the nearest feature is always a corner, a face or the interior. Include
  // transitions, normal projections and extrema. A line here is always axis-aligned.
  function nearest(p,lo,hi) {
    const marks=[0,1]
    if (p.type==='arc') {
      const angle=a=>{
        const sign=Math.sign(p.turn)
        let sweep=((a-p.angle)*sign%(2*PI)+2*PI)%(2*PI)
        if(sweep<=Math.abs(p.turn)+EPS)marks.push(Math.min(1,sweep/Math.abs(p.turn)))
      }
      for(let i=0;i<4;i++)angle(i*H)
      for(const x of [lo[0],hi[0]]) {
        for(const y of [lo[1],hi[1]])angle(Math.atan2(y-p.c[1],x-p.c[0]))
        const a=Math.acos(clamp((x-p.c[0])/p.r,-1,1))
        angle(a);angle(-a)
      }
      for(const y of [lo[1],hi[1]]) {
        const b=Math.asin(clamp((y-p.c[1])/p.r,-1,1))
        angle(b);angle(PI-b)
      }
    } else {
      for(let i=0;i<2;i++) {
        const d=p.b[i]-p.a[i]
        if(Math.abs(d)>EPS)for(const x of [lo[i],hi[i]])marks.push(clamp((x-p.a[i])/d,0,1))
      }
    }
    let distance=Infinity, at
    for(const t of marks) {
      const a=point(p,t)
      const d=Math.hypot(...a.map((x,i)=>outside(x,lo[i],hi[i])))
      if(d<distance){distance=d;at=a}
    }
    return {distance,at}
  }

  function obstacles(scene,spec) {
    const items=[...scene.fixed, {ref:'LENS',box:scene.camera.box}]
    if (spec.rib) {
      const [cx,cy]=scene.camera.uv
      items.push({ref:'LID-RIB',box:[cx-8,cy+16,0,cx+8,cy+20,spec.rib]})
    }
    // Additional underside parts are explicit design scenarios, never EDA readings.
    const [cx,cy]=scene.camera.uv
    for(const pcb of scene.fixed.filter(o=>o.ref==='PCB')) {
      const z=pcb.box[2]
      if(spec.extras==='staggered'&&pcb.board==='A')items.push(
        {ref:'A-UNDER',board:'A',box:[cx-19,cy+16,z-4,cx-12,cy+20,z]})
      if(spec.extras!=='none'&&pcb.board==='B')items.push(
        {ref:'B-UNDER',board:'B',box:[cx+12,cy-20,z-4,cx+19,cy-16,z]})
    }
    return items
  }

  // Both top bends and the crossbar share a single Y displacement. Use the
  // union over the full tolerance interval, not just two end positions. The
  // two variable-length vertical leads have nested ranges. All other leads
  // and the two outer bends remain fixed. Indexing follows guideRoute.
  function swept(p,i,spec,id) {
    if(!spec.drift || i<2 || i>6)return {p,dy:0}
    if(i!==2&&i!==6)return {p,dy:spec.drift}
    const end=i===2?'b':'a', q=p[end]
    const edge=[q[0],q[1]+(id==='upper'?1:-1)*spec.drift]
    return {p:{...p,[end]:edge},dy:0}
  }

  function distanceTo(item,p,spec,clip,drift) {
    const b=item.box, pointXY=item.disk && item.disk.slice(0,2)
    if(spec.kind==='flat') {
      // Extrude the capsule in XZ by +/-4 in Y. Cylinder boxes only overestimate.
      const q=nearest(p,[b[0],b[2]],[b[3],b[5]])
      const dy=Math.max(0,outside(clip[1],b[1],b[4])-4)
      const edge=q.distance-spec.thickness/2
      const gap=dy>0?Math.hypot(Math.max(0,edge),dy):edge
      return {gap,inside:dy===0 && q.distance<EPS, at:[q.at[0],clip[1],q.at[1]]}
    }
    const lo=pointXY||b.slice(0,2),hi=pointXY||b.slice(3,5)
    const q=nearest(p,[lo[0],lo[1]-drift],[hi[0],hi[1]+drift])
    const y=q.at[1]
    q.at[1]+=clamp(clamp(y,lo[1],hi[1])-y,-drift,drift)
    const xy=Math.max(q.distance-(item.disk ? item.disk[2]/2 : 0),0)
    const dz=outside(clip[2],b[2],b[5])
    const d=Math.hypot(xy,dz)
    return {gap:d-(spec.diameter+spec.oversize)/2,inside:d<EPS,at:[...q.at,clip[2]]}
  }

  function status(rule,margin=0) {
    if(rule.gap < -EPS)return 'interference'
    if(rule.margin < -EPS)return 'gap'
    return margin < -EPS ? 'short' : 'ready'
  }

  function inspect(route,items,scene,spec,clip) {
    if(!route.parts.length)return
    const checks=[]
    const sweep=route.parts.map((p,i)=>swept(p,i,spec,route.id))
    const add=(ref,board,req,d)=>checks.push({...d,ref,board,req,margin:d.gap-req})
    for(const item of items) {
      const req=Math.max(item.gap||0,scene.gap)
      let best=null
      sweep.forEach(({p,dy},i)=>{
        // Only the initial outward plug lead is joined to its host. Every later
        // primitive is checked against the camera just like the other obstacles.
        if(item.ref==='LENS' && i===0)return
        const d=distanceTo(item,p,spec,clip,dy)
        if(!best||d.gap<best.gap)best=d
      })
      if(best)add(item.ref,item.board||'',req,best)
    }
    // Include the mid point of the 180° return as well as quarter-arc endpoints.
    const flat=spec.kind==='flat', half=flat ? spec.thickness/2 : (spec.diameter+spec.oversize)/2
    const points=sweep.flatMap(({p,dy})=>[p.a,p.b,point(p,.5)].flatMap(([x,y])=>
      dy?[[x,y-dy],[x,y+dy]]:[[x,y]])).map(a=>flat?[a[0],clip[1],a[1]]:[...a,clip[2]])
    for (let i=0;i<6;i++) {
      const k=i%3,sgn=i<3?1:-1
      const gap=a=>sgn*(a[k]-scene.shell[i])-(flat && k===1?4:half)
      const at=points.reduce((a,b)=>gap(a)<gap(b)?a:b)
      add(['X-','Y-','BOTTOM','X+','Y+','LID'][i],'',scene.gap,{gap:gap(at),at})
    }
    checks.sort((a,b)=>a.margin-b.margin)
    route.worst=checks[0]
    route.conflicts=checks.filter(c=>c.margin < -EPS)
    route.boards=['A','B'].map(board=>{
      const worst=checks.find(k=>!k.board||k.board===board)
      return {board,worst,status:status(worst,route.balance)}
    })
    route.status=status(route.worst,route.balance)
  }
  const limits={stock:[1,500],reserve:[0,100],radius:[.5,15],diameter:[.4,4],
    rib:[0,6],thickness:[.1,1],guideX:[86,92],offset:[15,25],shortfall:[0,50],oversize:[0,1],drift:[0,2]}
  const choices={kind:['round','flat'],exit:['left','right'],via:['auto','lower','upper'],
    extras:['none','b','staggered']}
  const labels={stock:'原线有效长度',reserve:'安装预留',radius:'中心线弯曲半径',diameter:'圆线外径',
    rib:'底盖压筋高度',thickness:'排线厚度',guideX:'右导向 X',offset:'避让距离',
    shortfall:'有效线长负偏差量',oversize:'圆线外径正偏差量',drift:'导向避让距离的双向偏差量'}
  function validate(scene,s) {
    for(const k of Object.keys(s))if(!Object.hasOwn(defaults,k))throw Error('无法识别的输入参数')
    for(const [k,v] of Object.entries(choices))if(!v.includes(s[k]))throw Error('输入选项不在试验范围')
    for(const [k,[a,b]] of Object.entries(limits)) {
      if(!Number.isFinite(s[k])||s[k]<a||s[k]>b)
        throw Error(labels[k]+'应为 '+a+' 至 '+b+' 毫米')
    }
    if(s.shortfall>=s.stock)throw Error('有效线长扣除负偏差后应大于零')
    if(s.drift&&(s.exit!=='left'||s.kind!=='round'))throw Error('仅左出圆线可用导向位置偏差')
    if(s.kind==='flat'&&s.oversize)throw Error('排线请按最大厚度输入，不用圆线外径偏差')
    if(s.exit==='left' && s.radius<=(s.kind==='flat'?s.thickness:s.diameter+s.oversize)/2)
      throw Error('弯曲半径必须大于线厚或线径的一半')
    if(!scene||scene.schema!=='shell-wire-lab/v1'||scene.units!=='mm'||
      !Number.isFinite(scene.gap)||scene.gap<1||!Array.isArray(scene.fixed)||
      String(scene.shell)!=='18,18,0,102,82,32')throw Error('请重新生成本例两版共壳数据')
    const c=scene.camera
    if(!c||String(c.box)!=='38,37,0,82,63,7'||String(c.uv)!=='60,50'||c.face!=='bottom'||c.turn!==0)
      throw Error('镜头基准已变，当前夹点和出线口需重新定义')
    for(const board of ['A','B'])if(scene.fixed.filter(o=>o.board===board&&o.ref==='PCB').length!==1)
      throw Error('缺少两版 PCB 的独立复核数据')
    for(const o of scene.fixed) {
      if(!['','A','B'].includes(o.board)||!o.ref||!Array.isArray(o.box)||o.box.length!==6||
         !o.box.every(Number.isFinite)||o.box.slice(0,3).some((x,i)=>o.box[i+3]<=x)||
         !Number.isFinite(o.gap)||o.gap<0||
         (o.disk!=null&&(!Array.isArray(o.disk)||o.disk.length!==3||!o.disk.every(Number.isFinite)||o.disk[2]<=0)))
        throw Error('障碍几何数据缺失，请重新生成试验数据')
    }
  }

  function analyze(scene,options={}) {
    const spec = {...defaults,...options}
    validate(scene,spec)
    const [x0,y0,,x1,y1] = scene.camera.box, y = (y0+y1)/2
    const clip = [scene.shell[3]-6, y, 3.5]
    const end=clip.slice(0,2)
    const flat=spec.kind==='flat'
    const routes=[]
    if(flat)routes.push(ribbon(scene,spec,clip))
    else if (spec.exit==='right') {
      routes.push(measure('straight',[segment([x1,y],end)],spec))
    } else {
      for (const id of ['upper','lower']) {
        const d=y+(id==='upper'?1:-1)*spec.offset
        const knots=[[x0,y],[x0-9,y],[x0-9,d],[spec.guideX,d],[spec.guideX,y],end]
        const maxRadius=Math.min(9-1,(spec.offset-spec.drift)/2,(spec.guideX-x0+9)/2,end[0]-(spec.guideX)-1)
        routes.push(spec.radius>maxRadius+EPS ? rejectedBend(id,maxRadius)
          : {...measure(id,guideRoute(knots,spec.radius),spec),maxRadius})
      }
    }
    const items=obstacles(scene,spec)
    for (const r of routes)inspect(r,items,scene,spec,clip)
    if(spec.drift||spec.shortfall||spec.oversize) {
      const nominal=analyze(scene,{...spec,drift:0,shortfall:0,oversize:0})
      for(const r of routes) {
        const n=nominal.routes.find(q=>q.id===r.id)
        r.nominal={status:n.status,balance:n.balance,required:n.required,gap:n.worst?.gap??null}
      }
    }
    const auto=routes.reduce((a,b)=> (b.worst?.margin ?? -Infinity)>(a.worst?.margin ?? -Infinity)+EPS?b:a)
    const selected=routes.find(p=>p.id===spec.via)||auto
    const channel=Math.min(...scene.fixed.filter(o=>o.ref==='PCB').map(o=>o.box[2]))-scene.camera.box[5]
    const needed=spec.thickness+2*scene.gap
    const slot=flat&&spec.exit==='left'?{available:channel,needed,deficit:Math.max(0,needed-channel)}:null
    const available={A:[],B:[],common:[]}
    for (const r of routes) {
      if (r.status==='ready')available.common.push(r.id)
      for(const row of r.boards||[])if(row.status==='ready')available[row.board].push(r.id)
    }
    const split=available.common.length===0 && available.A.length>0 && available.B.length>0
    const minimum=clip[0]-(spec.exit==='left'?x0:x1)+spec.reserve
    return {spec,minimum,clip,selected,routes,slot,available,split,plane:flat?'xz':'xy',
      additions:items.slice(scene.fixed.length+1)}
  }
  function canReturn(r) {
    return r.spec.kind==='round' && !r.spec.rib && r.spec.extras==='none' && r.selected.status==='ready'
  }

  // Ignore only arithmetic noise at an exact grid line. The coordinates were
  // translated from shell space, so cancellation can leave a very small local
  // value with roundoff proportional to the original coordinate. This is not
  // a clearance tolerance and never applies to the route feasibility checks.
  function gridUnits(mm,scale,reference=0) {
    const value=mm*scale,nearest=Math.round(value)
    const noise=4*Number.EPSILON*scale*Math.max(1,Math.abs(mm),reference)
    return Math.abs(value-nearest)<=noise ? nearest : value
  }

  // Each quadrant is monotone in both axes, so the expanded endpoint bounds
  // cover every point of the swept tube. Round outwards to a micron.
  function layoutCopy(scene,options) {
    const result=analyze(scene,options)
    if(!canReturn(result))throw Error('该条件不能完整回传，不生成排布副本')
    const copy=structuredClone(scene.plan)
    if(!copy || JSON.stringify(copy.sources)!==JSON.stringify(scene.sources))
      throw Error('来源未匹配，不生成排布副本')
    copy.baseline={parts:structuredClone(copy.parts),placements:structuredClone(copy.placements)}
    const cam=copy.parts.parts.find(k=>k.id===scene.camera.part)
    const [u,v]=scene.camera.uv, h=result.clip[2], r=(result.spec.diameter+result.spec.oversize)/2
    const bound=Math.max(...scene.shell.map(Math.abs))
    const low=x=>Math.floor(gridUnits(x,1000,bound))/1000
    const high=x=>Math.ceil(gridUnits(x,1000,bound))/1000
    const boxes=[],trace=[]
    for(const [i,original] of result.selected.parts.entries()) {
      const {p,dy}=swept(original,i,result.spec,result.selected.id)
      const n=p.type==='arc'?8:1
      for(let j=0;j<n;j++) {
        const [x,y]=point(p,j/n),[s,t]=point(p,(j+1)/n)
        trace.push([...point(original,j/n),h])
        boxes.push([low(Math.min(x,s)-u-r),low(Math.min(y,t)-v-r-dy),low(h-r),
          high(Math.max(x,s)-u+r),high(Math.max(y,t)-v+r+dy),high(h+r)])
      }
    }
    const host=copy.placements.find(row=>row.id===scene.camera.id)
    if(!host||host.part!==cam.id||host.face!==scene.camera.face||host.turn!==scene.camera.turn||
        host.uv[0]!==u||host.uv[1]!==v)throw Error('安装片已移动，请重新生成走线数据')
    host.locked=true;host.rotate=false
    cam.service=boxes
    trace.push([...result.clip])
    cam.fixed_clip={face:host.face,turn:host.turn,xyz:[...result.clip],trace,
      local:[result.clip[0]-u,result.clip[1]-v,h-scene.shell[2]]}
    cam.source='走线试验 · 圆线保守包络。外径上偏差 '+result.spec.oversize+'，导向 ±'+
      result.spec.drift+'，线长下偏差量 '+result.spec.shortfall+' mm。未计接头和储线。含预留需 '+
      (Math.ceil(gridUnits(result.selected.required,100))/100).toFixed(2)+' mm。请与同次复核记录一并使用。'
    return copy
  }

  // Compare guide levels only. Preserve a manually chosen side and stock length.
  // Adjust the last guide towards the camera only as far as the last bend requires.
  function compare(scene,options={},step=1,{fixedX=false}={}) {
    if(![1,.1].includes(step))throw Error('比选步长只支持 1 或 0.1 毫米')
    const start=analyze(scene,options), s=start.spec
    const result={tested:0,feasible:0,shortest:null,balanced:null,rows:[]}
    if(s.kind!=='round'||s.exit!=='left')return result
    const guideX=fixedX?s.guideX:Math.max(86,Math.min(s.guideX,start.clip[0]-1-s.radius))
    for(let k=150;k<=250;k+=step*10) {
      const offset=k/10
      const {selected:p}=analyze(scene,{...s,offset,guideX})
      const margin=p.worst?.margin??null
      const row={offset,guideX,id:p.id,status:p.status,margin,balance:p.balance,required:p.required,
        score:margin===null?null:Math.min(margin,p.balance)}
      result.tested++
      result.rows.push(row)
      if(row.status!=='ready')continue
      result.feasible++
      if(!result.shortest||row.required<result.shortest.required-EPS)result.shortest=row
      if(!result.balanced||row.score>result.balanced.score+EPS)result.balanced=row
    }
    return result
  }
  const schema = 'board-shell-check/wiring-study-2'
  const clone = item=>JSON.parse(JSON.stringify(item))
  // Match the shape of the local data. Only allow insignificant floating-point
  // differences in regenerated results, never in source or obstacle geometry.
  function same(expected, candidate, numeric=false) {
    if(expected===candidate)return true
    if(numeric && Number.isFinite(expected) && Number.isFinite(candidate))
      return Math.abs(expected-candidate)<1e-9
    if(!expected||!candidate||typeof expected!=='object'||typeof candidate!=='object'||
       Array.isArray(expected)!==Array.isArray(candidate))return false
    const keys=Object.keys(expected)
    return keys.length===Object.keys(candidate).length &&
      keys.every(k=>Object.hasOwn(candidate,k)&&same(expected[k],candidate[k],numeric))
  }
  function record(scene,options,{fixedX=false}={}) {
    if(typeof fixedX!=='boolean')throw Error('请确认右导向是否锁定')
    const study=analyze(scene,options)
    return clone({schema,units:'mm',version:scene.version,sources:scene.sources,physicalTest:false,
      description:'换型静态复核。出线、背面增件、压筋及偏差为试验输入。图示标称中心线，判定覆盖所设极限。长度与净距最差位置可能不同。',
      scene,study,fixedX,comparison:compare(scene,study.spec,.1,{fixedX}),coarse:compare(scene,study.spec,1,{fixedX})})
  }
  // Saved input files are untrusted. Never use their scene, result text or
  // overlay coordinates for display. All geometry comes from this local build.
  function recheck(scene,doc){
    if(doc?.schema!==schema||doc.units!=='mm'||doc.physicalTest!==false||!doc.study?.spec)
      throw Error('请打开本页导出的走线复核记录 JSON。排布副本请在桌面版打开。')
    // Compatible bundled scenes differ only in this version field. Compare
    // against the local scene with its old label, then use current inputs.
    const compatible=scene.version==='0.9.3'&&['0.9.0','0.9.1','0.9.2'].includes(doc.version)
    const original=compatible?{...scene,version:doc.version}:scene
    if(doc.version!==original.version||!same(scene.sources,doc.sources)||!same(original,doc.scene))
      throw Error('记录版本、壳体或双板依据不同，未替换当前方案。请用生成该记录的试验页复核。')
    const spec=doc.study.spec
    if(!same({...defaults,...spec},spec))throw Error('记录缺少参数，请重新导出。')
    const verified=record(scene,spec,doc)
    if(!same({...verified,version:original.version,scene:original,
              study:doc.study,comparison:doc.comparison,coarse:doc.coarse},doc))
      throw Error('记录字段或导向设置有变化。请核对来源。')
    for(const k of ['study','comparison','coarse'])
      if(!same(verified[k],doc[k],true))throw Error('记录与现场复算不一致，当前方案未变。请核对原参数后重新导出。')
    return verified.study
  }
  const api = {analyze,compare,recheck,record,canReturn,layoutCopy,limits,labels, defaults:Object.freeze(defaults)}
  if (typeof module !== 'undefined') module.exports = api
  else scope.Wire = api
})(globalThis)
