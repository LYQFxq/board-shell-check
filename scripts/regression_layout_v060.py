"""Exercise a clean, extracted Windows application without importing any application code."""
from pathlib import Path
import argparse
import csv
import hashlib
import json
import math
import os
import subprocess
import tempfile


def tree(root):
    return {p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def read(path):
    return json.loads(path.read_bytes())


def run(app,review,output,work):
    if not __debug__:
        raise ValueError("不能使用优化模式运行验收。")
    paths=[Path(p).resolve() for p in (app,review,output,work)]
    app,review,output,work=paths
    if any(a.is_relative_to(b) for i,a in enumerate(paths) for j,b in enumerate(paths) if i!=j):
        raise ValueError("请分别使用解压目录、两版复核目录和新的输出、运行目录。")
    exe=app/"BoardShellCLI.exe"
    assert exe.is_file() and read(review/"review.json")["status"]=="pass"
    before=tree(app),tree(review)
    output.mkdir(parents=True,exist_ok=False)
    work.mkdir(parents=True,exist_ok=False)
    env={k:v for k,v in os.environ.items() if k.upper() not in {"PYTHONPATH","PYTHONHOME","VIRTUAL_ENV"}}
    env.update(TMP=str(work),TEMP=str(work),TMPDIR=str(work),BOARDSHELL_LIBRARY=str(work/"users"))
    def cli(*args,fail=False):
        p=subprocess.run([str(exe),"layout",*map(str,args)],capture_output=True,encoding="utf8",errors="strict",
                         cwd=work,env=env,timeout=100)
        assert "Traceback" not in p.stderr,p.stderr[-320:]
        if fail:
            assert p.returncode and p.stderr,p.stderr[-240:]
            return True
        assert p.returncode==0,p.stderr[-256:]
        return json.loads(p.stdout)
    src=app/"samples/layout"
    fixture=cli("scan",src/"camera-44.stl")["scan"]
    dxf=cli("scan",src/"camera-44.dxf","--depth",7)["scan"]
    blind=cli("scan",src/"blind.stl")["scan"]
    assert fixture["circles"]==dxf["circles"] and fixture["size"]==dxf["size"]==[44,26,7]
    assert len(fixture["circles"])==5 and len(blind["circles"])==4 and [-18,-9,2.8] not in blind["circles"]
    cli("scan",src/"camera-44.dxf",fail=True)
    # Match both constants in the source without importing application code.
    import re
    version_file=Path(__file__).resolve().parents[1]/"src/board_shell/__init__.py"
    constants=version_file.read_text("utf8")
    expected,=re.findall(r'^DESKTOP_BUILD = "([^"]+)"$',constants,re.M)
    report,=re.findall(r'^__version__ = "([^"]+)"$',constants,re.M)
    build=subprocess.run([str(exe),"--version"],cwd=work,env=env,timeout=30,
                         capture_output=True,encoding="utf8",check=True).stdout.strip()
    assert expected==build and report==read(review/"review.json")["version"],"便携程序或报告格式不一致"
    version=report
    result=dict(version=version,build=build,source_imports=False,app_sha256=before[0]["BoardShellCLI.exe"],
                review_sha256=before[1]["review.json"],scans=[fixture,dxf,blind],cases=[],physical_test="pending")
    cases=[
        ("01-共壳冲突","lid",0,None,False,0),
        ("02-风扇排位","lid",1,"FAN1",True,1),
        ("03-三面原状","triad",0,None,False,0),
        ("04-三面共壳","triad",1,"LENS",True,3),
        ("05-七件原状","seven",0,None,False,0),
        ("06-七件排位","seven",2,"SCREEN",True,5),
    ]
    for name,sample,pick,part,want,count in cases:
        folder=output/name
        ref=["--review",review] if sample!="seven" else []
        extra=["--auto","--pick",pick,"--piece",part,"--modes","both"] if pick else []
        r=cli("run","--sample",sample,*ref,*extra,"--output",folder)
        assert r["version"]==result["version"] and r["passed"]==want
        assert cli("verify",folder,*ref)["verified"]
        data=read(folder/"layout.json")
        d=data["result"]
        assert d["passed"]==want and len(list(folder.glob("*.dxf")))==count
        assert set(data["files"])|{"layout.json"}==set(tree(folder))
        assert all(tree(folder)[key]==value for key,value in data["files"].items())
        if want:
            assert len(r["search"]["options"])==3 and not r["issues"]
            assert len(data["trial"])==2
            for file,trial in data["trial"].items():
                assert trial["sha256"]==data["files"][file]
                assert trial["topology"]["status"]=="topology-clean"
                assert trial["topology"]["connected_surface_shells"]==1
                assert max(h["center_error_mm"] for h in trial["holes"])<.001
            with (folder/"孔窗坐标.csv").open(encoding="utf-8-sig",newline="") as fp:
                lines=list(csv.reader(fp))
            assert len(lines)==1+sum(len(m["holes"])+len(m["cuts"]) for m in d["members"])
            if sample=="triad":
                assert r["changes"]==8
                assert r["placements"][1]["locked"] and r["placements"][1]["uv"]==[60,50]
            if sample=="lid":
                assert r["changes"]==5 and r["placements"][0]["uv"][1]==61.75
                assert math.isclose(r["cooling"]["required_m3h"],6.2)
                assert {o["board"] for o in r["cooling"]["obstructions"] if o["ref"]=="PCB"}=={"A","B"}
            if sample=="seven":
                assert r["reserve"]>.1
        else:
            assert r["issues"] and not data["trial"] and not list(folder.glob("*.stl"))
            if sample!="seven":
                assert {i["board"] for i in r["issues"] if i["against"]=="C4"}=={"A","B"}
            if sample=="triad":
                assert any(i["against"]=="J1-ACCESS" for i in r["issues"])
        result["cases"].append(dict(name=name,passed=want,verified=True,issues=len(r["issues"]),
            openings_changed=r["changes"],reserve_mm=r["reserve"],dxf=count,coupons=len(data["trial"]),
            options=r.get("search",{}).get("options",[])))
        print(name,len(r["issues"]),count,flush=True)
    folder=output/cases[1][0]
    stored=tree(folder)
    cli("run","--sample","lid","--review",review,"--output",folder,fail=True)
    assert tree(folder)==stored
    cli("verify",folder,fail=True)
    cli("run","--sample","triad","--review",review,"--piece","FAN1","--output",work/"conflict",fail=True)
    assert not (work/"conflict").exists()
    assert (tree(app),tree(review))==before
    result.update(input_unchanged=True,blocked=["missing_depth","overwrite","missing_proof","failed_trial"])
    (output/"排布回归.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),"utf-8")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for option in ("app","review","output","workspace"):
        parser.add_argument("--"+option,type=Path,required=True)
    args=parser.parse_args()
    run(args.app,args.review,args.output,args.workspace)
