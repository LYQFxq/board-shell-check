// API-contract regression tests, run with `node --test tests/test_eda_adapter.mjs`.
// These stubs verify refusal/selection logic; they do not replace native EDA tests.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';

const script = await fs.readFile(new URL('../src/board_shell/js/read_pcb.js', import.meta.url), 'utf8');
const listScript = await fs.readFile(new URL('../src/board_shell/js/list_pcbs.js', import.meta.url), 'utf8');
const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
const execute = new AsyncFunction('eda', '__CLI__', script);
const list = new AsyncFunction('eda', listScript);

// Fast, deterministic simulated clocks. No real timeout or host calls.
function delayed(scriptBody) {
  let now = 0;
  const eda = api();
  const clock = {now: () => now};
  eda.sys_Timer.setTimeoutTimer = (_id, delay, fn) => {
    assert.ok(delay > 0 && delay <= 250);
    now += delay;
    if (now > 105000) throw new Error('unbounded poll');
    fn();
  };
  const operation = new AsyncFunction('eda', '__CLI__', 'Date', scriptBody);
  return {eda, clock, run: () => operation(eda,{args:{pcb_id:'board1'}},clock)};
}

test('both native paths tolerate an initially empty project tree that populates after 21 seconds', async () => {
  for (const body of [listScript,script]) {
    const {eda,clock,run} = delayed(body);
    eda.dmt_Pcb.getAllPcbsInfo = async () => clock.now() < 21000 ? [] : [{uuid:'board1'}];
    assert.equal((await run()).pcbs[0].id,'board1');
    assert.equal(clock.now(),21000);
  }
});

test('an explicit not-ready result cannot leak a previously published PCB list', async () => {
  for (const body of [listScript,script]) {
    const {eda,clock,run} = delayed(body);
    eda.dmt_Project.waitForReady = async () => clock.now() >= 2000;
    eda.dmt_Pcb.getAllPcbsInfo = async () => [{uuid:clock.now()<2000?'old-board':'board1'}];
    assert.equal((await run()).pcbs[0].id,'board1');
  }
});

test('a slow selected document waits independently without opening it twice', async () => {
  const {eda,clock,run} = delayed(script);
  let opened=0;
  eda.dmt_EditorControl.openDocument = async () => {opened++; return 'current';};
  eda.dmt_EditorControl.waitForDocumentReady = async id => id==='current' && clock.now()>=19000;
  assert.equal((await run()).pcb_id,'board1');
  assert.equal(opened,1);
  assert.equal(clock.now(),19000);
});

test('a missing project tree stops at the deadline without a document open', async () => {
  for (const body of [listScript,script]) {
    const {eda,clock,run} = delayed(body);
    eda.dmt_Project.getCurrentProjectInfo = async () => undefined;
    eda.dmt_EditorControl.openDocument = async () => assert.fail('cannot open a stale board');
    await assert.rejects(run(),/工程树.*45 秒/);
    assert.equal(clock.now(),45000);
  }
});

test('a never-ready document gives a bounded error without geometry reads', async () => {
  const {eda,clock,run} = delayed(script);
  eda.dmt_EditorControl.waitForDocumentReady = async () => false;
  eda.pcb_PrimitivePad.getAll = async () => assert.fail('cannot read an unready board');
  await assert.rejects(run(),/PCB.*25 秒/);
  assert.equal(clock.now(),25000);
});

test('readiness recovery still checks the selected board identity', async () => {
  const {eda,clock,run} = delayed(script);
  eda.dmt_Project.waitForReady = async () => clock.now()>=20500;
  eda.dmt_Pcb.getAllPcbsInfo = async () => [{uuid:'a-different-board'}];
  eda.dmt_EditorControl.openDocument = async () => assert.fail('cannot substitute the first board');
  await assert.rejects(run(),/已不存在/);
  assert.equal(clock.now(),20500);
});

function api() {
  const pad = {
    getState_Hole: () => ['ROUND', 125.9843], getState_Metallization: () => false,
    getState_HoleOffsetX: () => 0, getState_HoleOffsetY: () => 0,
    getState_PrimitiveId: () => 'pad1', getState_PadNumber: () => 'H1',
    getState_X: () => 100, getState_Y: () => 200,
  };
  const polyline = {
    getState_PrimitiveId: () => 'outline1',
    getState_Polygon: () => ({getSource: () => [0,0,'L',1000,0,1000,1000,0,1000,0,0]}),
  };
  return {
    sys_Timer: {setTimeoutTimer: (_id, _ms, fn) => fn()},
    dmt_Project: {waitForReady: async () => true, getCurrentProjectInfo: async () => ({uuid:'proj'})},
    dmt_Pcb: {getAllPcbsInfo: async () => [{uuid:'board1',name:'PCB1'}]},
    dmt_EditorControl: {openDocument: async () => 'tab1', waitForDocumentReady: async () => true},
    pcb_PrimitivePad: {getAll: async () => [pad]},
    pcb_PrimitiveComponent: {getAll: async () => []},
    pcb_PrimitiveFill: {getAll: async () => []},
    pcb_PrimitivePolyline: {getAll: async () => [polyline]},
    pcb_Primitive: {findPrimitives: async () => ({items:[{type:'Polyline',primitiveId:'outline1'}],hasMore:false})},
  };
}

test('returns explicitly selected PCB and millimetre standalone NPTH', async () => {
  const result = await execute(api(), {args:{pcb_id:'board1'}});
  assert.equal(result.pcb_id, 'board1');
  assert.equal(result.holes[0].x, 2.54);
  assert.equal(result.component_count, 0);
});

test('rejects a selected PCB absent from current project', async () => {
  await assert.rejects(execute(api(), {args:{pcb_id:'wrong-board'}}), /所选 PCB 已不存在/);
});

test('rejects extra Arc on board-outline layer rather than partial outline', async () => {
  const eda = api();
  eda.pcb_Primitive.findPrimitives = async () => ({items:[
    {type:'Polyline',primitiveId:'outline1'}, {type:'Arc',primitiveId:'extra-arc'}],hasMore:false});
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /额外圆弧/);
});

test('rejects standalone MULTI-layer FILL cutout', async () => {
  const eda = api(); eda.pcb_PrimitiveFill.getAll = async () => [{}];
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /挖槽/);
});

test('rejects slot NPTH rather than reducing it to a round centre', async () => {
  const eda = api(); const pads = await eda.pcb_PrimitivePad.getAll();
  pads[0].getState_Hole = () => ['SLOT', 100, 200];
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /槽孔/);
});

test('rejects incomplete or repeated board-outline pagination', async () => {
  const eda = api();
  eda.pcb_Primitive.findPrimitives = async () => ({items:[],hasMore:true});
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /分页不完整/);
  eda.pcb_Primitive.findPrimitives = async () => ({items:[],hasMore:true,nextCursor:'repeat'});
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /游标重复/);
});

test('waits through initially absent project info before listing PCB', async () => {
  const eda = api(); let count = 0;
  eda.dmt_Project.getCurrentProjectInfo = async () => ++count < 3 ? undefined : {uuid:'proj'};
  const result = await list(eda);
  assert.equal(count, 3);
  assert.deepEqual(result.pcbs, [{id:'board1',name:'PCB1'}]);
});

function componentApi() {
  const eda = api();
  const localPads = [
    {type:'PAD',id:'pth1',value:{centerX:100,centerY:0,padAngle:0,plated:true,hole:{holeType:'ROUND',width:100,height:100},padOffsetX:0,padOffsetY:0}},
    {type:'PAD',id:'smd1',value:{centerX:-100,centerY:0,padAngle:0,plated:true,hole:null,padOffsetX:0,padOffsetY:0}},
    {type:'FILL',id:'locator',value:{layerId:12,fillStyle:'SOLID',width:0,path:[['CIRCLE',0,200,50]]}},
  ];
  const pins = localPads.filter(p => p.type === 'PAD').map((record, i) => ({
    getState_PrimitiveId: () => 'comp1' + record.id,
    getState_ParentComponentPrimitiveId: () => 'comp1',
    getState_PadNumber: () => String(i + 1),
    getState_X: () => 1000,
    getState_Y: () => i === 0 ? 2100 : 1900,
    getState_Hole: () => i === 0 ? ['ROUND',100] : null,
    getState_Metallization: () => true,
    getState_HoleOffsetX: () => 0, getState_HoleOffsetY: () => 0,
    getState_Rotation: () => 90,
    getState_Net: () => i === 0 ? 'VCC' : 'GND',
  }));
  const component = {
    getState_PrimitiveId: () => 'comp1', getState_Designator: () => 'J1',
    getState_Footprint: () => ({uuid:'footprint1',name:'original-local-test'}),
    getState_Layer: () => 1, getState_X: () => 1000, getState_Y: () => 2000,
    getState_Rotation: () => 90, getAllPins: async () => pins,
  };
  eda.pcb_PrimitiveComponent.getAll = async () => [component];
  eda.sys_FileManager = {getDocumentFootprintSources: async () => [{footprintUuid:'footprint1',documentSource:
    [{type:'DOCHEAD',value:{docType:'FOOTPRINT',uuid:'footprint1'}}, ...localPads].map(record =>
      JSON.stringify({type:record.type,id:record.id}) + '||' + JSON.stringify(record.value) + '|').join('\n')}]};
  return {eda, localPads, pins, component};
}

test('reads PTH and footprint FILL circles with provenance, board transform, nets and explicit defaults', async () => {
  const {eda} = componentApi();
  const result = await execute(eda, {args:{pcb_id:'board1'}});
  assert.equal(result.holes.length, 3);
  const pth = result.holes.find(p => p.id === 'fp-pad:comp1:pth1');
  assert.equal(pth.origin, 'footprint');
  assert.equal(pth.metallized, true);
  assert.equal(pth.component_ref, 'J1');
  assert.equal(pth.net, 'VCC');
  assert.ok(Math.abs(pth.x - 25.4) < 1e-8);
  assert.ok(Math.abs(pth.y - 53.34) < 1e-8);
  const fill = result.holes.find(p => p.id === 'fp-fill:comp1:locator:0');
  assert.equal(fill.metallized, false);
  assert.ok(Math.abs(fill.x - 20.32) < 1e-8);
  assert.ok(Math.abs(fill.y - 50.8) < 1e-8);
  assert.ok(Math.abs(fill.diameter - 2.54) < 1e-8);
  assert.deepEqual(result.default_selected_hole_ids, ['pad1']);
  assert.equal(result.components[0].pins.length, 2);
  assert.equal(result.components[0].pins[1].diameter, null);
  assert.equal(result.coverage.status, 'complete');
  assert.equal(result.coverage.pad_without_hole_count, 1);
});

test('rejects missing local footprint and does not silently consult a remote library', async () => {
  const {eda} = componentApi();
  eda.sys_FileManager.getDocumentFootprintSources = async () => [];
  eda.lib_Footprint = {getGeometry: () => {throw new Error('must not fetch a remote footprint');}};
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /缺少.*封装源码|缺少.*工程库源码/);
});

test('rejects incomplete component Pad enumeration', async () => {
  const {eda, component, pins} = componentApi();
  component.getAllPins = async () => pins.slice(0, 1);
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /Pad 枚举数/);
});

test('rejects mismatched global pin coordinate, diameter or parent', async () => {
  for (const change of [
    pin => {pin.getState_X = () => 1001;},
    pin => {pin.getState_Hole = () => ['ROUND',120];},
    pin => {pin.getState_ParentComponentPrimitiveId = () => 'wrong-parent';},
  ]) {
    const {eda,pins} = componentApi(); change(pins[0]);
    await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /不一致|归属/);
  }
});

test('rejects missing hole dimensions or contradictory source/API offset', async () => {
  for (const change of [
    record => {delete record.value.hole.width;},
    record => {record.value.padOffsetX = 1;},
  ]) {
    const {eda,localPads} = componentApi(); change(localPads[0]);
    await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /缺失|偏移/);
  }
});

test('rejects noncircular footprint cutout instead of silently dropping it', async () => {
  const {eda,localPads} = componentApi();
  localPads[2].value.path = [[0,0,'L',100,0,100,20,0,20,0,0]];
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /非圆形封装挖槽/);
});

test('rejects unverified bottom-side mirror and duplicate footprint sources', async () => {
  const {eda,component} = componentApi(); component.getState_Layer = () => 2;
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /底面/);
  component.getState_Layer = () => 1;
  const old = eda.sys_FileManager.getDocumentFootprintSources;
  eda.sys_FileManager.getDocumentFootprintSources = async () => [...await old(), ...await old()];
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /UUID 缺失或重复/);
});

test('standalone PTH is a candidate but never a default installation selection', async () => {
  const eda = api(); const [pad] = await eda.pcb_PrimitivePad.getAll();
  pad.getState_Metallization = () => true;
  const result = await execute(eda, {args:{pcb_id:'board1'}});
  assert.equal(result.holes.length, 1);
  assert.equal(result.holes[0].metallized, true);
  assert.deepEqual(result.default_selected_hole_ids, []);
});

test('keeps real eccentric circular drilling and applies pad then component rotation', async () => {
  const {eda,localPads,pins} = componentApi();
  localPads[0].value.padOffsetX = 10;
  localPads[0].value.padAngle = 90;
  pins[0].getState_HoleOffsetX = () => 10;
  pins[0].getState_Rotation = () => 180;
  const result = await execute(eda, {args:{pcb_id:'board1'}});
  const hole = result.holes.find(item => item.id === 'fp-pad:comp1:pth1');
  assert.ok(Math.abs(hole.x - 990 * .0254) < 1e-9);
  assert.ok(Math.abs(hole.y - 2100 * .0254) < 1e-9);
  assert.equal(hole.pad_center_x, 25.4);
  assert.deepEqual(hole.hole_offset_local_mm, [.254, 0]);
  assert.equal(hole.hole_offset_rotation_deg, 180);
});

test('preserves the real small negative source offset instead of rounding it to zero', async () => {
  const {eda,localPads,pins} = componentApi();
  localPads[0].value.padOffsetX = -.01;
  pins[0].getState_HoleOffsetX = () => -.01;
  const result = await execute(eda, {args:{pcb_id:'board1'}});
  const hole = result.holes.find(item => item.id === 'fp-pad:comp1:pth1');
  assert.ok(Math.abs(hole.y - hole.pad_center_y + .000254) < 1e-9);
  assert.equal(hole.hole_offset_local_mm[0], -.000254);
});

test('standalone eccentric hole uses the actual Pad rotation', async () => {
  const eda = api(); const [pad] = await eda.pcb_PrimitivePad.getAll();
  pad.getState_HoleOffsetX = () => 10;
  pad.getState_Rotation = () => 90;
  const result = await execute(eda, {args:{pcb_id:'board1'}});
  assert.ok(Math.abs(result.holes[0].x - 2.54) < 1e-9);
  assert.ok(Math.abs(result.holes[0].y - 210 * .0254) < 1e-9);
});

test('global Pad.getAll component wrappers are deduplicated by true per-component IDs without parent getter', async () => {
  const {eda,pins} = componentApi();
  const originals = await eda.pcb_PrimitivePad.getAll();
  const wrappers = pins.map(pin => {const result = {...pin}; delete result.getState_ParentComponentPrimitiveId; return result;});
  eda.pcb_PrimitivePad.getAll = async () => [...originals,...wrappers];
  const result = await execute(eda, {args:{pcb_id:'board1'}});
  assert.equal(result.holes.length, 3);
  assert.equal(result.coverage.standalone_pad_count, 1);
  assert.equal(result.coverage.component_pad_count, 2);
  assert.deepEqual(result.default_selected_hole_ids, ['pad1']);
});

test('small offset sign contradiction is not masked by positional rounding tolerance', async () => {
  const {eda,localPads,pins} = componentApi();
  localPads[0].value.padOffsetX = -.01;
  pins[0].getState_HoleOffsetX = () => .01;
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /孔偏移/);
});

test('reads embedded current-project footprint by public local source API when package helper is empty', async () => {
  const {eda,component} = componentApi();
  const [source] = await eda.sys_FileManager.getDocumentFootprintSources();
  eda.sys_FileManager.getDocumentFootprintSources = async () => [];
  component.getState_Footprint = () => ({uuid:'footprint1',libraryUuid:'current-local-project',name:'original'});
  eda.lib_LibrariesList = {getProjectLibraryUuid: async () => 'current-local-project'};
  eda.dmt_Project.getCurrentProjectInfo = async () => ({uuid:'current-local-project'});
  let count = 0;
  eda.lib_Footprint = {getDocumentSource: async (uuid,libraryUuid) => {
    assert.equal(uuid,'footprint1'); assert.equal(libraryUuid,'current-local-project'); count++;
    return source.documentSource;
  }};
  const result = await execute(eda, {args:{pcb_id:'board1'}});
  assert.equal(count,1);
  assert.equal(result.holes.length,3);
  assert.equal(result.footprint_sources[0].source_method,'current-project-library-source-api');
  component.getState_Footprint = () => ({uuid:'footprint1',libraryUuid:'some-remote-library'});
  await assert.rejects(execute(eda, {args:{pcb_id:'board1'}}), /绑定不是当前工程库/);
  assert.equal(count,1);
});

test('API coordinate quantization cannot reverse a smaller genuine hole offset', async () => {
  const {eda,localPads,pins} = componentApi();
  localPads[0].value.padOffsetX = -.01;
  pins[0].getState_HoleOffsetX = () => -.01;
  pins[0].getState_Y = () => 2100.05;
  const result = await execute(eda, {args:{pcb_id:'board1'}});
  const hole = result.holes.find(item => item.id === 'fp-pad:comp1:pth1');
  assert.ok(hole.y < hole.pad_center_y);
  assert.ok(Math.abs(hole.y - hole.pad_center_y + .000254) < 1e-9);
});

test('project alias maps only to verified current project identity and source DOCHEAD UUID', async () => {
  const {eda,component} = componentApi();
  const [source] = await eda.sys_FileManager.getDocumentFootprintSources();
  eda.sys_FileManager.getDocumentFootprintSources = async () => [];
  component.getState_Footprint = () => ({uuid:'footprint1',libraryUuid:'actual-local-project'});
  eda.lib_LibrariesList = {getProjectLibraryUuid: async () => 'project'};
  eda.dmt_Project.getCurrentProjectInfo = async () => ({uuid:'actual-local-project'});
  eda.lib_Footprint = {getDocumentSource: async (uuid,libraryUuid) => {
    assert.equal(libraryUuid,'actual-local-project');
    return source.documentSource;
  }};
  assert.equal((await execute(eda,{args:{pcb_id:'board1'}})).holes.length,3);
  eda.lib_Footprint.getDocumentSource = async () => source.documentSource.replaceAll('footprint1','other-footprint');
  await assert.rejects(execute(eda,{args:{pcb_id:'board1'}}), /DOCHEAD/);
});

test('native flat SOLID MULTI circle uses 2r drill diameter, not display stroke width', async () => {
  const {eda,localPads} = componentApi();
  localPads[2].value.width = .2;
  localPads[2].value.path = ['CIRCLE',-161.415,-78.74,21.654];
  const result = await execute(eda,{args:{pcb_id:'board1'}});
  const fill = result.holes.find(hole => hole.source_kind === 'fill');
  assert.ok(Math.abs(fill.diameter - 1.1000232) < 1e-9);
  assert.equal(fill.source_line_width_mm, .00508);
  assert.notEqual(fill.diameter, (2*21.654+.2)*.0254);
});

test('accepts the single Region used by the CLI for a circle only with matching Polyline source', async () => {
  const eda = api();
  const primitive = {type:'Region', layerId:11, primitiveId:'outline1'};
  eda.pcb_Primitive.findPrimitives = async () => ({items:[primitive],hasMore:false});
  const run = () => execute(eda,{args:{pcb_id:'board1'}});
  await assert.rejects(run(), /单一|一个/);
  const [shape] = await eda.pcb_PrimitivePolyline.getAll();
  shape.getState_Polygon = () => ({getSource:() => ['CIRCLE', 500, 400, 1000]});
  eda.pcb_PrimitivePolyline.getAll = async () => [shape];
  assert.deepEqual((await run()).outline_sources, [['CIRCLE',500,400,1000]]);
  primitive.primitiveId = 'second';
  await assert.rejects(run(), /单一|一个/);
});
