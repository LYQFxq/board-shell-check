"""Board-only screen. Coordinates are always front-view millimetres."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
import math

from .core import ValidationError, _distance_segment, _inside_polygon


class _Region:
    """Conservative bounds. The index only excludes shapes that cannot win or touch."""
    __slots__="bounds","children","members"

    def __init__(self,items):
        self.children=None
        if len(items)<=24:
            self.members=items
            self.bounds=(min(x.x-x.u-x.r for _,x in items),min(x.y-x.v-x.r for _,x in items),
                         max(x.x+x.u+x.r for _,x in items),max(x.y+x.v+x.r for _,x in items))
        else:
            xs=[m.x for _,m in items]
            ys=[m.y for _,m in items]
            horiz=max(xs)-min(xs)>=max(ys)-min(ys)
            items.sort(key=lambda t:t[1].x if horiz else t[1].y)
            n=len(items)//2
            left,right=self.children=(_Region(items[:n]),_Region(items[n:]))
            a,b,c,d=left.bounds
            l,t,r,u=right.bounds
            self.bounds=(min(a,l),min(b,t),max(c,r),max(d,u))

    def lower_bound(self,x,y):
        a,b,c,d=self.bounds
        return max(a-x,x-c,b-y,y-d,0.)

    def candidates(self,x,y,radius,closest,mount):
        found=[]
        def walk(node):
            nonlocal closest
            if node.lower_bound(x,y)>max(closest,radius)+1e-8:
                return
            if node.children:
                a,b=node.children
                if b.lower_bound(x,y)<a.lower_bound(x,y):
                    a,b=b,a
                walk(a)
                walk(b)
            else:
                found.extend(node.members)
                for _,m in node.members:
                    if m.kind!="待核孔" and not (mount and m.kind=="孔口"):
                        closest=min(closest,m.distance(x,y))
        walk(self)
        return (m for _,m in sorted(found))

    def window(self,l,b,r,t):
        x1,y1,x2,y2=self.bounds
        if x1>r or x2<l or y1>t or y2<b:
            return
        if self.children:
            for group in self.children:
                yield from group.window(l,b,r,t)
        else:
            yield from self.members


@dataclass(frozen=True, slots=True)
class Opening:
    """Disk dilated by a centred rectangle of half-sizes u, v."""
    ref: str
    x: float
    y: float
    r: float
    u: float = 0.
    v: float = 0.
    kind: str = "开窗"

    def distance(self, x, y):
        dx = abs(x-self.x)-self.u
        dy = abs(y-self.y)-self.v
        return math.hypot(max(dx, 0), max(dy, 0))+min(max(dx, dy), 0)-self.r


@dataclass(frozen=True)
class Plate:
    name: str
    outline: tuple
    holes: tuple
    marks: tuple
    notes: tuple = ()
    source: str = "演示板"
    digest: str = ""
    complete: bool = True


    @cached_property
    def index(self):
        return _Region(list(enumerate(self.marks))) if len(self.marks)>480 else None


@dataclass(frozen=True, slots=True)
class Check:
    nearest: str
    gap: float
    limit: float
    clear: bool
    touching: int
    pending: tuple = ()

    @property
    def usable(self):
        return self.clear and not self.pending


def probe(board, x, y, diameter, offset, extra, *, others=(), mount=0):
    """Worst projected edge distance to an opening, hole or the outline."""
    if not all(math.isfinite(v) for v in (x,y,diameter,offset,extra)) or min(offset,extra)<0 or diameter<=0:
        raise ValidationError("请核对头径、位置及余量。")
    if (type(mount) is not int or not 0<=mount<=len(board.holes) or
            (mount and math.dist(board.holes[mount-1][:2],(x,y))>.002)):
        raise ValidationError("支点与所选安装孔不同心。请重新选择对应孔，或按壳上螺钉检查。")
    boundary = board.outline
    closest = min(_distance_segment((x,y), p, boundary[i-1]) for i,p in enumerate(boundary))
    if not _inside_polygon((x,y), boundary):
        closest = -closest
    ref = "板边"
    radius = diameter/2+offset
    count = 0
    pending = []
    if mount:
        a,b,d=board.holes[mount-1]
        if (diameter-d)/2<=offset+math.hypot(x-a,y-b)+1e-10:
            pending.append("支撑面可能未覆盖整圈孔边")
    for i,(a,b,d) in enumerate(board.holes,1):
        if i==mount:
            continue
        r = math.hypot(a-x, b-y)-d/2
        if r < closest:
            ref, closest = f"孔 {i}", r
    for i,(a,b,d,*ident) in enumerate(others,1):
        r = math.hypot(x-a,y-b)-d/2-offset
        if r < closest:
            ref, closest = f"相邻支点 {ident[0] if ident else i}", r
    candidates=board.index.candidates(x,y,radius+extra,closest,mount) if board.index else board.marks
    for pt in candidates:
        if mount and pt.kind=="孔口" and pt.ref==f"孔 {mount} 开窗":
            continue
        distance = pt.distance(x, y)
        if pt.kind=="待核孔":
            if distance <= radius+extra:
                pending.append(pt.ref)
            continue
        if distance <= radius:
            count += 1
        if distance < closest:
            ref, closest = pt.ref, distance
    gap = closest-radius
    limit = max(0, math.floor((closest-offset-extra)*200+1e-9)/100)
    if extra==0 and limit>0 and closest-offset-limit/2<=1e-10:
        limit=round(limit-.01,2)
    return Check(ref, gap, limit, gap+1e-10>=extra and gap>1e-10, count, tuple(pending))



AXES = {"下":(0,-1), "上":(0,1), "左":(-1,0), "右":(1,0)}


def shifts(board, x, y, diameter, offset, extra, *, others=(), mount=0):
    """Nearest feasible step in each cardinal direction. Never modify the original board."""
    if probe(board,x,y,diameter,offset,extra,others=others,mount=mount).clear or mount:
        return {}
    from dataclasses import replace
    horizon = diameter/2+offset+extra+5.000001
    if board.index:
        region=board.index.window(x-horizon,y-horizon,x+horizon,y+horizon)
        marks=(m for idx,m in region)
    else:
        marks=board.marks
    local = replace(board,marks=tuple(m for m in marks if m.distance(x,y)<=horizon))
    result = {}
    for label,(dx,dy) in AXES.items():
        for i in range(1,101):
            if probe(local, x+dx*i/20, y+dy*i/20, diameter, offset, extra, others=others).usable:
                result[label]=i/20
                break
    return dict(sorted(result.items(), key=lambda item:item[1]))


def from_native(pcb):
    """Geometry from a validated read_project result, including optional pad envelopes."""
    if not pcb or not pcb.get("outline"):
        raise ValidationError("请选择并读取一块 PCB。")
    holes, marks = [], []
    bounds = {(c["ref"], p["local_id"]): p.get("rear_bound")
              for c in pcb.get("components",[]) for p in c.get("pins",[]) if p.get("local_id")}
    candidates = set(pcb.get("default_selected_hole_ids",[]))
    estimate = 0
    for h in pcb["holes"]:
        x, y, d = h["x"], h["y"], h["diameter"]
        if (h["id"] in candidates and h["origin"]=="standalone" and h["source_kind"]=="pad"
                and not h["metallized"] and not h.get("net")):
            holes.append((x,y,d))
            continue
        pad = bounds.get((h.get("component_ref"),h["local_id"]))
        name = h.get("name") or h["id"]
        if pad:
            r,u,v = pad
            if not all(math.isfinite(n) and 0<=n<=5000 for n in pad):
                raise ValidationError(f"{name} 读到无效焊盘范围。")
            marks.append(Opening(name,x,y,r,u,v,"焊盘包络"))
        else:
            kind = "定位孔" if h["source_kind"]=="fill" or not h["metallized"] else "钻孔"
            marks.append(Opening(name,x,y,d/2,kind=kind))
            estimate += kind=="钻孔"
    rim = tuple(tuple(q) for q in pcb["outline"])
    if rim[-1]==rim[0]:
        rim=rim[:-1]
    notes = ["原生板只核所读通孔与焊盘包络，不含阻焊开窗、焊锡和底面贴片。请用生产包复核。"]
    if estimate:
        notes.append(f"其中 {estimate} 处仅有钻孔，未取得焊盘外形。")
    if not marks:
        notes.append("未读到可查焊脚，仅能核对板边与候选孔。")
    return Plate(pcb.get("source_name","嘉立创 PCB"),rim,tuple(holes),tuple(marks),
                 tuple(notes),"原生 PCB",pcb.get("source_sha256",""),False)

@dataclass(frozen=True, slots=True)
class Fixture:
    ref: str
    x: float
    y: float
    d: float
    mounted: bool = False


def _args(board,spots,i):
    item=spots[i]
    others=tuple((s.x,s.y,s.d,s.ref) for j,s in enumerate(spots) if j!=i)
    mount=0
    if item.mounted:
        holes=[n for n,(x,y,d) in enumerate(board.holes,1) if math.hypot(item.x-x,item.y-y)<=.002]
        mount=holes[0] if len(holes)==1 else -1
    return mount,others


def evaluate(board,spots,offset,extra):
    if len(spots)>12 or len({s.ref for s in spots})!=len(spots):
        raise ValidationError("最多核对 12 个支点，编号不能重复。")
    checks=[]
    for i,s in enumerate(spots):
        mount,others=_args(board,spots,i)
        if mount<0:
            checks.append(Check("未配对安装孔",0,0,False,0,("请核对同心孔",)))
        else:
            checks.append(probe(board,s.x,s.y,s.d,offset,extra,others=others,mount=mount))
    return tuple(checks)


def move_choices(board,spots,i,offset,extra):
    mount,others=_args(board,spots,i)
    s=spots[i]
    if mount:
        return {}
    return shifts(board,s.x,s.y,s.d,offset,extra,others=others)


def from_board(b):
    z=b.pcb["box"][2]
    marks=[]
    for item in b.items[1:]:
        x,y,bottom,u,v,w=item["box"]
        if bottom<z:
            marks.append(Opening(item["ref"],(x+u)/2,(y+v)/2,0,(u-x)/2,(v-y)/2,"板背器件"))
    rim=tuple(map(tuple,b.rim))
    if rim and rim[0]==rim[-1]:
        rim=rim[:-1]
    notes=["板位记录仅看已提供的板背包络与安装孔，不含焊点、阻焊和未提供的器件。"]
    if b.missing:
        notes.append(f"记录中另有 {len(b.missing)} 项未补齐。")
    return Plate(b.label,rim,tuple(map(tuple,b.holes)),tuple(marks),
                 tuple(notes),"板位记录","",False)


def example(version):
    """Two independent teaching fixtures. No customer file or live telemetry."""
    delta=4 if version=="A" else 0
    marks=[Opening("J1.1",14,42,.95),Opening("J1.2",16.54,42,.95),
           Opening("JP2.2",49.27,36+delta,.9508),Opening("JP2.1",46.73,36+delta,.0508,.9,.9),
           Opening("J2.1",52.19,35+delta,.0508,.85,.85),Opening("J2.2",54.73,35+delta,.9008),
           Opening("K1.1",20,12,1.2),Opening("K1.2",27.5,12,1.2)]
    for i in range(6):
        marks.extend([Opening(f"U1.{i+1}",28,24+2.54*i,.86),
                      Opening(f"U1.{12-i}",38,24+2.54*i,.86)])
    return Plate(f"支架样例 {version}",((0.,0.),(66.,0.),(66.,56.),(0.,56.)),
                 ((5.,5.,2.7),(61.,5.,2.7),(61.,51.,2.7),(5.,51.,2.7)),tuple(marks),
                 ("自建尺寸示例。只核对平面投影，焊锡高度、支架强度与接触需实物确认。",))
