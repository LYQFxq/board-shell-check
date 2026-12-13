// Offline CLI stubs. These checks never open EDA.
import assert from 'node:assert/strict';
import {test} from 'node:test';
import fs from 'node:fs/promises';

const AsyncFunction = Object.getPrototypeOf(async function(){}).constructor;
const script = async name => new AsyncFunction('eda', '__CLI__',
  await fs.readFile(new URL('../src/board_shell/js/' + name, import.meta.url), 'utf8'));
const read = await script('read_pcb.js');
const list = await script('list_pcbs.js');
const selected = {args:{pcb_id:'b'}};

function api() {
  return {
    dmt_Project: {waitForReady: async () => true, getCurrentProjectInfo: async () => ({uuid:'project-id'})},
    dmt_Pcb: {getAllPcbsInfo: async () => [{uuid:'b', title:'Board'}]},
    dmt_EditorControl: {openDocument: async () => 'tab', waitForDocumentReady: async () => true},
    pcb_PrimitivePad: {getAll: async () => []},
    pcb_PrimitiveComponent: {getAll: async () => []},
    pcb_PrimitiveFill: {getAll: async () => []},
    pcb_PrimitivePolyline: {getAll: async () => [{
      getState_PrimitiveId: () => 'edge',
      getState_Polygon: () => ({getSource: () => [0,0,'L',10,0,10,10,0,10,0,0]}),
    }]},
    pcb_Primitive: {findPrimitives: async () => ({items:[{type:'Polyline',primitiveId:'edge'}],hasMore:false})},
  };
}

test('ambiguous PCB ids are rejected before opening any document', async () => {
  const eda = api();
  eda.dmt_Pcb.getAllPcbsInfo = async () => [{uuid:'b',title:'one'}, {uuid:'b',title:'two'}];
  eda.dmt_EditorControl.openDocument = async () => assert.fail('ambiguous document opened');
  await assert.rejects(list(eda), /重复|唯一/);
  await assert.rejects(read(eda, selected), /重复|唯一/);
});

test('opaque cutout enumeration cannot be treated as no cutouts', async () => {
  for (const bad of [null, undefined, {items:[]}]) {
    const eda = api();
    eda.pcb_PrimitiveFill.getAll = async () => bad;
    await assert.rejects(read(eda, selected), /挖槽|FILL/);
  }
});

test('project library cache must verify the binding of every component', async () => {
  const eda = api();
  let requests = 0;
  const part = (id, libraryUuid) => ({
    getState_PrimitiveId: () => id, getState_Designator: () => id,
    getState_Footprint: () => ({uuid:'fp',libraryUuid}), getAllPins: async () => [],
    getState_X: () => 0, getState_Y: () => 0, getState_Rotation: () => 0, getState_Layer: () => 1,
  });
  const local = part('C1', 'project-id');
  eda.pcb_PrimitiveComponent.getAll = async () => [local, part('C2', 'different-library')];
  eda.sys_FileManager = {getDocumentFootprintSources: async () => []};
  eda.lib_LibrariesList = {getProjectLibraryUuid: async () => 'project'};
  eda.lib_Footprint = {getDocumentSource: async () => {
    requests++;
    return '{"type":"DOCHEAD"}||{"docType":"FOOTPRINT","uuid":"fp"}|';
  }};
  await assert.rejects(read(eda, selected), /当前工程库/);
  assert.equal(requests, 1);
  eda.pcb_PrimitiveComponent.getAll = async () => [local, part('C2', 'project')];
  const result = await read(eda, selected);
  assert.equal(result.component_count, 2);
  assert.equal(requests, 2);
});

test('missing board-outline ids cannot compare equal as two undefined values', async () => {
  const eda = api();
  eda.pcb_Primitive.findPrimitives = async () => ({items:[{type:'Polyline'}],hasMore:false});
  const poly = (await eda.pcb_PrimitivePolyline.getAll())[0];
  poly.getState_PrimitiveId = () => undefined;
  eda.pcb_PrimitivePolyline.getAll = async () => [poly];
  await assert.rejects(read(eda, selected), /板框/);
});
