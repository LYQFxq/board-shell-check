"""Native Z-buffer view in assembly space. Viewing never modifies geometry."""
from dataclasses import dataclass
from itertools import chain
import math
from . import footprint
from .orbit import frame
from .stl import _cross3
from .ui_mesh import shade_mesh
from .trial_render import encode

# Each material occupies 32 consecutive ramp values in the shared depth raster.
RAMPS={"shell":((38,79,103),(102,196,198)), "board":((14,81,65),(80,166,120)),
       "peer":((60,76,99),(180,194,213)), "selected":((12,52,151),(58,141,255)),
       "conflict":((146,27,37),(248,89,75))}
STYLES={"shell":"实体壳","xray":"半透明","body":"仅元件"}


@dataclass(frozen=True)
class Model:
    triangles: object
    bounds: tuple
    members: list
    sweep: list
    board: str
    ref: str
    sweep_rim: object = None


@dataclass(frozen=True)
class Camera:
    width:int
    height:int
    point:object
    scale:float


def scene(study,result,index):
    row=result["rows"][index]
    members=[]
    conflict={(r["board"],r["ref"]) for r in (*row["body_conflicts"],*row["peer_hits"]) if r["state"]=="blocked"}
    conflict.update((r["board"],"PCB") for r in row.get("board_fit",[]) if r["state"] in ("hit","inside"))
    for part in study.report["rows"]:
        if row["board"] and part["board"] not in ("",row["board"]):
            continue
        key=(part["board"],part["ref"])
        if key==(row["board"],row["ref"]):
            role,box="selected",row["body_mm"]
        else:
            role="conflict" if key in conflict else "board" if key[1]=="PCB" else "peer"
            box=part["box"]
        members.append(dict(ref=part["ref"],board=part["board"],box=box,role=role))
        if part.get("outline_mm"):
            members[-1]["outline_mm"]=part["outline_mm"]
            if part["state"] in ("hit","inside") and part.get("witness_mm"):
                members[-1]["contact_mm"]=part["witness_mm"]
    b=study.mesh["bounds_mm"]
    rim=next((m.get("outline_mm") for m in members if m["role"]=="selected"),None)
    return Model(study.mesh["triangles_mm"],tuple(b["min"]+b["max"]),members,row["sweep_mm"],
                 row["board"],row["ref"],rim if row.get("sweep_shape")=="board-z" else None)


def projection(model,width,height,yaw,pitch,zoom,offset=(0.,0.)):
    center,scale=frame(model.bounds,width,height,12,zoom)
    a,e=math.radians(yaw),math.radians(pitch)
    co,si,ce,se=math.cos(a),math.sin(a),math.cos(e),math.sin(e)
    def point(p):
        x=(p[0]-center[0])*scale
        y=(p[1]-center[1])*scale
        z=(p[2]-center[2])*scale
        d=x*si-y*co
        return (width*.5+offset[0]+x*co+y*si,height*.5+offset[1]+d*se-z*ce,d*ce+z*se)
    return Camera(width,height,point,scale)


def corners(box):
    return [(box[3*x],box[3*y+1],box[3*z+2]) for z in (0,1) for y in (0,1) for x in (0,1)]


def edges(box, rim=None):
    if rim:
        return [((*a,z),(*b,z)) for z in (box[2],box[5]) for a,b in footprint.edges(rim)]+[
            ((*a,box[2]),(*a,box[5])) for a in rim]
    q=corners(box)
    return [(q[i],q[i+bit]) for i in range(8) for bit in (1,2,4) if not i&bit]


def _box(box, rim=None):
    if rim:
        z,Z=box[2],box[5]
        for a,b,c in footprint.cells(rim):
            yield (*a,z),(*c,z),(*b,z)
            yield (*a,Z),(*b,Z),(*c,Z)
        from .core import _signed_area
        for a,b in footprint.edges(rim if _signed_area(rim)>0 else rim[::-1]):
            yield (*a,z),(*b,z),(*b,Z)
            yield (*a,z),(*b,Z),(*a,Z)
        return
    p=corners(box)
    for a,b,c,d in ((0,2,3,1),(4,5,7,6),(0,1,5,4),(2,6,7,3),(0,4,6,2),(1,3,7,5)):
        yield (p[a],p[b],p[c])
        yield (p[a],p[c],p[d])


def _palette():
    table=[(244,248,251)]
    for dark,light in RAMPS.values():
        table.extend(tuple(round(a+(b-a)*i/31) for a,b in zip(dark,light)) for i in range(32))
    return table


PALETTE=_palette()
CHANNELS=[bytes(ch)+bytes(256-len(ch)) for ch in zip(*PALETTE)]


def _faces(camera,tris,kind):
    start=1+32*tuple(RAMPS).index(kind)
    for t in tris:
        screen=[camera.point(p) for p in t]
        nx,ny,nz=_cross3(*screen)
        if nz>=0:
            continue
        level=max(0.,min(1.,(.38*nx+.65*ny-.65*nz)/math.hypot(nx,ny,nz)))
        yield screen,start+round(31*level)


def render(model,camera,mode,cancelled=None):
    if mode not in STYLES:
        raise ValueError("请选择装配显示方式。")
    w,h=camera.width,camera.height
    parts=list(chain.from_iterable(_faces(camera,_box(v["box"],v.get("outline_mm")),v["role"])
                                   for v in model.members))
    walls=_faces(camera,model.triangles,"shell") if mode!="body" else ()
    front=shade_mesh(w,h,chain(walls,parts),cancelled)
    rgb=bytearray(3*w*h)
    for i,channel in enumerate(CHANNELS):
        rgb[i::3]=front.translate(channel)
    if mode=="xray":
        back=shade_mesh(w,h,parts,cancelled)
        for i,level in enumerate(front):
            if i%8192==0 and cancelled is not None and cancelled.is_set():
                return None
            if 0<level<=32:
                k=3*i
                a,b,c=PALETTE[back[i]]
                rgb[k]=(rgb[k]+3*a)//4
                rgb[k+1]=(rgb[k+1]+3*b)//4
                rgb[k+2]=(rgb[k+2]+3*c)//4
    return encode(rgb,w,h)
