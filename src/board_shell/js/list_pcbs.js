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
    throw new Error('工程树在 15 秒内未就绪。请确认 .eprj3 与关联 PCB 文件完整，在 EDA 中打开并保存后重试。' + lastError);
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
return {pcbs};
