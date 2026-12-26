"""A single physical PCB, its fixed envelopes, and explicitly chosen mounting bores."""
from __future__ import annotations

from dataclasses import dataclass
import math

from .core import ValidationError, _distance_segment, _inside_polygon, transform_point
from .curve_study import manual_items
from .module_library import val, vec
from .trial_planar import edges


@dataclass(frozen=True)
class Board:
    label: str
    items: list
    holes: list
    missing: tuple = ()
    notes: tuple = ()
    blank: str = ""  # native = outline preview, model = standalone physical blank

    @property
    def pcb(self):
        return self.items[0]

    @property
    def rim(self):
        x,y,_,u,v,_ = self.pcb["box"]
        return self.pcb.get("outline_mm") or [[x,y],[u,y],[u,v],[x,v]]


def board(label, items, holes=(), missing=(), notes=(), *, blank=""):
    items = manual_items(items)
    if sum(i["ref"]=="PCB" for i in items) != 1:
        raise ValidationError("一次仅放一块板，板框位号须为 PCB。")
    if len(set(i["board"] for i in items))>1:
        raise ValidationError("请先选定一个 PCB 版次。")
    items.sort(key=lambda row:row["ref"]!="PCB")
    if not isinstance(holes,(list,tuple)) or len(holes)>32:
        raise ValidationError("每板最多支持 32 个明确的安装孔。")
    if blank not in ("","native","model") or (blank and len(items)!=1):
        raise ValidationError("裸板预检只能包含一个板框。")
    result = Board(label,items,[],tuple(missing),tuple(notes),blank)
    for raw in holes:
        x,y,d = vec(raw,3,"孔心 X、Y、孔径")
        val(d,"孔径",.4,80)
        if (not _inside_polygon((x,y),result.rim) or
                min(_distance_segment((x,y),a,b) for a,b in edges(result.rim)) < d/2+.05):
            raise ValidationError("安装孔落在板外、缺口或过于靠近板边。请核实孔心和直径。")
        if any(math.hypot(x-X,y-Y)<(d+D)/2+.05 for X,Y,D in result.holes):
            raise ValidationError("安装孔重叠或过近。")
        result.holes.append([x,y,d])
    return result


def pcb_item(rim,z,thickness):
    x,y = map(min,zip(*rim))
    u,v = map(max,zip(*rim))
    return dict(ref="PCB",box=[x,y,z,u,v,z+thickness],outline_mm=rim)


SHAPES = {"rect":"矩形板", "notch":"L 形缺角板", "bevel":"八边削角板", "step":"凹槽板",
          "round":"圆形转接板", "wide":"超宽板", "cool":"散热试装板", "bump":"背面凸台圆板", "contact":"贴壳导热板"}


def sample(key):
    """Dimensioned geometry exercises, not exported customer designs."""
    holes = [[25,25,3.2],[95,25,3.2],[95,75,3.2],[25,75,3.2]]
    parts = [dict(ref="J1",box=[37.96,27.4,9.6,48.12,36.6,23.9]),
             dict(ref="J2",box=[81,28,9.6,92,36,19.9]),
             dict(ref="C4",box=[73.5,55,9.6,83.5,65,27.8]),
             dict(ref="U1",box=[54.31,45.31,9.6,61.31,52.31,15.1])]
    if key in ("rect","cool"):
        if key=="cool":
            parts[1]=dict(ref="J2",box=[78,28,9.6,89,36,19.9])
            parts[2]=dict(parts[2],ref="U2")
        rim = [(20,20),(100,20),(100,80),(20,80)]
    elif key=="contact":
        rim=[(20,20),(100,20),(100,80),(20,80)]
        parts=[dict(ref="T1",box=[68,68,9.6,78,78,36.7]),
               dict(ref="定位块",box=[70,34,9.6,76,42,22.])]
    elif key=="notch":
        rim = [(20,20),(100,20),(100,80),(40,80),(40,50),(20,50)]
        holes.pop()
    elif key=="bevel":
        rim = [(25,20),(95,20),(100,25),(100,75),(95,80),(25,80),(20,75),(20,25)]
    elif key=="step":
        rim = [(20,20),(100,20),(100,80),(71,80),(71,65),(51,65),(51,80),(20,80)]
    elif key in ("round","bump"):
        rim = [(60+29*math.cos(i*math.tau/48),50+29*math.sin(i*math.tau/48)) for i in range(48)]
        holes = [[60,26,3.2],[84,50,3.2],[60,74,3.2],[36,50,3.2]]
        parts = [parts[-1],dict(ref="J1",box=[46,31,9.6,54,36,23.9])]
        if key=="bump":
            parts.append(dict(ref="底部凸台",box=[41,40,5,53,49,8]))
    elif key=="wide":
        rim = [(-15,20),(135,20),(135,80),(-15,80)]
    else:
        raise ValidationError("未知的换板试验。")
    data=board(SHAPES[key],[pcb_item(rim,8,1.6)]+parts,holes,
                 notes=["人工几何试验。孔和器件用来复现避让问题，未连接电路。"])
    return pose(data,0,0,0,-1) if key=="contact" else data

def pose(data, rotation=0, x=0, y=0, z=0):
    """A rigid transform about world (0,0), with no rescaling or mirroring."""
    shift = dict(origin_x=x,origin_y=y,rotation_deg=rotation)
    z = val(z,"板位 Z 平移")
    items = []
    for item in data.items:
        a,b,c,d,e,h = item["box"]
        i,j = transform_point((a,b),shift)
        k,l = transform_point((d,e),shift)
        row = dict(item,box=[min(i,k),min(j,l),c+z,max(i,k),max(j,l),h+z])
        if item.get("outline_mm"):
            row["outline_mm"] = [transform_point(p,shift) for p in item["outline_mm"]]
        items.append(row)
    holes = [[*transform_point((a,b),shift),d] for a,b,d in data.holes]
    return board(data.label,items,holes,data.missing,data.notes,blank=data.blank)


def posts(features):
    return [p for p in features if p["kind"]=="boss"]


def compare(holes, features, tolerance=.3):
    found, pairs = posts(features), []
    for i,(a,b,d) in enumerate(holes):
        for j,p in enumerate(found):
            delta = math.dist((a,b),p["center"])
            if delta <= tolerance:
                pairs.append((delta,i,j))
    used, seen, result = set(),set(),[]
    for delta,i,j in sorted(pairs):
        if i in used or j in seen:
            continue
        used.add(i)
        seen.add(j)
        result.append(dict(hole=i+1,post=j+1,offset_mm=delta,
                           diameter_delta_mm=found[j]["inner"]*2-holes[i][2]))
    return dict(matched=len(result), holes=len(holes), posts=len(found), pairs=result,
                aligned=bool(len(result)==len(holes)>=2), tolerance_mm=tolerance)


def alignments(data, features, tolerance=.3):
    """Find rigid hole correspondences. Do not move a single item independently."""
    found = posts(features)
    if not 2 <= len(data.holes) <= len(found) or len(found)>64:
        return []
    result = []
    for deg in (0,90,180,270):
        xy = [transform_point((x,y),dict(rotation_deg=deg)) for x,y,d in data.holes]
        for post in found:
            dx,dy = (a-b for a,b in zip(post["center"],xy[0]))
            # Pair roughly from a seed and refine by the mean residual.
            match = compare([[x+dx,y+dy,d] for (x,y),(_,_,d) in zip(xy,data.holes)],
                            features,2*tolerance+1e-7)
            if not match["aligned"]:
                continue
            delta = [[a-b for a,b in zip(found[p["post"]-1]["center"],xy[p["hole"]-1])]
                     for p in match["pairs"]]
            dx,dy = [sum(q)/len(delta) for q in zip(*delta)]
            holes = [[x+dx,y+dy,d] for (x,y),(_,_,d) in zip(xy,data.holes)]
            refined = compare(holes,features,tolerance)
            if refined["aligned"]:
                result.append(dict(rotation=deg,shift=[dx,dy],**refined))
    return sorted(result,key=lambda r:(max(x["offset_mm"] for x in r["pairs"]),
                                       r["rotation"]!=0,math.hypot(*r["shift"])))
