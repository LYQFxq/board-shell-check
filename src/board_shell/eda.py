"""Read a copied native .eprj3 through JLCEDA Pro's official CLI.

No EDA project mutation APIs are used. Only the session opened by this call is
closed. Source projects are never opened in EDA; their local snapshot is.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .core import ValidationError, _number, validate_outline


JS_DIR = Path(__file__).resolve().parent / "js"


def _associated_files(project):
    source = Path(project).resolve()
    files = [source]
    for dirname in ("pcb", "sch", "panel", "block"):
        folder = source.parent / dirname
        if folder.is_symlink():
            raise ValidationError("工程关联目录含符号链接。请另存为普通独立文件夹工程后重试。")
        if folder.exists():
            for file in folder.rglob("*"):
                if file.is_symlink():
                    raise ValidationError("工程关联文件含符号链接。请先另存为普通独立工程。")
                if file.is_file():
                    files.append(file)
    return sorted(files, key=lambda f: f.relative_to(source.parent).as_posix())


def _file_hashes(project):
    source = Path(project).resolve()
    return {file.relative_to(source.parent).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
            for file in _associated_files(source)}


def project_fingerprint(project):
    """Aggregate hash of the current project and known associated file bytes."""
    source = Path(project).resolve()
    digest = hashlib.sha256()
    for file in _associated_files(source):
        digest.update(file.relative_to(source.parent).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(file.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def project_matches_snapshot(project, pcb):
    """Whether the current source file set and bytes match the read snapshot."""
    expected = pcb.get("source_files") if isinstance(pcb, dict) else None
    if not isinstance(expected, dict) or not expected:
        return False
    try:
        return _file_hashes(project) == expected
    except (OSError, ValidationError):
        return False


def _snapshot_project(project, run_dir):
    source = Path(project).resolve()
    if source.suffix.lower() != ".eprj3" or not source.is_file():
        raise ValidationError("请选择存在的嘉立创 EDA 专业版 .eprj3 工程文件，并保留同目录的 pcb 关联目录。")
    if Path(project).is_symlink():
        raise ValidationError("本版不读取符号链接工程。请先复制为普通独立工程目录。")
    raw = source.read_bytes()
    try:
        metadata = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValidationError(".eprj3 不是受支持的 UTF-8 原生工程。请在 EDA 专业版另存为文件夹工程后重试。") from None
    if not isinstance(metadata, dict) or metadata.get("format") != "folder":
        raise ValidationError("本版只支持 .eprj3 文件夹工程。请在 EDA 专业版另存为文件夹格式，保留 pcb 等关联目录。")
    native_pcbs = metadata.get("profile", {}).get("pcbs", {})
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
    if len(files) > 2000 or sum(p.stat().st_size for p in files) > 128 * 1024 * 1024:
        raise ValidationError("工程超出本版 2000 文件或 128 MB 快照限制。请将需校核的 PCB 另存为独立工程。")
    if not (source.parent / "pcb").is_dir() or not any((source.parent / "pcb").glob("*.epcb2")):
        raise ValidationError("缺少 pcb/*.epcb2 关联文件。请复制完整工程文件夹，不能只复制 .eprj3。")
    digest = hashlib.sha256()
    target_dir = run_dir / "project-copy"
    target_dir.mkdir()
    for file in sorted(files, key=lambda f: f.relative_to(source.parent).as_posix()):
        relative = file.relative_to(source.parent)
        data = file.read_bytes()
        digest.update(relative.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(data)
        digest.update(b"\0")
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
            if isinstance(detail, dict):
                detail = detail.get("message") or detail.get("code") or str(detail)
            detail = str(detail or error or "未提供错误原因")
            # Keep exception concise; raw output remains inside local run_dir.
            raise ValidationError("EDA CLI 读取失败：" + detail[:600])
        return message.get("value")


def _parse_outline(sources):
    if not isinstance(sources, list) or len(sources) != 1:
        raise ValidationError("本版需要且仅支持一条闭合直线 PCB 板框。请在 EDA 板框层合并为单一闭合多段线；弧线、切口与多板框暂不支持。")
    source = sources[0]
    if not isinstance(source, list) or len(source) < 9 or source[2] != "L":
        raise ValidationError("EDA 板框格式无法识别。请改为单一闭合直线多段线后保存。")
    values = []
    for i, value in enumerate(source):
        if isinstance(value, str):
            if value != "L" or len(values) < 2 or len(values) % 2:
                raise ValidationError("PCB 板框含圆弧、曲线或未支持指令。请使用单一闭合直线多段线板框。")
        else:
            values.append(_number(value, "EDA 板框坐标") * 0.0254)
    if len(values) % 2:
        raise ValidationError("EDA 板框坐标不完整。请修复板框后保存。")
    return validate_outline([values[i:i + 2] for i in range(0, len(values), 2)])


def read_project(exe, project, pcb_id=None, work_dir=None, progress=None):
    """Read a fresh snapshot via a new hidden EDA session.

    With pcb_id=None only list PCB choices. Always choose a PCB explicitly on
    the next call. ``progress`` receives Chinese status strings. Debug files
    stay in work_dir and are not part of the result or shareable reports.
    """
    progress = progress or (lambda text: None)
    base = Path(work_dir) if work_dir is not None else Path.cwd() / "work" / "eda-runs"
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
        opened = cli.run(["open", "--path", str(snapshot), "--headless", "true"])
        if not isinstance(opened, dict) or not opened.get("sessionId"):
            raise ValidationError("EDA 未返回新读取会话编号。请重试并检查本地诊断日志。")
        session_id = str(opened["sessionId"])
        script = "list_pcbs.js" if pcb_id is None else "read_pcb.js"
        script_file = JS_DIR / script
        if not script_file.is_file():
            raise ValidationError("软件包缺少 EDA 读取脚本。请重新解压完整软件包。")
        progress("等待工程与 PCB 就绪并读取原生几何…")
        args = ["invoke", "--session", session_id, "--code-file", str(script_file), "--timeout", "45000"]
        if pcb_id is not None:
            args += ["--args", json.dumps({"pcb_id": str(pcb_id)}, ensure_ascii=False, separators=(",", ":"))]
        value = cli.run(args, timeout=55)
        if not isinstance(value, dict) or not isinstance(value.get("pcbs"), list):
            raise ValidationError("EDA 返回的数据结构与本版适配器不一致。请使用已验证 CLI 版本或更新软件。")
        pcbs = value["pcbs"]
        if any(not isinstance(p, dict) or not isinstance(p.get("id"), str) or not p["id"] for p in pcbs):
            raise ValidationError("EDA 返回的 PCB 编号无效。请重新保存工程并重试。")
        result = {"pcbs": pcbs, "pcb_id": pcb_id, "eda_version": version,
                  "source_name": source_name, "source_sha256": source_hash, "source_files": source_files,
                  "warnings": []}
        if version != "4.1.126.e878aa07":
            result["warnings"].append("当前 CLI 属于兼容 4.1.x 范围；完整实测版本为 4.1.126.e878aa07。")
        if pcb_id is not None:
            if value.get("pcb_id") != pcb_id or not any(p["id"] == pcb_id for p in pcbs):
                raise ValidationError("EDA 返回了不同的 PCB。请重新读取 PCB 列表再选择。")
            holes = value.get("holes")
            if not isinstance(holes, list) or not holes:
                raise ValidationError("所选 PCB 没有受支持的非金属化圆形安装孔。请选对 PCB，或补齐安装孔后保存。")
            seen = set()
            for hole in holes:
                if not isinstance(hole, dict) or not hole.get("id") or hole["id"] in seen:
                    raise ValidationError("EDA 安装孔编号缺失或重复。请检查 PCB 后重试。")
                seen.add(hole["id"])
                for key in ("x", "y", "diameter"):
                    hole[key] = _number(hole.get(key), "EDA 安装孔 " + key)
                if hole["diameter"] <= 0:
                    raise ValidationError("EDA 安装孔直径无效。请修复 PCB。")
            component_count = value.get("component_count")
            if not isinstance(component_count, int) or component_count < 0:
                raise ValidationError("EDA 未返回有效元件数量，无法确认安装孔读取范围。请更新适配器后重试。")
            result.update(holes=holes, outline=_parse_outline(value.get("outline_sources")),
                          component_count=component_count, hole_scope="standalone-npth")
            if component_count:
                result["warnings"].append(
                    "此 PCB 含封装元件。本版仅校核独立 NPTH 圆孔，不读取封装内嵌定位孔。请确认所需安装孔已独立建为 NPTH 后检查。")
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
    if result is not None and cleanup_error:
        result["warnings"].append("本次独立 EDA 会话未确认关闭，请检查本地诊断日志并关闭本软件创建的隐藏会话。")
    return result
