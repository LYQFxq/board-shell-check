"""Independent checks of the extracted trial CLI. Requires fresh native A/B results.

No application modules, network, slicer, print service or remote repository are used.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import struct
import subprocess

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text("utf-8-sig"))


def tree(path):
    return {p.relative_to(path).as_posix():sha(p) for p in sorted(path.rglob("*")) if p.is_file()}


def independent_mesh(path, report):
    data=path.read_bytes()
    count,=struct.unpack_from("<I",data,80)
    assert count>0 and len(data)==84+50*count
    offset=report["origin_mm"]
    triangles=[]
    neighbors={}
    volumes=[]
    for t in struct.iter_unpack("<12fH",data[84:]):
        a,b,c=t[3:6],t[6:9],t[9:12]
        u,v=tuple(i-j for i,j in zip(b,a)),tuple(i-j for i,j in zip(c,a))
        normal=tuple(u[i-2]*v[i-1]-u[i-1]*v[i-2] for i in range(3))
        assert math.hypot(*normal)>0
        assert sum(x*y for x,y in zip(t[:3],normal)) > .99998*math.hypot(*normal)
        volumes.append(sum(p*n for p,n in zip(a,normal))/6.)
        for e in ((a,b),(b,c),(c,a)):
            assert e not in neighbors
            neighbors[e]=len(triangles)
        triangles.append((a,b,c))
    assert all((q,p) in neighbors for p,q in neighbors)
    mesh_points={p for p,q in neighbors}
    spans=[max(axis)-min(axis) for axis in zip(*mesh_points)]
    assert math.dist(spans,report["size_mm"])<.00002
    volume=math.fsum(volumes)
    assert volume>0 and abs(volume-report["volume_mm3"])<.00001
    info=dict(volume_mm3=volume,edge_pairs=len(neighbors)//2,triangles=count,vertices=len(mesh_points),
              dimensions_mm=spans,oriented_edges_paired=True)
    todo,seen=[0],set()
    while todo:
        i=todo.pop()
        if i in seen:
            continue
        seen.add(i)
        a,b,c=triangles[i]
        todo.extend([neighbors[b,a],neighbors[c,b],neighbors[a,c]])
    assert len(seen)==len(triangles)==report["triangles"]
    info.update(face_connected=True,normals_match=True)
    vertices={tuple(v+o for v,o in zip(point,offset)) for face in triangles for point in face}
    return info,vertices


def ring_samples(vertices,axis,plane,a,b,r):
    """Measure angular coverage of the *actual* tessellated bore in model coordinates."""
    i,j=[k for k in range(3) if k!=axis]
    angles={round(math.atan2(p[j]-b,p[i]-a),5) for p in vertices if
            abs(p[axis]-plane)<.00008 and abs(math.hypot(p[i]-a,p[j]-b)-r)<.00008}
    if not angles:
        return 0
    ordered=sorted(angles)
    max_gap=max(y-x for x,y in zip(ordered,ordered[1:]+[ordered[0]+math.tau]))
    return len(angles) if max_gap < .16 else 0


def execute(app,review,output,work,matrix=False):
    if not __debug__:
        raise RuntimeError("请在未启用 -O 的 Python 下运行。")
    roots=[p.resolve() for p in (app,review,output,work)]
    app,review,output,work=roots
    if any(p.is_relative_to(q) for i,p in enumerate(roots) for j,q in enumerate(roots) if i!=j):
        raise ValueError("请将运行包、复核结果、输出和临时目录分开。")
    exe=app/"BoardShellCLI.exe"
    assert exe.is_file() and read(review/"review.json")["status"]=="pass"
    before=tree(app),tree(review)
    output.mkdir(parents=True,exist_ok=False)
    work.mkdir(parents=True,exist_ok=False)
    tmp=work/"temp"
    tmp.mkdir()
    env={k:v for k,v in os.environ.items() if k.upper() not in {"PYTHONPATH","PYTHONHOME","VIRTUAL_ENV"}}
    env.update(TEMP=str(tmp),TMP=str(tmp),TMPDIR=str(tmp))
    def call(*args,fail=None):
        result=subprocess.run([str(exe),"trial",*map(str,args)],cwd=work,env=env,timeout=90,
                              capture_output=True,encoding="utf8",errors="strict")
        if fail:
            assert result.returncode!=0 and fail in result.stderr and "Traceback" not in result.stderr,result.stderr[-420:]
            return
        assert result.returncode==0,result.stderr[-420:]
        return json.loads(result.stdout)

    ref=["--review",review]
    wall=["--stl",app/"samples/trial/wall-openings.stl","--units","mm"]
    notch=["--stl",app/"samples/stl-original/right-v-notch-binary.stl","--units","mm"]
    drawing=["--dxf",app/"samples/panels/normal.dxf"]
    labels=["H1","H2","H4","H3"]
    scan=call("scan",*ref)
    assert [p["label"] for p in scan["holes"]]==labels
    version = subprocess.run([str(exe), "--version"], cwd=work, env=env, timeout=30,
                             capture_output=True, encoding="utf8", check=True).stdout.strip()
    # Match both constants in the source without importing application code.
    import re
    version_file=Path(__file__).resolve().parents[1]/"src/board_shell/__init__.py"
    constants=version_file.read_text("utf8")
    expected,=re.findall(r'^DESKTOP_BUILD = "([^"]+)"$',constants,re.M)
    report,=re.findall(r'^__version__ = "([^"]+)"$',constants,re.M)
    assert expected==version and report==read(review/"review.json")["version"],"便携程序或报告格式不一致"
    trace=dict(version=report,build=version,cli_sha256=sha(exe),review_sha256=sha(review/"review.json"),
               physical_test="pending",cases=[],rejections=[],matrix=[])
    cases=[
        ("01-共壳四孔立板","upright",ref,[],"X",labels),
        ("02-双孔立板只留V2","upright",wall,["--select","P1","P2","--wall-holes","V2","--post-height",8],"strip",["P1","P2"]),
        ("03-原件前窗","crop",ref,["--box",20,16.5,-1.5,100,31,32],"box",["H1","H2"]),
        ("04-对角双孔","frame",ref,["--select","H1","H3"],"strip",["H1","H3"]),
        ("05-平面四孔","frame",ref,[],"X",labels),
        ("06-凹口原件","crop",notch,["--box",76,20,-3,102,80,0],"box",["P2","P4"]),
        ("07-DXF三孔","frame",drawing,["--select","H1","H2","H3"],"Y",["H1","H2","H3"]),
        ("08-手工双孔","frame",[],["--point",0,0,3.2,"--point",55,0,3.2],"strip",["M1","M2"]),
        ("09-单孔环","frame",ref,["--select","H4"],"ring",["H4"]),
    ]
    for name,mode,source,options,shape,chosen in cases:
        directory=output/name
        r=call(mode,*source,*options,"--output",directory)
        assert r==read(directory/"trial.json") and r["physical_test"]=="pending"
        assert r["version"]==trace["version"] and r["units"]=="mm" and r["scope"]=="selected-features-only"
        assert r["shape"]==shape and r["selected"]==chosen and len(r["holes"])==len(chosen)
        assert len(r["pairs"])==len(chosen)*(len(chosen)-1)//2
        assert all(abs(p["delta_mm"])<=.001 for p in r["pairs"])
        assert len(tree(directory))==3 and (directory/"试打核验单.html").is_file()
        model,=directory.glob("*.stl")
        assert sha(model)==r["sha256"]
        info,vertices=independent_mesh(model,r)
        if source==ref:
            assert set(r["boards"])==set("AB")
            assert all(b["status"]=="within" and len(b["rows"])==len(chosen) for b in r["boards"].values())
        else:
            assert not r["boards"]
        if mode=="upright":
            w=r["upright"]
            assert w["post_count"]==len(chosen) and w["post_height_mm"]==8
            assert w["relief_count"]>0 and w["height_mm"]==32
            for h in r["holes"]:
                for z,d in ((-2.4,3.2),(8,3.2),(8,6.4)):
                    assert ring_samples(vertices,2,z,*h["uv_mm"],d/2)>=48
            info["post_rings"]=len(chosen)
        if source==ref and mode in ("upright","crop"):
            assert [round(x,4) for x in r["front"]["measured_mm"]]==[34.26,7.6,48.82,25.4]
            for k,expected in (("A","left"),("B","right")):
                f=r["front"]["boards"][k]
                assert f["within"] and f["critical"]==expected and abs(f["gap_mm"]-.70)<.00001
        if mode=="upright" and source==wall:
            assert w["omitted"]==["V1"] and [h["label"] for h in w["measured_bores"]]==["V2"]
            assert len(w["cross_pairs"])==2
            for y in (16.5,18.0):
                assert ring_samples(vertices,1,y,87,21,3.2)>=48
                assert not ring_samples(vertices,1,y,60,10,2.1)
            info["wall_ring_verified"]="V2"
        if shape=="X":
            assert sorted(round(p["measured_mm"],3) for p in r["pairs"])==[50,50,70,70,86.023,86.023]
        if source==notch:
            assert info["dimensions_mm"]==[26,60,3] and info["volume_mm3"]<26*60*3-2*math.pi*1.6**2*3-1
        if not source:
            assert r["unverified"] and abs(r["pairs"][0]["measured_mm"]-55)<.001
        replay=work/(name+"-replay")
        assert call("replay",*source,"--record",directory/"trial.json","--output",replay)==r
        assert tree(directory)==tree(replay)
        trace["cases"].append(dict(case=name,stl=model.name,sha256=sha(model),selected=chosen,
                                   check=info,replay_identical=True))
        print(name,"ok",flush=True)

    bad=work/"diagnostic"
    r=call("upright",*ref,"--select","H1","H2","--post-height",12,"--output",bad)
    assert all(not f["within"] and f["critical"]=="top" and abs(f["gap_mm"]+2)<.00001
               for f in r["front"]["boards"].values())
    assert "存在超限项" in (bad/"试打核验单.html").read_text("utf8")
    trace["height_diagnostic"]={"height_mm":12,"front":r["front"]["boards"],"not_in_examples":True}
    damaged=read(output/cases[0][0]/"trial.json")
    damaged["settings"]["post_height"]=12.
    record=work/"changed.json"
    record.write_text(json.dumps(damaged),"utf8")
    for message,args in [
        ("所选孔号",["frame",*ref,"--select","H99"]),
        ("孔号重复",["frame",*ref,"--select","H1","H1"]),
        ("柱外径",["upright",*ref,"--post-diameter",3.3]),
        ("立板圆孔",["upright",*wall,"--wall-holes","V9"]),
        ("边界切到",["crop",*ref,"--box",25,16.5,-1.5,100,31,32]),
        ("DXF",["upright",*drawing]),
        ("--units",["frame","--stl",wall[1]]),
        ("不一致",["replay",*ref,"--record",record]),
    ]:
        directory=work/"blocked"
        call(*args,"--output",directory,fail=message)
        assert not directory.exists()
        trace["rejections"].append(message)
    existing=output/cases[0][0]
    hashes=tree(existing)
    call("frame",*ref,"--output",existing,fail="全新")
    assert hashes==tree(existing)
    trace["rejections"].append("拒绝覆盖")
    if matrix:
        for side in ("front","back","left","right"):
            for count in range(1,5):
                for subset in itertools.combinations(labels,count):
                    folder=work/"matrix"/(side+"-"+"-".join(subset))
                    r=call("upright",*ref,"--side",side,"--select",*subset,"--output",folder)
                    info,vertices=independent_mesh(next(folder.glob("*.stl")),r)
                    assert r["selected"]==list(subset) and r["upright"]["side"]==side
                    assert r["upright"]["post_count"]==count and len(r["holes"])==count
                    for h in scan["holes"]:
                        n=ring_samples(vertices,2,8,h["u"],h["v"],1.6)
                        assert (n>=48)==(h["label"] in subset)
                    trace["matrix"].append(dict(side=side,holes=list(subset),sha256=r["sha256"],
                                                checked_posts=count,face_connected=True))
            print(side,"15/15",flush=True)
        assert len(trace["matrix"])==60
    assert before==(tree(app),tree(review))
    trace["inputs_unchanged"]=True
    (output/"trial-regression.json").write_text(json.dumps(trace,ensure_ascii=False,indent=2),"utf8")
    print("OK",len(trace["cases"]),len(trace["rejections"]),len(trace["matrix"]))


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    for key in ("app","review","output","workspace"):
        parser.add_argument("--"+key,type=Path,required=True)
    parser.add_argument("--matrix",action="store_true",help="4 侧立板各验证 15 种非空底孔组合")
    args=parser.parse_args()
    execute(args.app,args.review,args.output,args.workspace,args.matrix)
