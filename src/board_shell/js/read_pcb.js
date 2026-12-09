const selected = __CLI__.args?.pcb_id;
if (typeof selected !== 'string' || !selected) throw new Error('必须明确选择 PCB。');
const pause = ms => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('board-shell-wait-' + Math.random(), ms, resolve));
const deadline = Date.now() + 15000;
let infos;
let lastError = '';
do {
    try {
        await eda.dmt_Project.waitForReady(undefined, 1000);
        const current = await eda.dmt_Project.getCurrentProjectInfo();
        if (current) infos = await eda.dmt_Pcb.getAllPcbsInfo();
        if (infos && (Array.isArray(infos) ? infos.length : Object.keys(infos).length)) break;
    } catch (error) { lastError = error?.message || String(error); }
    await pause(250);
} while (Date.now() < deadline);
if (!infos || !(Array.isArray(infos) ? infos.length : Object.keys(infos).length)) {
    throw new Error('工程树在 15 秒内未就绪，请确认完整工程可在 EDA 中打开并保存后重试。' + lastError);
}
const entries = Array.isArray(infos) ? infos : Object.values(infos || {});
const pcbs = entries.map(p => ({id: p.uuid || p.pcbUuid || p.id, name: p.title || p.name || p.uuid || p.id}));
if (!pcbs.some(p => p.id === selected)) throw new Error('所选 PCB 已不存在，请重新读取 PCB 列表。');
const tab = await eda.dmt_EditorControl.openDocument(selected);
let docReady = false;
const docDeadline = Date.now() + 15000;
while (tab && Date.now() < docDeadline) {
    if (await eda.dmt_EditorControl.waitForDocumentReady(tab, 1000)) { docReady = true; break; }
    await pause(250);
}
if (!tab || !docReady) {
    throw new Error('所选 PCB 无法打开。请确认关联 pcb 文件完整，并在 EDA 中保存后重试。');
}
const pads = await eda.pcb_PrimitivePad.getAll();
const components = await eda.pcb_PrimitiveComponent.getAll();
// MULTI-layer standalone FILL denotes a cutout, not copper artwork. It cannot
// be silently omitted while claiming that the board's 2D geometry is covered.
const cutouts = await eda.pcb_PrimitiveFill.getAll(12);
if (cutouts && cutouts.length) {
    throw new Error('PCB 含 MULTI 层 FILL 挖槽/切口。本版不支持该孔型；请使用独立圆形 NPTH 安装孔，或另存不含挖槽的受支持校核工程。');
}
const holes = [];
for (const pad of pads) {
    const hole = pad.getState_Hole();
    if (!hole || pad.getState_Metallization()) continue;
    if (hole[0] !== 'ROUND' || !Number.isFinite(hole[1]) || hole[1] <= 0) {
        throw new Error('所选 PCB 含非金属化槽孔或不支持的孔型。请使用圆形非金属化安装孔，或拆分支持的测试 PCB。');
    }
    if (Math.abs(pad.getState_HoleOffsetX() || 0) > 1e-8 || Math.abs(pad.getState_HoleOffsetY() || 0) > 1e-8) {
        throw new Error('安装孔存在相对焊盘的偏心，本版未支持。请将圆孔中心与焊盘中心重合后重试。');
    }
    holes.push({id: pad.getState_PrimitiveId(), name: pad.getState_PadNumber(),
        x: pad.getState_X() * 0.0254, y: pad.getState_Y() * 0.0254, diameter: hole[1] * 0.0254});
}
const polylines = await eda.pcb_PrimitivePolyline.getAll(undefined, 11);
// Enumerate the complete board-outline layer, not just polylines. Otherwise an
// additional Arc / Line / Region could silently be omitted from the check.
const boardItems = [];
let cursor;
const seenCursors = new Set();
do {
    const page = await eda.pcb_Primitive.findPrimitives({layers: [11], limit: 1000, cursor});
    if (!page || !Array.isArray(page.items)) throw new Error('无法完整读取板框层，请使用适配的 CLI 版本。');
    boardItems.push(...page.items);
    if (boardItems.length > 20000) throw new Error('板框层图元过多，请将需校核板框整理为单一闭合直线多段线。');
    if (page.hasMore && !page.nextCursor) throw new Error('板框层分页不完整，请更新适配器后重试。');
    cursor = page.nextCursor;
    if (cursor && seenCursors.has(cursor)) throw new Error('板框层分页游标重复，无法保证读取完整。');
    if (cursor) seenCursors.add(cursor);
} while (cursor);
if (boardItems.length !== 1 || boardItems[0].type !== 'Polyline' ||
    !polylines || polylines.length !== 1 ||
    boardItems[0].primitiveId !== polylines[0].getState_PrimitiveId()) {
    throw new Error('本版仅支持板框层中的单一闭合直线多段线。请移除额外圆弧、线段、区域或文字板框图元；不要仅保留部分外形。');
}
const outlines = (polylines || []).map(p => p.getState_Polygon().getSource());
return {pcb_id: selected, pcbs, holes, outline_sources: outlines, component_count: (components || []).length};
