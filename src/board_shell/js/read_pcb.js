const selected = __CLI__.args?.pcb_id;
if (typeof selected !== 'string' || !selected) throw new Error('必须明确选择 PCB。');
const pause = ms => new Promise(resolve => eda.sys_Timer.setTimeoutTimer('board-shell-wait-' + Math.random(), ms, resolve));
// A project can open before its PCB tree is populated. A false readiness
// signal must not authorize an earlier project's list. Keep a fixed upper
// bound even if the system clock jumps backwards.
const deadline = Date.now() + 45000;
let infos;
let lastError = '';
for (let probe = 0; probe < 180; ++probe) {
    const remaining = deadline - Date.now();
    if (remaining <= 0) break;
    try {
        const ready = await eda.dmt_Project.waitForReady(undefined, Math.min(1000, remaining));
        const current = ready !== false && await eda.dmt_Project.getCurrentProjectInfo();
        if (current) infos = await eda.dmt_Pcb.getAllPcbsInfo();
        if (infos && (Array.isArray(infos) ? infos.length : Object.keys(infos).length)) break;
    } catch (error) { lastError = error?.message || String(error); }
    const delay = Math.min(250, deadline - Date.now());
    if (delay > 0) await pause(delay);
}
if (!infos || !(Array.isArray(infos) ? infos.length : Object.keys(infos).length)) {
    throw new Error('工程树在 45 秒内未就绪。请确认 .eprj3 和关联 PCB 文件完整，等待 EDA 完成打开与保存后重试。' + lastError);
}
const entries = Array.isArray(infos) ? infos : Object.values(infos || {});
const pcbs = entries.map(p => {
    const id = p?.uuid || p?.pcbUuid || p?.id;
    return {id, name: p?.title || p?.name || id};
});
if (!pcbs.length || pcbs.some(p => typeof p.id !== 'string' || !p.id.trim()) ||
    new Set(pcbs.map(p => p.id)).size !== pcbs.length) {
    throw new Error('EDA 返回的 PCB 编号缺失或重复，不能唯一确认目标。请修复工程并重新读取列表。');
}
if (!pcbs.some(p => p.id === selected)) throw new Error('所选 PCB 已不存在，请重新读取 PCB 列表。');
const tab = await eda.dmt_EditorControl.openDocument(selected);
if (!tab) throw new Error('所选 PCB 无法打开，请确认关联 pcb 文件完整并重新保存。');
let docReady = false;
const docDeadline = Date.now() + 25000;
for (let probe = 0; probe < 100; ++probe) {
    const remaining = docDeadline - Date.now();
    if (remaining <= 0) break;
    if (await eda.dmt_EditorControl.waitForDocumentReady(tab, Math.min(1000, remaining))) {
        docReady = true;
        break;
    }
    const delay = Math.min(250, docDeadline - Date.now());
    if (delay > 0) await pause(delay);
}
if (!docReady) {
    throw new Error('所选 PCB 在 25 秒内未就绪。请确认关联 pcb 文件完整，并在 EDA 中保存后重试。');
}
const pads = await eda.pcb_PrimitivePad.getAll();
const components = await eda.pcb_PrimitiveComponent.getAll();
if (!Array.isArray(pads) || !Array.isArray(components)) throw new Error('无法完整枚举焊盘或器件，请更新原生读取适配器。');
if (components.length > 1000 || pads.length > 20000) throw new Error('PCB 超出本版器件或焊盘数量限制，请另存为需校核的小板工程。');
// A standalone FILL is still outside this adapter's supported primitive set.
// Footprint-local FILL is read below from the actual document's saved sources.
const cutouts = await eda.pcb_PrimitiveFill.getAll(12);
if (!Array.isArray(cutouts)) throw new Error('无法完整枚举独立 MULTI 层 FILL 挖槽，请更新读取适配器。');
if (cutouts.length) {
    throw new Error('PCB 含独立 MULTI 层 FILL 挖槽/切口。本轮仅支持 Pad 圆孔和封装源码内的整圆 FILL 定位孔；请使用支持的圆孔图元，不能忽略独立挖槽。');
}
const holes = [];
const componentRows = [];
let componentPadCount = 0;
let noHolePadCount = 0;
let fillCircleCount = 0;
let standalonePadCount = 0;
const candidateIds = new Set();
const finite = (value, label) => {
    if (typeof value !== 'number' || !Number.isFinite(value)) throw new Error(label + '缺失或不是有限数值，无法保证几何读取完整。');
    return value;
};
// Observed 4.1.126 editor Pad coordinates are quantized to 0.1 mil. Permit
// that read precision here; local hole-offset comparisons are much tighter.
const close = (a, b, label, tolerance = 0.11) => {
    if (Math.abs(a - b) > tolerance) throw new Error(label + '与本地封装源不一致；请在 EDA 中保存完整工程后重读，不能混用库版本。');
};
function sourceRecords(raw, label, expectedUuid) {
    if (typeof raw !== 'string' || !raw.trim() || raw.length > 8 * 1024 * 1024) throw new Error(label + '本地封装源码缺失或超过大小限制。');
    const records = [];
    const geometryIds = new Set();
    for (const line of raw.split(/\r?\n/)) {
        let text = line.trim();
        if (!text) continue;
        if (text.endsWith('|')) text = text.slice(0, -1);
        const split = text.indexOf('||');
        if (split < 0) throw new Error(label + '不是受支持的原生分段源码；缺少封装几何字段。');
        let head, value;
        try { head = JSON.parse(text.slice(0, split)); value = JSON.parse(text.slice(split + 2)); }
        catch (_) { throw new Error(label + '原生封装源码不能解码，请保存后重试。'); }
        if (!head || typeof head.type !== 'string' || !value || typeof value !== 'object') throw new Error(label + '源码记录结构不受支持。');
        if (head.type === 'PAD' || head.type === 'FILL') {
            if (typeof head.id !== 'string' || !head.id || geometryIds.has(head.id)) throw new Error(label + '封装几何 ID 缺失或重复，无法确认读取完整。');
            geometryIds.add(head.id);
        }
        records.push({type: head.type, id: head.id, value});
        if (records.length > 50000) throw new Error(label + '封装图元过多。');
    }
    const heads = records.filter(record => record.type === 'DOCHEAD');
    if (!heads.length || heads.some(head => head.value.docType !== 'FOOTPRINT' || head.value.uuid !== expectedUuid)) throw new Error(label + '本地源 DOCHEAD 类型/UUID 与绑定封装不一致，不能回退到远程库猜测孔径。');
    return records;
}
function addCandidate(candidate) {
    if (!candidate.id || candidateIds.has(candidate.id)) throw new Error('圆孔候选 ID 重复，无法可追溯地选择安装孔。');
    candidateIds.add(candidate.id);
    holes.push(candidate);
    if (holes.length > 20000) throw new Error('圆孔候选过多，请拆分需校核的小板工程。');
}
function readPad(pad, context) {
    const id = pad.getState_PrimitiveId();
    if (typeof id !== 'string' || !id) throw new Error('焊盘图元 ID 缺失。');
    const x = finite(pad.getState_X(), '焊盘 X');
    const y = finite(pad.getState_Y(), '焊盘 Y');
    const metallized = pad.getState_Metallization();
    if (typeof metallized !== 'boolean') throw new Error('焊盘金属化状态缺失，不能猜测 PTH/NPTH。');
    const hole = pad.getState_Hole();
    let diameter = null;
    let offsetX = 0, offsetY = 0;
    let drillPoint = [x, y];
    let offsetRotation = null;
    if (hole !== null && hole !== undefined) {
        if (!Array.isArray(hole) || typeof hole[0] !== 'string') throw new Error('焊盘孔型结构未知，请更新适配器。');
        const size = finite(hole[1], '焊盘孔径');
        if (size < 0) throw new Error('焊盘孔径不能为负数。');
        if (size > 0) {
            if (hole[0] !== 'ROUND') throw new Error('PCB 含槽孔或不支持的焊盘孔型；本轮只支持圆形 PTH/NPTH。');
            offsetX = finite(pad.getState_HoleOffsetX(), 'Pad ' + id + ' 孔偏移 X');
            offsetY = finite(pad.getState_HoleOffsetY(), 'Pad ' + id + ' 孔偏移 Y');
            if (context.drillPoint) {
                close(offsetX, context.expectedOffset[0], (context.ref || id) + ' 孔偏移 X', 1e-6);
                close(offsetY, context.expectedOffset[1], (context.ref || id) + ' 孔偏移 Y', 1e-6);
                if (offsetX !== 0 || offsetY !== 0) {
                    if (typeof pad.getState_Rotation !== 'function') throw new Error('偏心圆孔 ' + id + ' 缺少 API Pad 旋转角，不能校验实际孔心。');
                    const apiRotation = finite(pad.getState_Rotation(), 'Pad ' + id + ' 旋转角');
                    const angleDifference = ((apiRotation - context.offsetRotation) % 360 + 540) % 360 - 180;
                    if (Math.abs(angleDifference) > 1e-5) throw new Error('偏心圆孔 ' + id + ' 的 API Pad 旋转角与本地封装姿态不一致。');
                }
                offsetRotation = context.offsetRotation;
                // Keep one coordinate basis: API Pad centre plus the actual
                // transformed local offset. Do not combine a rounded API
                // centre with a different source-derived centre, which could
                // reverse a very small offset in the displayed deltas.
                const angle = offsetRotation * Math.PI / 180;
                drillPoint = [x + offsetX * Math.cos(angle) - offsetY * Math.sin(angle),
                    y + offsetX * Math.sin(angle) + offsetY * Math.cos(angle)];
                close(drillPoint[0], context.drillPoint[0], (context.ref || id) + ' 钻孔中心X');
                close(drillPoint[1], context.drillPoint[1], (context.ref || id) + ' 钻孔中心Y');
            } else if (offsetX !== 0 || offsetY !== 0) {
                if (typeof pad.getState_Rotation !== 'function') throw new Error('偏心圆孔 ' + id + ' 缺少 Pad 旋转角，不能把孔心当作焊盘中心。');
                offsetRotation = finite(pad.getState_Rotation(), 'Pad ' + id + ' 旋转角');
                const angle = offsetRotation * Math.PI / 180;
                drillPoint = [x + offsetX * Math.cos(angle) - offsetY * Math.sin(angle),
                    y + offsetX * Math.sin(angle) + offsetY * Math.cos(angle)];
            }
            diameter = size;
        }
    }
    const padNumber = String(pad.getState_PadNumber() ?? '');
    const net = typeof pad.getState_Net === 'function' ? (pad.getState_Net() || '') : '';
    const pin = {id, pad_number: padNumber, net: String(net), x: x * 0.0254, y: y * 0.0254,
        metallized, hole_type: diameter === null ? null : 'ROUND', diameter: diameter === null ? null : diameter * 0.0254,
        hole_center_x: diameter === null ? null : drillPoint[0] * 0.0254,
        hole_center_y: diameter === null ? null : drillPoint[1] * 0.0254};
    if (diameter === null) { noHolePadCount++; return {pin, x, y, diameter}; }
    addCandidate({id: context.id || id,
        name: context.origin === 'footprint' ? context.ref + '.' + (padNumber || context.localId) : (padNumber || id),
        x: pin.hole_center_x, y: pin.hole_center_y, diameter: pin.diameter, origin: context.origin, source_kind: 'pad',
        pad_center_x: pin.x, pad_center_y: pin.y,
        hole_offset_local_mm: [offsetX * 0.0254, offsetY * 0.0254], hole_offset_rotation_deg: offsetRotation,
        component_id: context.componentId || null, component_ref: context.ref || null, pad_number: padNumber,
        metallized, net: pin.net, footprint_id: context.footprintId || null, local_id: context.localId || id,
        source_method: context.origin === 'footprint' ? 'component-pins+local-footprint-source' : 'pcb_PrimitivePad.getAll'});
    return {pin, x, y, diameter};
}
const componentPins = new Map();
const componentPinIds = new Set();
for (const component of components) {
    const id = component.getState_PrimitiveId();
    const pins = typeof component.getAllPins === 'function' ? await component.getAllPins() :
        await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id);
    if (!Array.isArray(pins) || componentPins.has(id)) throw new Error('无法完整枚举器件 Pad，或器件 ID 重复。');
    componentPins.set(id, pins);
    for (const pin of pins) {
        const pinId = pin.getState_PrimitiveId();
        if (typeof pinId !== 'string' || !pinId || componentPinIds.has(pinId)) throw new Error('器件 Pad 真实图元 ID 缺失或重复。');
        componentPinIds.add(pinId);
    }
}
for (const pad of pads) {
    if (componentPinIds.has(pad.getState_PrimitiveId())) continue;
    const parent = typeof pad.getState_ParentComponentPrimitiveId === 'function' ? pad.getState_ParentComponentPrimitiveId() : null;
    if (parent) {
        throw new Error('焊盘器件归属与逐器件 Pad 真实 ID 枚举不一致，无法确认完整覆盖。');
    }
    readPad(pad, {origin: 'standalone'});
    standalonePadCount++;
}
let footprintSources = [];
if (components.length) {
    if (typeof eda.sys_FileManager?.getDocumentFootprintSources !== 'function') throw new Error('当前 CLI 缺少本地封装源码读取 API，不能保证封装内定位孔未被遗漏。');
    footprintSources = await eda.sys_FileManager.getDocumentFootprintSources();
    if (!Array.isArray(footprintSources)) throw new Error('未能获取本地文档封装源码，不能使用独立孔确认框替代读取。');
}
const sourceMap = new Map();
const sourceMethods = new Map();
for (const source of footprintSources) {
    if (!source || typeof source.footprintUuid !== 'string' || sourceMap.has(source.footprintUuid)) throw new Error('本地封装源码 UUID 缺失或重复。');
    sourceMap.set(source.footprintUuid, source.documentSource);
    sourceMethods.set(source.footprintUuid, 'current-document-package-efoo');
}
const usedSources = new Map();
let projectLibraryUuid;
let projectIdentity;
for (const component of components) {
    const id = component.getState_PrimitiveId();
    const ref = component.getState_Designator() || id;
    const footprint = component.getState_Footprint();
    if (!footprint || typeof footprint.uuid !== 'string') throw new Error('器件 ' + ref + ' 缺少本地封装绑定。');
    if (sourceMethods.get(footprint.uuid) === 'current-project-library-source-api' &&
        footprint.libraryUuid !== projectIdentity && footprint.libraryUuid !== 'project') {
        // The same footprint UUID does not prove that a later component is
        // bound to the same project library as the previously read component.
        throw new Error('器件 ' + ref + ' 的绑定不是当前工程库，不能复用首次读取的封装源。');
    }
    if (!sourceMap.has(footprint.uuid)) {
        // New native folder documents embed local library DOCHEAD sections in
        // SCH/PCB files. The package-export helper can return no separate .efoo
        // entries. Read the bound *current project* source through its public
        // source API, never a system/personal/remote library fallback.
        if (typeof eda.lib_LibrariesList?.getProjectLibraryUuid !== 'function' || typeof eda.lib_Footprint?.getDocumentSource !== 'function') throw new Error('器件 ' + ref + ' 缺少可用的当前工程库源码读取 API。');
        projectLibraryUuid ??= await eda.lib_LibrariesList.getProjectLibraryUuid();
        projectIdentity ??= (await eda.dmt_Project.getCurrentProjectInfo())?.uuid;
        if (typeof projectIdentity !== 'string' || !projectIdentity ||
            (projectLibraryUuid !== 'project' && projectLibraryUuid !== projectIdentity) ||
            (footprint.libraryUuid !== projectIdentity && footprint.libraryUuid !== 'project')) throw new Error('器件 ' + ref + ' 缺少当前文档本地封装源码，且绑定不是当前工程库；不能回退远程库猜测孔位。');
        // API alias 'project' and this session's actual current-project UUID
        // are equivalent only after both identities are explicitly verified.
        const localSource = await eda.lib_Footprint.getDocumentSource(footprint.uuid, projectIdentity);
        if (typeof localSource !== 'string' || !localSource.trim()) throw new Error('器件 ' + ref + ' 当前工程库中缺少封装源，请保存完整原生工程后重读。');
        sourceMap.set(footprint.uuid, localSource);
        sourceMethods.set(footprint.uuid, 'current-project-library-source-api');
    }
    const layer = component.getState_Layer();
    if (layer !== 1) throw new Error('器件 ' + ref + ' 位于底面或未知层；本轮尚未验证封装镜像变换，请使用顶面校核样件。');
    const cx = finite(component.getState_X(), ref + ' X');
    const cy = finite(component.getState_Y(), ref + ' Y');
    const rotation = finite(component.getState_Rotation(), ref + ' 旋转角');
    const rad = rotation * Math.PI / 180;
    const intoBoard = (x, y) => [cx + x * Math.cos(rad) - y * Math.sin(rad), cy + x * Math.sin(rad) + y * Math.cos(rad)];
    const raw = sourceMap.get(footprint.uuid);
    const records = sourceRecords(raw, '器件 ' + ref + '：', footprint.uuid);
    usedSources.set(footprint.uuid, raw);
    const sourcePads = records.filter(record => record.type === 'PAD');
    const pins = componentPins.get(id);
    if (!Array.isArray(pins) || pins.length !== sourcePads.length) throw new Error('器件 ' + ref + ' 的 Pad 枚举数与本地封装源码不一致，不能保证孔位完整。');
    const localPins = new Map();
    for (const pin of pins) {
        const parent = typeof pin.getState_ParentComponentPrimitiveId === 'function' ? pin.getState_ParentComponentPrimitiveId() : null;
        if (parent && parent !== id) throw new Error('器件 ' + ref + ' 的 Pad 归属无法核对。');
        const pinId = pin.getState_PrimitiveId();
        const sourcePad = sourcePads.find(record => pinId === record.id || pinId === id + record.id);
        if (!sourcePad || localPins.has(sourcePad.id)) throw new Error('器件 ' + ref + ' 的 Pad ID 不能映射到本地封装源码。');
        localPins.set(sourcePad.id, pin);
    }
    const pinRows = [];
    for (const record of sourcePads) {
        const body = record.value;
        const localX = finite(body.centerX, ref + ' 局部 Pad X');
        const localY = finite(body.centerY, ref + ' 局部 Pad Y');
        const expected = intoBoard(localX, localY);
        let offset = [0, 0];
        if (body.hole && body.hole.width > 0) offset = [finite(body.padOffsetX, ref + ' 局部孔偏移X'), finite(body.padOffsetY, ref + ' 局部孔偏移Y')];
        const padAngle = finite(body.padAngle, ref + ' 局部Pad旋转');
        const padRad = padAngle * Math.PI / 180;
        const expectedDrill = intoBoard(localX + offset[0] * Math.cos(padRad) - offset[1] * Math.sin(padRad),
            localY + offset[0] * Math.sin(padRad) + offset[1] * Math.cos(padRad));
        const extracted = readPad(localPins.get(record.id), {id: 'fp-pad:' + id + ':' + record.id,
            origin: 'footprint', componentId: id, ref, footprintId: footprint.uuid, localId: record.id,
            drillPoint: expectedDrill, expectedOffset: offset, offsetRotation: rotation + padAngle});
        close(extracted.x, expected[0], ref + ' Pad X'); close(extracted.y, expected[1], ref + ' Pad Y');
        if (typeof body.plated !== 'boolean' || (extracted.diameter !== null && body.plated !== extracted.pin.metallized)) throw new Error('器件 ' + ref + ' 的 PTH/NPTH 状态与封装源不一致。');
        if (body.hole === null) {
            if (extracted.diameter !== null) throw new Error('器件 ' + ref + ' 的 Pad 开孔状态与封装源不一致。');
        } else {
            const hole = body.hole;
            if (!hole || typeof hole !== 'object' || Array.isArray(hole)) throw new Error('器件 ' + ref + ' 的本地封装缺少可读孔径字段。');
            const width = finite(hole.width, ref + ' 孔宽');
            const height = finite(hole.height, ref + ' 孔高');
            if (width === 0 && height === 0) {
                if (extracted.diameter !== null) throw new Error('器件 ' + ref + ' 无孔 Pad 被 API 读为开孔。');
            } else {
                if (hole.holeType !== 'ROUND' || width <= 0 || height <= 0) throw new Error('器件 ' + ref + ' 含槽孔或不支持孔型；不能缩减成圆孔。');
                close(width, height, ref + ' 圆孔宽高');
                if (extracted.diameter === null) throw new Error('器件 ' + ref + ' 的本地圆孔未被 Pad API 读出。');
                close(width, extracted.diameter, ref + ' 圆孔直径');
            }
        }
        // Optional rear-side preflight. Keep the ordinary project report byte compatible.
        // Unknown rotations and off-centre holes use an outer bound about the actual drill.
        if (__CLI__.args?.rear_envelopes && extracted.diameter !== null && body.plated &&
            Array.isArray(body.specialPad) && !body.specialPad.length) {
            const copper = body.defaultPad;
            const a = copper?.width / 2, b = copper?.height / 2;
            if (['RECT', 'ELLIPSE', 'OVAL', 'OBLONG'].includes(copper?.padType) &&
                Number.isFinite(a) && Number.isFinite(b) && a > 0 && b > 0) {
                const hx = a * 0.0254, hy = b * 0.0254;
                const drift = Math.hypot(...offset) * 0.0254;
                const drill = extracted.pin.diameter / 2;
                const angle = rotation + padAngle;
                if (copper.padType === 'RECT' && drift === 0 && angle % 90 === 0 &&
                    Math.min(hx, hy) >= drill) {
                    extracted.pin.rear_bound = angle % 180 === 0 ? [0, hx, hy] : [0, hy, hx];
                } else {
                    const radius = copper.padType === 'ELLIPSE' ? Math.max(hx,hy) : Math.hypot(hx,hy);
                    extracted.pin.rear_bound = [Math.max(radius + drift,drill), 0, 0];
                }
            }
        }
        pinRows.push({...extracted.pin, local_id: record.id});
        componentPadCount++;
    }
    for (const record of records.filter(record => record.type === 'FILL' && record.value.layerId === 12)) {
        const body = record.value;
        const strokeWidth = finite(body.width, ref + ' MULTI层FILL描线宽');
        if (body.fillStyle !== 'SOLID' || strokeWidth < 0 || !Array.isArray(body.path) || !body.path.length) throw new Error('器件 ' + ref + ' 的 MULTI 层挖槽参数不支持；仅支持 SOLID 整圆定位孔。');
        const paths = body.path[0] === 'CIRCLE' ? [body.path] : body.path;
        paths.forEach((path, index) => {
            if (!Array.isArray(path) || path.length !== 4 || path[0] !== 'CIRCLE') throw new Error('器件 ' + ref + ' 含非圆形封装挖槽/定位孔；本轮不支持，不能静默漏检。');
            const localX = finite(path[1], ref + ' 定位孔X');
            const localY = finite(path[2], ref + ' 定位孔Y');
            const radius = finite(path[3], ref + ' 定位孔半径');
            if (radius <= 0) throw new Error('器件 ' + ref + ' 定位孔半径无效。');
            const point = intoBoard(localX, localY);
            addCandidate({id: 'fp-fill:' + id + ':' + record.id + ':' + index,
                name: ref + '.孔' + record.id + (paths.length > 1 ? '-' + (index + 1) : ''),
                x: point[0] * 0.0254, y: point[1] * 0.0254, diameter: radius * 2 * 0.0254,
                origin: 'footprint', source_kind: 'fill', component_id: id, component_ref: ref,
                pad_number: '', metallized: false, net: '', footprint_id: footprint.uuid, local_id: record.id,
                source_method: 'current-document-footprint-source', subpath_index: index,
                source_line_width_mm: strokeWidth * 0.0254,
                diameter_rule: 'MULTI SOLID Slot Region circle: 2 * path radius; drawing stroke is not added'});
            fillCircleCount++;
        });
    }
    componentRows.push({id, ref, x: cx * 0.0254, y: cy * 0.0254, rotation, layer,
        footprint_id: footprint.uuid, footprint_name: footprint.name || '', pins: pinRows,
        coverage: {status: 'complete', pad_count: sourcePads.length,
            fill_hole_count: holes.filter(hole => hole.component_id === id && hole.source_kind === 'fill').length}});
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
    if (boardItems.length > 20000) throw new Error('板框层图元过多，请将需校核板框整理为单一闭合多段线。');
    if (page.hasMore && !page.nextCursor) throw new Error('板框层分页不完整，请更新适配器后重试。');
    cursor = page.nextCursor;
    if (cursor && seenCursors.has(cursor)) throw new Error('板框层分页游标重复，无法保证读取完整。');
    if (cursor) seenCursors.add(cursor);
} while (cursor);
// The 4.1.126 CLI indexes a CIRCLE Polyline as a Region in findPrimitives.
// Never infer its outline from the region bounds or from another graphic.
const singleSource = Array.isArray(polylines) && polylines.length === 1
    ? polylines[0].getState_Polygon().getSource() : null;
const circleRegion = boardItems[0]?.type === 'Region' && boardItems[0]?.layerId === 11 &&
    Array.isArray(singleSource) && singleSource.length === 4 && singleSource[0] === 'CIRCLE';
if (boardItems.length !== 1 || (boardItems[0]?.type !== 'Polyline' && !circleRegion) ||
    typeof boardItems[0].primitiveId !== 'string' || !boardItems[0].primitiveId.trim() ||
    !Array.isArray(polylines) || polylines.length !== 1 ||
    boardItems[0].primitiveId !== polylines[0].getState_PrimitiveId()) {
    throw new Error('请在板框层保留一个闭合多段线图元（直线、圆弧或整圆）。请合并额外圆弧、线段，移除无关区域或文字，保留完整外形。');
}
const outlines = [singleSource];
return {pcb_id: selected, pcbs, holes, outline_sources: outlines, component_count: components.length,
    components: componentRows,
    default_selected_hole_ids: holes.filter(hole => hole.origin === 'standalone' && hole.source_kind === 'pad' && !hole.metallized).map(hole => hole.id),
    footprint_sources: [...usedSources].map(([footprint_id, document_source]) => ({footprint_id, document_source,
        source_method: sourceMethods.get(footprint_id)})),
    coverage: {status: 'complete', scope: 'all-round-pad-holes-and-local-footprint-circle-fills',
        component_total: components.length, component_scanned: componentRows.length,
        pcb_pad_api_count: pads.length, standalone_pad_count: standalonePadCount, component_pad_count: componentPadCount,
        pad_without_hole_count: noHolePadCount, footprint_circle_fill_count: fillCircleCount,
        round_hole_candidate_count: holes.length, footprint_source_count: usedSources.size,
        missing: [], exclusions: ['独立 MULTI 层 FILL、非圆孔、底面封装镜像不支持并明确拒绝。',
            '过孔(VIA)不作为安装孔候选；未执行电气连通校验。']}};
