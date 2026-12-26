"""A flat 1:1 trial printable with the same outer contour and through holes."""
from __future__ import annotations

import math
import struct

from .core import ValidationError, _signed_area
from .tray import _binary
from .trial_planar import edges, triangulate


def solid(rings, thickness):
    rings = [list(map(tuple,r)) for r in rings]
    for i,r in enumerate(rings):
        if (_signed_area(r) > 0) != (i==0):
            r.reverse()
    tris = []
    for t in triangulate(rings):
        tris.append([(*p,0.) for p in reversed(t)])
        tris.append([(*p,thickness) for p in t])
    for r in rings:
        for a,b in edges(r):
            lo,hi = (*a,0.),(*b,0.)
            u,v = (*a,thickness),(*b,thickness)
            tris.extend([(lo,hi,v),(v,u,lo)])
    return _binary(tris)


def circle(x,y,diameter):
    steps = max(40,min(128,math.ceil(math.pi/math.acos(1-.015/diameter))))
    # Triangulate the actual single-precision contour to avoid vanishing
    # slivers between two rows of nearly collinear bore vertices in STL.
    return [struct.unpack("<ff",struct.pack("<ff",x+diameter/2*math.cos(i*math.tau/steps),
                                            y+diameter/2*math.sin(i*math.tau/steps)))
            for i in range(steps)]


def gauge(board):
    x,y,z,_,_,top = board.pcb["box"]
    if not .2 <= top-z <= 20:
        raise ValidationError("试打板厚应在 0.2 至 20 mm 之间。")
    rings = [[(a-x,b-y) for a,b in board.rim]]
    rings.extend(circle(a-x,b-y,d) for a,b,d in board.holes)
    return solid(rings,top-z)

def coupon(before,after,steps,features):
    """Cut the same region twice and put a flat cut edge down for slicing."""
    from pathlib import Path
    from .trial import Part
    from .trial_clip import crop
    from .trial_output import encode
    key=min(steps,key=lambda s:(s["kind"]!="rib","neck_mm" not in s))
    zone=next(f for f in features if list(f["center"])==key["center_mm"])
    x,y,u,v=zone["bounds"]
    z=zone["z"]-1.1
    report=dict(kind=key["kind"],center_mm=key["center_mm"])
    last=""
    for margin in (3.35,4.61,6.07):
        files={}
        box=[x-margin,y-margin,z,u+margin,v+margin,before["bounds_mm"]["max"][2]+.2]
        try:
            for name,mesh in [("before",before),("after",after)]:
                part=Part(Path(mesh["source_name"]),mesh,"z",z,{},(),())
                cut=crop(part,box,allow_split=True)
                placed,_=encode([[(a,-c,b) for a,b,c in tri] for tri in cut.triangles],{})
                files[f"section-{name}.stl"]=placed.data
                report[name+"_mm3"]=placed.report["volume_mm3"]
            if report["after_mm3"]>=report["before_mm3"]:
                raise ValidationError("局部试件未体现有效减料。")
            return files,dict(report,box_mm=box)
        except ValidationError as exc:
            last=str(exc)
    return {},dict(reason="局部切片未通过闭合检查。"+last)

def mockup(data,proof,mesh_reader):
    """Flat-bottom top-side height gauge. Never hide missing or overhanging blocks."""
    from .core import _inside_polygon
    from .obstacles import _through_inside
    from .stl import slice_stl
    from .trial_output import volume
    if data.missing:
        raise ValidationError("缺少元件尺寸，未生成带元件试打板。")
    x,y,z,_,_,top=data.pcb["box"]
    t=top-z
    if "volume_mm3" not in proof:
        raise ValidationError("带孔板框未通过回读，已停用元件试件。")
    rings=[[(a-x,b-y) for a,b in data.rim]]+[circle(a-x,b-y,d) for a,b,d in data.holes]
    for i,ring in enumerate(rings):
        if (_signed_area(ring)>0)!=(i==0):
            ring.reverse()

    pads=[]
    boxes=[]
    for item in data.items[1:]:
        a,b,_,u,v,h=item["box"]
        if h<=top+.0001:
            continue
        lo,hi=(a-.02,b-.02),(u+.02,v+.02)
        if (any(not _inside_polygon(p,data.rim) for p in (lo,hi,(lo[0],hi[1]),(hi[0],lo[1]))) or
                any(_through_inside(p,q,lo,hi) for p,q in edges(data.rim))):
            raise ValidationError(item["ref"]+" 伸出或过于靠近板边，未生成带元件试打板。")
        if any(math.hypot(max(a-c,0,c-u),max(b-d,0,d-v))<=diam/2+.02 for c,d,diam in data.holes):
            raise ValidationError(item["ref"]+" 贴近安装孔，未生成带元件试打板。")
        if any(c<u+.02 and a<e+.02 and d<v+.02 and b<f+.02 for c,d,e,f in boxes):
            raise ValidationError("元件投影相叠或贴合，未生成带元件试打板。")
        if min(u-a,v-b,h-top)<.01 or len(boxes)>=64:
            raise ValidationError("元件过薄或超出 64 件，未生成带元件试打板。")
        boxes.append((a,b,u,v))
        pads.append(([(a-x,b-y),(u-x,b-y),(u-x,v-y),(a-x,v-y)],h-z))
    if not pads:
        raise ValidationError("无板顶元件，仅生成板框试件。")
    triangles=[]
    def side(ring,lower,upper):
        for p,q in edges(ring):
            triangles.extend([((*p,lower),(*q,lower),(*q,upper)),((*p,lower),(*q,upper),(*p,upper))])
    for face in triangulate(rings):
        triangles.append([(*p,0.) for p in reversed(face)])
    for ring in rings:
        side(ring,0.,t)
    for face in triangulate(rings+[pad[::-1] for pad,_ in pads]):
        triangles.append([(*p,t) for p in face])
    extra=0.
    for pad,height in pads:
        side(pad,t,height)
        extra+=_signed_area(pad)*(height-t)
        for face in triangulate([pad]):
            triangles.append([(*p,height) for p in face])
    raw=_binary(triangles)
    mesh=mesh_reader(raw,"mockup.stl")
    bulk=volume(mesh["triangles_mm"])
    bores=slice_stl(mesh,"z",t*.5)["holes"]
    level=t+(min(h for _,h in pads)-t)/2
    blocks=slice_stl(mesh,"z",level)["areas"]
    if (mesh["quality"]["connected_surface_shells"]!=1 or len(bores)!=len(data.holes) or
            len(blocks)!=len(pads) or abs(mesh["bounds_mm"]["max"][2]-max(h for _,h in pads))>.002 or
            not math.isclose(bulk,proof["volume_mm3"]+extra,rel_tol=2e-5,abs_tol=.005)):
        raise ValidationError("元件试件回读未通过，已停用此导出。")
    return raw,dict(count=len(pads),height_mm=mesh["bounds_mm"]["max"][2],volume_mm3=bulk,
                    origin_mm=[x,y,z],sha256=mesh["source_sha256"])


# Fixed, local filenames. Never interpolate a user-provided reference into a path.
BACK_FILES = tuple(f"back-{i:02}.stl" for i in range(1,65))


def backing(data,mesh_reader):
    """Detach the lower boxes so both the PCB and the gauges can print flat."""
    from .core import _inside_polygon
    from .obstacles import _through_inside
    from .trial_output import volume
    x,y,base,*_=data.pcb["box"]
    below=[p for p in data.items[1:] if p["box"][2]<base-.0001]
    if not below:
        return {},[]
    if data.missing or len(below)>len(BACK_FILES):
        raise ValidationError("背面尺寸不全或超过 64 件。")
    files,parts,occupied={},[],[]
    for name,p in zip(BACK_FILES,below):
        a,b,z,u,v,hi=p["box"]
        ref=p["ref"]
        size=(u-a,v-b,base-z)
        if hi<base-.0001 or min(size)<.01:
            raise ValidationError(ref+" 未贴合板底或占位尺寸太小。")
        lo,upper=(a-.02,b-.02),(u+.02,v+.02)
        if (any(not _inside_polygon(pt,data.rim) for pt in (lo,upper,(lo[0],upper[1]),(upper[0],lo[1]))) or
                any(_through_inside(i,j,lo,upper) for i,j in edges(data.rim))):
            raise ValidationError(ref+" 超出或贴近板边。")
        if any(math.hypot(max(a-c,0,c-u),max(b-d,0,d-v))<=diam/2+.02 for c,d,diam in data.holes):
            raise ValidationError(ref+" 贴近安装孔。")
        if any(c<u+.02 and a<e+.02 and d<v+.02 and b<f+.02 for c,d,e,f in occupied):
            raise ValidationError(ref+" 与其他背面占位块相叠或贴合。")
        occupied.append((a,b,u,v))
        w,h,t=size
        raw=solid([[(0.,0.),(w,0.),(w,h),(0.,h)]],t)
        mesh=mesh_reader(raw,name)
        bounds=mesh["bounds_mm"]
        if (any(abs(hi-target)>.002 or abs(lo)>.002 for lo,hi,target in zip(bounds["min"],bounds["max"],size)) or
                not math.isclose(volume(mesh["triangles_mm"]),w*h*t,rel_tol=1e-5)):
            raise ValidationError(ref+" 背面占位块回读尺寸或体积不符。")
        parts.append(dict(file=name,ref=ref,size_mm=list(size),origin_mm=[a,b,z],
                          board_offset_mm=[a-x,b-y],sha256=mesh["source_sha256"]))
        files[name]=raw
    return files,parts
