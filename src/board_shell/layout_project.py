"""A portable layout freezes only used modules. A dual-board plan must be paired with its proofs."""
from copy import deepcopy
from pathlib import Path
import json

from .core import ValidationError
from .input_guard import read_object
from .layout import check, shapes, manual_scene, review_scene, setup
from .layout_cooling import screen
from .module_library import val, fields, catalog
from .module_store import document
from .layout_reuse import limits, compare, changed_features, impact_rows
from .trial_link import verify

SCHEMA="board-shell/plan-1"


def as_bytes(data):
    return (json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+"\n").encode("utf-8")


def assert_current(scene):
    if scene.get("kind")=="dual":
        if not getattr(scene,"proof",None):
            raise ValidationError("当前缺少 A/B 复核来源，请重新读取。")
        verify(scene.proof)


def baseline(plan):
    return deepcopy({k:plan[k] for k in ("placements","parts")})


def make_plan(scene,library,placements,rules=None,step=2,cooling=None,baseline=None,reuse=None):
    lib,rows,settings=setup(scene,library,placements,rules)
    data=dict(schema=SCHEMA,units="mm",space="dual" if scene["kind"]=="dual" else scene["box"][3:],
              sources=dict(scene["sources"]),parts=document(lib),placements=rows,
              rules=settings,step=val(step,"排位步长",.1,500),cooling=deepcopy(cooling))
    if baseline is not None:
        fields(baseline,("placements","parts"))
        prev,old,_=setup(scene,catalog(baseline.get("parts")),baseline.get("placements"),settings)
        data["baseline"]=dict(parts=document(prev),placements=old)
    if reuse is not None:
        if baseline is None:
            raise ValidationError("请先设定旧壳孔窗基准。")
        data["reuse"]=limits(reuse)
    if cooling is not None:
        screen(scene,lib,check(scene,lib,rows,settings),cooling)
    return data


def decode(raw,library,review=None):
    fields(raw,("schema","units","space","placements","parts","rules","step","cooling","sources","baseline","reuse"))
    if raw.get("schema")!=SCHEMA or raw.get("units")!="mm":
        raise ValidationError("请选择本版毫米排布方案。")
    space=raw.get("space")
    if space=="dual":
        if not review:
            raise ValidationError("本方案需关联原 A/B 复核，请选择对应的 review.json。")
        scene=review_scene(review)
    else:
        scene=manual_scene(space)
    if ("parts" in raw or "sources" in raw) and raw.get("sources")!=scene["sources"]:
        raise ValidationError("复核来源与方案保存时不一致，请重新关联、复查并另存。")
    lib=catalog(raw["parts"]) if "parts" in raw else library
    return scene,make_plan(scene,lib,raw.get("placements"),raw.get("rules"),raw.get("step",2.),
                           raw.get("cooling"),raw.get("baseline"),raw.get("reuse"))


def open_plan(path,library,review=None):
    p=Path(path)
    if p.stat().st_size>8*1024**2:
        raise ValidationError("排布文件过大。")
    return decode(read_object(p.read_bytes(),"排布方案"),library,review)


def write_plan(scene,plan,path):
    p=Path(path)
    if p.suffix.lower()!=".json":
        raise ValidationError("请选择新的 JSON 文件。")
    assess(scene,plan)
    assert_current(scene)
    with p.open("xb") as f:
        f.write(as_bytes(plan))


def _features(members):
    return {label:dict(face=m["face"],shape=s) for m in members for label,s in shapes(m)}


def _diff(before,after):
    old,new=_features(before),_features(after)
    changes=[]
    for key in sorted(old.keys()|new.keys()):
        a,b=old.get(key),new.get(key)
        if a==b:
            continue
        delta=None
        if a and b and a["face"]==b["face"]:
            delta=[y-x for x,y in zip(a["shape"][:2],b["shape"][:2])]
        changes.append(dict(feature=key,old=a,new=b,delta=delta))
    return changes


def assess(scene,plan):
    if plan.get("sources")!=scene["sources"] or plan.get("space")!=("dual" if scene["kind"]=="dual" else scene["box"][3:]):
        raise ValidationError("方案的内腔或共壳校核来源已变化。")
    library=catalog(plan["parts"])
    report=check(scene,library,plan["placements"],plan["rules"])
    report["cooling"]=screen(scene,library,report,plan["cooling"])
    report["changes"],report["revisions"]=[],[]
    if "baseline" in plan:
        base=plan["baseline"]
        prior=catalog(base["parts"])
        prev=check(scene,prior,base["placements"],plan["rules"])
        if "reuse" in plan:
            report["reuse"]=compare(prev["members"],report["members"],plan["reuse"])
            report["changes"]=changed_features(report["reuse"])
            report["impact"]=impact_rows(prev,report)
        else:
            report["changes"]=_diff(prev["members"],report["members"])
        old={m["id"]:m for m in prev["members"]}
        new={m["id"]:m for m in report["members"]}
        for key in sorted(set(old)|set(new)):
            a,b=old.get(key),new.get(key)
            if a and b and prior[a["part"]]==library[b["part"]] and all(a[x]==b[x] for x in ("face","uv","turn")):
                continue
            report["revisions"].append(dict(id=key,old=a,new=b))
    return report
