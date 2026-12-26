"""Native EDA snapshot, component dimensions and hand-off to a single board."""
from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

from .assembly import check_assembly
from .core import ValidationError, transform_point
from .curve_study import _read, read_boxes, reviewed_targets
from .input_guard import read_object
from .layout_scene import target
from .module_library import fields, val, caption
from .obstacles import _target
from .retro_board import board, pcb_item
from .u_shell import candidates

CSV = ["ref","x_mm","y_mm","h_mm","offset_x","offset_y"]
SCHEMA = "board-shell/retro-board-1"


def snapshot(data):
    return dict(schema=SCHEMA,units="mm",label=data.label,items=data.items,holes=data.holes,
                **({"blank":data.blank} if data.blank else {}),
                missing=list(data.missing),notes=list(data.notes))


def from_snapshot(doc):
    fields(doc,("schema","units","label","items","holes","missing","notes","blank"))
    if doc.get("schema")!=SCHEMA or doc.get("units")!="mm":
        raise ValidationError("请选择毫米换板记录。")
    for key in ("missing","notes"):
        if (not isinstance(doc.get(key,[]),list) or len(doc.get(key,[]))>5000):
            raise ValidationError("换板记录的备注或缺项无效。")
    return board(caption(doc.get("label"),"板名",150),doc.get("items"),doc.get("holes",[]),
                 [caption(x) for x in doc.get("missing",[])],
                 [caption(x,"备注",300) for x in doc.get("notes",[])],blank=doc.get("blank",""))


def dimensions_template(refs):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(CSV)
    for ref in refs:
        ref = caption(ref,"位号")
        if ref[:1] in "=+-@":
            raise ValidationError("位号包含表格公式前缀，请先核实原位号。")
        w.writerow([ref,"","","",0,0])
    return buf.getvalue().encode("utf-8-sig")


def profiles(path):
    if not path:
        return {}
    path=Path(path)
    if path.suffix.lower()==".json":
        data = _read(path,"装配参数")
        if (data.get("schema")!="board-shell-assembly/1" or data.get("units")!="mm"
                or not isinstance(data.get("component_profiles"),dict)):
            raise ValidationError("请选择带 component_profiles 的毫米装配 JSON。")
        return data["component_profiles"]
    if path.suffix.lower()!=".csv" or path.stat().st_size > 1024**2:
        raise ValidationError("请用本页导出的 CSV 尺寸表，最多 1 MB。")
    source = dict(kind="assembly_spec",title="换板尺寸表，需与实物核对")
    data = {}
    with path.open("r",encoding="utf-8-sig",newline="") as stream:
        rows = csv.reader(stream,strict=True)
        if next(rows,None)!=CSV:
            raise ValidationError("CSV 表头须为 "+",".join(CSV))
        for n,row in enumerate(rows,2):
            if not row:
                continue
            if len(row)!=6:
                raise ValidationError(f"尺寸表第 {n} 行应有 6 列。")
            ref = caption(row[0],"位号")
            if ref in data:
                raise ValidationError("尺寸表重复位号 "+ref)
            if not any(row[1:4]):
                data[ref]={}
                continue
            x,y,h = [val(raw,f"第 {n} 行外形或高度",.001,1000) for raw in row[1:4]]
            offsets=[val(raw or 0,"封装偏移",-1000,1000) for raw in row[4:]]
            env=dict(shape="rect",center_xy_mm=offsets,size_xy_mm=[x,y],source=source)
            data[ref]=dict(max_height_mm=h,source=source,xy_envelope=env)
    return data


def _selected(pcb, identifiers, config):
    selected = set(identifiers)
    return [[*transform_point([p["x"],p["y"]],config),p["diameter"]]
            for p in candidates(pcb) if p["id"] in selected]


def native(pcb, profile=None, z=8., thickness=1.6, selected=None):
    if not pcb.get("outline"):
        raise ValidationError("工程含多块 PCB，请在主界面选定并读取一块后再换板。")
    z = val(z,"PCB 底面 Z")
    thickness = val(thickness,"PCB 厚度",.2,20.)
    if profile and Path(profile).suffix.lower() in (".obj",".zip"):
        from .eda_obj import linked
        ids = pcb.get("default_selected_hole_ids",[]) if selected is None else selected
        return linked(pcb,profile,z,thickness,_selected(pcb,ids,{}))
    sizes = profiles(profile)
    # Only the stack and height rows are consumed here. The old housing, its lid,
    # openings and obstacles carry no evidential value for this selected cover.
    stack = dict(base_z_mm=z-1,standoff_mm=1,pcb_thickness_mm=thickness,
                 lid_inner_z_mm=z+thickness+1000,required_top_clearance_mm=0,
                 required_bottom_clearance_mm=0)
    assembly = {"schema":"board-shell-assembly/1","units":"mm",
                "stack":stack,"component_profiles":sizes}
    out = check_assembly(pcb,{},assembly)
    by_ref = {h["ref"]:h for h in out["height_rows"]}
    items = [pcb_item(pcb["outline"],z,thickness)]
    missing = []
    for component in pcb.get("components",[]):
        ref = component["ref"]
        row = _target(component,sizes.get(ref),by_ref[ref],{},allow_bottom=True)
        if row.get("reason"):
            missing.append(ref)
            continue
        items.append(dict(ref=ref,box=target(row,"",False)["box"]))
    ids = pcb.get("default_selected_hole_ids",[]) if selected is None else selected
    holes = _selected(pcb,ids,{})
    notes = ["从原生工程读入，板厚和底面标高按本页输入，元件按尺寸表校核。",
             "仅使用已选独立非金属化、无网络圆焊盘孔，需核对是否用作安装孔。"]
    from .native_contour import CURVE_NOTICE
    if CURVE_NOTICE in pcb.get("warnings",[]):
        notes.append(CURVE_NOTICE)
    if len(holes)!=len(ids):
        notes.append("部分所选孔不符合独立安装孔筛选条件，已略过。")
    if set(sizes)-{c["ref"] for c in pcb.get("components",[])}:
        notes.append("尺寸表另有未在此板找到的位号，请核对表的版次。")
    return board("嘉立创原生 PCB",items,holes,missing,notes)


def read_board(path, version="B", *, z=8., mount_diameter=None):
    path=Path(path)
    if path.suffix.lower() in (".obj",".zip",".stl") and not path.is_dir():
        from .eda_obj import standalone
        return standalone(path,z,mount_diameter)
    if mount_diameter is not None or float(z)!=8.:
        raise ValidationError("板底 Z 与孔径筛选仅适用于三维板文件。")
    if path.is_dir() or path.name.casefold()=="review.json":
        if version not in ("A","B"):
            raise ValidationError("请选择 A 或 B 版。")
        items,scene = reviewed_targets(path)
        root=path if path.is_dir() else path.parent
        name=f"after-{version}/检查结果.json"
        raw=(root/name).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=scene["sources"][name]:
            raise ValidationError("板壳复核内容已变化。")
        doc = read_object(raw,"板壳复核")
        config = doc["config"]
        holes = _selected(doc["pcb"],config["selected_hole_ids"],config)
        return board("共壳复核 "+version,[i for i in items if i["board"]==version],holes,
                     notes=["从已重算的共壳复核读取，尺寸按所选版的包络输入。"])
    doc = _read(path,"换板输入")
    if doc.get("schema")==SCHEMA:
        return from_snapshot(doc)
    return board("手工包络",[i for i in read_boxes(path) if i["board"] in ("",version)],
                 notes=["仅验证清单包含的项目，未提供安装孔。"])
