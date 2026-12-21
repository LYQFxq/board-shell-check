"""Offline verification of the extracted Windows CLI. No import of the app; no replay fallback.

All example inputs are copied or read directly from the clean portable tree.
Real EDA sessions get a separate private workspace. Never send that workspace.
"""
from pathlib import Path
import argparse
from collections import Counter
import hashlib
import json
import math
import os

import struct
import subprocess
import time

CASES = (
    ("01-共用前窗","offset","free",None),
    ("02-锁定中心超限","offset","center","17.55"),
    ("03-接口转向","rotate","free",None),
    ("04-加强筋干涉","rib","free",None),
    ("05-缺局部障碍资料","missing","free",None),
)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def tree(root):
    return {p.relative_to(root).as_posix():sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def verify_mesh(path,nominal):
    """Independent binary triangle, oriented edge and bounding-box check."""
    data = path.read_bytes()
    count, = struct.unpack_from("<I",data,80)
    assert len(data)==84+50*count
    edges,vertices = Counter(),set()
    vol = []
    for t in struct.iter_unpack("<12fH",data[84:]):
        a,b,c = t[3:6],t[6:9],t[9:12]
        vertices.update((a,b,c))
        for u,v in ((a,b),(b,c),(c,a)):
            assert u!=v
            edges[u,v]+=1
        # Orient each face relative to the origin. The winding check is separate.
        vol.append(sum(a[k]*(b[(k+1)%3]*c[(k+2)%3]-b[(k+2)%3]*c[(k+1)%3]) for k in range(3))/6)
    assert all(n==1 and edges[v,u]==1 for (u,v),n in edges.items())
    dimensions = [max(axis)-min(axis) for axis in zip(*vertices)]
    for measured,expected in zip(dimensions,nominal,strict=True):
        assert abs(measured-expected)<.00002,(measured,expected)
    assert math.fsum(vol)>0
    return {"triangles":count,"vertices":len(vertices),"dimensions_mm":dimensions,
            "volume_mm3":math.fsum(vol),"edge_pairs":len(edges)//2,"oriented_edges_paired":True}


def verify(folder,case,version):
    data = read(folder/"review.json")
    assert data["variant"]==case[1] and data["lock"]==case[2]
    assert data["version"]==version and data["physical_test"]=="not-performed"
    assert len({x["sha256"] for x in data["boards"].values()})==2
    assert all(sha(folder/name)==h for name,h in data["files"].items())
    assert set(tree(folder))==set(data["files"])|{"review.json","共壳设计评审.html"}
    for phase,boards in data["review"].items():
        assert set(boards)=={"A","B"}
        for label,summary in boards.items():
            detail = read(folder/(phase+"-"+label)/"检查结果.json")
            assert summary["status"]==detail["result"]["status"]
            assert detail["pcb"]["source_sha256"]==data["boards"][label]["sha256"]
            assert detail["panel"]["source_sha256"]==data["shell_sha256" if phase=="before" else "revised_sha256"]
    boards = data["limits"]["boards"]
    changed = data["changes"]["changed"]
    assert len(changed)==1 and changed[0]["ref"]=="J1"
    assert data["changes"]["mounts_kept"]==4 and data["changes"]["pin_count"]==33
    assert data["changes"]["unchanged_parts"]==12
    if case[1]!="rotate":
        assert abs(changed[0]["dx_mm"]-3)<.00001 and changed[0]["moved_pins"]==["1","2"]
        assert boards["B"]["anchor_x_range"]==[18.74,21.34]
        assert abs(boards["B"]["return_dx"]+1.7)<.00001
    else:
        assert changed[0]["angle_deg"]==90 and boards["B"]["anchor_x_range"] is None
    details = {"case":case[0],"status":data["status"],"reasons":data["reasons"],
               "eda_versions":sorted({v["eda"] for v in data["boards"].values()}),
               "boards":{k:v["sha256"] for k,v in data["boards"].items()},
               "shell":data["shell_sha256"],"review_sha256":sha(folder/"review.json")}
    if case==CASES[0]:
        assert data["status"]=="pass"
        assert [data["review"][stage][b]["status"] for stage in ("before","after") for b in "AB"]==[
                "pass","fail","pass","pass"]
        for b in "AB":
            summary=data["review"]["after"][b]
            assert summary["holes_ok"]==4 and summary["outline"] and summary["heights_ok"]==13
            assert summary["port"]==summary["local"]=="pass"
            assert data["post_constraints"][b]["anchor_x_range"]==[20.04,23.04]
        assert data["selected"]["window"]==[34.26,7.6,48.82,25.4]
        assert [data["limits"]["solutions"][mode]["width_mm"] for mode in ("free","left","center")]==[14.56,15.86,17.56]
        assert data["print"]["datum_holes_mm"]==[[25,25],[95,25]]
        for key,name,dims in (("coupon","front-coupon.stl",(80,14.5,33.5)),("tray","revised-tray.stl",(120,100,33.5))):
            measurement=verify_mesh(folder/name,dims)
            assert abs(measurement["volume_mm3"]-data["trial"][key+"_mm3"])<1e-6
            details[key]=measurement
        assert (folder/"layout-reference.dxf").is_file() and (folder/"revised-front.dxf").is_file()
    else:
        assert data["status"]=="blocked" and "after" not in data["review"]
        assert not any(f.suffix.lower() in {".stl",".dxf"} for f in folder.rglob("*"))
        reasons=" ".join(data["reasons"])
        if case==CASES[1]:
            assert "17.55" in reasons and "17.56" in reasons
        if case==CASES[2]:
            assert "朝向" in reasons and "凹入" in reasons
        if case==CASES[3]:
            assert "C4" in reasons and data["candidate_review"]["B"]["port"]=="pass"
            assert data["candidate_review"]["B"]["local"]=="fail"
        if case==CASES[4]:
            assert "局部障碍" in reasons and data["local_basis"]=="missing"
    return details


def run(args):
    if not __debug__:
        raise RuntimeError("Use python without -O for regression checks.")
    source=args.app.resolve()
    output=args.output.resolve()
    work=args.workspace.resolve()
    if output.is_relative_to(source) or work.is_relative_to(source) or work.is_relative_to(output) or output.is_relative_to(work):
        raise ValueError("运行包、输出和临时目录应分别存放。")
    exe = source/"BoardShellCLI.exe"
    assert exe.is_file() and (source/"板壳校核.exe").is_file() and args.cli.is_file()
    before = tree(source)
    work.mkdir(parents=True,exist_ok=False)
    output.mkdir(parents=True,exist_ok=False)
    cwd = work/"empty"
    cwd.mkdir()
    tmp = work/"temp"
    tmp.mkdir()
    env = {k:v for k,v in os.environ.items() if k.upper() not in {"PYTHONPATH","PYTHONHOME","VIRTUAL_ENV"}}
    env.update(TEMP=str(tmp),TMP=str(tmp),TMPDIR=str(tmp))
    def invoke(*arguments):
        return subprocess.run([str(exe),*map(str,arguments)],cwd=cwd,env=env,timeout=220,capture_output=True,
                              encoding="utf-8",errors="strict")
    version=invoke("--version")
    assert version.returncode==0 and version.stdout.strip(),version.stderr[-256:]
    # Match both constants in the source without importing application code.
    import re
    version_file=Path(__file__).resolve().parents[1]/"src/board_shell/__init__.py"
    constants=version_file.read_text("utf8")
    expected,=re.findall(r'^DESKTOP_BUILD = "([^"]+)"$',constants,re.M)
    report,=re.findall(r'^__version__ = "([^"]+)"$',constants,re.M)
    build=version.stdout.strip()
    assert expected==build,"源码与便携程序版本不一致"
    trace={"version":report,"build":build,"cli_sha256":sha(exe),"gui_sha256":sha(source/"板壳校核.exe"),
           "source_imports":False,"test_kind":"extracted-cli-native-eda","cases":[]}
    base=source/"samples/cohousing/study.json"
    for case in CASES:
        name,variant,lock,budget=case
        study = base
        folder=output/name
        args_list = ["--cli",args.cli.resolve(),"--cohousing",study,"--change",variant,
                     "--window-lock",lock,"--workspace",work/"private-runtime","--output",folder]
        if budget:
            args_list.extend(["--max-window-mm",budget])
        started = time.monotonic()
        p=invoke(*args_list)
        if p.returncode:
            raise RuntimeError(name+" "+p.stderr[-650:])
        result=verify(folder,case,trace["version"])
        assert json.loads(p.stdout)["status"]==result["status"]
        result["runtime_seconds"]=round(time.monotonic()-started,3)
        trace["cases"].append(result)
        print(name,result["status"],result["runtime_seconds"],flush=True)
    hashes=tree(output/CASES[0][0])
    check=invoke("--cohousing",base,"--output",output/CASES[0][0],"--workspace",work/"private-runtime","--cli",args.cli)
    assert check.returncode==2 and tree(output/CASES[0][0])==hashes
    trace["existing_directory_unchanged"]=True
    trace["same_source_shell"]=len({v["shell"] for v in trace["cases"]})==1
    trace["same_reference"]=len({v["boards"]["A"] for v in trace["cases"]})==1
    trace["app_and_samples_unchanged"]=tree(source)==before
    trace["empty_cwd_unchanged"]=not list(cwd.iterdir())
    assert all(trace[n] for n in ("app_and_samples_unchanged","same_source_shell","same_reference","empty_cwd_unchanged"))
    (output/"native-regression.json").write_text(json.dumps(trace,ensure_ascii=False,indent=2),"utf-8")
    print("Validated",len(CASES),"native paired runs and repeat-export guard.")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for option in ("app","output","workspace","cli"):
        parser.add_argument("--"+option,type=Path,required=True)
    run(parser.parse_args())
