"""Read a copied native .eprj3 through JLCEDA Pro's official CLI.

No EDA project mutation APIs are used. Only the session opened by this call is
closed. Source projects are never opened in EDA; their local snapshot is.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .core import ValidationError, _number, validate_outline
from .input_guard import ASSOCIATED_DIRS, check_destination, read_object


JS_DIR = Path(__file__).resolve().parent / "js"
_OWNER_RECOVERY_VERSION = "4.1.126.e878aa07"
COMPONENT_PAD_NOTICE = "已读取元件全部 Pad 与本地封装整圆定位孔。普通电子 PTH 仅列为候选；请选择需校核的安装对象，不将未选孔报告为通过。"


def _missing_wmic_bootstrap(error):
    """Only a structured stock-CLI bootstrap failure permits owner recovery."""
    detail = getattr(error, "_cli_error_detail", "")
    return (getattr(error, "_cli_error_code", None) == "SPAWN_OWNER_FAILED"
            and "Failed to spawn the server copy" in detail
            and re.search(r"\bspawn\s+[^\r\n]*WMIC\.exe\s+ENOENT\b", detail, re.I) is not None)


def _associated_files(project):
    source = Path(project).resolve()
    files = [source]
    # Local project libraries are part of the saved engineering input too.
    # Omitting these would lose component geometry and miss subsequent edits.
    pending = [source.parent / dirname for dirname in ASSOCIATED_DIRS]
    while pending:
        folder = pending.pop()
        if folder.is_symlink() or folder.is_junction():
            raise ValidationError("工程关联目录含符号链接或目录联接。请另存为普通独立文件夹工程后重试。")
        if not folder.is_dir():
            continue
        for file in folder.iterdir():
            if file.is_symlink() or file.is_junction():
                raise ValidationError("工程关联文件含符号链接或目录联接。请先另存为普通独立工程。")
            if file.is_dir():
                pending.append(file)
            elif file.is_file():
                files.append(file)
    for pattern in ("*.efoo", "*.efoo2", "*.esym", "*.esym2", "*.edev", "*.edev2", "*.edevice"):
        for file in source.parent.glob(pattern):
            if file.is_symlink() or file.is_junction():
                raise ValidationError("工程本地库文件含符号链接。请另存完整普通工程后重读。")
            if file.is_file():
                files.append(file)
    if len(files) > 2000 or sum(p.stat().st_size for p in files) > 128 * 1024 * 1024:
        raise ValidationError("工程超出本版 2000 文件或 128 MB 快照限制。请将需校核的 PCB 另存为独立工程。")
    return sorted(files, key=lambda f: f.relative_to(source.parent).as_posix())


def _file_hashes(project, *, aggregate=None):
    source = Path(project).resolve()
    records = {}
    for file in _associated_files(source):
        relative = file.relative_to(source.parent)
        data = file.read_bytes()
        records[relative.as_posix()] = hashlib.sha256(data).hexdigest()
        if aggregate is not None:
            _hash_member(aggregate, relative, data)
    return records


def _hash_member(digest, relative, data):
    digest.update(relative.as_posix().encode("utf-8"))
    digest.update(b"\0")
    digest.update(data)
    digest.update(b"\0")


def project_fingerprint(project):
    """Aggregate hash of the current project and known associated file bytes."""
    source = Path(project).resolve()
    digest = hashlib.sha256()
    for file in _associated_files(source):
        _hash_member(digest, file.relative_to(source.parent), file.read_bytes())
    return digest.hexdigest()


def project_matches_snapshot(project, pcb):
    """Whether the current source file set and bytes match the read snapshot."""
    expected = pcb.get("source_files") if isinstance(pcb, dict) else None
    if not isinstance(expected, dict) or not expected:
        return False
    try:
        aggregate = hashlib.sha256() if "source_sha256" in pcb else None
        actual = _file_hashes(project, aggregate=aggregate)
        return actual == expected and (aggregate is None or aggregate.hexdigest() == pcb["source_sha256"])
    except (OSError, ValidationError):
        return False


def _snapshot_project(project, run_dir):
    source = Path(project).resolve()
    if source.suffix.lower() != ".eprj3" or not source.is_file():
        raise ValidationError("请选择存在的嘉立创 EDA 专业版 .eprj3 工程文件，并保留同目录的 pcb 关联目录。")
    if Path(project).is_symlink():
        raise ValidationError("本版不读取符号链接工程。请先复制为普通独立工程目录。")
    if source.stat().st_size > 128 * 1024 * 1024:
        raise ValidationError("工程文件超出本版 128 MB 快照限制。请另存为独立工程。")
    raw = source.read_bytes()
    metadata = read_object(raw, ".eprj3 工程")
    if metadata.get("format") != "folder":
        raise ValidationError("本版只支持 .eprj3 文件夹工程。请在 EDA 专业版另存为文件夹格式，保留 pcb 等关联目录。")
    profile = metadata.get("profile")
    native_pcbs = profile.get("pcbs") if isinstance(profile, dict) else None
    if not isinstance(native_pcbs, dict) or not native_pcbs:
        raise ValidationError("工程内没有 PCB。请在 EDA 中创建并保存 PCB，或选择正确的工程文件。")
    def check_references(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in {"source", "path"} and isinstance(value, str) and value:
                    # File-folder projects must not reach outside their snapshot.
                    ref = value.replace("\\", "/")
                    if ":" in ref or ref.startswith("/") or ".." in ref.split("/"):
                        raise ValidationError("工程含指向外部目录的关联路径。本版请先在 EDA 另存为完整独立文件夹工程。")
                check_references(value)
        elif isinstance(obj, list):
            for value in obj:
                check_references(value)
    check_references(metadata)
    files = _associated_files(source)
    if not (source.parent / "pcb").is_dir() or not any((source.parent / "pcb").glob("*.epcb2")):
        raise ValidationError("缺少 pcb/*.epcb2 关联文件。请复制完整工程文件夹，不能只复制 .eprj3。")
    digest = hashlib.sha256()
    target_dir = run_dir / "project-copy"
    target_dir.mkdir()
    for file in files:
        relative = file.relative_to(source.parent)
        data = file.read_bytes()
        if file == source and data != raw:
            raise ValidationError("校验后工程描述文件已变化。请完成保存后再读取。")
        _hash_member(digest, relative, data)
        target = target_dir / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    snapshot = target_dir / source.name
    if _file_hashes(source) != _file_hashes(snapshot):
        raise ValidationError("复制快照期间原生工程发生了变化。请完成 EDA 保存后重新读取，保证本次校核对应同一版文件。")
    return snapshot, source.name, digest.hexdigest()


class _CLI:
    def __init__(self, executable, run_dir):
        self.exe = Path(executable)
        if not self.exe.is_file():
            raise ValidationError("找不到 EDA CLI 程序。请在设置中选择嘉立创 EDA 专业版 lceda-pro.exe。")
        self.run_dir = run_dir
        self.counter = 0
        self._owner_process = None

    def run(self, arguments, timeout=50, envelope=True):
        self.counter += 1
        stem = f"cli-{self.counter:02d}"
        stdout = self.run_dir / (stem + ".stdout.txt")
        stderr = self.run_dir / (stem + ".stderr.txt")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            with stdout.open("wb") as out, stderr.open("wb") as err:
                completed = subprocess.run([str(self.exe), *map(str, arguments)], cwd=self.run_dir,
                                           stdout=out, stderr=err, timeout=timeout,
                                           creationflags=creationflags, check=False)
        except subprocess.TimeoutExpired:
            raise ValidationError("EDA CLI 响应超时。请确认 EDA 已完成启动、工程可打开，然后重试。超时调用未强制终止用户会话。") from None
        except OSError as exc:
            raise ValidationError(f"无法启动 EDA CLI：{exc.strerror or type(exc).__name__}。请检查所选程序及本机运行权限。") from None
        output = stdout.read_text("utf-8-sig", errors="replace").strip()
        error = stderr.read_text("utf-8-sig", errors="replace").strip()
        if not envelope:
            if completed.returncode != 0:
                raise ValidationError("EDA CLI 无法运行。请确认选择的是支持 CLI 的专业版程序。")
            return output
        # The CLI prints a JSON envelope. A diagnostic banner, if any, may
        # precede it; never accept a partial JSON result or ok:false.
        message = None
        try:
            message = json.loads(output)
        except json.JSONDecodeError:
            for line in reversed(output.splitlines()):
                try:
                    candidate = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(candidate, dict) and "ok" in candidate:
                    message = candidate
                    break
        if not isinstance(message, dict):
            raise ValidationError("EDA CLI 未返回受支持的 JSON 结果。请使用专业版 4.1.126 或兼容的 4.1.x CLI，并查看本地诊断日志。")
        if completed.returncode != 0 or message.get("ok") is not True:
            detail = message.get("error", {})
            code = detail.get("code") if isinstance(detail, dict) and message.get("ok") is False else None
            if isinstance(detail, dict):
                detail = detail.get("message") or detail.get("code") or str(detail)
            detail = str(detail or error or "未提供错误原因")
            message_text=detail.casefold()
            if "render-process-gone: oom" in message_text or "out of memory" in message_text:
                detail="内存不足，EDA 渲染会话已中断。请先保存工作，待系统内存可用后再读取。本次未生成检查结论。"
            elif "invoke timed out" in message_text:
                detail="读取超时，未取得完整 PCB 信息。请确认系统资源充足，工程可正常打开并已保存，再重新读取。"
            # Keep exception concise; raw output remains inside local run_dir.
            failure = ValidationError("EDA CLI 读取失败：" + detail[:600])
            failure._cli_error_code = code
            failure._cli_error_detail = detail
            raise failure
        return message.get("value")

    def start_owner(self, expected_version, timeout=45):
        """Start the stock client's resident mode without changing its files.

        This installed-version fallback keeps the owner managed by EDA. We
        never stop it: it may serve other editor windows after this read.
        Popen duplicates redirected handles; closing our copies after launch
        leaves the child's D-directory log handles valid until it exits.
        """
        if expected_version != _OWNER_RECOVERY_VERSION:
            raise ValidationError("当前 EDA 版本未验证本地后台恢复方式，请先正常打开专业版客户端后重试。")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        try:
            with (self.run_dir / "owner.stdout.txt").open("wb") as out, (self.run_dir / "owner.stderr.txt").open("wb") as err:
                self._owner_process = subprocess.Popen([str(self.exe), "--owner"], cwd=self.run_dir,
                                                       stdout=out, stderr=err, creationflags=creationflags)
        except OSError:
            raise ValidationError("无法启动 EDA 本地后台，请先正常打开专业版客户端后重试，并查看本地诊断日志。") from None
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            returncode = self._owner_process.poll()
            if returncode is not None and returncode != 0:
                raise ValidationError("EDA 本地后台启动后退出，请先正常打开专业版客户端，并查看本地诊断日志。")
            try:
                state = self.run(["doctor"], timeout=min(5, remaining))
            except ValidationError:
                state = None
            if isinstance(state, dict) and state.get("connected") is True:
                if state.get("versionMatch") is True and state.get("bridgeVersion") == expected_version:
                    return
                raise ValidationError("EDA 本地后台版本未匹配，请使用已验证的专业版客户端并重试。")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(.5, remaining))
        raise ValidationError("等待 EDA 本地后台就绪超时，请先正常打开专业版客户端后重试，并查看本地诊断日志。")

    def open_snapshot(self, snapshot, version, progress):
        arguments = ["open", "--path", str(snapshot), "--headless", "true"]
        try:
            return self.run(arguments)
        except ValidationError as initial:
            if version != _OWNER_RECOVERY_VERSION or not _missing_wmic_bootstrap(initial):
                raise
            progress("正在恢复 EDA 本地后台连接…")
            try:
                self.start_owner(version)
            except ValidationError as recovery:
                raise recovery from initial
            # One retry only. A repeated or different failure is never hidden.
            return self.run(arguments)


def _parse_outline(sources):
    if not isinstance(sources, list) or len(sources) != 1:
        raise ValidationError("请在 EDA 板框层保留单一闭合多段线或整圆。内孔轮廓或多板框无法同时使用。")
    source = sources[0]
    if isinstance(source, list) and source[:1] == ['CIRCLE']:
        from .native_contour import circle
        return circle(source)
    if isinstance(source, list) and any(cmd in source for cmd in ("ARC","CARC")):
        from .native_contour import curved
        return curved(source)
    if not isinstance(source, list) or len(source) < 9 or source[2] != "L":
        raise ValidationError("EDA 板框格式无法识别。请改为单一闭合直线多段线后保存。")
    values = []
    for i, value in enumerate(source):
        if isinstance(value, str):
            if (value != "L" or len(values) < 2 or len(values) % 2
                    or i + 2 >= len(source) or isinstance(source[i+1], str)):
                raise ValidationError("PCB 板框含未支持的曲线指令。请使用单一闭合多段线或整圆。")
        else:
            values.append(_number(value, "EDA 板框坐标") * 0.0254)
    if len(values) % 2:
        raise ValidationError("EDA 板框坐标不完整。请修复板框后保存。")
    return validate_outline([values[i:i + 2] for i in range(0, len(values), 2)])


def _validate_candidate_coverage(components, holes, coverage):
    """Cross-check the actual drill centers, not the potentially offset pad centers."""
    expected, actual, fills = Counter(), Counter(), Counter()
    for component in components:
        for pin in component["pins"]:
            if pin.get("hole_type") != "ROUND":
                continue
            x, y = pin["x"], pin["y"]
            if "hole_center_x" in pin or "hole_center_y" in pin:
                x = _number(pin.get("hole_center_x"), "封装钻孔中心 X")
                y = _number(pin.get("hole_center_y"), "封装钻孔中心 Y")
            expected[(component["id"], pin["pad_number"], x, y,
                      float(pin["diameter"]), pin["metallized"])] += 1
    for hole in holes:
        if hole["origin"] != "footprint":
            continue
        if hole["source_kind"] == "fill":
            fills[hole["component_id"]] += 1
        else:
            actual[(hole["component_id"], hole["pad_number"], hole["x"], hole["y"],
                    hole["diameter"], hole["metallized"])] += 1
    if expected != actual:
        raise ValidationError("封装 Pad 钻孔与圆孔候选不一致，请完整保存工程后重读。")
    for component in components:
        detail = component["coverage"]
        count = detail.get("fill_hole_count", fills[component["id"]])
        if type(count) is not int or count != fills[component["id"]]:
            raise ValidationError("封装 FILL 定位孔计数不一致，请核对封装后重读。")
    totals = {"component_pad_count": sum(len(c["pins"]) for c in components),
              "footprint_circle_fill_count": sum(fills.values()),
              "footprint_source_count": len({c["footprint_id"] for c in components})}
    if "standalone_pad_count" in coverage:
        count = coverage["standalone_pad_count"]
        if type(count) is not int or count < sum(h["origin"] == "standalone" for h in holes):
            raise ValidationError("独立 Pad 计数不一致。请重新读取工程。")
        totals["pad_without_hole_count"] = count + totals["component_pad_count"] + sum(fills.values()) - len(holes)
    for key, total in totals.items():
        if key in coverage and (type(coverage[key]) is not int or coverage[key] != total):
            raise ValidationError("封装、Pad 或圆孔扫描计数不一致。请重新读取完整工程。")


def _validate_geometry_payload(value):
    """Validate the complete candidate/footprint contract before exposing data.

    This validator is independent of CLI process launching so tests can assert
    fail-closed coverage behavior without pretending to run native EDA.
    """
    def text(data, key, label, allow_empty=False):
        item = data.get(key)
        if not isinstance(item, str) or (not allow_empty and not item.strip()):
            raise ValidationError(label + "缺失或无效，无法追溯原生几何。")
        return item

    def count(data, key, label):
        item = data.get(key)
        if type(item) is not int or item < 0:
            raise ValidationError(label + "缺失或无效，不能确认读取完整。")
        return item

    component_count = count(value, "component_count", "元件数量")
    coverage = value.get("coverage")
    if not isinstance(coverage, dict) or coverage.get("status") != "complete" or coverage.get("missing") != []:
        raise ValidationError("原生读取未证明所有元件及本地封装几何覆盖完整；请修复缺失项后重读。")
    components = value.get("components")
    if not isinstance(components, list) or len(components) != component_count:
        raise ValidationError("元件列表与元件数量不一致，不能仅用独立安装孔替代封装扫描。")
    component_ids, refs = set(), set()
    for component in components:
        if not isinstance(component, dict):
            raise ValidationError("元件读取结构无效。")
        ident, ref = text(component, "id", "元件ID"), text(component, "ref", "元件位号")
        if ident in component_ids or ref in refs:
            raise ValidationError("元件 ID 或位号重复，无法与高度及接口配置唯一关联。")
        component_ids.add(ident)
        refs.add(ref)
        for key in ("x", "y", "rotation"):
            component[key] = _number(component.get(key), "元件 " + ref + " " + key)
        if type(component.get("layer")) is not int or component["layer"] != 1:
            raise ValidationError("元件 " + ref + " 不在顶面，本轮未验证底面封装镜像。")
        text(component, "footprint_id", "元件 " + ref + " 本地封装编号")
        pins = component.get("pins")
        component_coverage = component.get("coverage")
        if not isinstance(pins, list) or not isinstance(component_coverage, dict) or component_coverage.get("status") != "complete":
            raise ValidationError("元件 " + ref + " 的全部 Pad 及封装扫描状态缺失。")
        if count(component_coverage, "pad_count", ref + " Pad数量") != len(pins):
            raise ValidationError("元件 " + ref + " 的 Pad 列表不完整。")
        pin_ids = set()
        for pin in pins:
            if not isinstance(pin, dict):
                raise ValidationError("元件 " + ref + " 的 Pad 摘要格式无效。")
            pin_id = text(pin, "id", "元件Pad ID")
            if pin_id in pin_ids:
                raise ValidationError("元件 " + ref + " 的 Pad ID 重复。")
            pin_ids.add(pin_id)
            text(pin, "pad_number", "Pad编号", allow_empty=True)
            text(pin, "net", "Pad网络", allow_empty=True)
            for key in ("x", "y"):
                pin[key] = _number(pin.get(key), ref + " Pad " + key)
            if type(pin.get("metallized")) is not bool:
                raise ValidationError("元件 " + ref + " 的 Pad 金属化状态缺失。")
            if pin.get("hole_type") is None:
                if pin.get("diameter") is not None:
                    raise ValidationError("无孔 Pad 携带了不一致的孔径。")
            elif pin.get("hole_type") == "ROUND":
                if _number(pin.get("diameter"), ref + " Pad孔径") <= 0:
                    raise ValidationError("元件 Pad 圆孔直径必须大于零。")
            else:
                raise ValidationError("元件 " + ref + " 的 Pad 孔型未受支持，不能静默减少为圆孔。")
    holes = value.get("holes")
    if not isinstance(holes, list) or not holes:
        raise ValidationError("所选 PCB 没有受支持的圆孔候选。请选对 PCB，并确认原生安装孔或封装孔已保存。")
    hole_ids = set()
    component_map = {component["id"]: component for component in components}
    for hole in holes:
        if not isinstance(hole, dict):
            raise ValidationError("原生圆孔候选格式无效。")
        ident = text(hole, "id", "圆孔候选ID")
        if ident in hole_ids:
            raise ValidationError("圆孔候选 ID 重复，无法显式选择检查对象。")
        hole_ids.add(ident)
        for key in ("x", "y", "diameter"):
            hole[key] = _number(hole.get(key), "圆孔候选 " + key)
        if hole["diameter"] <= 0:
            raise ValidationError("圆孔候选直径必须大于零。")
        if hole.get("origin") not in ("standalone", "footprint") or hole.get("source_kind") not in ("pad", "fill"):
            raise ValidationError("圆孔候选缺少独立/封装来源类型。")
        if type(hole.get("metallized")) is not bool:
            raise ValidationError("圆孔候选缺少 PTH/NPTH 状态。")
        text(hole, "local_id", "圆孔局部图元ID")
        text(hole, "source_method", "圆孔读取方法")
        text(hole, "pad_number", "候选Pad编号", allow_empty=True)
        if hole["origin"] == "footprint":
            parent = component_map.get(text(hole, "component_id", "封装圆孔元件ID"))
            if not parent or hole.get("component_ref") != parent["ref"] or hole.get("footprint_id") != parent["footprint_id"]:
                raise ValidationError("封装圆孔的元件或封装来源无法关联。")
        elif hole.get("component_id") is not None:
            raise ValidationError("独立孔错误地引用了器件，无法确认归属。")
    for key, expected in (("component_total", component_count), ("component_scanned", component_count),
                          ("round_hole_candidate_count", len(holes))):
        if count(coverage, key, "扫描覆盖计数") != expected:
            raise ValidationError("原生扫描计数不一致，不能保证全部候选已读回。")
    _validate_candidate_coverage(components, holes, coverage)
    sources = value.get("footprint_sources")
    if not isinstance(sources, list):
        raise ValidationError("原生封装源指纹数据缺失。")
    source_hashes = {}
    for source in sources:
        if not isinstance(source, dict):
            raise ValidationError("封装源结构无效。")
        ident = text(source, "footprint_id", "本地封装ID")
        document = text(source, "document_source", "本地封装源")
        if ident in source_hashes:
            raise ValidationError("本地封装源ID重复。")
        source_hashes[ident] = hashlib.sha256(document.encode("utf-8")).hexdigest()
    if set(source_hashes) != {component["footprint_id"] for component in components}:
        raise ValidationError("本地封装源集合与全部元件绑定不一致，不能回退远程库。")
    selected = value.get("default_selected_hole_ids")
    if (not isinstance(selected, list) or any(not isinstance(item, str) for item in selected)
            or len(set(selected)) != len(selected) or not set(selected) <= hole_ids):
        raise ValidationError("默认圆孔候选选择无效。")
    candidate_map = {hole["id"]: hole for hole in holes}
    if any(candidate_map[ident]["origin"] != "standalone" or candidate_map[ident]["source_kind"] != "pad" or candidate_map[ident]["metallized"] for ident in selected):
        raise ValidationError("普通元件 PTH 或封装孔不能被自动当作安装孔。请显式选择。")
    return {"holes": holes, "component_count": component_count, "components": components,
            "coverage": coverage, "footprint_source_hashes": source_hashes,
            "default_selected_hole_ids": selected, "hole_scope": "explicit-round-hole-candidates"}


def read_project(exe, project, pcb_id=None, work_dir=None, progress=None, *, read_single=False, rear_envelopes=False):
    """Read a fresh snapshot via a new hidden EDA session.

    With pcb_id=None only list PCB choices unless read_single is enabled.
    In that case continue in this session only for exactly one PCB. ``progress`` receives Chinese status strings. Debug files
    stay in work_dir and are not part of the result or shareable reports.
    """
    progress = progress or (lambda text: None)
    base = Path(work_dir) if work_dir is not None else Path.cwd() / "work" / "eda-runs"
    check_destination(base, [project])
    base.mkdir(parents=True, exist_ok=True)
    run_dir = Path(tempfile.mkdtemp(prefix="read-", dir=base))
    progress("复制原生工程到独立本地快照…")
    snapshot, source_name, source_hash = _snapshot_project(project, run_dir)
    source_files = _file_hashes(snapshot)
    cli = _CLI(exe, run_dir)
    session_id = None
    result = None
    cleanup_error = None
    try:
        help_text = cli.run(["--help"], envelope=False)
        match = re.search(r"(?:JLCEDA|LCEDA)\s+Pro\s+(\d+\.\d+\.\d+(?:\.[\w]+)?)", help_text, re.I)
        if not match:
            raise ValidationError("无法确认 EDA CLI 版本。请安装支持 CLI 的专业版 4.1.126，并选择正确的 lceda-pro.exe。")
        version = match.group(1)
        version_nums = tuple(map(int, version.split(".")[:3]))
        if not ((4, 1, 126) <= version_nums < (4, 2, 0)):
            raise ValidationError(f"当前 CLI {version} 未在本版兼容范围内。本版适配 4.1.126 至 4.1.x，请使用已验证版本或升级适配器。")
        progress("启动独立 EDA 读取会话…")
        opened = cli.open_snapshot(snapshot, version, progress)
        if not isinstance(opened, dict) or not opened.get("sessionId"):
            raise ValidationError("EDA 未返回新读取会话编号。请重试并检查本地诊断日志。")
        session_id = str(opened["sessionId"])
        # Only the shell builder opts into the one-board shortcut. Keep the
        # same immutable snapshot, without reopening a second EDA instance.
        def invoke(pcb_id):
            script = "list_pcbs.js" if pcb_id is None else "read_pcb.js"
            script_file = JS_DIR / script
            if not script_file.is_file():
                raise ValidationError("软件包缺少 EDA 读取脚本。请重新解压完整软件包。")
            progress("等候 EDA 工程树就绪（最多 45 秒）…" if pcb_id is None else
                     "等待工程树和所选 PCB 就绪，随后读取几何（首次加载可能较慢）…")
            # Allow up to 45 s for the project, 25 s for the selected document,
            # then leave time for geometry transfer and the CLI envelope.
            args = ["invoke", "--session", session_id, "--code-file", str(script_file), "--timeout", "100000"]
            if pcb_id is not None:
                selection = {"pcb_id": str(pcb_id)}
                if rear_envelopes:
                    selection["rear_envelopes"] = True
                args += ["--args", json.dumps(selection, ensure_ascii=False, separators=(",", ":"))]
            value = cli.run(args, timeout=120)
            if not isinstance(value, dict) or not isinstance(value.get("pcbs"), list):
                raise ValidationError("EDA 返回的数据结构与本版适配器不一致。请使用已验证 CLI 版本或更新软件。")
            pcbs = value["pcbs"]
            if (not pcbs or any(not isinstance(p, dict) or not isinstance(p.get("id"), str)
                                or not p["id"].strip() for p in pcbs)
                    or len({p["id"] for p in pcbs}) != len(pcbs)):
                raise ValidationError("EDA 返回的 PCB 编号为空、无效或重复。请重新保存工程并重试。")
            return value, pcbs

        value, pcbs = invoke(pcb_id)
        if read_single and pcb_id is None and len(pcbs) == 1:
            pcb_id = pcbs[0]["id"]
            value, pcbs = invoke(pcb_id)
            if len(pcbs) != 1 or pcbs[0]["id"] != pcb_id:
                raise ValidationError("两次读取的 PCB 清单不一致。请在 EDA 中保存后重试。")
        result = {"pcbs": pcbs, "pcb_id": pcb_id, "eda_version": version,
                  "source_name": source_name, "source_sha256": source_hash, "source_files": source_files,
                  "warnings": []}
        if version != "4.1.126.e878aa07":
            result["warnings"].append("当前 CLI 属于兼容 4.1.x 范围；完整实测版本为 4.1.126.e878aa07。")
        if pcb_id is not None:
            if value.get("pcb_id") != pcb_id or not any(p["id"] == pcb_id for p in pcbs):
                raise ValidationError("EDA 返回了不同的 PCB。请重新读取 PCB 列表再选择。")
            result.update(_validate_geometry_payload(value))
            result["outline"] = _parse_outline(value.get("outline_sources"))
            if any(x in value["outline_sources"][0] for x in ("ARC","CARC","CIRCLE")):
                from .native_contour import CURVE_NOTICE
                result["warnings"].append(CURVE_NOTICE)
            if result["components"]:
                result["warnings"].append(COMPONENT_PAD_NOTICE)
        progress("原生读取完成，正在关闭本次独立会话…")
    finally:
        if session_id is not None:
            try:
                cli.run(["session", "close", "--session", session_id, "--destroy", "true"], timeout=30)
            except ValidationError as exc:
                cleanup_error = str(exc)
                (run_dir / "cleanup-warning.txt").write_text(
                    "仅本软件创建的会话未确认关闭：" + session_id + "\n" + cleanup_error,
                    encoding="utf-8")
    if result is not None and not project_matches_snapshot(project, {"source_files": source_files}):
        raise ValidationError("EDA 读取期间原生工程或关联文件已变化。请完成保存后重新读取。")
    if result is not None and cleanup_error:
        result["warnings"].append("本次独立 EDA 会话未确认关闭，请检查本地诊断日志并关闭本软件创建的隐藏会话。")
    return result
