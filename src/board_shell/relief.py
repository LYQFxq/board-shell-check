"""Conservative local relief on downward-facing, straight ribs and hollow bosses.

Input is one closed, positively oriented shell. Only modify a copy and preserve the
outer bounds and bore axes. The caller must re-open it and fit all envelopes again.
"""
from __future__ import annotations

from collections import defaultdict
import math

from .core import ValidationError
from .obstacles import _rectangle_polygon
from .module_library import val
from .tray import _binary, _normal


def _edges(t):
    return zip(t, (t[1],t[2],t[0]))


def _caps(tris):
    links, pending = defaultdict(list), set()
    for i, t in enumerate(tris):
        for p in t:
            links[p].append(i)
        if t[0][2] == t[1][2] == t[2][2] and _normal(t)[2] < -.99999:
            pending.add(i)
    while pending:
        todo = [pending.pop()]
        group, vertices = set(), set()
        while todo:
            i = todo.pop()
            group.add(i)
            for v in tris[i]:
                if v not in vertices:
                    vertices.add(v)
                    for j in links[v]:
                        if j in pending:
                            pending.remove(j)
                            todo.append(j)
        if not 4 <= len(vertices) <= 512:
            continue
        skirt = {j for v in vertices for j in links[v]}-group
        anchors = {p for j in skirt for p in tris[j]}-vertices
        if not anchors or min(p[2] for p in anchors) < min(vertices)[2]+1:
            continue
        if any(abs(_normal(tris[j])[2]) > .005 for j in skirt):
            continue
        x,y,z = map(min, zip(*vertices))
        u,v,_ = map(max, zip(*vertices))
        if max(u-x,v-y) > 50 or min(u-x,v-y) < .5:
            continue
        c = ((x+u)/2,(y+v)/2)
        free = min(p[2] for p in anchors)-1
        info = dict(faces=group, vertices=vertices, skirt=skirt, center=c, z=z, limit=free,
                    bounds=(x,y,u,v))
        if (len(vertices)==4 and len(group)==2 and
                all(p[0] in (x,u) and p[1] in (y,v) for p in vertices)
                and max(u-x,v-y) >= 1.5*min(u-x,v-y)):
            yield dict(info, kind="rib")
        elif len(vertices) >= 24 and len(vertices)==len(group):
            radii = {p:math.dist(p[:2],c) for p in vertices}
            ri,ro = min(radii.values()),max(radii.values())
            if (ro-ri < .8 or ri < .5 or
                    any(min(abs(r-ri),abs(r-ro)) > .002 for r in radii.values())):
                continue
            outer = {p for p,r in radii.items() if r > (ri+ro)/2}
            edges = [(a,b) for i in sorted(group) for a,b in _edges(tris[i])
                     if a in outer and b in outer]
            full = set(edges)
            edges = [(a,b) for a,b in edges if (b,a) not in full]
            if (len(edges)==len(outer) and len(outer) >= 12 and
                    max(math.dist(a,b) for a,b in edges) < .65*ro and
                    all(any(math.dist(p[:2],q[:2]) < .001 for q in anchors) for p in outer)):
                yield dict(info, kind="boss", inner=ri, radius=ro, outside=outer, edges=edges)


def features(mesh):
    """Recognized candidate surfaces, not evidence of load capacity or fastening."""
    caps = list(_caps(mesh["triangles_mm"]))
    return sorted(caps, key=lambda f:(f["z"],f["center"]))


def _obstacles(f, items, gap):
    x,y,u,v = f["bounds"]
    for item in items:
        a,b,c,d,e,h = item["box"]
        if h+gap <= f["z"]+1e-6 or c-gap > f["limit"]:
            continue
        if a-gap>=u or d+gap<=x or b-gap>=v or e+gap<=y:
            continue
        if item.get("outline_mm"):
            pad = [(x-gap,y-gap),(u+gap,y-gap),(u+gap,v+gap),(x-gap,v+gap)]
            if not _rectangle_polygon(pad,item["outline_mm"])[0]:
                continue
        radial = math.hypot(max(a-gap-f["center"][0],0,f["center"][0]-d-gap),
                            max(b-gap-f["center"][1],0,f["center"][1]-e-gap))
        if f["kind"]=="rib" or radial < f["radius"]:
            yield item["ref"],h+gap,radial


def _relieve(tris, f, problems, wall):
    bottom = f["z"]
    neck = f.get("radius")
    ceiling = bottom
    for ref, height, radial in problems:
        safe = math.ceil((height+.06)*100)/100
        if f["kind"]=="boss" and radial > f["inner"]+wall+.06:
            neck = min(neck,math.floor((radial-.05)*100)/100)
            ceiling = max(ceiling,safe)
        elif f["kind"]=="boss" and ref != "PCB":
            raise ValidationError("柱孔周围壁厚不足，保留原柱，请移动零件或改孔位。")
        else:
            bottom = max(bottom,safe)
    note = dict(kind=f["kind"], center_mm=list(f["center"]), original_z_mm=f["z"],
                new_z_mm=bottom, refs=sorted(set(p[0] for p in problems)))
    tapered = neck is not None and neck < f["radius"] and ceiling > bottom
    shoulder = ceiling+f["radius"]-neck+.2 if tapered else bottom
    if shoulder > f["limit"] or (f["kind"]=="boss" and bottom-f["z"]>3):
        raise ValidationError("靠近壳顶或需要大幅缩短柱体，请重新设计该处。")
    cap, side, extension = {},{},[]
    for p in f["vertices"]:
        low = (*p[:2],bottom)
        if tapered and p in f["outside"]:
            cap[p] = (*[a+(b-a)*neck/f["radius"] for a,b in zip(f["center"],p)],bottom)
            side[p] = (*p[:2],shoulder)
        else:
            cap[p] = side[p] = low
    if tapered:
        note.update(neck_mm=neck, original_radius_mm=f["radius"], bore_radius_mm=f["inner"],
                    taper_z_mm=[ceiling,shoulder])
        for a,b in f["edges"]:
            m,n = (*cap[a][:2],ceiling), (*cap[b][:2],ceiling)
            extension.extend([(cap[b],cap[a],m),(cap[b],m,n),(n,m,side[a]),(n,side[a],side[b])])
    changed = {}
    for group, mapping in ((f["faces"],cap),(f["skirt"],side)):
        for i in group:
            new = tuple(mapping.get(p,p) for p in tris[i])
            if sum(a*b for a,b in zip(_normal(new),_normal(tris[i]))) < .99:
                raise ValidationError("局部修改会翻转原有网格，已跳过。")
            changed[i]=new
    return changed,extension,note


def propose(mesh, items, gap, *, wall=.9, candidates=None):
    """Return an STL proposal or None. Never write to the source."""
    gap = val(gap,"预留",0.,20.)
    wall = val(wall,"柱壁预留",.5,10.)
    tris = mesh["triangles_mm"]
    changes, holds, used, extra = [],[],{},[]
    for f in features(mesh) if candidates is None else candidates:
        problems = list(_obstacles(f,items,gap))
        if not problems:
            continue
        try:
            modified,out,note = _relieve(tris,f,problems,wall)
            if used.keys() & modified.keys():
                raise ValidationError("相邻筋柱共用边界，请人工检查。")
            used.update(modified)
            extra.extend(out)
            changes.append(note)
        except ValidationError as exc:
            holds.append(dict(center_mm=list(f["center"]),reason=str(exc)))
    if not changes:
        return None,[],holds
    result = [used.get(i,t) for i,t in enumerate(tris)]+extra
    return _binary(result),changes,holds
