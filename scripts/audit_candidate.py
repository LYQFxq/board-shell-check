"""Inspect a local candidate tree without executing code or loading binaries.

Example (run from the independent project root):
    python scripts/audit_candidate.py --root CANDIDATE --output audit.json

Exit 0: the checks below found no blocking issue. Exit 1: findings contain at
least one error. Exit 2: invalid arguments or an incomplete scan. This is a
file/metadata audit, not a security certification or a substitute for running
the three native-EDA regression cases in a clean directory.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from datetime import datetime, timezone
import zipfile


SCHEMA = "board-shell-candidate-audit/1"
STANDARD_MODULES = set(getattr(sys, "stdlib_module_names", ())) | set(sys.builtin_module_names)
# The Windows CPython 3.12 build used here ships this platform.py helper
# without an entry in sys.stdlib_module_names. Pin its bytes and location.
# Verify a new CPython distribution separately if it changes.
# CPython x64. The 3.12.10 digest was matched against the PSF-signed
# _wmi.pyd in python-3.12.10-embed-amd64.zip from python.org.
WINDOWS_PLATFORM_HELPERS = frozenset({
    "1a105311a5ed88a31472b141b4b6daa388a1cd359fe705d9a7a4aba793c5749f",  # 3.12.3
    "a980f1e7a29842bd946863fc2693fbeb555a9dc0f9e1630dfed9a2fcdef3ece2",  # 3.12.10
})
FORBIDDEN_DIRS = {".cache", ".runtime", "logs", "log", "private", "node_modules", ".venv", "venv"}
TEXT_EXTENSIONS = {
    ".py", ".pyw", ".ps1", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".json", ".jsonl",
    ".txt", ".md", ".html", ".htm", ".css", ".svg", ".toml", ".ini", ".cfg", ".yml",
    ".yaml", ".bat", ".cmd", ".spec", ".csv", ".xml", ".manifest", ".eprj3", ".epcb2", ".esch2", ".dxf",
    ".efoo", ".efoo2", ".esym", ".esym2", ".edev", ".edev2", ".edevice", ".elib",
    ".tcl", ".msg", ".properties", ".env", ".gitignore", ".gitattributes",
}
DOC_EXTENSIONS = {".md", ".txt", ".html", ".htm"}
NATIVE_TEXT_EXTENSIONS = {".eprj", ".eprj2", ".eprj3", ".epcb", ".epcb2", ".esch", ".esch2",
                          ".efoo", ".efoo2", ".esym", ".esym2", ".edev", ".edev2", ".edevice", ".elib"}
TEXT_EXTENSIONS |= NATIVE_TEXT_EXTENSIONS
EDA_EXTENSIONS = NATIVE_TEXT_EXTENSIONS | {".elibz", ".dxf"}
PRIVATE_CAD_EXTENSIONS = {".sldprt", ".sldasm", ".slddrw", ".dwg", ".dwt", ".step", ".stp", ".iges", ".igs", ".x_t", ".x_b"}
INSTALLER_EXTENSIONS = {".msi", ".msix", ".msixbundle", ".appx", ".appxbundle", ".msp", ".cab", ".iss", ".nsi", ".nsh"}
BINARY_EXTENSIONS = {".exe", ".dll", ".pyd", ".so", ".dylib", ".lib", ".a"}
ARCHIVE_EXTENSIONS = {".zip", ".7z", ".rar", ".tar", ".gz", ".bz2", ".xz", ".whl"}
# Library UUIDs identify required EDA library bindings, not user accounts.
# Ownership is audited by the meaning of native metadata fields below.
PRIVATE_PROJECT_PATH = "/".join(("Z:", "Users", "ExampleUser", "Documents", "Example"))
PRIVATE_SOURCE = re.compile(r"(?<![a-z0-9])[a-z]:/+(?:Users/[^/\s]+/|Codex数据/(?:项目|新聊天项目)/|xwechat_files/)", re.I)
FORBIDDEN_PACKAGE = re.compile(r"pyside\d*|pyqt\d*|win32com|comtypes|autocad|solidworks", re.I)
OLD_CODE = re.compile(
    r"sheetmetal[_-]?workbench|old[_-]?workbench|(?:^|[/_.-])(?:bending|bend|tooling|mould|mold|swcad|sw_cad|cad_bridge|sw_bridge)(?:$|[/_.-])|折弯|弯折|模具|刀具库",
    re.I,
)
COMPANY_PATH = re.compile(r"公司工程|公司图纸|客户图纸|company[_-]?(?:project|drawing)|customer[_-]?(?:project|drawing)", re.I)
HISTORY_WORDS = re.compile(r"历史|旧项目|旧工作台|来源|原项目|不纳入|不包含|禁止|排除|不得|未包含|先前|既有", re.I)
PRODUCT_EXECUTABLES = {"boardshell.exe", "boardshellcli.exe", "板壳校核.exe", "钣金协同工作台.exe", "python.exe", "pythonw.exe"}
CPYTHON_DLL = re.compile(
    r"(?:python\d+(?:_d)?|vcruntime\d+(?:_\d+)?|msvcp\d+(?:_\d+)?|ucrtbase|"
    r"api-ms-win-(?:crt|core)-[\w-]+|libcrypto-[\w.-]+|libssl-[\w.-]+|libffi-[\w.-]+|"
    r"tcl(?:dde|reg)?[\d.]+t?|tk[\d.]+t?|zlib\d*|bz2|lzma)\.dll$",
    re.I,
)


def _is_reparse(path: Path) -> bool:
    """Reject symlinks and Windows junction/reparse points without following."""
    data = path.lstat()
    return stat.S_ISLNK(data.st_mode) or bool(getattr(data, "st_file_attributes", 0) & 0x400)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _source_package(relative: str) -> str | None:
    parts = Path(relative).with_suffix("").parts
    try:
        start = parts.index("board_shell")
    except ValueError:
        return None
    module = list(parts[start:])
    if module[-1] == "__init__":
        module.pop()
    else:
        module = module[:-1]
    return ".".join(module)


def _imports(text: str, relative: str) -> tuple[list[dict], list[dict]]:
    """Resolve normal imports and literal dynamic imports without importing."""
    records, errors = [], []
    try:
        tree = ast.parse(text, filename=relative)
    except (SyntaxError, ValueError) as exc:
        return [], [{"line": getattr(exc, "lineno", None), "reason": "Python 源码无法完成 AST 解析"}]
    package = _source_package(relative)
    importlib_aliases = {"importlib"}
    dynamic_aliases = {"__import__"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                records.append({"module": alias.name, "line": node.lineno, "kind": "import"})
                if alias.name == "importlib":
                    importlib_aliases.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if package is None or node.level > len(package.split(".")):
                    errors.append({"line": node.lineno, "reason": "相对导入无法在 board_shell 包内解析"})
                    continue
                prefix = package.split(".")[:len(package.split(".")) - node.level + 1]
                module = ".".join(prefix + ([node.module] if node.module else []))
                if not node.module:
                    for alias in node.names:
                        records.append({"module": module + "." + alias.name, "line": node.lineno, "kind": "relative"})
                else:
                    records.append({"module": module, "line": node.lineno, "kind": "relative"})
            else:
                records.append({"module": node.module or "", "line": node.lineno, "kind": "from"})
                if node.module == "importlib":
                    for alias in node.names:
                        if alias.name == "import_module":
                            dynamic_aliases.add(alias.asname or alias.name)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        dynamic = isinstance(func, ast.Name) and func.id in dynamic_aliases
        dynamic = dynamic or (isinstance(func, ast.Attribute) and func.attr == "import_module"
                              and isinstance(func.value, ast.Name) and func.value.id in importlib_aliases)
        if dynamic:
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                module = node.args[0].value
                if module.startswith("."):
                    errors.append({"line": node.lineno, "reason": "动态相对导入需要人工确认，未按白名单放行"})
                else:
                    records.append({"module": module, "line": node.lineno, "kind": "dynamic-literal"})
            else:
                errors.append({"line": node.lineno, "reason": "发现目标不是字面量的动态导入，无法确认依赖白名单"})
    return records, errors


def _native_ownership(content: str) -> tuple[list[dict], list[dict]]:
    """Inspect native JSON or JSONL envelopes by field context, never UUID value."""
    records, findings, errors = [], [], []
    try:
        records.append((json.loads(content), None))
    except (ValueError, TypeError):
        for line_no, line in enumerate(content.splitlines(), 1):
            text = line.strip()
            if not text:
                continue
            if text.endswith("|"):
                text = text[:-1]
            pieces = text.split("||", 1) if "||" in text else [text]
            try:
                for piece in pieces:
                    # Native JSONL empty payloads are deletion/tombstone rows.
                    # Their headers still need scanning; they have no value.
                    records.append((json.loads(piece) if piece.strip() else None, line_no))
            except (ValueError, TypeError):
                errors.append({"line": line_no, "reason": "原生元数据无法按 JSON/JSONL 完整解码，所有者字段检查未完成"})
    if not records and not errors:
        errors.append({"line": None, "reason": "原生文本为空，所有者字段检查未完成"})
    def walk(value, parts, line):
        if isinstance(value, dict):
            for key, child in value.items():
                trail = parts + [str(key)]
                lowered = [part.casefold() for part in trail]
                owner_field = str(key).casefold() in {"owner_uuid", "creator_uuid", "modifier_uuid"}
                owner_field = owner_field or lowered[-2:] == ["owner", "uuid"]
                if owner_field and child not in (None, "", [], {}):
                    findings.append({"line": line, "field": ".".join(trail)})
                walk(child, trail, line)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, parts + [str(index)], line)
    for value, line in records:
        walk(value, [], line)
    return findings, errors


def _local_test_import(root: Path, relative: str, module: str) -> bool:
    """Allow only a real test_*.py sibling of a module already inside tests/."""
    source = root / relative
    if "tests" not in [part.casefold() for part in Path(relative).parts[:-1]]:
        return False
    if not re.fullmatch(r"test_[A-Za-z0-9_]+", module):
        return False
    sibling = source.parent / (module + ".py")
    try:
        return sibling.is_file() and not _is_reparse(sibling)
    except OSError:
        return False


def _local_script_import(root: Path, relative: str, module: str) -> bool:
    """Resolve declared fixture/check helpers inside the same source project.

    This does not allow similarly named third-party packages, absent helpers,
    or imports from product runtime code. The candidate must contain the actual
    independent source package and the exact sibling scripts file.
    """
    if module not in {"create_stl_samples", "create_notch_sample_v032", "regression_stl_v032", "verify_gui_v032",
                      "regression", "regression_stl_v033", "prepare_local_update_v040",
                      "write_build_info_v040", "validate_flow_v040", "check_native_flow_v040",
                      "verify_reports_v040", "crosscheck_controls_v040"}:
        return False
    source = root / relative
    if source.parent.name.casefold() not in {"scripts", "tests"}:
        return False
    project = source.parent.parent
    helper = project / "scripts" / (module + ".py")
    try:
        return ((project / "src/board_shell/__init__.py").is_file()
                and helper.is_file() and not _is_reparse(helper)
                and helper.resolve().is_relative_to(project.resolve()))
    except OSError:
        return False


def _verification_tool(root: Path, relative: str, module: str) -> bool:
    """The read-only PE verifier may import the explicitly pinned development libraries."""
    required = {"pefile": "pefile==2024.8.26", "PIL": "Pillow==12.0.0"}.get(module)
    if not required or Path(relative).as_posix() != "scripts/verify_exe_icon_resources_v040.py":
        return False
    pins = root / "requirements-build.txt"
    try:
        if not (root / "src/board_shell/__init__.py").is_file() or not pins.is_file() or _is_reparse(pins):
            return False
        rows = [line.strip() for line in pins.read_text("utf-8-sig").splitlines()]
        return [row for row in rows if row.casefold().startswith(required.split("==")[0].casefold())] == [required]
    except (OSError, UnicodeError):
        return False


def audit(root: Path, output: Path) -> dict:
    findings, manifest, imported, binaries, archives, requirements = [], [], [], [], [], []
    excluded_outputs, historical_refs = [], []
    complete = True

    def finding(severity, rule, relative, message, line=None):
        item = {"severity": severity, "rule": rule, "path": relative, "message": message}
        if line is not None:
            item["line"] = line
        findings.append(item)

    def name_checks(relative, is_dir=False):
        lower = relative.casefold()
        parts = Path(relative).parts
        suffix = Path(relative).suffix.casefold()
        if any(part.casefold() in FORBIDDEN_DIRS for part in parts):
            finding("error", "forbidden-directory", relative, "候选包含缓存、运行环境、日志或私有工作目录")
        if FORBIDDEN_PACKAGE.search(relative):
            finding("error", "forbidden-dependency", relative, "路径或库名指向禁止随包提供的 Qt/COM/CAD 依赖")
        # Documents can accurately describe excluded modules. Their prose and
        # names are not evidence that the corresponding code was included.
        documentation = (parts and parts[0].casefold() in {"docs", "licenses"}) or suffix in DOC_EXTENSIONS
        if not documentation and OLD_CODE.search(relative):
            finding("error", "excluded-module", relative, "疑似旧工作台、折弯、模具或 SW/CAD 互联代码路径，需要移除或核查")
        if COMPANY_PATH.search(relative):
            finding("error", "company-artifact-name", relative, "路径名称疑似公司或客户工程/图纸")
        if ".git/refs/remotes" in lower or (".git" in [part.casefold() for part in parts] and Path(relative).name.casefold() == "fetch_head"):
            finding("error", "git-remote-metadata", relative, "候选含远端引用或拉取来源记录")
        if is_dir:
            return
        if suffix in PRIVATE_CAD_EXTENSIONS:
            finding("error", "private-cad-format", relative, "此候选范围不含 SW/AutoCAD/通用三维 CAD 原始工程")
        if suffix in EDA_EXTENSIONS and not any(part.casefold() == "samples" for part in parts[:-1]):
            finding("error", "native-project-location", relative, "原生 EDA/DXF 样件必须位于所属源码/运行包的 samples 目录下")
        if suffix in INSTALLER_EXTENSIONS:
            finding("error", "installer-artifact", relative, "候选包不收旧安装器、安装脚本或系统安装包")
        if suffix in {".db", ".sqlite", ".sqlite3", ".mdb", ".accdb", ".bak", ".log", ".err"}:
            finding("error", "database-log-or-backup", relative, "候选不收数据库、私有日志或备份文件")
        if Path(relative).name.casefold() in {"prepare_samples.py", "prepare-samples.py"}:
            finding("error", "sample-preparation-script", relative, "带历史来源路径的样件准备脚本不应进入候选包")
        if suffix == ".exe":
            executable = Path(relative).name.casefold()
            if re.search(r"easyeda|lceda|jlc.*eda|setup|installer|install[-_.]", executable):
                finding("error", "external-executable", relative, "不应随包分发官方 EDA 客户端或安装器")
            elif executable not in PRODUCT_EXECUTABLES:
                finding("error", "unapproved-executable", relative, "可执行文件不属于本产品/标准 CPython 名单，需人工确认来源")
        elif suffix == ".dll" and not CPYTHON_DLL.fullmatch(Path(relative).name):
            finding("error", "unknown-native-library", relative, "DLL 不在标准 CPython/Tcl/Tk 运行库文件名白名单中，需人工核实")
        elif suffix == ".pyd":
            module_name = Path(relative).name.split(".", 1)[0]
            if module_name.casefold() == "_wmi":
                if parts[-2:] != ("_internal","_wmi.pyd"):
                    finding("error", "unknown-python-extension", relative, "平台辅助模块所在位置或名称不匹配")
            elif module_name not in STANDARD_MODULES:
                finding("error", "unknown-python-extension", relative, "PYD 不属于当前 Python 标准库扩展名单")
        elif suffix in {".so", ".dylib", ".lib", ".a"}:
            finding("error", "unexpected-native-format", relative, "Windows 运行候选不应含未核实的共享库或开发链接库")
        if suffix in {".pyc", ".pyo"} and not any(part.casefold() == "_internal" for part in parts):
            finding("error", "loose-bytecode", relative, "候选源码不应附带零散 Python 编译缓存")
        if ".git" in [part.casefold() for part in parts] and Path(relative).name.casefold() == "config":
            # Contents are checked below; an otherwise local Git history does
            # not become a remote merely because its metadata is included.
            finding("warning", "git-config-present", relative, "候选含 Git 配置；将检查是否出现远端配置，仍建议导出干净源码")

    def walk_error(exc):
        nonlocal complete
        filename = Path(exc.filename) if exc.filename else root
        try:
            relative = filename.relative_to(root).as_posix()
        except ValueError:
            relative = "."
        finding("error", "directory-unreadable", relative, "目录遍历失败，扫描不完整")
        complete = False

    try:
        if _is_reparse(root):
            raise ValueError("candidate root must be an ordinary directory")
        for directory, dirs, files in os.walk(root, topdown=True, followlinks=False, onerror=walk_error):
            parent = Path(directory)
            dirs.sort()
            files.sort()
            for dirname in list(dirs):
                path = parent / dirname
                relative = path.relative_to(root).as_posix()
                name_checks(relative, is_dir=True)
                try:
                    if _is_reparse(path):
                        finding("error", "linked-directory", relative, "候选含符号链接或目录联接；不跟随，扫描不完整")
                        dirs.remove(dirname)
                        complete = False
                except OSError:
                    finding("error", "directory-unreadable", relative, "无法检查目录属性")
                    dirs.remove(dirname)
                    complete = False
            for filename in files:
                path = parent / filename
                relative = path.relative_to(root).as_posix()
                if path.absolute() == output.absolute():
                    excluded_outputs.append(relative)
                    continue
                name_checks(relative)
                try:
                    if _is_reparse(path):
                        finding("error", "linked-file", relative, "候选含符号链接或重解析文件；不跟随")
                        complete = False
                        continue
                    before = path.stat()
                    if not stat.S_ISREG(before.st_mode):
                        finding("error", "non-regular-file", relative, "候选包含非常规文件；未读取")
                        complete = False
                        continue
                    digest = _sha256(path)
                    if path.name.casefold() == "_wmi.pyd" and digest not in WINDOWS_PLATFORM_HELPERS:
                        finding("error", "unknown-python-extension", relative, "平台辅助模块与已核对的 CPython 发行文件摘要不一致")
                    after = path.stat()
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        finding("error", "file-changed", relative, "文件在扫描时发生变化，清单不可视为稳定候选")
                        complete = False
                    manifest.append({"path": relative, "bytes": after.st_size, "sha256": digest})
                    suffix = path.suffix.casefold()
                    if suffix in BINARY_EXTENSIONS:
                        binary_name = path.name.casefold()
                        classification = ("product-executable" if binary_name in PRODUCT_EXECUTABLES - {"python.exe", "pythonw.exe"}
                                          else "cpython-or-native-runtime")
                        binaries.append({"path": relative, "classification": classification,
                                         "verified_origin": False, "inspection": "filename-and-sha256-only"})
                    if suffix in ARCHIVE_EXTENSIONS:
                        info = {"path": relative, "inspection": "not-opened", "members": []}
                        if path.name.casefold() == "base_library.zip":
                            try:
                                with zipfile.ZipFile(path) as bundle:
                                    for member in bundle.infolist():
                                        entry = member.filename.replace("\\", "/")
                                        info["members"].append(entry)
                                        if entry.startswith("/") or ".." in entry.split("/"):
                                            finding("error", "archive-path-traversal", relative, "标准库 ZIP 内存在非局部成员路径")
                                        if FORBIDDEN_PACKAGE.search(entry) or OLD_CODE.search(entry):
                                            finding("error", "archive-excluded-module", relative, "ZIP 成员名称包含禁止的依赖或旧模块")
                                info["inspection"] = "member-names-only"
                            except (OSError, zipfile.BadZipFile):
                                finding("error", "archive-unreadable", relative, "标准库 ZIP 无法列出成员")
                                complete = False
                        else:
                            finding("error", "opaque-archive", relative, "非标准库压缩包未逐项展开检查，不能按候选白名单放行")
                        archives.append(info)
                    special_git_config = path.name.casefold() in {"config", "packed-refs"} and ".git" in [p.casefold() for p in path.parts]
                    if suffix not in TEXT_EXTENSIONS and not special_git_config and path.name.casefold() not in {"license", "copying", "authors", ".gitmodules", ".gitconfig"}:
                        continue
                    if after.st_size > 64 * 1024 * 1024:
                        finding("error", "text-size-limit", relative, "文本文件超过 64 MB，未执行完整内容检查")
                        complete = False
                        continue
                    raw = path.read_bytes()
                    try:
                        content = raw.decode("utf-8-sig")
                    except UnicodeDecodeError:
                        try:
                            content = raw.decode("gb18030")
                        except UnicodeDecodeError:
                            finding("error", "text-decode", relative, "候选文本无法按 UTF-8/GB18030 完整读取")
                            complete = False
                            continue
                    for line_no, line in enumerate(content.splitlines(), 1):
                        normalized = line.replace("\\\\", "/").replace("\\", "/")
                        if PRIVATE_SOURCE.search(normalized):
                            doc = suffix in DOC_EXTENSIONS and (any(part.casefold() == "docs" for part in Path(relative).parts[:-1]) or path.name.casefold() == "readme.md")
                            if doc and HISTORY_WORDS.search(line):
                                historical_refs.append({"path": relative, "line": line_no, "reason": "文档中的历史来源/排除说明，不作为运行依赖"})
                            else:
                                finding("error", "private-source-path", relative, "文本含旧私有工程绝对路径，可能保留旧工程依赖或泄漏本机路径", line_no)
                        if (special_git_config or path.name.casefold() in {".gitconfig", ".gitmodules"}) and re.search(r"\[\s*remote\b|\[\s*submodule\b|^\s*(?:url|pushurl)\s*=", line, re.I):
                            finding("error", "git-remote-configuration", relative, "检测到 Git 远端或子模块配置；本轮候选不应包含", line_no)
                        if special_git_config and re.search(r"\brefs/remotes/", line):
                            finding("error", "git-remote-configuration", relative, "检测到 Git 打包远端引用", line_no)
                    if suffix in NATIVE_TEXT_EXTENSIONS:
                        owners, metadata_errors = _native_ownership(content)
                        for item in owners:
                            finding("error", "native-owner-metadata", relative,
                                    "原生所有者/创建者/修改者字段非空：" + item["field"], item["line"])
                        for item in metadata_errors:
                            finding("error", "native-metadata-unreadable", relative, item["reason"], item["line"])
                            complete = False
                    if path.name.casefold().startswith("requirements") and suffix == ".txt":
                        build_only = "build" in path.name.casefold()
                        for line_no, line in enumerate(content.splitlines(), 1):
                            value = line.strip()
                            if value and not value.startswith("#"):
                                requirements.append({"path": relative, "line": line_no, "declaration": value,
                                                     "scope": "build-tool-declaration" if build_only else "dependency-declaration",
                                                     "installed_version_verified": False})
                                if not build_only:
                                    finding("error", "declared-runtime-dependency", relative, "运行依赖声明含非空条目；本版运行期只允许标准库与 board_shell，需核实", line_no)
                    if suffix in {".py", ".pyw", ".spec"}:
                        modules, errors = _imports(content, relative)
                        for error in errors:
                            finding("error", "python-import-analysis", relative, error["reason"], error.get("line"))
                        for item in modules:
                            module = item["module"]
                            root_module = module.partition(".")[0]
                            local_test = _local_test_import(root, relative, module)
                            local_script = _local_script_import(root, relative, module)
                            verification = _verification_tool(root, relative, module)
                            allowed = root_module == "board_shell" or root_module in STANDARD_MODULES or local_test or local_script or verification
                            if FORBIDDEN_PACKAGE.search(module) or OLD_CODE.search(module):
                                allowed = False
                            imported.append({"path": relative, **item, "allowed": allowed,
                                             "classification": "project" if root_module == "board_shell" else "stdlib" if root_module in STANDARD_MODULES else "test-local" if local_test else "project-script" if local_script else "verification-tool" if verification else "third-party-or-unknown"})
                            if not allowed:
                                finding("error", "python-dependency-whitelist", relative, f"Python 导入不在标准库/board_shell 白名单内：{module}", item["line"])
                except OSError as exc:
                    finding("error", "file-unreadable", relative, "文件无法完成读取或哈希：" + type(exc).__name__)
                    complete = False
    except (OSError, ValueError) as exc:
        finding("error", "root-scan-failed", ".", "候选根目录无法完整扫描：" + type(exc).__name__)
        complete = False
    errors = sum(f["severity"] == "error" for f in findings)
    return {
        "schema": SCHEMA,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "candidate_label": root.name,
        "scanner_python": sys.version.split()[0],
        "status": "pass" if complete and not errors else "fail",
        "scan_complete": complete,
        "summary": {"files": len(manifest), "bytes": sum(x["bytes"] for x in manifest), "errors": errors,
                    "warnings": sum(f["severity"] == "warning" for f in findings)},
        "manifest": sorted(manifest, key=lambda x: x["path"]),
        "dependency_inventory": {
            "python_allowed_roots": sorted({x["module"].partition(".")[0] for x in imported if x["allowed"]}),
            "python_imports": sorted(imported, key=lambda x: (x["path"], x["line"], x["module"])),
            "native_files": sorted(binaries, key=lambda x: x["path"]),
            "archives": archives,
            "requirement_declarations": requirements,
        },
        "findings": findings,
        "historical_document_references_ignored": historical_refs,
        "excluded_generated_outputs": excluded_outputs,
        "scope": ["逐文件 SHA-256 与长度", "路径/扩展名禁止项", "Python 源码 AST 与字面量动态导入",
                  "原生JSON/JSONL所有者字段、旧工程路径及Git远端配置（库UUID不按账号值误判）", "二进制文件名与标准库 ZIP 成员名"],
        "limitations": [
            "未执行候选代码、EDA 或安装器，未验证实际运行依赖与异机兼容。",
            "未反编译或逆向 EXE/DLL/PYD，不能证明二进制内部没有额外模块、路径、账号或行为。",
            "本产品 EXE 和 CPython 原生库只按文件名分类，未验证数字签名或二进制来源。",
            "标准库 ZIP 只列成员名，不分析其中字节码；其他压缩包按未审查而阻止放行。",
            "AST 导入分析不能发现所有反射、别名改写、exec 或二进制扩展中的动态加载；构建依赖声明仅列示，未安装或验证版本。",
            "所有者检查针对明确的原生字段语义；库UUID关联不等于账号，仍不是任意个人信息的完整识别。",
            "文档中的历史来源/排除路径可按明确词语忽略；不把提及未支持 SW/CAD 的文案视为代码泄漏。",
            "pass 只表示本脚本覆盖的规则未发现阻断项，不是安全认证或完整验收通过。",
        ],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True, help="候选根目录；扫描不运行其中任何程序")
    parser.add_argument("--output", type=Path, required=True, help="输出 JSON（包括 SHA-256 manifest 和依赖清单）")
    args = parser.parse_args(argv)
    root = args.root.absolute()
    output = args.output.absolute()
    if not root.is_dir():
        parser.error("--root 必须是存在的候选目录")
    if not STANDARD_MODULES:
        parser.error("需要 Python 3.10+ 的标准库模块名单")
    if output == root or output.is_dir():
        parser.error("--output 必须是 JSON 文件路径")
    result = audit(root, output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": result["status"], "scan_complete": result["scan_complete"], **result["summary"]}, ensure_ascii=False))
    return 2 if not result["scan_complete"] else 1 if result["summary"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
