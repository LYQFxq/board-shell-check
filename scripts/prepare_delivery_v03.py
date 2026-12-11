"""Prepare a local v0.3 delivery using explicit file allowlists; no publication.

Use --plan-only before the final local commit. Actual copying requires a clean
canonical Git checkout and retains its genuine tracked bytes/history unchanged.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import uuid
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
CHAT = ROOT.parents[2]
OUT = CHAT / "outputs/嘉立创板壳校核_20261211_v0.3"
VERSION = "0.3.1"
BLOCKED = {"__pycache__", ".runtime", ".browser-runtime", "private-runtime", "isolated-cwd", "negative-inputs", "research"}
ROOT_FILES = ("run.py", "README.md", "PRODUCT.md", "DESIGN.md", "BoardShell.spec", "build.ps1", "requirements-build.txt", ".gitignore", ".gitattributes")
SCRIPTS = ("regression.py", "regression_v02.py", "regression_stl.py", "package_regression.py", "package_regression_v02.py", "package_regression_stl.py",
           "audit_candidate.py", "make_offset_demo.py", "create_control_board.py", "create_stl_samples.py", "verify_reports.py", "verify_reports_v02.py", "verify_reports_v03.py",
           "render_reports.cjs", "render_reports_v02.cjs", "render_reports_v03.cjs", "prepare_delivery.py", "prepare_delivery_v02.py", "prepare_delivery_v03.py", "finalize_delivery_v03.py", "edit_videos_v02.py", "edit_videos_v03.py", "verify_gui_v03.py", "write_build_info_v03.py", "verify_window_icons_v03.py")
TECH_DOCS = {"规则核对.md", "v0.2数字尺寸与真实性.md", "v0.2原生尺寸对照.md", "v0.2读取适配实测说明.md", "v0.2新增功能与验收表.md"}
EVIDENCE_DIRS = ("v0.3-stl-native-regression", "v0.3-package-clean-regression", "v0.3-legacy-native-regression", "v0.3-ui", "v0.3-gui-reports", "v0.3-report-previews", "v0.3-ui-layout", "v0.3-stl-readonly-preflight")
LEGACY_SUMMARIES = ("v0.2-native-regression/regression-summary.json", "v0.2-package-clean-regression/package-regression-summary.json", "v0.2-report-verification.json")
LOCAL_RECORDING_DIRS = ("recording", "recording-v02", "recording-v03", "recording-v031-final")
FULL_LOCAL_FILES = ("scripts/verify_exe_icon_resources_v03.py", "work/run_automated_final.py")


class DeliveryError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise DeliveryError(message)


def sha(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):
            digest.update(block)
    return digest.hexdigest()


def git(*arguments, cwd=ROOT):
    return subprocess.check_output(["git",*map(str,arguments)],cwd=cwd)


def require_clean_git(root=ROOT):
    require((root/".git").is_dir(),"交付源必须是独立的真实Git仓库目录")
    require(not git("status","--porcelain","--untracked-files=all",cwd=root).strip(),"请先记录真实本地修改，确保Git工作区干净；脚本不会代写提交")
    require(not git("remote",cwd=root).strip(),"本轮不创建或使用远端；源仓库存在远端配置，请先核对")
    require(not (root/".git/index.lock").exists(),"Git仍在写入，请待当前Git操作完成")


def eligible(path, base):
    relative=path.relative_to(base)
    require(not path.is_symlink(),"不复制未核对的符号链接："+relative.as_posix())
    return path.is_file() and not any(part in BLOCKED for part in relative.parts) and path.suffix.lower() not in {".pyc",".pyo"}


def files(base, predicate=None):
    if not base.is_dir():
        return []
    return [path for path in sorted(base.rglob("*")) if eligible(path,base) and (predicate is None or predicate(path))]


def current_doc(path):
    return path.suffix.lower()==".md" and (path.name.startswith("v0.3") or path.name in TECH_DOCS)


def sample_allowed(path):
    return not path.name.startswith("library-discovery") and path.name not in {"native-build.json","assembly-tall-cap.json"}


def source_files():
    selected=[]
    for name in ROOT_FILES:
        require((ROOT/name).is_file(),"缺少项目根文件："+name)
        selected.append(ROOT/name)
    for folder in ("src","tests","licenses"):
        require((ROOT/folder).is_dir(),"缺少独立项目目录："+folder)
        selected.extend(files(ROOT/folder))
    selected.extend(files(ROOT/"samples",sample_allowed))
    for name in SCRIPTS:
        require((ROOT/"scripts"/name).is_file(),"缺少复现辅助脚本："+name)
        selected.append(ROOT/"scripts"/name)
    selected.extend(files(ROOT/"scripts/js"))
    for relative in ("assets/workbench.ico", "assets/BoardShell.manifest"):
        require((ROOT/relative).is_file(),"缺少构建素材："+relative)
        selected.append(ROOT/relative)
    selected.extend(files(ROOT/"docs",current_doc))
    for name in ("LICENSE","LICENSE.md","COPYING"):
        if (ROOT/name).is_file():selected.append(ROOT/name)
    return sorted(set(selected))


def evidence_files():
    base=ROOT/"evidence"
    def safe_evidence(path):
        return path.suffix.lower() in {".json",".txt",".html",".png",".jpg",".jpeg",".svg",".md"} and not any(
            word in path.name.casefold() for word in ("build-log","stdout","stderr","console","command.json"))
    selected=[path for folder in EVIDENCE_DIRS for path in files(base/folder,safe_evidence)]
    for path in sorted(base.glob("v0.3-*")):
        if path.is_file() and path.suffix.lower() in {".json",".txt"} and not any(word in path.name for word in ("build-log","source-audit","stdout","stderr","console")):
            selected.append(path)
    for relative in LEGACY_SUMMARIES:
        if (base/relative).is_file():selected.append(base/relative)
    return sorted(set(selected))


def copy_file(source,target):
    require(source.is_file() and not source.is_symlink(),"复制来源不是已核对的普通文件")
    require(OUT.resolve()==OUT.absolute(),"交付根目录不能是指向其他位置的链接")
    require(target.resolve().is_relative_to(OUT.resolve()),"复制目标必须在固定交付根目录内")
    target.parent.mkdir(parents=True,exist_ok=True)
    require(not target.is_symlink(),"目标不能是符号链接")
    if target.is_file() and source.stat().st_size==target.stat().st_size and sha(source)==sha(target):
        return
    shutil.copy2(source,target)


def add_tree(plan,base,target,predicate=None):
    for source in files(base,predicate):plan[target/source.relative_to(base)]=source


def media_authoring_allowed(path):
    excluded={"models","model","voice-models","venv",".venv","tooling","node_modules","site-packages"}
    return not any(part.casefold() in excluded for part in path.parts) and path.suffix.lower() in {
        ".mp4",".mkv",".mov",".webm",".wav",".mp3",".srt",".ass",".json",".md",".py",".js",".cjs",".png",".jpg",".jpeg",".csv",".txt"}


def plan_files(runtime):
    candidate,full=OUT/"评委候选",OUT/"完整本地项目"
    plan={}
    for source in source_files():
        relative=source.relative_to(ROOT)
        for target in (candidate/"源码",full):plan[target/relative]=source
    for name in ("板壳校核.exe","BoardShellCLI.exe"):
        require((runtime/name).is_file(),"v0.3运行包未构建完整："+name)
        plan[candidate/"Windows本地测试包"/name]=runtime/name
    require((runtime/"_internal").is_dir(),"运行包缺少独立Python/Tk依赖目录")
    for source in sorted((runtime/"_internal").rglob("*")):
        if source.is_file():
            require(not source.is_symlink(),"运行依赖不能是未核对链接")
            plan[candidate/"Windows本地测试包/_internal"/source.relative_to(runtime/"_internal")]=source
    # Documentation/samples are supplied from the source allowlist, not stale
    # copies embedded in an earlier runtime directory.
    for source in source_files():
        relative=source.relative_to(ROOT)
        if relative.parts[0] in {"samples","docs","licenses","assets"} or relative==Path("README.md"):
            plan[candidate/"Windows本地测试包"/relative]=source
    for source in evidence_files():
        relative=source.relative_to(ROOT/"evidence")
        for target in (candidate/"验收证据",candidate/"源码/evidence",candidate/"Windows本地测试包/evidence",full/"evidence"):
            plan[target/relative]=source
    final=ROOT/"evidence/v0.3-video/final"
    for source in files(final,lambda p:p.parent==final and p.suffix.lower() in {".mp4",".srt"} and p.name.startswith(("评审","宣传"))):
        target=candidate/"演示视频" if source.name.startswith("评审") else OUT/"宣传素材"
        plan[target/source.name]=source
    # Work/media and raw video verification data stay only in the full checkout.
    for name in LOCAL_RECORDING_DIRS:
        add_tree(plan,ROOT/"work"/name,full/"work"/name,media_authoring_allowed)
    add_tree(plan,CHAT/"work/recording-v03",full/"work/chat-recording-v03",media_authoring_allowed)
    add_tree(plan,ROOT/"evidence/v0.3-video",full/"evidence/v0.3-video",media_authoring_allowed)
    # Build/recording orchestration and PE/Pillow verification are local
    # development tools only, outside the review candidate's runtime scope.
    for relative in FULL_LOCAL_FILES:
        source=ROOT/relative
        require(source.is_file(),"缺少完整本地开发工具："+relative)
        plan[full/relative]=source
    # Complete every tracked file byte-for-byte, including real historical
    # documents deliberately absent from the current review candidate.
    for raw in git("ls-files","-z").decode("utf-8").split("\0"):
        if raw:
            source=ROOT/raw
            require(source.is_file() and not source.is_symlink(),"Git跟踪文件缺失或为未支持链接："+raw)
            plan[full/raw]=source
    for source in sorted((ROOT/".git").rglob("*")):
        if source.is_file():
            require(not source.is_symlink(),"Git目录含未核对链接")
            plan[full/".git"/source.relative_to(ROOT/".git")]=source
    return plan


def check_readme_links(path):
    text=path.read_text("utf-8")
    for match in re.finditer(r"\]\((?:<([^>]+)>|([^\n)]+))\)",text):
        target=(match.group(1) or match.group(2)).split("#",1)[0]
        if not target or re.match(r"^[a-z][a-z0-9+.-]*:",target,re.I):continue
        target=unquote(target)
        resolved=(path.parent/target).resolve()
        require(resolved.exists(),"README相对链接缺失："+str(path.relative_to(OUT))+" → "+target)


def history_bundle():
    history=OUT/"本地开发记录";history.mkdir(parents=True,exist_ok=True)
    (history/"Git提交记录.txt").write_bytes(git("log","--date=iso-strict","--format=%h %ad %s"))
    bundle=history/"真实本地开发历史.bundle"
    expected={line.split()[1]:line.split()[0] for line in git("show-ref").decode().splitlines()}
    expected["HEAD"]=git("rev-parse","HEAD").decode().strip()
    recreate=not bundle.exists()
    if bundle.exists():
        heads={line.split()[1]:line.split()[0] for line in git("bundle","list-heads",bundle).decode().splitlines()}
        recreate=heads!=expected
        if recreate:copy_file(bundle,history/"历史bundle"/(sha(bundle)+".bundle"))
    if recreate:
        pending=history/("pending-"+uuid.uuid4().hex+".bundle")
        subprocess.run(["git","bundle","create",str(pending),"--all"],cwd=ROOT,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        os.replace(pending,bundle)
    subprocess.run(["git","bundle","verify",str(bundle)],cwd=ROOT,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    return {"filename":bundle.name,"sha256":sha(bundle),"head":expected["HEAD"],"verified":True}


def prepare(runtime=None,plan_only=False):
    runtime=(runtime or ROOT/"dist-v03/BoardShellCheck").resolve()
    plan=plan_files(runtime)
    if plan_only:
        return {"plan_only":True,"copied":False,"files":len(plan),"destination":OUT.name,
                "candidate_files":sum(1 for path in plan if (OUT/"评委候选") in path.parents)}
    require_clean_git()
    for target,source in plan.items():
        require(target.resolve().is_relative_to(OUT.resolve()),"交付计划含越界目标")
    for target,source in sorted(plan.items()):copy_file(source,target)
    bundle=history_bundle()
    for source in files(OUT/"本地开发记录"):
        copy_file(source,OUT/"完整本地项目/work/local-git-history"/source.relative_to(OUT/"本地开发记录"))
    require_clean_git(OUT/"完整本地项目")
    for readme in (OUT/"评委候选/源码/README.md",OUT/"评委候选/Windows本地测试包/README.md"):
        check_readme_links(readme)
    start=OUT/"先打开这里.md"
    start.write_text("# 板壳校核 0.3.1 · 本地交付\n\n"
        "- [Windows使用与复现](评委候选/Windows本地测试包/README.md)\n"
        "- [本地测试程序](评委候选/Windows本地测试包/板壳校核.exe)（保持整个目录完整）\n"
        "- [源项目说明](评委候选/源码/README.md)\n"
        "- [评审视频目录](评委候选/演示视频)\n"
        "- [宣传素材](宣传素材)\n"
        "- [完整本地项目](完整本地项目/README.md)\n\n"
        "仅本地准备，未报名、上传或发布。最终验收结果以同目录的交付完整性检查.json为准；目录准备完成不代表验收已通过。\n",encoding="utf-8")
    candidate_start=OUT/"评委候选/开始使用.md"
    candidate_start.write_text("# 钣金协同工作台 · 板壳校核 0.3.1\n\n先阅读[Windows使用说明](Windows本地测试包/README.md)，或查看[源项目与复现](源码/README.md)。\n\n"
        "[v0.3安装与复现](源码/docs/v0.3安装与复现.md) · [当前候选清单](源码/docs/v0.3提交候选清单.md)\n\n"
        "外部嘉立创EDA须单独安装。本工具只校核明确选取的网格截面、安装孔和有依据的尺寸包络，不是全三维或实体装配验收。\n",encoding="utf-8")
    record={"schema":"board-shell-v03-preparation/1","version":VERSION,"copied":True,"final_acceptance_claimed":False,
            "head":git("rev-parse","HEAD").decode().strip(),"history_bundle":bundle,
            "files":[{"path":target.relative_to(OUT).as_posix(),"sha256":sha(target)} for target in sorted(plan)],
            "generated_files":[start.relative_to(OUT).as_posix(),candidate_start.relative_to(OUT).as_posix()],
            "no_upload_or_publish":True}
    (OUT/"准备文件记录.json").write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return {"copied":True,"files":len(plan),"head":record["head"],"destination":OUT.name,"final_acceptance_claimed":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime",type=Path,default=ROOT/"dist-v03/BoardShellCheck")
    parser.add_argument("--plan-only",action="store_true",help="只生成白名单数量和目标摘要，不复制、压包或写验收")
    args=parser.parse_args()
    print(json.dumps(prepare(args.runtime,args.plan_only),ensure_ascii=False,indent=2))


if __name__=="__main__":main()
