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
