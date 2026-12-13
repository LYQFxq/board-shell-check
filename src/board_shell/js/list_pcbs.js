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
return {pcbs};
