"""Publish one immutable decision, only after re-reading all proposed geometry."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import re
import tempfile

from . import __version__
from .assembly import load_assembly_file
from .cohousing import analyse, digest, evaluate, check_alignment
from .core import ValidationError, _rectangle
from .input_guard import check_destination
from .joint_clearance import critical, joint_state
from .report import export_report, _safe_metadata
from .shared import solve_windows
from .tray import read_tray, stl_bytes, coupon_bytes, inspect_coupon, volume_mm3


def _json(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2)+"\n", "utf-8")


def _drawing(path,lines):
    """Closed 1:1 millimetre X/Y or U/Z loops, no production parameters."""
    stream = ["0","SECTION","2","HEADER","9","$ACADVER","1","AC1015",
              "9","$INSUNITS","70","4","9","$MEASUREMENT","70","1","0","ENDSEC",
              "0","SECTION","2","TABLES","0","TABLE","2","LAYER","70",str(len(lines))]
    for layer in lines:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",layer):
            raise ValidationError("导出前壁图层名请使用英文字母、数字、短横线或下划线。")
        stream.extend(["0","LAYER","2",layer,"70","0","62","7","6","CONTINUOUS"])
    stream.extend(["0","ENDTAB","0","ENDSEC","0","SECTION","2","ENTITIES"])
    for n,(layer,points) in enumerate(lines.items(),256):
        stream.extend(["0","LWPOLYLINE","5",f"{n:X}","100","AcDbEntity","8",layer,"100",
                       "AcDbPolyline","90",str(len(points)),"70","1"])
        for x,y in points:
            stream.extend(["10",format(x,".10g"),"20",format(y,".10g")])
    stream.extend(["0","ENDSEC","0","EOF"])
    path.write_bytes(("\r\n".join(stream)+"\r\n").encode("ascii"))


def _quad(a,b,c,d):
    return [(a,b),(c,b),(c,d),(a,d)]


def _layout_reference(directory,review,updated):
    """A placement guide only: intentionally different from a cutting DXF."""
    layers = {}
    for phase,inputs in (("BEFORE",review["limits"]["boards"]),("AFTER",updated)):
        for name,board in inputs.items():
            horizontal,vertical = board["anchor_x_range"],board["anchor_y_range"]
            if horizontal and vertical and horizontal[1]>horizontal[0] and vertical[1]>vertical[0]:
                layers[name+"_"+phase+"_ANCHOR"] = _quad(horizontal[0],vertical[0],horizontal[1],vertical[1])
    for i,zone in enumerate(review["heights"]["zones"],1):
        layers[f"TOP_ZONE_{i}"] = zone["board_xy"]
    if layers:
        _drawing(directory/"layout-reference.dxf",layers)
    return list(layers)


def _save_revised(directory,pair,result,model):
    """Write a new side plate and read it using the same path as imported assembly files."""
    wall_bounds = (model.inside[0],0.,model.inside[2],model.height)
    settings = deepcopy(pair.model)
    for key in ("source_files","source_name"):
        settings.pop(key,None)
    port,wall = settings["ports"][0],settings["walls"][0]
    settings["derived_clearance"] = {"original_mm":result["limits"]["base_mm"],
                                     "added_mm":result["limits"]["reserve_mm"]}
    port["required_clearance_mm"] = result["limits"]["required_mm"]
    wall.pop("openings")
    wall["openings_dxf"] = "revised-front.dxf"
    _drawing(directory/wall["openings_dxf"], {"WALL_OUTLINE":_quad(*wall_bounds),
                                             port["opening_layer"]:_quad(*model.window)})
    path = directory/"revised-assembly.json"
    _json(path,settings)
    return load_assembly_file(path)


def _proof(directory,pair,result):
    model = replace(pair.tray,window=tuple(result["selected"]["window"]))
    target = directory/"revised-tray.stl"
    target.write_bytes(stl_bytes(model))
    reread,panel = read_tray(target)
    if reread != model:
        raise ValidationError("修改壳体与约束解不一致，已取消试件。")
    assembly = _save_revised(directory,pair,result,reread)
    check_alignment(reread,assembly)
    after = evaluate(pair,panel,assembly)
    if not all(outcome["passed"] for outcome in after.values()):
        raise ValidationError("重读修改后壳体时出现未通过项，已取消试件。")
    reverse = solve_windows(pair.boards["A"],pair.boards["B"],pair.study.registration,assembly,
                            reserve=0,edge=pair.study.edge)
    if not reverse["solutions"]["fixed"]["feasible"]:
        raise ValidationError("共用前窗再次反向校验未通过。")
    local = directory/"front-coupon.stl"
    data,_ = coupon_bytes(reread)
    local.write_bytes(data)
    checked = inspect_coupon(local,reread)
    guide = _layout_reference(directory,result,reverse["boards"])
    part,full = volume_mm3(local),volume_mm3(target)
    if part >= full:
        raise ValidationError("局部件体积与壳体不符。")
    critical = {}
    for key,item in reverse["boards"].items():
        margins = item["port"]["margins_mm"]
        side = min(margins,key=margins.get)
        critical[key] = {"side":side,"margin_mm":margins[side]}
    trial = {"coupon_mm3":part,"tray_mm3":full,"fraction":part/full,"critical":critical,
             "standoff_mm":assembly["stack"]["standoff_mm"],
             "scope":"仅为本次两个已复核 STL 的几何体积比，未切片或实打。"}
    return after, panel, {"print":checked,"trial":trial,"post_constraints":reverse["boards"],
                          "guide_layers":guide,"revised_shell":asdict(reread),
                          "revised_sha256":panel["source_sha256"]}


def _summary(boards,key,basis):
    row = boards[key]
    part = critical(boards,key,basis)
    sub = row["assembly"]
    local = sub.get("obstacle_check",{}).get("status","not-configured")
    if basis=="confirmed-none":
        local = "confirmed-none"
    return {"status":row["status"],"joint_status":joint_state(row,basis),
            "critical_pair":part["metric"] if part else None,"holes_ok":sum(h["passed"] for h in row["rows"]),
            "outline":row["outline_passed"],"heights_ok":sum(h["passed"] for h in sub["height_rows"]),
            "local":local,"port":sub["port_rows"][0]["status"]}


def _records(directory,pair,result):
    public = {k:v for k,v in result.items() if k not in ("before","after")}
    public.update(schema="board-shell-cohousing-report/1",version=__version__,units="mm",
                  case_sha256=pair.study.source_hash,variant=pair.study.variant,
                  source_shell=asdict(pair.tray),shell_sha256=pair.panel["source_sha256"],
                  assembly_files=pair.model["source_files"],physical_test="not-performed",
                  registration=pair.study.registration,assembly_limits="单前窗、同基准、局部静态几何。无插拔、实打或电气结论。",
                  boards={k:{"sha256":p["source_sha256"],"eda":p["eda_version"],"id":p["pcb_id"],
                             "warnings":p.get("warnings",[])} for k,p in pair.boards.items()})
    phases = [("before",result["before"],pair.panel,pair.study.shell)]
    if result["status"]=="pass":
        after,panel,proof = _proof(directory,pair,result)
        public.update(proof)
        phases.append(("after",after,panel,directory/"revised-tray.stl"))
    elif result["after"]:
        # No unapproved drawing or mesh. Keep the numerical evidence for a remaining blocker.
        public["candidate_review"] = {k:_summary(result["after"],k,result["local_basis"]) for k in result["after"]}
        public["candidate_checks"] = result["after"]
    public["review"] = {}
    for phase,checked,panel,shell in phases:
        summary = public["review"][phase] = {}
        for label,project in zip(("A","B"),pair.study.projects):
            row = checked[label]
            detail = directory/(phase+"-"+label)
            sources = {"project":project,"shell":shell}
            if phase=="after":
                sources["assembly"] = directory/"revised-assembly.json"
            export_report(detail,pair.boards[label],panel,row["config"],row,sources)
            summary[label] = _summary(checked,label,result["local_basis"])
    public = _safe_metadata(public)
    public["files"] = {p.relative_to(directory).as_posix():digest(p)
                       for p in sorted(directory.rglob("*")) if p.is_file()}
    _json(directory/"review.json",public)
    from .shared_view import render
    (directory/"共壳设计评审.html").write_text(render(public,directory),"utf-8")
    return public


def publish(pair, result, destination):
    """Unconditional freshness and recomputation gate, even after an earlier preview."""
    target = Path(destination).absolute()
    check_destination(target,pair.study.sources())
    if os.path.lexists(target):
        raise ValidationError("请指定全新输出目录，已有文件保持不动。")
    pair.verify()
    fresh = analyse(pair,lock=result["lock"],reserve=result["limits"]["reserve_mm"],
                    max_width=result["limits"]["max_width_mm"])
    if fresh != result:
        raise ValidationError("上次约束结果已失效，请重新计算。")
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".cohousing-",dir=target.parent) as td:
        pending = Path(td)/"export"
        pending.mkdir()
        public = _records(pending,pair,fresh)
        pair.verify()
        if os.path.lexists(target):
            raise ValidationError("输出目录已存在，未替换已有结果。")
        pending.rename(target)
    return public
