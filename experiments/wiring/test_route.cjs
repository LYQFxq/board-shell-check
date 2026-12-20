const test = require('node:test')
const assert = require('node:assert/strict')
require('./scene.js')
const wire = require('./route.js')
const base = globalThis.CableScene
const run = (overrides={}, room=base) => wire.analyze(room, overrides)
const close = (v,target,eps=1e-7) => assert.ok(Math.abs(v-target)<=eps, v+' != '+target)

test('right exit to fixed clip needs 14 mm plus 6 mm allowance',()=>{
  const r = run({exit:'right'})
  close(r.selected.length,14)
  close(r.selected.required,20)
  close(r.selected.balance,10)
  assert.equal(r.selected.status,'ready')
  assert.deepEqual(r.clip,[96,50,3.5])
  assert.equal(run({exit:'right',stock:19.99}).selected.status,'short')
  assert.equal(run({exit:'right',stock:20}).selected.status,'ready')
})

test('same mounting geometry with a left exit cannot use the original 30 mm harness',()=>{
  const r=run({exit:'left'})
  assert.equal(r.routes.length,2)
  for (const path of r.routes) {
    // Straight runs total 72. Four 90° arcs at R5 add 31.41592654 mm.
    close(path.length,103.4159265359)
    close(path.required,109.4159265359)
    close(path.balance,-79.4159265359)
    assert.equal(path.status,'short')
    assert.deepEqual(path.parts[0].a,[38,50])
    assert.deepEqual(path.parts.at(-1).b,[96,50])
    assert.equal(path.parts.filter(it=>it.type==='arc').length,4)
  }
  assert.equal(run({exit:'left',stock:110}).selected.status,'ready')
})
test('hold a full 1 mm of straight cable at each terminal before a bend',()=>{
  const r=run({exit:'left',radius:5.01,stock:150})
  assert.equal(r.selected.status,'bend')
  assert.equal(r.selected.length,null)
  assert.equal(r.selected.maxRadius,5)
  assert.equal(r.selected.parts.length,0)
  assert.equal(run({exit:'left',radius:5,stock:120}).selected.status,'ready')
  assert.equal(run({exit:'right',radius:10}).selected.status,'ready')
})
test('a closed bottom rib can foul a long harness, auto uses the other channel',()=>{
  const q={exit:'left',stock:110,rib:3}
  const r=run(q)
  const top=r.routes.find(p=>p.id==='upper')
  assert.equal(top.status,'interference')
  assert.equal(top.worst.ref,'LID-RIB')
  close(top.worst.gap,-.5)
  assert.deepEqual(top.boards.map(b=>[b.board,b.status]),[['A','interference'],['B','interference']])
  assert.equal(r.selected.id,'lower')
  assert.equal(r.selected.status,'ready')
  close(r.selected.worst.gap,2.5)
  assert.equal(run({...q,via:'upper'}).selected.status,'interference')
  assert.equal(run({...q,via:'upper',rib:1.51}).selected.status,'gap')
  assert.equal(run({...q,via:'upper',rib:1.50}).selected.status,'ready')
})
test('flat 8 mm ribbon folds in XZ and reports both faces even if length suffices',()=>{
  const spec={kind:'flat',exit:'left',stock:110,radius:2,thickness:.3}
  const r=run(spec)
  assert.equal(r.plane,'xz')
  assert.equal(r.routes.length,1)
  const a=r.selected
  assert.equal(a.id,'fold')
  // 62 straight, one 180 and two 90 degree arcs, R2.
  close(a.length,74.56637061436)
  assert.equal(a.status,'gap')
  assert.ok(a.balance>0)
  assert.deepEqual(a.conflicts.map(k=>k.ref).sort(),['LENS','PCB','PCB'])
  a.conflicts.forEach(k=>close(k.gap,.35))
  close(r.slot.available,1)
  close(r.slot.needed,2.3)
  close(r.slot.deficit,1.3)
  assert.equal(run({...spec,exit:'right'}).selected.status,'ready')
  assert.equal(run({...spec,radius:2.5}).selected.status,'interference')
  assert.equal(run({...spec,radius:5.01}).selected.status,'bend')
})
test('individually feasible board revisions may have no common route',()=>{
  const opts={exit:'left',stock:110,extras:'staggered'}
  const r=run(opts)
  assert.deepEqual(r.available,{A:['lower'],B:['upper'],common:[]})
  assert.equal(r.split,true)
  assert.equal(r.routes[0].worst.ref,'A-UNDER')
  assert.equal(r.routes[1].worst.ref,'B-UNDER')
  assert.ok(r.routes.every(t=>t.status==='interference'))
  assert.equal(run({...opts,extras:'b',via:'lower'}).selected.status,'interference')
  assert.equal(run({...opts,extras:'b',via:'auto'}).selected.id,'upper')
  assert.equal(run({...opts,extras:'b',rib:3}).split,false)
})
test('moving the cable guide rescues a common route without changing the housing',()=>{
  const q={exit:'left',stock:120,extras:'staggered',offset:22}
  const before=run({...q,offset:21.9})
  assert.equal(before.split,true)
  const r=run(q)
  assert.deepEqual(r.available.common,['upper','lower'])
  // At the underside corner the two legs of the triangle are 2 and 0.5 mm.
  close(r.selected.worst.gap,1.06155281280883)
  close(r.selected.required,117.4159265359)
  close(r.minimum,64)
  const x=run({exit:'left',stock:120,radius:6,guideX:89})
  assert.equal(x.selected.status,'ready')
  assert.equal(x.selected.maxRadius,6)
  assert.equal(run({...q,offset:23}).selected.status,'ready')
})
test('guide comparison reports a short route and a balanced route without changing the stock',()=>{
  const opts={exit:'left',stock:120,extras:'staggered',radius:5}
  const s=wire.compare(base,opts)
  assert.equal(s.feasible,2)
  assert.equal(s.shortest.offset,22)
  assert.equal(s.balanced.offset,23)
  assert.equal(s.balanced.guideX,90)
  close(s.balanced.balance,.584073464102)
  assert.equal(wire.compare(base,{...opts,stock:30}).feasible,0)
  assert.equal(wire.compare(base,{...opts,stock:30}).balanced,null)
  assert.equal(wire.compare(base,{...opts,radius:6}).balanced.guideX,89)
  assert.equal(wire.compare(base,{...opts,kind:'flat'}).tested,0)
})
test('missing evidence, stale geometry and empty or invalid field values cannot be shown as ready',()=>{
  for(const opts of [{stock:NaN},{stock:''},{reserve:-1},{extra:1},{rib:Infinity},{radius:0},{diameter:0},
      {exit:'left',radius:1,diameter:2},{exit:'left',kind:'flat',radius:.5,thickness:1},{guideX:83},{exit:'rear'},{via:'straight'}]) {
    assert.throws(()=>run(opts),/输入|毫米|设定|半径/)
  }
  const s=structuredClone(base)
  s.fixed=s.fixed.filter(o=>o.board!=='A')
  assert.throws(()=>run({},s),/两版/)
  const bad=structuredClone(base);bad.camera.box[3]=84
  assert.throws(()=>run({},bad),/镜头/)
  const corrupt=structuredClone(base);corrupt.fixed[2].box[2]=NaN
  assert.throws(()=>run({},corrupt),/几何/)
})
test('machine-readable copy links to the source layout, preserves the baseline and never drops unmodelled fixtures',()=>{
  const state={exit:'left',stock:110}
  const before=JSON.stringify(base)
  const plan=wire.layoutCopy(base,state)
  assert.equal(plan.schema,'board-shell/plan-1')
  assert.deepEqual(plan.sources,base.sources)
  const cam=p=>p.parts.parts.find(k=>k.id==='CAM44')
  assert.equal(cam(plan.baseline).service.length,0)
  const {trace,...datum}=cam(plan).fixed_clip
  assert.deepEqual(datum,{face:'bottom',turn:0,xyz:[96,50,3.5],local:[36,0,3.5]})
  assert.equal(trace.length,38)
  assert.deepEqual(trace[0],[38,50,3.5])
  assert.deepEqual(trace.at(-1),datum.xyz)
  const driftPlan=wire.layoutCopy(base,{...state,stock:125,offset:23.3,drift:.3})
  const nominal=cam(driftPlan).fixed_clip.trace
  close(Math.max(...nominal.map(x=>Math.abs(x[1]-50))),23.3)
  assert.equal(wire.layoutCopy(base,{}).parts.parts.find(p=>p.id==='CAM44').fixed_clip.trace.length,2)
  const shifted=structuredClone(base)
  shifted.plan.placements.find(r=>r.id==='LENS').uv[0]++
  assert.throws(()=>wire.layoutCopy(shifted,state),/安装片/)
  const boxes=cam(plan).service
  assert.ok(boxes.length>5&&boxes.length<=80)
  assert.deepEqual(boxes[0],[-27,-1,2.5,-21,1,4.5])
  assert.equal(JSON.stringify(base),before)
  for(const patch of [{stock:30},{rib:3},{extras:'b'},{kind:'flat',exit:'right'}])
    assert.throws(()=>wire.layoutCopy(base,{...state,...patch}),/副本/)
})

const worst={exit:'left',stock:120,extras:'staggered',offset:23,shortfall:1,oversize:.2,drift:.3}
test('same stock, both boards and same side must survive diameter, guide and length extremes',()=>{
  const a=run(worst)
  assert.equal(a.selected.nominal.status,'ready')
  assert.equal(a.selected.status,'short')
  close(a.selected.balance,119-(119.4159265359+.6))
  close(a.selected.worst.gap,Math.hypot(2.7,.5)-1.1)
  const b=run({...worst,offset:22})
  assert.equal(b.selected.status,'gap')
  close(b.selected.worst.gap,Math.hypot(1.7,.5)-1.1)
  const c=run({...worst,offset:22.4})
  assert.equal(c.available.common.length,2)
  close(c.selected.balance,.1840734641)
  close(c.selected.worst.margin,Math.hypot(2.1,.5)-2.1)
  assert.equal(wire.compare(base,worst).feasible,0)
  const fine=wire.compare(base,worst,.1)
  assert.equal(fine.tested,101)
  assert.equal(fine.feasible,1)
  close(fine.balanced.offset,22.4)
  assert.equal(wire.compare(base,{...worst,via:'lower'},.1).balanced.id,'lower')
  assert.equal(wire.compare(base,{...worst,stock:125},.1).feasible>1,true)
  assert.throws(()=>wire.compare(base,worst,0),/步长/)
})
test('max OD, minimum remaining lead and the full guide interval are enforced',()=>{
  for (const invalid of [{shortfall:-1},{shortfall:30},{oversize:-.1},{drift:NaN},
    {drift:.1},{kind:'flat',oversize:.3},{exit:'left',radius:1.1,oversize:.2}])
    assert.throws(()=>run(invalid))
  assert.equal(run({stock:21,shortfall:1.01}).selected.status,'short')
  assert.equal(run({...worst,offset:15,radius:7.5,guideX:86}).selected.status,'bend')
  const x=wire.layoutCopy(base,{...worst,stock:125,extras:'none'})
  const boxes=x.parts.parts.find(k=>k.id==='CAM44').service
  close(Math.max(...boxes.flatMap(b=>[Math.abs(b[1]),Math.abs(b[4])])),24.4,.0011)
})
test('continuous swept gap matches dense oracle including the inside of a guide interval',()=>{
  const scene=structuredClone(base)
  scene.fixed.push({board:'A',ref:'custom',gap:1,box:[56,72.04,2,58,72.06,5]})
  const spec={...worst,extras:'none',offset:22.4,via:'upper',drift:1}
  const a=run(spec,scene).selected
  close(a.worst.gap,-1.1)
  assert.ok(a.worst.at[1]>=72.04-1e-8&&a.worst.at[1]<=72.06+1e-8)
  for (const offset of [17,20,22,23.3,24]) for(const via of ['lower','upper']){
    const opts={...worst,drift:.55,offset,via}
    const swept=run(opts).selected
    const dense=Array.from({length:51},(_,i)=>run({...opts,drift:0,offset:offset-.55+1.1*i/50}).selected)
    close(swept.balance,Math.min(...dense.map(q=>q.balance)))
    const target=Math.min(...dense.map(q=>q.worst.margin))
    assert.ok(swept.worst.margin<=target+1e-8)
    close(swept.worst.margin,target,.01101)
  }
})

test('reopen a record by recomputing its actual inputs, including a failed or flat routing',()=>{
  for(const spec of [worst,{...worst,stock:125,offset:23.3},{...worst,via:'lower',offset:22.4},
      {exit:'left',kind:'flat',radius:2,stock:110},{exit:'left',radius:9},{}]){
    const note=JSON.parse(JSON.stringify(wire.record(base,spec)))
    const reopened=wire.recheck(base,note)
    assert.deepEqual(reopened,JSON.parse(JSON.stringify(run(spec))))
    assert.equal(note.physicalTest,false)
    if(spec.stock===125)assert.equal(note.comparison.feasible,26)
    note.study.spec.stock=22
    assert.notEqual(reopened.spec.stock,22)
  }
})

for (const version of ['0.9.0','0.9.1','0.9.2']) test('recompute a '+version+' route from local geometry without trusting old outcomes or labels',()=>{
  const scene={...base,version}
  const older=wire.record(scene,worst,{fixedX:true})
  const source=JSON.stringify(older)
  assert.deepEqual(wire.recheck(base,older),JSON.parse(JSON.stringify(run(worst))))
  assert.equal(JSON.stringify(older),source)
  for(const change of [
    v=>{v.scene.version='0.8.1'}, v=>{v.version=v.scene.version='0.8.1'},
    v=>{v.sources={}},v=>{v.scene.shell[3]++}, v=>{v.description='已装配'},
    v=>{v.study.spec.stock=125}, v=>{v.comparison.feasible++},v=>{v.extra=true},
    v=>{delete v.fixedX},v=>{v.coarse.rows.pop()},v=>{v.physicalTest=true}
  ]){
    const copy=JSON.parse(source)
    change(copy)
    assert.throws(()=>wire.recheck(base,copy))
  }
})

test('never import a foreign, partial or edited conclusion as a verified result',()=>{
  const clean=wire.record(base,worst)
  for(const mutate of [
    v=>{v.physicalTest=true},v=>{v.version='older'},v=>{v.sources={}},
    v=>{v.scene.shell[3]++},v=>{v.scene.camera.uv[0]++},
    v=>{delete v.study.spec.drift},v=>{v.study.spec.drift=-.3},
    v=>{v.study.selected.status='ready'},v=>{v.comparison.feasible=101},
    v=>{v.coarse.rows[0].offset=45},v=>{v.study.spec.untracked=5},
    v=>{v.study.spec.stock=125},v=>{delete v.study.routes}
  ]){
    const bad=JSON.parse(JSON.stringify(clean)); mutate(bad)
    assert.throws(()=>wire.recheck(base,bad))
  }
  for(const v of [undefined,{},null,'record',[],clean.study])assert.throws(()=>wire.recheck(base,v))
  assert.equal(wire.recheck(base,clean).selected.status,'short')
})

test('a fixed guide X must not be shifted silently to make a larger bend fit',()=>{
  const spec={...worst,stock:130,radius:6,guideX:90}
  const locked=wire.compare(base,spec,.1,{fixedX:true})
  assert.equal(locked.feasible,0)
  assert.ok(locked.rows.every(k=>k.status==='bend'&&k.guideX===90))
  const movable=wire.compare(base,spec,.1,{fixedX:false})
  assert.ok(movable.feasible>0)
  assert.equal(movable.balanced.guideX,89)
  const doc=wire.record(base,spec,{fixedX:true})
  assert.equal(doc.comparison.feasible,0)
  assert.equal(wire.recheck(base,doc).selected.status,'bend')
})

test('an exact clearance at a millimetre grid edge survives upper and lower guide export',()=>{
  // The latch starts at Y=75.6, the swept outside edge at 74.6. The required gap is 1.0 mm.
  for (const via of ['upper','lower']) for(let i=224;i<=235;i++){
    const spec={exit:'left',stock:125,diameter:2,oversize:.2,shortfall:1,drift:.3,offset:i/10,via}
    const cam=wire.layoutCopy(base,spec).parts.parts.find(p=>p.id==='CAM44')
    const span=cam.service[18], outward=via==='upper'?span[4]:-span[1]
    assert.equal(outward,(i+14)/10,via+' at '+i/10)
    if(i===232)close(75.6-(50+outward),1,1e-12)
  }
})

test('genuine sub-micron excess still expands swept-box limits outwards',()=>{
  for (const via of ['upper','lower']){
    const spec={exit:'left',stock:125,diameter:2,oversize:.2,drift:.3,offset:23.2000002,via}
    const span=wire.layoutCopy(base,spec).parts.parts.find(p=>p.id==='CAM44').service[18]
    assert.equal(via==='upper'?span[4]:-span[1],24.601)
  }
})

test('required wire length rounds up to a hundredth only for real excess',()=>{
  for(const [reserve,expected] of [[6.1,'20.10'],[6.1000002,'20.11'],[6.0999998,'20.10']]){
    const cam=wire.layoutCopy(base,{exit:'right',reserve}).parts.parts.find(p=>p.id==='CAM44')
    assert.ok(cam.source.includes('含预留需 '+expected+' mm'),cam.source)
  }
})
