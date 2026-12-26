"""Read local triangle geometry only. No external materials, scripts or extraction."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import io
from pathlib import Path
import tempfile
import zipfile
import zlib

from .core import ValidationError, _number
from .module_library import val
from .retro_board import board, pcb_item
from .tray import _binary
from .trial import inspect_part

MAX_BYTES = 48*1024**2
BAD = "请用专业版导出单板装配体 OBJ（毫米、仅元件模型、板顶 Z=0），或选择其单 OBJ 压缩包。"
FLAT = "需一块厚度均匀的闭合板体，顶面平行 XY，不含阶梯或倒角。请另存裸板或改用原生工程。"


def _content(path):
    if not path.is_file() or path.stat().st_size>MAX_BYTES:
        raise ValidationError("模型过大或不存在。请选不超过 48 MiB 的本地文件。")
    with path.open("rb") as f:
        raw=f.read(MAX_BYTES+1)
    if not raw or len(raw)>MAX_BYTES:
        raise ValidationError(BAD)
    sha=hashlib.sha256(raw).hexdigest()
    if path.suffix.lower()==".zip":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                files=[i for i in z.infolist() if not i.is_dir()]
                targets=[i for i in files if i.filename.lower().endswith(".obj")]
                if len(files)>64 or len(targets)!=1 or any(i.flag_bits&1 for i in files):
                    raise ValidationError(BAD)
                target=targets[0]
                if (target.file_size>MAX_BYTES or target.compress_type not in
                        (zipfile.ZIP_DEFLATED,zipfile.ZIP_STORED)):
                    raise ValidationError(BAD)
                with z.open(target) as f:
                    raw=f.read(MAX_BYTES+1)
                if len(raw)!=target.file_size or len(raw)>MAX_BYTES:
                    raise ValidationError(BAD)
        except (zipfile.BadZipFile,zlib.error,ValueError,EOFError,RuntimeError,NotImplementedError,OSError) as ex:
            raise ValidationError(BAD) from ex
    return raw,sha


def _groups(raw):
    """Join faces at identical vertices. A material can span unrelated devices."""
    vertices=[]
    faces=[]
    parent={}
    def root(v):
        while parent[v]!=v:
            parent[v]=parent[parent[v]]
            v=parent[v]
        return v
    for line in io.BytesIO(raw):
        fields=line.partition(b"#")[0].split()
        if not fields or fields[0] in (b"vt",b"vn",b"mtllib",b"o",b"g",b"s",b"usemtl"):
            continue
        if fields[0]==b"v" and len(fields)==4:
            p=tuple(_number(n,"网格坐标") for n in fields[1:])
            if len(vertices)>=320000 or max(map(abs,p))>1e5:
                raise ValidationError("OBJ 坐标或顶点数超限，建议先精简网格。")
            parent.setdefault(p,p)
            vertices.append(p)
        elif fields[0]==b"f" and len(fields)==4:
            if len(faces)>=450000:
                raise ValidationError("OBJ 超过 45 万个三角面。请降低网格精度。")
            tri=[]
            for tok in fields[1:]:
                index=tok.partition(b"/")[0]
                if len(index)>9 or not index.removeprefix(b"-").isdigit():
                    raise ValidationError(BAD)
                k=int(index)
                if k==0 or abs(k)>len(vertices):
                    raise ValidationError("OBJ 三角面引用了不存在的顶点。")
                tri.append(vertices[k-1 if k>0 else k])
            a=root(tri[0])
            parent[root(tri[1])]=a
            parent[root(tri[2])]=a
            faces.append(tri)
        else:
            raise ValidationError(BAD)
    groups=defaultdict(list)
    for face in faces:
        groups[root(face[0])].append(face)
        if len(groups)>1600:
            raise ValidationError("OBJ 包含太多独立网格，请关闭丝印、走线和过孔模型。")
    if not groups:
        raise ValidationError(BAD)
    return groups.values()


def _bounds(tris):
    pts=[p for tri in tris for p in tri]
    return [f(p[k] for p in pts) for f in (min,max) for k in range(3)]


def _merge(boxes):
    # A body, pins and printing can be disconnected. Merge touching envelopes
    # rather than invent an electrical reference from a material name.
    merged=[]
    for b in boxes:
        i=0
        while i<len(merged):
            r=merged[i]
            if all(min(b[j+3],r[j+3])+.03>=max(b[j],r[j]) for j in range(3)):
                b=[min(b[j],r[j]) for j in range(3)]+[max(b[j],r[j]) for j in range(3,6)]
                merged.pop(i)
                i=0
            else:
                i+=1
        merged.append(b)
    if len(merged)>149 or any(min(c-a for c,a in zip(b[3:],b))<.0001 for b in merged):
        raise ValidationError("OBJ 零件过多或含零厚度贴图。请只导出板体和元件模型。")
    return merged


def _flat(tris,b):
    if not .1999<=b[5]-b[2]<=20.001:
        return False
    for tri in tris:
        if any(min(abs(p[2]-b[2]),abs(p[2]-b[5]))>1e-5 for p in tri):
            return False
        if max(p[2] for p in tri)-min(p[2] for p in tri)>1e-5:
            if len({tuple(p[:2]) for p in tri})!=2:
                return False
    return True


def _split(raw):
    slabs=[]
    parts=[]
    for tris in _groups(raw.removeprefix(b"\xef\xbb\xbf")):
        box=_bounds(tris)
        if abs(box[5])<=1e-5 and _flat(tris,box):
            slabs.append((box,tris))
        else:
            parts.append(box)
    if len(slabs)!=1:
        raise ValidationError(BAD)
    return slabs[0][1],_merge(parts)


def read_model(path):
    path=Path(path)
    raw,sha=_content(path)
    bare=path.suffix.lower()==".stl"
    boxes=[]
    if not bare:
        tris,boxes=_split(raw)
        if len(tris)>36000:
            raise ValidationError("板体曲面过细，建议用简化装配体或原生工程。")
        raw=_binary(tris)
    with tempfile.TemporaryDirectory(prefix="pcb-") as tmp:
        model=Path(tmp)/"board.stl"
        model.write_bytes(raw)
        from .stl import read_stl
        mesh=read_stl(model,"mm")
        tris=mesh["triangles_mm"]
        if len(tris)>36000:
            raise ValidationError("板体超过 36000 面，请精简网格。")
        b=_bounds(tris)
        if not _flat(tris,b):
            raise ValidationError(FLAT)
        part=inspect_part(model,"mm","z",(b[2]+b[5])/2)
    if len(part.section["areas"])!=1:
        raise ValidationError(FLAT)
    rim=part.section["areas"][0]["points"]
    circles=[[h.u,h.v,h.diameter] for h in part.holes]
    return dict(rim=rim,circles=circles,thickness=b[5]-b[2],boxes=boxes,
                notes=part.notes,sha=sha,kind="裸板 STL" if bare else "装配 OBJ")


def _items(scan,z,refs):
    items=[]
    for ref,b in zip(refs,scan["boxes"],strict=True):
        delta=z+scan["thickness"]
        box=list(b)
        box[2]+=delta
        box[5]+=delta
        items.append(dict(ref=ref,box=box))
    return items


def standalone(path,z=8.,mount_diameter=None):
    z=val(z,"板底 Z")
    scan=read_model(path)
    holes=[]
    if mount_diameter is not None:
        d=val(mount_diameter,"安装孔公称直径",.4,80.)
        holes=[h for h in scan["circles"] if abs(h[2]-d)<=.05]
        if not holes:
            raise ValidationError("未找到该孔径 ±0.05 mm 的可信圆形通孔，请核对单位与孔径。")
    refs=[f"M{n+1:02d}" for n in range(len(scan["boxes"]))]
    items=[pcb_item(scan["rim"],z,scan["thickness"]),*_items(scan,z,refs)]
    notes=[f'{scan["kind"]} · 毫米，按导出网格。SHA256 {scan["sha"]}',
           f'检出 {len(scan["circles"])} 个近圆通孔。'+
           (f'按孔径 {d:g} ±0.05 mm 选了 {len(holes)} 个，须逐孔核实用途。' if holes else
            "未指定安装孔径，本次不对孔。"),
           "M 编号为相触零件的合并包络，包含引脚。模型不能证明元件完整性或电气位号，请与原工程逐件核对。"
           if refs else "仅裸板。未核对元件、焊脚和散热片。"]
    notes.extend(scan["notes"][:5])
    return board(scan["kind"],items,holes,notes=notes,blank="" if refs else "model")

def _near_contour(a,b):
    from .core import _distance_segment
    from .trial_planar import edges
    for p,q in edges(a):
        mid=[(x+y)/2 for x,y in zip(p,q)]
        if any(min(_distance_segment(t,u,v) for u,v in edges(b))>.10 for t in (p,mid)):
            return False
    return True


def linked(pcb,path,z,thickness,holes):
    """Allow direct XY binding only. A transformed or ambiguous assembly is unsafe."""
    from .native_contour import CURVE_NOTICE
    scan=read_model(path)
    if abs(scan["thickness"]-thickness)>.05:
        raise ValidationError(f'OBJ 板厚约 {scan["thickness"]:.3f} mm，与输入不符。请核实板厚及版本。')
    rim=pcb["outline"]
    if rim[0]==rim[-1]:
        rim=rim[:-1]
    model=scan["rim"]
    if (max(len(model),len(rim))>512 or not _near_contour(rim,model) or
            not _near_contour(model,rim)):
        raise ValidationError("OBJ 与原生板框不匹配。请核对版本、坐标系和单位。")
    circles=list(scan["circles"])
    for h in pcb.get("holes",[]):
        # Check electrical through holes too, but never promote them to mounts.
        matches=[i for i,(x,y,d) in enumerate(circles)
                 if (h["x"]-x)**2+(h["y"]-y)**2<=.10**2 and abs(h["diameter"]-d)<=.10]
        if len(matches)!=1:
            raise ValidationError(f'OBJ 不能唯一匹配原生孔 {h.get("name","")}。请核对版本与孔位。')
        circles.pop(matches[0])
    targets=pcb.get("components",[])
    refs=[]
    for b in scan["boxes"]:
        hits=[c["ref"] for c in targets if b[0]-.1<=c["x"]<=b[3]+.1 and b[1]-.1<=c["y"]<=b[4]+.1]
        if len(hits)!=1 or hits[0] in refs:
            raise ValidationError("有模型不能唯一对应到一个封装原点。请检查错版、相邻元件或改用尺寸表。")
        refs.append(hits[0])
    missing=[c["ref"] for c in targets if c["ref"] not in refs]
    notes=[f'原生板框、圆孔与 OBJ 几何对照。板厚取较大值。SHA256 {scan["sha"]}',
           f'按同一坐标下的封装原点关联 {len(refs)} 个包络，计入引脚。'
           '位置不能证明型号和朝向正确，请核对位号、焊脚和未绑定模型。',
           "安装孔取自原生工程中已选的独立非金属化无网络圆孔，需按实物确认。"]
    if CURVE_NOTICE in pcb.get("warnings",[]):
        notes.append(CURVE_NOTICE)
    # Cover both possible Z placements within the accepted thickness tolerance.
    height=max(thickness,scan["thickness"])
    parts=_items(scan,z,refs)
    for row in parts:
        row["box"][2]-=max(0.,scan["thickness"]-thickness)
        row["box"][5]+=max(0.,thickness-scan["thickness"])
    return board("嘉立创工程 + OBJ", [pcb_item(rim,z,height),*parts],holes,missing,notes)
