"""Prepare two gated v0.4.0 local archives, never publish or run EDA.

Uses only the Python standard library. Source bytes and saved acceptance records
are read directly; no frozen program, native EDA, browser, Git or media tool is
started. --help performs no filesystem writes. Existing output files are kept.
Default mode requires final GUI acceptance. Only explicit --pending-ui can
produce distinctly labelled archives while user-deferred GUI work remains open.
"""
from __future__ import annotations

import argparse
import binascii
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
from urllib.parse import unquote, urlsplit
import zipfile
from validate_flow_v040 import preset_ids, validate_flow


ROOT = Path(__file__).resolve().parents[1]
CHAT = ROOT.parents[2]
VERSION = "0.4.0"
DEFAULT_OUTPUT = CHAT / "outputs/嘉立创板壳校核_20261213_v0.4.0"
PENDING_OUTPUT = CHAT / "outputs/嘉立创板壳校核_20261213_v0.4.0_待界面验收"
EXECUTABLES = ("板壳校核.exe", "BoardShellCLI.exe")
ROOT_INPUTS = ("run.py", "README.md", "PRODUCT.md", "DESIGN.md", "BoardShell.spec", "build.ps1",
               "requirements-build.txt", ".gitignore", ".gitattributes")
SOURCE_TREES = ("src", "tests", "scripts", "docs", "samples", "assets", "licenses")
ASSOCIATED_DIRS = ("pcb", "sch", "panel", "block", "footprint", "symbol", "device", "library", "libraries")
BLOCKED_PARTS = {"__pycache__", ".git", ".runtime", ".browser-runtime", "private", "private-runtime",
                 "isolated-cwd", "negative-inputs", "node_modules", ".venv", "venv", "temp", "tmp",
                 "recording", "recordings", "qc", "cache", ".pytest_cache"}
MEDIA_SUFFIXES = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".wav", ".mp3", ".ogg", ".flac", ".m4a"}
EVIDENCE_SUFFIXES = {".json", ".md", ".txt", ".html", ".svg", ".png", ".jpg", ".jpeg", ".py"}
TEXT_EVIDENCE_SUFFIXES = {".json", ".md", ".txt", ".html", ".svg"}
ABSOLUTE_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\[^\\\s\"<>]+[\\/]|/(?:Users|home|tmp|mnt|private)/")
WINDOWS_PATH = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\[^\\\s\"<>]+[\\/]")
PUBLIC_URL = re.compile(r"https?://[^\s<>\"']+", re.I)
PROTECTED_PROOF_FIELDS = {"application_source_files", "entry_sha256", "build_inputs", "executables",
                          "input_sha256_before", "input_sha256_after", "source_inputs_before", "source_inputs_after",
                          "mode", "software_version", "version", "native_stages", "status", "case"}
NATIVE_CASES = {"01-normal-binary", "02-normal-ascii", "03-h3-plus2", "04-narrow-right", "05-coarse",
                "06-h3-nonround", "07-boundary-plus0p3", "08-low-lid", "09-bad-opening", "10-missing-height", "11-right-v-notch",
                "12-pillar", "13-rib", "14-rib-tight", "15-rib-clear", "16-rib-unknown",
                "17-dxf-normal", "18-dxf-h3", "19-dxf-edge"}
SHARED_SCRIPTS = {"regression.py", "regression_stl_v033.py", "verify_reports_v02.py",
                  "regression_stl_v032.py", "verify_gui_v032.py",
                  "create_control_board.py", "create_stl_samples.py", "create_notch_sample_v032.py",
                  "make_offset_demo.py", "audit_candidate.py", "package_regression.py",
                  "package_regression_stl.py", "prepare_delivery_v03.py", "finalize_delivery_v03.py",
                  "verify_gui_v03.py", "verify_window_icons_v03.py", "write_build_info_v03.py",
                  "change_hole.js", "create_control_board.js"}
GUI_CASES = {"01-normal", "02-h3", "03-coarse", "04-low", "05-opening", "06-missing", "07-boundary", "08-notch"}
GATE_FILES = {"build": "evidence/v0.4.0-build-info.json",
              "native": "evidence/v0.4.0-native-regression/regression-summary.json",
              "reports": "evidence/v0.4.0-native-report-verification.json",
              "widgets": "evidence/v0.4.0-offline-controls.json",
              "flow": "evidence/v0.4.0-native-controls.json",
              "crosscheck": "evidence/v0.4.0-联动复算.json",
              "icons": "evidence/v0.4.0-exe-icon-resources.json",
              "gui": "evidence/v0.4.0-gui-reports/gui-live-summary.json",
              "acceptance": "evidence/v0.4.0-验收摘要.json"}
UNIT_FILE = "evidence/v0.4.0-单元验证.json"


def gate_files(pending_ui=False):
    files = dict(GATE_FILES)
    if pending_ui:
        files.pop("gui")
        files["unit"] = UNIT_FILE
    return files


class ArchiveError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise ArchiveError(message)


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def ordinary(path):
    return not path.is_symlink() and not getattr(path, "is_junction", lambda: False)()


def local_file(relative, base=ROOT):
    require(isinstance(relative, str) and relative and "\\" not in relative and ":" not in relative,
            "文件记录须使用安全相对路径")
    name = PurePosixPath(relative)
    require(not name.is_absolute() and ".." not in name.parts, "文件记录不能越出项目")
    path = base.joinpath(*name.parts)
    require(path.is_file() and ordinary(path) and path.resolve().is_relative_to(base.resolve()),
            "文件不存在或不是独立本地文件：" + relative)
    return path


def read_json(relative):
    try:
        data = json.loads(local_file(relative).read_text("utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        raise ArchiveError("验收记录不是有效 JSON：" + relative) from exc
    require(isinstance(data, dict), "验收记录须为 JSON 对象：" + relative)
    return data


def samples_match(recorded, current):
    """The source ZIP intentionally omits the complete private preparation set.

    Check both inventories strictly. A changed, new or partially omitted entry
    cannot pass just because the other recorded names still match.
    """
    excluded = {"control-board-family/" + key for key in (
        "library-discovery.json","library-discovery-exact.json",
        "library-discovery-passives.json","native-build.json")}
    excluded.add("control-enclosure/assembly-tall-cap.json")
    return bool(current) and (recorded == current or
            (recorded.keys() - current.keys() == excluded
             and current == {k:v for k,v in recorded.items() if k not in excluded}))


def validate_gates(runtime, pending_ui=False):
    required = gate_files(pending_ui)
    records = {label: read_json(relative) for label, relative in required.items()}
    build, native, acceptance = (records[label] for label in ("build", "native", "acceptance"))
    require(build.get("version") == VERSION and build.get("frozen_cli_version_observed") == VERSION,
            "缺少当前版本构建记录或冻结 CLI 版本不符")
    actual_source = {path.relative_to(ROOT).as_posix(): sha(path) for path in sorted((ROOT / "src").rglob("*"))
                     if path.is_file() and path.suffix in {".py", ".js"}}
    require(actual_source and actual_source == build.get("application_source_files")
            and sha(ROOT / "run.py") == build.get("entry_sha256"), "应用源码已偏离冻结构建；请重新构建并验收")
    inputs = {relative: sha(local_file(relative)) for relative in
              ("BoardShell.spec", "assets/workbench.ico", "assets/BoardShell.manifest")}
    require(inputs == build.get("build_inputs"), "构建输入与当前 spec、图标或 manifest 不一致")
    binaries = {name: sha(local_file(name, runtime)) for name in EXECUTABLES}
    require(all(build.get("executables", {}).get(name) == digest for name, digest in binaries.items()),
            "待打包 EXE 与构建记录不一致")

    cases = native.get("cases", [])
    require(native.get("version") == VERSION and native.get("status") == "completed"
            and native.get("actual_native_cases_completed") == 19 and len(cases) == 19
            and {item.get("case") for item in cases} == NATIVE_CASES, "本轮十九例原生回归尚未完整完成")
    require(native.get("input_files_unchanged") is True and bool(native.get("input_sha256_before"))
            and native.get("input_sha256_before") == native.get("input_sha256_after"), "原生回归未证明输入不变")
    require(all(item.get("actual_native_cli_read") is True and item.get("json_recomputed_equal") is True
                and item.get("status") == item.get("expected_status")
                and item.get("status") in {"pass", "fail", "incomplete"} for item in cases),
            "原生回归缺少真实读取、复算或预期一致证明")
    require(native.get("passed") is True and native["mode"]=="source", "原生回归标记未通过")
    engines = {k:v for k,v in actual_source.items()
               if not Path(k).stem.startswith(("ui","viewport","display","window","review"))}
    require(native["engine_files"]==engines, "用于几何检查的代码已改变，不能沿用旧原生记录")
    files={p.relative_to(ROOT/"samples").as_posix():sha(p) for p in tree_files(ROOT/"samples")}
    require(samples_match(native["input_sha256_before"], files), "原生回归后的样件文件或目录清单发生变化")
    icon = records["icons"]
    require(icon["passed"] and icon["executable_sha256"]==binaries["板壳校核.exe"]
            and icon["all_pe_groups_preserve_original_nine_frames"], "程序图标证据缺失")
    controls = records["widgets"]
    require(controls["version"]==VERSION and controls["passed"] and controls["all_cases_in_one_withdrawn_app"]
            and controls["live_gui_acceptance"] is False and controls["tk_callback_errors"]==0
            and {c["case"] for c in controls["cases"]}==NATIVE_CASES, "缺少独立的离线控件验证")
    validate_flow(records["flow"], actual_source, sha(local_file("scripts/check_native_flow_v040.py")),
                  preset_ids(read_json("samples/cases.json")))
    cross = records["crosscheck"]
    flow_rows = records["flow"]["cases"] + records["flow"]["variants"]
    require(cross.get("passed") is True and cross.get("cli_mode")=="source"
            and cross.get("visible_window_acceptance") is False
            and cross.get("native_controls_summary_sha256")==sha(local_file(required["flow"]))
            and cross.get("cli_summary_sha256")==sha(local_file(required["native"]))
            and cross.get("validator_sha256")==sha(local_file("scripts/crosscheck_controls_v040.py"))
            and cross.get("report_verifier_sha256")==sha(local_file("scripts/verify_reports_v040.py"))
            and set(cross["matching_cases"])==NATIVE_CASES
            and len(set(cross["matching_cases"].values()))==len(NATIVE_CASES)
            and set(cross["matching_cases"].values()).issubset({r["case"] for r in records["flow"]["cases"]})
            and len(cross["reports"])==29 and all(cross["reports"][r["case"]]["recomputed"]
            and cross["reports"][r["case"]]["status"]==r["status"] for r in flow_rows),
            "控件、导出报告与 CLI 交叉复核证据缺失或已过期")
    proof = records["reports"]
    audited = {r["case"]:r for r in proof["reports"]}
    require(proof["passed"] and proof["version"]==VERSION and proof["read_only_report_file_count"]==38
            and set(audited)==NATIVE_CASES and proof["reports_unchanged"], "原生报告复核不完整")
    for item in cases:
        review = audited[item["case"]]
        require(review["full_result_recomputation_equal"] and review["result_status"]==item["status"],
                "报告复算或预期状态不符")
        navigation = review["html"]["navigation"]
        require(navigation["scope_and_f8_order_equal"] and navigation["all_local_links_resolve"]
                and navigation==cross["reports"][cross["matching_cases"][item["case"]]]["navigation"],
                "界面与 CLI 导出报告导航、范围或图示数量不一致")
        for kind in ("json", "html"):
            record = item.get("report_files", {}).get(kind, {})
            name = record.get("filename")
            require(isinstance(name, str) and PurePosixPath(name).name == name, "原生报告文件名无效")
            path = local_file("evidence/v0.4.0-native-regression/" + item["case"] + "/" + name)
            require(sha(path) == record.get("sha256") == review[kind+"_sha256"],
                    "原生报告已偏离回归记录：" + item["case"])

    if pending_ui:
        unit = records["unit"]
        require(unit.get("version") == VERSION and unit.get("passed") is True
                and unit.get("python_tests") == 386 and unit.get("node_tests") == 34 and unit.get("failed")==0
                and unit.get("entry_sha256")==build["entry_sha256"] and unit.get("skipped")==0
                and unit.get("tests") == {p.relative_to(ROOT).as_posix():sha(p) for p in tree_files(ROOT/"tests")}
                and unit.get("application_source_files") == build.get("application_source_files"),
                "待界面验收包仍须具备当前构建对应的 386 项 Python / 34 项 Node 单元验证")
        require(acceptance.get("version") == VERSION and acceptance.get("passed") is False
                and acceptance.get("executables")==binaries and acceptance["final_frozen_gui"]["completed_cases"]==0
                and acceptance.get("status") == "ui-deferred-by-user",
                "待界面验收包必须附用户暂缓界面验收的未通过摘要")
    else:
        gui = records["gui"]
        runtime_record = gui.get("runtime", {})
        cases = gui.get("cases", [])
        require(gui.get("status") == "completed" and gui.get("passed") is True and gui.get("live_read") is True
                and gui.get("completed_case_count") == 8 and len(cases) == 8
                and {item.get("case") for item in cases} == GUI_CASES
                and all(item.get("passed") is True and item.get("live_read") is True for item in cases),
                "本轮八例冻结 GUI 验收尚未完整完成")
        require(runtime_record.get("mode") == "frozen" and runtime_record.get("software_version") == VERSION
                and runtime_record.get("executable_sha256") == binaries["板壳校核.exe"], "GUI 记录不是当前冻结 EXE")
        require(gui.get("source_inputs_unchanged") is True and bool(gui.get("source_inputs_before"))
                and gui.get("source_inputs_before") == gui.get("source_inputs_after")
                and gui.get("old_results_loaded_into_app") is False, "GUI 验收未证明新鲜读取或输入不变")
        require(acceptance.get("version") == VERSION and acceptance.get("passed") is True
                and acceptance.get("current_build_interactive_workflows_verified") is True,
                "尚无本版局部干涉、对比、试算与可见界面验收记录")
    result = {"version": VERSION, "source_matches_build": True, "executables": binaries,
              "withdrawn_native_presets":27, "saved_variants_rechecked":2, "native_control_reads":83,
              "native_cases_completed": 19, "gui_cases_completed": 0 if pending_ui else 8, "inputs_unchanged": True,
              "inputs_unchanged_scope": "native-regression" if pending_ui else "native-and-gui",
              "status": "ui-deferred-by-user" if pending_ui else "accepted-local-update", "pending_ui": pending_ui,
              "gate_sha256": {relative: sha(local_file(relative)) for relative in required.values()}}
    if pending_ui:
        result.update(python_tests=386, node_tests=34)
    return result


def tree_files(base):
    require(base.is_dir() and ordinary(base), "缺少独立目录：" + base.name)
    for directory, folders, names in os.walk(base, followlinks=False):
        parent = Path(directory)
        folders[:] = sorted(name for name in folders if name.casefold() not in BLOCKED_PARTS)
        for name in folders:
            require(ordinary(parent / name), "不复制链接目录：" + (parent / name).relative_to(base).as_posix())
        for name in sorted(names):
            path = parent / name
            require(path.is_file() and ordinary(path) and path.resolve().is_relative_to(base.resolve()),
                    "不复制链接或目录外文件：" + path.relative_to(base).as_posix())
            yield path


def source_allowed(path):
    suffix, name = path.suffix.lower(), path.name.casefold()
    group = path.relative_to(ROOT).parts[0]
    if group=="docs":
        return name.startswith("v0.4.0-") and suffix==".md"
    if group=="scripts" and name not in SHARED_SCRIPTS and not name.endswith(("_v040.py","_v040.ps1")):
        return False
    return suffix not in MEDIA_SUFFIXES | {".pyc", ".pyo", ".log", ".zip", ".exe"} and not (
        name.startswith("library-discovery") or name in {"native-build.json", "assembly-tall-cap.json"}
        or name.startswith("official-") and suffix in {".html", ".txt"})


def candidate_json(data):
    """Redact local diagnostic paths in a candidate copy; never alter canonical JSON.

    HTTP(S) URLs, including /home or /tmp URL paths, and relative project/report
    paths are preserved. Numeric values, flags, geometry and proof hashes retain
    their values. Whole local path values become basenames, so source_path still
    identifies the relevant icon/program without exposing its user directories.
    """
    changes = 0

    def safe_text(value):
        nonlocal changes
        stripped = value.strip()
        try:
            parsed = urlsplit(stripped)
        except ValueError:
            parsed = None
        if parsed is not None and parsed.scheme.lower() in {"http", "https"} and parsed.netloc and PUBLIC_URL.fullmatch(stripped):
            return value
        basename = None
        if parsed is not None and parsed.scheme.lower() == "file":
            basename = PurePosixPath(unquote(parsed.path).replace("\\", "/")).name
        elif re.match(r"^[A-Za-z]:[\\/]", stripped) or stripped.startswith("\\\\"):
            basename = PureWindowsPath(stripped).name
        elif stripped.startswith("/"):
            basename = PurePosixPath(stripped).name
        if basename is not None:
            changes += 1
            return basename or "[本机绝对路径已省略]"
        # Diagnostic prose can contain a local path as part of an error. Remove
        # public URLs before looking for those paths, avoiding URL /home damage.
        prose = PUBLIC_URL.sub("", value)
        if WINDOWS_PATH.search(prose) or re.search(r"(?<![A-Za-z0-9:])/(?:Users|home|tmp|mnt|private)/", prose):
            changes += 1
            return "[含本机绝对路径的诊断文字已省略]"
        return value

    def clean(value):
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                safe_key = safe_text(key)
                require(safe_key not in result, "脱敏后的诊断键名冲突，请先整理分享证据")
                result[safe_key] = clean(item)
            return result
        if isinstance(value, list):
            return [clean(item) for item in value]
        return safe_text(value) if isinstance(value, str) else value

    def numeric_signature(value):
        if isinstance(value, dict):
            return [item for child in value.values() for item in numeric_signature(child)]
        if isinstance(value, list):
            return [item for child in value for item in numeric_signature(child)]
        return [(type(value).__name__, value)] if isinstance(value, (int, float, bool)) else []

    def proof_fields(value, location=()):
        result = []
        if isinstance(value, dict):
            for key, child in value.items():
                pointer = location + (key,)
                if key in PROTECTED_PROOF_FIELDS or key == "sha256" or key.endswith("_sha256"):
                    result.append((pointer, child))
                else:
                    result.extend(proof_fields(child, pointer))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                result.extend(proof_fields(child, location + (index,)))
        return result

    candidate = clean(data)
    require(numeric_signature(candidate) == numeric_signature(data), "候选证据不得改变几何数值或布尔验收标志")
    require(proof_fields(candidate) == proof_fields(data), "候选证据不得改变版本、运行模式、原生阶段、输入或 EXE 指纹")
    return candidate, changes


def evidence_files(pending_ui=False):
    selected, excluded, overrides, redactions = [], [], {}, []
    for entry in sorted((ROOT / "evidence").glob("v0.4.0-*")):
        candidates = tree_files(entry) if entry.is_dir() else [entry]
        for path in candidates:
            relative, name = path.relative_to(ROOT).as_posix(), path.name.casefold()
            reason = None
            if pending_ui and (any(marker in entry.name.casefold() for marker in ("gui", "-ui", "video", "capture", "take2"))
                               or any("take2" in part.casefold() for part in path.parts)):
                reason = "界面验收由用户暂缓，中间 GUI/截图/录像不能作为最终通过证据"
            elif path.suffix.lower() not in EVIDENCE_SUFFIXES or any("video" in part.casefold() for part in path.parts):
                reason = "媒体、未知类型或视频工作数据不属于本次本地更新包"
            elif any(word in name for word in ("build-log", "stdout", "stderr", "console", "command.json")):
                reason = "原始运行日志或命令记录不进入分享包"
            elif path.suffix.lower() == ".json":
                try:
                    raw_bytes = path.read_bytes()
                    canonical = json.loads(raw_bytes.decode("utf-8-sig"))
                except (ValueError, UnicodeError, OSError):
                    reason = "无法作为有效 JSON 分享证据核对"
                else:
                    candidate, count = candidate_json(canonical)
                    if count:
                        payload = (json.dumps(candidate, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
                        overrides[path] = payload
                        redactions.append({"file": relative, "canonical_raw_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                                           "candidate_sha256": hashlib.sha256(payload).hexdigest(),
                                           "local_path_values_redacted": count,
                                           "numeric_geometry_and_flags_unchanged": True,
                                           "runtime_native_and_input_proof_fields_unchanged": True})
            elif path.suffix.lower() in TEXT_EVIDENCE_SUFFIXES:
                try:
                    text = path.read_text("utf-8-sig")
                except (UnicodeError, OSError):
                    reason = "无法作为 UTF-8 分享证据核对"
                else:
                    if ABSOLUTE_PATH.search(PUBLIC_URL.sub("", text)):
                        reason = "包含本机绝对路径的诊断记录不进入分享包"
            if reason:
                excluded.append({"file": relative, "reason": reason})
            else:
                require(path.is_file() and ordinary(path), "证据必须为普通本地文件：" + relative)
                selected.append(path)
    require(set(gate_files(pending_ui).values()).issubset({path.relative_to(ROOT).as_posix() for path in selected}),
            "必需验收记录不是可归档 JSON；请核对本轮正式摘要")
    return selected, excluded, overrides, redactions


def verify_native_samples(files, base):
    chosen = set(files)
    projects = [path for path in files if path.suffix.lower() == ".eprj3"]
    require(projects, "样件目录缺少原生 .eprj3 工程")
    for project in projects:
        require(any((project.parent / "pcb").glob("*.epcb2")), "原生样件缺少关联 PCB：" + project.relative_to(base).as_posix())
        for dirname in ASSOCIATED_DIRS:
            folder = project.parent / dirname
            if folder.is_dir():
                associated = set(tree_files(folder))
                require(associated.issubset(chosen), "原生工程关联文件未完整纳入：" + project.relative_to(base).as_posix())
        for pattern in ("*.efoo", "*.efoo2", "*.esym", "*.esym2", "*.edev", "*.edevice"):
            require(set(project.parent.glob(pattern)).issubset(chosen), "原生工程本地库未完整纳入")


def windows_readme(pending_ui=False):
    badge = " · 待界面验收" if pending_ui else ""
    status = ("当前是本地待界面验收版。未完成最终可见界面、录屏与宣传短版复验。"
              if pending_ui else "本轮界面验收结果以配套证据为准。")
    warmup = ("# 钣金协同工作台 · 板壳校核 " + VERSION + badge + "\n\n" + status +
              " 本包只用于本地复测，未上传或提交。\n\n")
    return (warmup + local_file("docs/v0.4.0-使用与复现.md").read_text("utf-8-sig")).encode("utf-8-sig")


def runtime_sample(name):
    """Only actual sample application inputs belong in the ready-to-run package."""
    p=PurePosixPath(name)
    return (name=="cases.json" or p.suffix.lower() in
            {".epcb2",".eprj3",".epan2",".esch2",".ecfg",".stl",".dxf"}
            or (p.parent.as_posix()=="control-enclosure" and p.name.startswith("assembly-") and p.suffix==".json"))


def include_case_runner(plan,prefix):
    records = []
    for item in read_json(GATE_FILES["native"])["cases"]:
        key=item["case"]
        path="evidence/v0.4.0-native-regression/"+key+"/"
        config=local_file(path+"config.json")
        report=read_json(path+"检查结果.json")
        require(read_json(path+"config.json")=={k:v for k,v in report["config"].items() if k!="assembly"},
                "复测配置与实际读取不一致")
        for k in ("project","mechanical","assembly"):
            require(not item[k] or prefix+"samples/"+item[k] in plan, "缺少复测输入文件")
        plan[prefix+"复现参数/"+key+".json"]=config
        records.append({**{k:item[k] for k in ("case","project","mechanical","assembly","pcb_id","expected_status")},
                        "number":int(key[:2]),"config_sha256":sha(config)})
    index={"version":VERSION,"cases":records}
    plan[prefix+"复现参数/工况清单.json"]=(json.dumps(index,ensure_ascii=False,indent=2)+"\n").encode("utf-8")
    plan[prefix+"复测样件.ps1"]=local_file("scripts/rerun_case_v040.ps1")
    presets=read_json("samples/cases.json")["cases"]
    require(len({c["id"] for c in presets})==len(presets)==24, "演示预设编号异常")
    for c in presets:
        for k in ("project","dxf","stl","assembly"):
            if c.get(k):
                require(prefix+c[k] in plan,"本地预设缺少依赖 "+c[k])
        if c.get("assembly"):
            spec=read_json(c["assembly"])
            for wall in spec["walls"]:
                name=PurePosixPath(c["assembly"]).parent/wall["openings_dxf"]
                require(prefix+name.as_posix() in plan, "预设侧板缺失")


def make_plans(runtime, pending_ui=False):
    source = [local_file(name) for name in ROOT_INPUTS]
    for folder in SOURCE_TREES:
        source.extend(path for path in tree_files(ROOT / folder) if source_allowed(path))
    for name in ("LICENSE", "LICENSE.md", "COPYING"):
        if (ROOT / name).is_file():
            source.append(local_file(name))
    proof, excluded, candidate_overrides, redactions = evidence_files(pending_ui)
    source.extend(proof)
    source = sorted(set(source))
    verify_native_samples([path for path in source if path.is_relative_to(ROOT / "samples")], ROOT)
    allowed = set(EXECUTABLES) | {"_internal", "samples", "assets", "licenses", "README.md"}
    require(all(entry.name in allowed or entry.name.casefold() in BLOCKED_PARTS for entry in runtime.iterdir()),
            "运行包存在未审查的顶层内容，请先核对")
    require(all((runtime / folder).is_dir() for folder in ("_internal", "samples", "assets", "licenses")),
            "运行包缺少独立依赖、样件、图标或许可证")
    windows = [path for path in tree_files(runtime) if path.name != "README.md" or path.parent != runtime]
    verify_native_samples([path for path in windows if path.is_relative_to(runtime / "samples")], runtime)
    expected_samples = {path.relative_to(ROOT / "samples").as_posix(): sha(path) for path in source
                        if path.is_relative_to(ROOT / "samples")}
    actual_samples = {path.relative_to(runtime / "samples").as_posix(): sha(path) for path in windows
                      if path.is_relative_to(runtime / "samples")}
    require(actual_samples == expected_samples, "运行包样件与独立源项目不同；请更新构建附带样件")
    windows = [p for p in windows if not p.is_relative_to(runtime/"samples")
               or runtime_sample(p.relative_to(runtime/"samples").as_posix())]
    verify_native_samples([p for p in windows if p.is_relative_to(runtime/"samples")],runtime)
    suffix = "_待界面验收" if pending_ui else ""
    windows_prefix, source_prefix = "Windows本地测试包" + suffix + "/", "源码与本轮验收" + suffix + "/"
    windows = {windows_prefix + path.relative_to(runtime).as_posix(): path for path in windows}
    windows[windows_prefix + ("README_待界面验收.md" if pending_ui else "README.md")] = windows_readme(pending_ui)
    include_case_runner(windows,windows_prefix)
    source = {source_prefix + path.relative_to(ROOT).as_posix(): candidate_overrides.get(path, path) for path in source}
    if pending_ui:
        source[source_prefix + "README_待界面验收.md"] = ("# 板壳校核 0.4.0 源码与本轮验收 · 待界面验收\n\n"
            "先读 README.md 和 docs/v0.4.0-使用与复现.md。单元验证、19 例原生回归、27 项预设及两次另存重检已完成。可见界面与媒体验收暂缓，整体验收 passed=false。\n\n"
            "本轮状态以 evidence/v0.4.0-验收摘要.json 为准。可见窗口 8 个核心工况仍待检查。原生读取、隐藏控件、报告与软件包各有独立证据。\n\n"
            "README.md 保留为源码构建输入及开发说明；当前交付状态优先看本入口和本轮验收摘要。原始验收 JSON 不改，分享候选只脱敏本机路径，保留数值与指纹。\n").encode("utf-8")
    return {"Windows本地测试包": windows, "源码与本轮验收": source}, excluded, redactions


def payload_record(value):
    digest, crc, size = hashlib.sha256(), 0, 0
    if isinstance(value, bytes):
        blocks = (value,)
    else:
        stream = value.open("rb")
        blocks = iter(lambda: stream.read(1024 * 1024), b"")
    try:
        for block in blocks:
            digest.update(block)
            crc = binascii.crc32(block, crc)
            size += len(block)
    finally:
        if not isinstance(value, bytes):
            stream.close()
    return {"bytes": size, "sha256": digest.hexdigest(), "crc32": f"{crc & 0xffffffff:08x}"}


def write_and_verify_zip(target, plan):
    names = sorted(plan)
    require(len({name.casefold() for name in names}) == len(names), "Windows ZIP 成员名大小写冲突")
    expected = {}
    for name in names:
        require(not PurePosixPath(name).is_absolute() and ".." not in PurePosixPath(name).parts
                and ":" not in name and "\\" not in name, "ZIP 成员名不是安全相对路径")
        expected[name] = payload_record(plan[name])
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for name in names:
            value = plan[name]
            info = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            info.compress_type, info.create_system, info.external_attr = zipfile.ZIP_DEFLATED, 3, 0o100644 << 16
            info.file_size = expected[name]["bytes"]
            with archive.open(info, "w", force_zip64=True) as output:
                if isinstance(value, bytes):
                    output.write(value)
                else:
                    with value.open("rb") as stream:
                        for block in iter(lambda: stream.read(1024 * 1024), b""):
                            output.write(block)
    observed = []
    with zipfile.ZipFile(target, "r") as archive:
        members = archive.infolist()
        require([info.filename for info in members] == names, "ZIP 成员数量、顺序或文件名不符")
        for info in members:
            digest, crc, size = hashlib.sha256(), 0, 0
            with archive.open(info, "r") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
                    crc = binascii.crc32(block, crc)
                    size += len(block)
            actual = {"bytes": size, "sha256": digest.hexdigest(), "crc32": f"{crc & 0xffffffff:08x}"}
            require(actual == expected[info.filename] and info.file_size == size and info.CRC == crc & 0xffffffff,
                    "ZIP 逐成员 SHA256 或 CRC 校验失败：" + info.filename)
            observed.append({"member": info.filename, **actual})
    require(all(payload_record(plan[name]) == expected[name] for name in names), "打包期间源文件发生变化")
    return {"filename": target.name, "bytes": target.stat().st_size, "sha256": sha(target),
            "member_count": len(observed), "passed": True, "members": observed}


def write_json_exclusive(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description="校验本轮记录后生成两个 v0.4.0 本地更新 ZIP；不启动 EDA、不联网、不上传。")
    parser.add_argument("--output", type=Path, help="输出目录；默认严格版目录，--pending-ui 使用独立待验目录；相对路径按独立源项目解析")
    parser.add_argument("--runtime", type=Path, default=ROOT / "dist-v040/BoardShellCheck", help="待核验的冻结运行包目录")
    parser.add_argument("--pending-ui", action="store_true", help="明确生成待界面验收包；仍要求构建/19例原生/386+34单元通过及用户暂缓摘要，不代表最终通过")
    args = parser.parse_args()
    selected_output = args.output or (PENDING_OUTPUT if args.pending_ui else DEFAULT_OUTPUT)
    output = (selected_output if selected_output.is_absolute() else ROOT / selected_output).absolute()
    runtime = (args.runtime if args.runtime.is_absolute() else ROOT / args.runtime).resolve()
    require(ordinary(output) and output.resolve() == output, "输出目录不能为链接或含未归一化父路径")
    require(not output.is_relative_to(ROOT), "输出目录须位于源码项目之外，防止递归归档")
    gates = validate_gates(runtime, args.pending_ui)
    plans, excluded, redactions = make_plans(runtime, args.pending_ui)
    suffix = "_待界面验收" if args.pending_ui else ""
    zip_names = {label: f"板壳校核_v{VERSION}_{label}{suffix}.zip" for label in plans}
    metadata_names = (f"文件SHA256清单{suffix}.json", f"压缩包逐成员核验{suffix}.json", f"打包说明{suffix}.md")
    require(not any((output / name).exists() for name in (*zip_names.values(), *metadata_names)),
            "输出文件已存在；不会覆盖。请保留原包并选择新的 --output 目录")
    output.mkdir(parents=True, exist_ok=True)
    archives = [write_and_verify_zip(output / zip_names[label], plan) for label, plan in plans.items()]
    require(validate_gates(runtime, args.pending_ui) == gates, "打包期间构建或验收门槛文件发生变化")
    require(all(sha(local_file(item["file"])) == item["canonical_raw_sha256"] for item in redactions),
            "打包期间候选脱敏副本的原始验收记录发生变化")
    manifest = {"schema": "board-shell-local-update-manifest/1", "version": VERSION,
                "local_only": True, "status": gates["status"], "pending_ui": args.pending_ui,
                "overall_acceptance_passed": not args.pending_ui,
                "gates": gates, "archives": archives, "excluded_evidence": excluded,
                "candidate_json_redactions": redactions, "canonical_evidence_modified": False,
                "manifest_is_external": True, "manifest_and_verification_do_not_hash_themselves": True,
                "excluded_directory_names": sorted(BLOCKED_PARTS),
                "old_media_included": False, "v040_media_claimed_updated": False}
    write_json_exclusive(output / metadata_names[0], manifest)
    verification = {"schema": "board-shell-local-update-zip-verification/1", "version": VERSION,
                    "passed": True, "method": "Every ZIP member streamed back; SHA256, CRC32, size and exact member set compared to source plan",
                    "status": gates["status"], "pending_ui": args.pending_ui, "overall_acceptance_passed": not args.pending_ui,
                    "archives": [{key: value for key, value in item.items() if key != "members"} for item in archives],
                    "total_members_verified": sum(item["member_count"] for item in archives),
                    "source_unchanged_during_packaging": True, "gates_unchanged_during_packaging": True,
                    "clean_extraction_and_launch_checked_by_this_script": False,
                    "native_or_gui_operations_started_by_this_script": False,
                    "media_included": False}
    verification["canonical_evidence_modified"] = False
    verification["candidate_json_redaction_count"] = len(redactions)
    write_json_exclusive(output / metadata_names[1], verification)
    readme_name = "README_待界面验收.md" if args.pending_ui else "README.md"
    acceptance_note = ("**待界面验收。** 本版已完成下列本地技术复核。可见窗口、评审录屏与宣传短版仍待验收。\n\n" if args.pending_ui else "")
    evidence_note = ("已核对构建指纹、386 项 Python 与 34 项 Node 测试、19 例原生回归。隐藏控件另走完 27 项真实预设与 2 次试算重检。可见界面核心 8 例待验。" if args.pending_ui else "已核对原生 19 例、冻结 GUI 8 例记录及当前源码/EXE 指纹。")
    with (output / metadata_names[2]).open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(f"""# 板壳校核 {VERSION} 本地更新文件{suffix}

{acceptance_note}\
本目录只供本地复测。未报名、上传、提交或发布。压缩包不含旧视频、桌面截图、用户配置和运行日志。

## 运行软件

如果旁边已有“直接运行”目录，可在其中找到“板壳校核.exe”。需要换目录时，将 **{zip_names['Windows本地测试包']}** 完整解压至 D 盘独立目录。按包内 {readme_name} 选择已安装的嘉立创 EDA 专业版和原创样件。

## 查看源码与证据

**{zip_names['源码与本轮验收']}** 包含独立源码、构建输入、原生工程与关联文件、机械样件和验证记录。先看 README.md 及 evidence/v0.4.0-验收摘要.json。原始诊断日志仅留在开发目录。

- **{metadata_names[0]}** 记录两个 ZIP 的 SHA-256 和每个文件的相对路径、大小、SHA-256、CRC32。
- **{metadata_names[1]}** 记录压缩后逐文件读回的结果。其中 passed 只表示压缩包完整。{evidence_note}
- **干净解压与冻结复验.json** 在完成解压和独立运行复核后另行生成，记录命令行与源码的比较。若该记录缺失，请将这一步视为待验。

当前版检查二维几何和给定平面形状、高度范围组成的静态包络。实物试装、制造放行与异机兼容均须另行验证。
""")
    print(json.dumps({"version": VERSION, "local_only": True, "status": gates["status"], "pending_ui": args.pending_ui, "output": str(output),
                      "archives": [{key: value for key, value in item.items() if key != "members"} for item in archives],
                      "total_members_verified": verification["total_members_verified"]}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ArchiveError, KeyError, OSError, zipfile.BadZipFile) as exc:
        raise SystemExit("本地更新归档未完成：" + str(exc))
