"""Offline clearance preview of one saved mechanical outline. No footprint inference."""
from __future__ import annotations

from pathlib import Path
import tempfile

from .core import ValidationError, _number
from .eda import _snapshot_project, project_matches_snapshot, _parse_outline, _file_hashes
from .input_guard import read_object

MIL = 0.0254
FIELDS={"PAD","FILL","POLY","LINE","ARC","CIRCLE","REGION","RECT","BEZIER","SLOT","HOLE","SOLIDREGION","TRACK","COMPONENT"}


def pcb_rows(path, pcb_id, kinds=FIELDS):
    """Select one saved PCB document, never library primitives or empty tombstones."""
    found = active = False
    rows = {}
    with path.open("rb") as stream:
        for index, line in enumerate(stream, 1):
            line = line.strip()
            if not line:
                continue
            head, sep, data = line.partition(b"||")
            if not sep:
                raise ValidationError(f"{path.name} 第 {index} 行不完整，请保存后重读。")
            data = data.removesuffix(b"|")
            meta = read_object(head, "PCB 图元头")
            tag = meta.get("type")
            if not isinstance(tag,str):
                raise ValidationError("PCB 图元类型无效。")
            if tag == "DOCHEAD":
                doc = read_object(data, "PCB 文档头")
                active = doc.get("docType") == "PCB" and doc.get("uuid") == pcb_id
                if active and found:
                    raise ValidationError("同一板号重复出现，无法确定使用哪个 PCB。")
                found |= active
                continue
            if not active or tag=="LAYER":  # layer definition, never an edge primitive
                continue
            if tag not in kinds:
                # A new primitive on the mechanical outline must not disappear
                # solely because its record type is newer than this reader.
                if data and b'"layerId"' in data and data.lstrip().startswith(b"{"):
                    extra=read_object(data,"PCB 附加记录")
                    if str(extra.get("layerId"))=="11":
                        raise ValidationError("板框层含未支持的图元，请确认后另存单一轮廓。")
                continue
            identifier = meta.get("id")
            ticket = meta.get("ticket", index)
            if not isinstance(identifier, str) or not identifier or type(ticket) is not int:
                raise ValidationError(f"第 {index} 行的 {tag} 图元编号有误。")
            key = (tag, identifier)
            value = read_object(data, f"{tag} 第 {index} 行") if data else None
            if key in rows:
                previous, old = rows[key]
                if previous > ticket:
                    continue
                if previous == ticket and value != old:
                    raise ValidationError("同版本存在冲突的板图记录。")
            rows[key] = (ticket, value)
    return {(k, i): v for (k, i), (_, v) in rows.items() if v is not None} if found else None


def _select(folder, board_id, kinds):
    meta = read_object(folder.read_bytes(), "原生工程")
    index = meta["profile"]["pcbs"]
    if board_id is None and len(index) == 1:
        board_id = next(iter(index))
    if board_id not in index:
        raise ValidationError("请选定单个 PCB 编号，可选 " + "、".join(index))
    matches = [data for f in (folder.parent / "pcb").glob("*.epcb2")
               if (data := pcb_rows(f, board_id, kinds)) is not None]
    if len(matches) != 1:
        raise ValidationError("工程里的 PCB 编号必须唯一匹配本地板图。请重新保存完整工程。")
    return board_id, matches[0]


def _mm(value):
    return round(_number(value, "图元尺寸") * MIL, 9)



def outline(rows):
    """Only one closed outer edge. Reject rotated and rounded R records."""
    edges=[(kind,row.get("path")) for (kind,_),row in rows.items()
           if row.get("layerId")==11]
    if len(edges)!=1 or edges[0][0]!="POLY":
        raise ValidationError("裸板预检只支持第 11 层上的一条闭合板框，不合并多个轮廓。")
    path=edges[0][1]
    if not isinstance(path,list) or not path or len(path)>2100:
        raise ValidationError("板框缺失或过于复杂。")
    if path[0]=="R":
        if len(path)!=7 or path[-2:]!=[0,0]:
            raise ValidationError("矩形板框含旋转、圆角或未知参数，请另存为闭合多段线。")
        x,y,w,h=(_number(s,"矩形板框") for s in path[1:5])
        if min(w,h)<=0:
            raise ValidationError("请核对矩形板框宽高。")
        path=[x,y,"L",x+w,y,x+w,y-h,x,y-h,x,y]
    return _parse_outline([path])


def _bores(rows):
    """Only standalone round, unplated records. Never infer footprint drill centres."""
    found=[]
    for (kind,_),v in rows.items():
        if v.get("layerId")!=12 or v.get("netName")!="" or v.get("parentId"):
            continue
        if kind=="PAD" and v.get("plated") is False and v.get("padOffsetX")==v.get("padOffsetY")==0:
            h=v.get("hole") or {}
            if (h.get("holeType")=="ROUND" and h.get("width")==h.get("height") and
                    _mm(h.get("width"))>0):
                found.append([_mm(v["centerX"]),_mm(v["centerY"]),_mm(h["width"])])
        elif kind=="FILL" and v.get("fillStyle")=="SOLID" and not v.get("networkList"):
            paths=v.get("path")
            if (isinstance(paths,list) and len(paths)==1 and isinstance(paths[0],list)
                    and len(paths[0])==4 and paths[0][0]=="CIRCLE"):
                _,a,b,r=paths[0]
                if _mm(r)>0:
                    found.append([_mm(a),_mm(b),2*_mm(r)])
    return found


def read_blank(project,pcb_id=None,*,z=8.,thickness=1.6,mount_diameter=None):
    from .retro_board import board,pcb_item
    from .module_library import val
    from .native_contour import CURVE_NOTICE
    z=val(z,"裸板底面 Z")
    thickness=val(thickness,"裸板厚度",.05,30.)
    diameter=None if mount_diameter is None else val(mount_diameter,"待确认孔径",.4,80.)
    with tempfile.TemporaryDirectory(prefix="mechanical-board-") as tmp:
        source,_,digest=_snapshot_project(project,Path(tmp))
        try:
            selected,rows=_select(source,pcb_id,FIELDS)
            points=outline(rows)
            holes=_bores(rows)
            features=next(v["path"] for (k,_),v in rows.items() if v.get("layerId")==11)
        except (KeyError,TypeError,AttributeError,IndexError,OverflowError) as exc:
            raise ValidationError("板框或独立圆孔记录不完整，请先在原工程核对。") from exc
        meta=dict(source_files=_file_hashes(source),source_sha256=digest,pcb_id=selected,candidates=len(holes))
    if not project_matches_snapshot(project,meta):
        raise ValidationError("读取时原生工程有变化，请完成保存后重读。")
    chosen=[h for h in holes if diameter is not None and abs(h[2]-diameter)<=.0500001]
    sizes="、".join(f"{s:g}" for s in sorted(set(round(h[2],3) for h in holes))[:10])
    notes=["仅裸板。未读取元件、焊脚、封装内孔、槽、内挖空或热源。请核实安装孔用途，不能据此判断整机。",
           f"独立圆孔候选 {len(holes)} 个"+(f"（直径 {sizes} mm）" if sizes else "")+
           ("，未筛孔。" if diameter is None else f"，按 {diameter:g} ±0.05 mm 选入 {len(chosen)} 个。"),
           "原工程内容校验值 "+digest]
    if any(cmd in features for cmd in ("ARC","CARC","CIRCLE")):
        notes.append(CURVE_NOTICE)
    data=board("嘉立创板形预检",[pcb_item(points,z,thickness)],chosen,notes=notes,blank="native")
    return data,meta
