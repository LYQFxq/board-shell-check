// Sample-generation tool only. The read-only desktop app does not call this.
const options = __CLI__.args || {};
const pcbId = options.pcb_id;
const holeName = options.hole_name;
const dx = options.dx_mm;
if (typeof pcbId !== 'string' || typeof holeName !== 'string' || !Number.isFinite(dx)) {
    throw new Error('样件修改参数无效。');
}
const pause = ms => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('board-shell-demo-' + Math.random(), ms, resolve));
let pcbs = [];
const deadline = Date.now() + 15000;
do {
    await eda.dmt_Project.waitForReady(undefined, 1000);
    if (await eda.dmt_Project.getCurrentProjectInfo()) pcbs = await eda.dmt_Pcb.getAllPcbsInfo();
    if (pcbs.some(p => p.uuid === pcbId)) break;
    await pause(250);
} while (Date.now() < deadline);
if (!pcbs.some(p => p.uuid === pcbId)) throw new Error('副本 PCB 未就绪或不存在，未修改任何孔。');
const tab = await eda.dmt_EditorControl.openDocument(pcbId);
let ready = false;
const docDeadline = Date.now() + 15000;
while (tab && Date.now() < docDeadline) {
    if (await eda.dmt_EditorControl.waitForDocumentReady(tab, 1000)) { ready = true; break; }
    await pause(250);
}
if (!ready) throw new Error('副本 PCB 文档未就绪，未修改任何孔。');
const matches = (await eda.pcb_PrimitivePad.getAll()).filter(p => p.getState_PadNumber() === holeName);
if (matches.length !== 1) throw new Error('目标孔名称不是唯一的独立焊盘，未修改任何孔。');
const pad = matches[0];
const hole = pad.getState_Hole();
if (!hole || hole[0] !== 'ROUND' || pad.getState_Metallization() ||
    Math.abs(pad.getState_HoleOffsetX() || 0) > 1e-8 || Math.abs(pad.getState_HoleOffsetY() || 0) > 1e-8) {
    throw new Error('目标孔不是受支持的无偏心圆形 NPTH，未修改。');
}
const beforeX = pad.getState_X() * 0.0254;
const beforeY = pad.getState_Y() * 0.0254;
if (Math.abs(beforeX - options.expected_x_mm) > 0.00001 || Math.abs(beforeY - options.expected_y_mm) > 0.00001) {
    throw new Error('修改前孔位与刚读取的副本不一致，已停止修改；请重新运行。');
}
const moved = await eda.pcb_PrimitivePad.modify(pad.getState_PrimitiveId(), {x: pad.getState_X() + dx / 0.0254});
if (!moved || !(await eda.pcb_Document.save())) throw new Error('副本孔位移动或保存失败。');
const readback = await eda.pcb_PrimitivePad.get(pad.getState_PrimitiveId());
if (!readback) throw new Error('副本保存后无法回读目标孔。');
return {saved: true, hole_name: holeName, pcb_id: pcbId,
    before_x_mm: beforeX, before_y_mm: beforeY,
    after_x_mm: readback.getState_X() * 0.0254, after_y_mm: readback.getState_Y() * 0.0254};
