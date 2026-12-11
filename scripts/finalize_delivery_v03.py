"""Gate, assemble, audit and archive the local v0.3 delivery. Never publishes.

Missing/failed evidence stops before copying. No Git add/commit, EDA, recording,
audio generation, deployment or remote operation is performed by this script.
"""
from __future__ import annotations
import argparse
from datetime import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("local_v03_delivery_preparation",ROOT/"scripts/prepare_delivery_v03.py")
prep=importlib.util.module_from_spec(spec)
spec.loader.exec_module(prep)
OUT,VERSION=prep.OUT,prep.VERSION
require,sha=prep.require,prep.sha
EXECUTABLES=("板壳校核.exe","BoardShellCLI.exe")
GUI_CASES={"01-normal":"01-normal-binary","02-h3":"03-h3-plus2","03-coarse":"05-coarse",
           "04-low":"08-low-lid","05-opening":"09-bad-opening","06-missing":"10-missing-height"}


def read_json(path,label):
    require(path.is_file(),label+"证据缺失："+path.name)
    value=json.loads(path.read_text("utf-8-sig"))
    require(isinstance(value,dict),label+"证据必须为JSON对象")
    return value


def validate_record_flags(native,package,report,gui,build,video):
    cases=native.get("cases",[])
    require(native.get("status")=="completed" and native.get("actual_native_cases_completed")==10 and len(cases)==10,"十例真实原生回归尚未完成")
    require(native.get("input_files_unchanged") is True,"原生回归未证明输入保持不变")
    require(all(item.get("actual_native_cli_read") is True and item.get("json_recomputed_equal") is True
        and item.get("status")==item.get("expected_status") and item.get("status") in {"pass","fail","incomplete"} for item in cases),"原生工况缺少真实读取、复算或预期一致记录")
    if "passed" in native:require(native["passed"] is True,"原生回归标记为未通过")
    labels={item["case"] for item in cases}
    require(len(labels)==10,"原生工况编号重复")
    require(package.get("passed") is True and package.get("version")==VERSION and len(package.get("cases",[]))==10,"十例0.3包体回归尚未通过")
    require({item.get("case") for item in package["cases"]}==labels,"包体与原生工况集合不一致")
    require(all(item.get("actual_frozen_exe_native_read") is True and item.get("json_recomputed_equal") is True
        and item.get("matches_source_native_numeric_result") is True and item.get("explicit_pairs_preserved") is True for item in package["cases"]),"包体缺少实际读取/精确复算/配对保留证明")
    require(all(package.get(key) is True for key in ("input_files_unchanged","original_samples_unchanged","original_runtime_unchanged","copied_runtime_unchanged","native_source_reports_unchanged")),"包体回归的源或复制输入/运行包/来源报告发生变化")
    require(report.get("passed") is True and report.get("reports_unchanged") is True and len(report.get("reports",[]))==10,"十份原生报告核查尚未通过")
    require({item.get("case") for item in report["reports"]}==labels and all(item.get("full_result_recomputation_equal") is True for item in report["reports"]),"报告工况集合或全对象复算记录不一致")
    require(gui.get("passed") is True and gui.get("version")==VERSION and gui.get("same_host") is True and bool(gui.get("cases")),"当前版本真实GUI验收尚未通过")
    require(build.get("version")==VERSION and bool(build.get("application_source_files")) and bool(build.get("entry_sha256")),"缺少当前构建的源文件指纹")
    visual=video.get("manual_visual_review")
    require(video.get("technical_checks_passed") is True and isinstance(visual,dict) and visual.get("passed") is True,"成片技术检查或实际视觉复核尚未通过")
    require(video.get("input_media_unchanged") is True and video.get("no_synthetic_ui") is True,"视频缺少真实界面与原片未变记录")
    jobs=video.get("jobs",[])
    require({job.get("id") for job in jobs}=={"review","promo"},"缺少评审与宣传两份成片的技术记录")
    return labels


def verify_file_record(base,record,label):
    require(isinstance(record,dict),label+"缺少文件指纹")
    name=record.get("filename")
    require(isinstance(name,str) and name and Path(name).name==name and "/" not in name and "\\" not in name and ":" not in name,label+"须使用独立文件名")
    file=base/name
    require(file.is_file() and not file.is_symlink() and sha(file)==record.get("sha256"),label+"文件与已检查的SHA256不同")
    return file


def validate_gui_report_flags(record):
    require(record.get("version")==VERSION and record.get("passed") is True
        and record.get("all_six_gui_reports_verified") is True
        and record.get("report_files_unchanged") is True,"六份当前GUI导出报告尚未完整核查")
    reports=record.get("reports",[])
    require(len(reports)==6 and {item.get("case") for item in reports}==set(GUI_CASES),"GUI导出报告核查缺少完整六工况")
    fields=("passed","whole_gui_result_recomputed_equal","whole_native_result_recomputed_equal",
            "native_numeric_result_exactly_equal","input_sources_equal","geometry_and_coverage_equal",
            "configuration_equal_after_documented_ui_metadata_normalization")
    require(all(item.get("native_case")==GUI_CASES[item["case"]] and all(item.get(field) is True for field in fields)
        for item in reports),"GUI报告缺少全对象复算、来源、配对或原生数字一致记录")


def validate_gates(args):
    paths={"native":args.native_summary,"package":args.package_summary,"report":args.report_verification,
           "gui":args.gui_acceptance,"gui_reports":args.gui_report_verification,"build":args.build_info,"video":args.video_verification}
    data={key:read_json(path,key) for key,path in paths.items()}
    native,package,report,gui,build,video=(data[key] for key in ("native","package","report","gui","build","video"))
    labels=validate_record_flags(native,package,report,gui,build,video)
    validate_gui_report_flags(data["gui_reports"])
    for item in data["gui_reports"]["reports"]:
        folder=args.gui_report_verification.parent/"v0.3-gui-reports"/item["case"]
        baseline=args.native_summary.parent/item["native_case"]/"检查结果.json"
        require(sha(folder/"检查结果.json")==item.get("json_sha256")
            and sha(folder/"检查报告.html")==item.get("html_sha256")
            and sha(baseline)==item.get("native_json_sha256"),"已核查的GUI导出或原生基准报告发生变化："+item["case"])
    actual_source={path.relative_to(ROOT).as_posix():sha(path) for path in sorted((ROOT/"src").rglob("*")) if path.is_file() and path.suffix in {".py",".js"}}
    require(actual_source==build["application_source_files"] and sha(ROOT/"run.py")==build["entry_sha256"],"当前应用源码与实际构建指纹不一致，必须重新构建及验收")
    expected_build_inputs={relative:sha(ROOT/relative) for relative in ("BoardShell.spec","assets/workbench.ico","assets/BoardShell.manifest")}
    require(build.get("build_inputs")==expected_build_inputs,"构建spec或Logo与实际构建输入指纹不一致")
    actual_exe={name:sha(args.runtime/name) for name in EXECUTABLES if (args.runtime/name).is_file()}
    require(len(actual_exe)==2 and all(build.get("executables",{}).get(name)==digest for name,digest in actual_exe.items()),"运行EXE与构建记录不一致")
    require(all(gui.get("executables",{}).get(name)==digest for name,digest in actual_exe.items()),"EXE与真实GUI验收字节不一致")
    require(package.get("executable",{}).get("sha256")==actual_exe["BoardShellCLI.exe"],"CLI与干净目录回归所测字节不一致")
    commit=build.get("implementation_commit")
    require(isinstance(commit,str) and bool(commit),"构建记录缺少真实实现提交")
    subprocess.run(["git","merge-base","--is-ancestor",commit,"HEAD"],cwd=ROOT,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    for item in package["cases"]:
        file=args.native_summary.parent/item["case"]/"检查结果.json"
        require(sha(file)==item.get("source_report_sha256"),"包体所比对的原生来源报告已变化："+item["case"])
        require(str(read_json(file,"原生报告").get("software","")).endswith(VERSION),"原生来源报告不是当前补丁版本："+item["case"])
    for item in report["reports"]:
        folder=args.native_summary.parent/item["case"]
        require(sha(folder/"检查结果.json")==item.get("json_sha256") and sha(folder/"检查报告.html")==item.get("html_sha256"),"已核查的原生JSON/HTML报告已变化："+item["case"])
    media=[]
    for job in video["jobs"]:
        movie=verify_file_record(args.video_verification.parent,job.get("narrated_video"),job["id"]+"成片")
        prefix="评审" if job["id"]=="review" else "宣传"
        require(movie.name.startswith(prefix) and movie.suffix.lower()==".mp4","成片文件名须明确区分评审与宣传")
        media.append({"job":job["id"],"filename":movie.name,"sha256":sha(movie)})
        require(bool(job.get("subtitles")),job["id"]+"缺少已验证字幕")
        for record in job["subtitles"]:
            file=verify_file_record(args.video_verification.parent,record,job["id"]+"字幕")
            require(file.suffix.lower()==".srt" and file.name.startswith(prefix),"字幕名称或类型不符合当前成片")
            media.append({"job":job["id"],"filename":file.name,"sha256":sha(file)})
        if job.get("silent_video"):
            file=verify_file_record(args.video_verification.parent,job["silent_video"],job["id"]+"无声成片")
            require(file.name.startswith(prefix),"无声成片名称不符")
            media.append({"job":job["id"],"filename":file.name,"sha256":sha(file)})
    return {"paths":paths,"data":data,"executables":actual_exe,"application_source_files":actual_source,
            "media":media,"labels":sorted(labels),"evidence_sha256":{key:sha(path) for key,path in paths.items()}}


def archive(folder,output):
    sources={path.relative_to(folder.parent).as_posix():path for path in sorted(folder.rglob("*")) if path.is_file()}
    require(bool(sources),"不能打包空目录："+folder.name)
    if not output.exists():
        with zipfile.ZipFile(output,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=True) as zipped:
            for name,path in sources.items():
                require(not path.is_symlink(),"压缩包来源含未核对链接")
                kind=zipfile.ZIP_STORED if path.suffix.lower() in {".mp4",".wav",".png",".jpg",".zip",".bundle"} else zipfile.ZIP_DEFLATED
                zipped.write(path,name,compress_type=kind)
    with zipfile.ZipFile(output) as zipped:
        require(zipped.testzip() is None,"ZIP CRC验证失败："+output.name)
        require(len(zipped.namelist())==len(sources) and set(zipped.namelist())==set(sources),"已有ZIP成员与当前文件不同；请保留旧产物后处理该ZIP："+output.name)
        for name,path in sources.items():
            digest=hashlib.sha256()
            with zipped.open(name) as stream:
                for block in iter(lambda:stream.read(1024*1024),b""):digest.update(block)
            require(digest.hexdigest()==sha(path),"ZIP解压字节与当前文件不同："+name)
    return {"filename":output.name,"bytes":output.stat().st_size,"sha256":sha(output),"members":len(sources),"zip_crc_and_decompressed_sha256_match":True}


def run(args):
    proof=validate_gates(args)
    prep.require_clean_git()
    if args.check_only:
        print(json.dumps({"gates_passed":True,"copied":False,"archived":False,"native_cases":len(proof["labels"]),"executables":proof["executables"]},ensure_ascii=False,indent=2))
        return
    OUT.mkdir(parents=True,exist_ok=True)
    integrity_path=OUT/"交付完整性检查.json"
    if integrity_path.is_file():
        prep.copy_file(integrity_path,OUT/"本地开发记录/历史完整性"/(sha(integrity_path)+".json"))
    integrity_path.write_text(json.dumps({"schema":"board-shell-v03-delivery-integrity/1","version":VERSION,"passed":False,
        "status":"finalizing-local-files-not-yet-accepted","checked_local":datetime.now().astimezone().isoformat(timespec="seconds")},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    prep.prepare(args.runtime)
    candidate,full=OUT/"评委候选",OUT/"完整本地项目"
    # Sanitized video evidence exposes no raw source paths or uncut footage.
    video_summary={"schema":"board-shell-v03-video-release-evidence/1","technical_checks_passed":True,
        "manual_visual_review":{"passed":True},"source_manifest_sha256":proof["evidence_sha256"]["video"],
        "no_synthetic_ui":True,"input_media_unchanged":True,"media":proof["media"],
        "scope":"Technical decode and actual selected-frame visual review; subjective listening not claimed"}
    video_path=candidate/"验收证据/v0.3-video-verification.json"
    video_path.parent.mkdir(parents=True,exist_ok=True)
    video_path.write_text(json.dumps(video_summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    plan=prep.plan_files(args.runtime)
    expected={path.relative_to(candidate).as_posix() for path in plan if candidate in path.parents}
    expected.update({"开始使用.md","验收证据/v0.3-video-verification.json","文件清单.json"})
    actual={path.relative_to(candidate).as_posix() for path in candidate.rglob("*") if path.is_file()}
    require(actual<=expected,"候选出现白名单之外的遗留文件："+", ".join(sorted(actual-expected)[:8]))
    for name,digest in proof["executables"].items():require(sha(candidate/"Windows本地测试包"/name)==digest,"候选EXE复制后与实测字节不一致")
    for item in proof["media"]:
        base=candidate/"演示视频" if item["job"]=="review" else OUT/"宣传素材"
        require((base/item["filename"]).is_file() and sha(base/item["filename"])==item["sha256"],"交付成片或字幕与已验证字节不一致")
    approved_media={candidate/"演示视频"/item["filename"] for item in proof["media"] if item["job"]=="review"}
    require(all(path in approved_media for path in candidate.rglob("*") if path.is_file() and path.suffix.lower() in {".mp4",".wav",".mp3",".flac",".ogg"}),"原片、旁白或未验证媒体混入候选")
    manifest=candidate/"文件清单.json"
    manifest.write_text(json.dumps({"schema":"board-shell-v03-candidate-files/1","version":VERSION,"excludes_itself":True,
        "files":[{"path":path.relative_to(candidate).as_posix(),"bytes":path.stat().st_size,"sha256":sha(path)} for path in sorted(candidate.rglob("*")) if path.is_file() and path!=manifest]},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    audit_path=OUT/"评委候选文件清单.json"
    subprocess.run([sys.executable,str(ROOT/"scripts/audit_candidate.py"),"--root",str(candidate),"--output",str(audit_path)],cwd=ROOT,check=True)
    audit=read_json(audit_path,"候选审计")
    require(audit.get("status")=="pass" and audit.get("scan_complete") is True,"候选审计未完整通过")
    prep.require_clean_git(full)
    # Check that no evidence changed during preparation/audit before archiving.
    require(all(sha(path)==proof["evidence_sha256"][key] for key,path in proof["paths"].items()),"准备期间验收证据发生变化")
    archives=[archive(candidate,OUT/"评委候选_本地待审核.zip"),archive(candidate/"Windows本地测试包",OUT/"Windows本地测试包.zip"),
              archive(full,OUT/"完整本地项目_仅本机留存.zip"),archive(OUT/"宣传素材",OUT/"宣传素材_本地待发布.zip")]
    integrity={"schema":"board-shell-v03-delivery-integrity/1","version":VERSION,"passed":True,
        "checked_local":datetime.now().astimezone().isoformat(timespec="seconds"),"canonical_head":prep.git("rev-parse","HEAD").decode().strip(),
        "evidence_sha256":proof["evidence_sha256"],"application_source_files":proof["application_source_files"],"entry_sha256":sha(ROOT/"run.py"),
        "executables":proof["executables"],"candidate_executable_bytes_match_gui_and_package_tests":True,
        "native_cases":len(proof["labels"]),"packaged_cases":10,"report_verification_passed":True,"gui_acceptance_passed":True,
        "video_technical_and_manual_visual_review_passed":True,"subjective_audio_review_claimed":False,
        "candidate_audit_summary":audit["summary"],"candidate_audit_scan_complete":True,"full_git_clean":True,
        "raw_media_only_in_full_local_project":True,"archives":archives,"no_upload_or_publish":True,
        "limits":["同机数字样件验收；未做异机或实体装配验证","STL仅为明确选定网格截面，不验证贯穿孔、原CAD误差或全三维干涉","电气功能、制造、热和原厂全部公差未验证","报名、上传、发布、远端仓库与最终开源许可未执行"]}
    (OUT/"交付完整性检查.json").write_text(json.dumps(integrity,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (OUT/"压缩包SHA256.txt").write_text("\n".join(item["sha256"]+"  "+item["filename"] for item in archives)+"\n",encoding="utf-8")
    print(json.dumps({"passed":True,"destination":OUT.name,"archives":archives},ensure_ascii=False,indent=2))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime",type=Path,default=ROOT/"dist-v03/BoardShellCheck")
    parser.add_argument("--native-summary",type=Path,default=ROOT/"evidence/v0.3-stl-native-regression/regression-summary.json")
    parser.add_argument("--package-summary",type=Path,default=ROOT/"evidence/v0.3-package-clean-regression/package-regression-summary.json")
    parser.add_argument("--report-verification",type=Path,default=ROOT/"evidence/v0.3-report-verification.json")
    parser.add_argument("--gui-acceptance",type=Path,default=ROOT/"evidence/v0.3-gui-acceptance.json")
    parser.add_argument("--gui-report-verification",type=Path,default=ROOT/"evidence/v0.3-gui-report-verification.json")
    parser.add_argument("--build-info",type=Path,default=ROOT/"evidence/v0.3-build-info.json")
    parser.add_argument("--video-verification",type=Path,default=ROOT/"evidence/v0.3-video/final/视频剪辑与验证.json")
    parser.add_argument("--check-only",action="store_true",help="只核对全部真实证据与指纹，不复制、不审计、不压包")
    run(parser.parse_args())


if __name__=="__main__":main()
