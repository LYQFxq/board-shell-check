"""Functional faces on the same verified targets as the static curve study.

The swept region extends from the selected face straight past the shell and
all known obstacles. A path reaching outside is intentional. It is checked
separately from the six-face packaging reserve on the original target.
"""
from __future__ import annotations

from .core import ValidationError
from . import footprint
from .curve_fit import _facets, _row, _trim
from .module_library import caption, val, vec
from collections import Counter

# A binary STL stores float32 coordinates. Classify the nominal path first;
# allow this tiny guard only at the outer boundary of the design reserve.
GUARD = .00001
LABEL = {"blocked": "受阻", "touch": "贴面待核", "tight": "余量不足",
         "clear": "直通", "unknown": "待复核"}


def _first(facets, box, k, sign, start):
    """Closest axial contact over the entire face, including off-centre hits."""
    best = None
    for t in facets:
        if any(t[i] > box[i+3] or t[i+3] < box[i] for i in range(3)):
            continue
        for p in _trim(t[-1], box, (0,1,2)):
            key = (max(0., (p[k]-start)*sign), tuple(p))
            if best is None or key < best:
                best = key
    return (best[0],list(best[1])) if best else (None,None)


def _shell(facets, bounds, box, pad, k, sign, start):
    hit = _row(facets,bounds,box,0)
    status = {"hit":"blocked","inside":"blocked","touch":"touch","unknown":"unknown"}
    state = status.get(hit["state"],"clear")
    if state == "clear" and pad > GUARD:
        expanded = [v if i%3 == k else v+(-1 if i<3 else 1)*(pad-GUARD)
                    for i,v in enumerate(box)]
        outer = _row(facets,bounds,expanded,0)
        if outer["state"] in status:
            state, box = ("unknown" if outer["state"]=="unknown" else "tight"), expanded
    if state == "clear":
        return state, None, None
    d, p = _first(facets,box,k,sign,start)
    return state, d, p


def _vertical_board(facets,bounds,box,rim,pad,sign,start):
    """The actual straight Z extraction sweep, padded only in XY."""
    hit=_row(facets,bounds,box,0,rim)
    state={"hit":"blocked","inside":"blocked","touch":"touch","unknown":"unknown"}.get(hit["state"],"clear")
    extra=max(0.,pad-GUARD) if state=="clear" else 0.
    if not extra and state=="clear":
        return state,None,None
    regions=[]
    for cell in footprint.cells(rim):
        xs,ys=zip(*cell)
        regions.append(([min(xs)-extra,min(ys)-extra,box[2],max(xs)+extra,max(ys)+extra,box[5]],cell))
    best=None
    for x,y,z,X,Y,Z,tri in facets:
        if (z>box[5] or Z<box[2] or x>box[3]+extra or X<box[0]-extra or
                y>box[4]+extra or Y<box[1]-extra):
            continue
        for b,cell in regions:
            if x>b[3] or y>b[4] or X<b[0] or Y<b[1]:
                continue
            for p in footprint._trim_cell(_trim(tri,b,(0,1,2)),cell,extra):
                t=max(0.,(p[2]-start)*sign)
                if best is None or t<best[0]:
                    best=t,list(p)
    if best is None:
        return state,None,None
    return ("tight" if extra else state),best[0],best[1]


def _neighbors(rows, me, box, k, sign, start, sweep_rim=None):
    hits = []
    for other in rows:
        if other is me or (me["board"] and other["board"] not in ("",me["board"])):
            continue
        b = other["box"]
        widths = [min(b[i+3],box[i+3])-max(b[i],box[i]) for i in range(3)]
        if min(widths) < -1e-7:
            continue
        near = b[k if sign>0 else k+3]
        if sweep_rim:
            area, patch=footprint.intersection(sweep_rim,b)
            if patch is None:
                continue
            if area<=1e-12:
                widths[0]=0.
        if other.get("outline_mm"):
            area, patch = footprint.intersection(other["outline_mm"],box)
            if patch is None:
                continue
            if k < 2:
                near = patch[k if sign>0 else k+2]
            if area <= 1e-12:
                widths[0] = 0.
        travel = max(0.,(near-start)*sign)
        hits.append(dict(board=other["board"],ref=other["ref"],state="blocked" if min(widths)>1e-7 else "touch",
                         travel_mm=travel))
    return sorted(hits, key=lambda x:(x["travel_mm"],x["ref"]))


def _body_contacts(targets,item):
    """Positive-volume overlaps at rest only. A support face may intentionally touch."""
    box=item["box"]
    conflicts=[]
    mount="unrated"
    for other in targets:
        if other is item or item["board"] and other["board"] not in ("",item["board"]):
            continue
        b=other["box"]
        overlap=[min(b[j+3],box[j+3])-max(b[j],box[j]) for j in range(3)]
        if other.get("outline_mm") and other["board"] in ("",item["board"]):
            mount = footprint.mounting(other["outline_mm"],box)
        elif item["board"] and other["board"]==item["board"] and other["ref"]=="PCB":
            mount=("outside" if min(overlap[:2])<=1e-7 else
                   "overhang" if any(box[i]<b[i]-1e-7 or box[i+3]>b[i+3]+1e-7 for i in (0,1))
                   else "within")
        # A placed component normally rests on a PCB plane. Only positive penetration
        # beyond STL precision is a body conflict there. Lateral tangency needs review.
        support="PCB" in (item["ref"],other["ref"]) and abs(overlap[2])<=GUARD
        if min(overlap)>=-GUARD and not support:
            rim = other.get("outline_mm") or item.get("outline_mm")
            if rim:
                area, bounds = footprint.intersection(rim,box if other.get("outline_mm") else b)
                if bounds is None:
                    continue
                overlap[:2] = [bounds[2]-bounds[0],bounds[3]-bounds[1]]
                if area <= 1e-12:
                    overlap[0] = 0.
            conflicts.append(dict(board=other["board"],ref=other["ref"],overlap_mm=overlap,box_mm=b,
                                  state="blocked" if min(overlap)>GUARD else "touch"))
            if rim:
                conflicts[-1]["overlap_xy_mm2"] = area
    return conflicts,mount


def _profile(study, item, axes, kind, size, offset):
    u, v, k, sign = axes
    b = item["box"]
    pos = b[k+3] if sign > 0 else b[k]
    face = [b[u],b[v],b[u+3],b[v+3]]
    floor, old, source = 0., None, "body"
    if study.proof and item["board"] and kind=="face" and k==1 and sign<0:
        p = study.proof.reference.boards[item["board"]]["port"]
        if p["ref"] == item["ref"]:
            delta = study.report["shift_mm"]
            face = [a+delta[i%2*2] for i,a in enumerate(p["envelope_uz_mm"])]
            pos = p["front_xy_mm"][1]+delta[1]
            floor = p["required_clearance_mm"]
            old = [a+delta[i%2*2] for i,a in enumerate(p["opening_uz_mm"])]
            source = "review"
    if kind == "tool":
        mid = [(face[i]+face[i+2])/2+offset[i] for i in (0,1)]
        if not all(face[i]<=mid[i]<=face[i+2] for i in (0,1)):
            raise ValidationError("工具中心偏出元件工作面，请减小偏移。")
        face = [mid[i]+s*size[i]/2 for s in (-1,1) for i in (0,1)]
        source = "tool"
    return face,pos,floor,old,source


def _route(study, facets, dimensions, targets, item, axes, settings):
    face,start,floor,old,source = dimensions
    u,v,k,sign = axes
    bounds = study.mesh["bounds_mm"]
    box = list(item["box"])
    box[u],box[v],box[u+3],box[v+3] = face
    end = k+3 if sign>0 else k
    far = bounds["max" if sign>0 else "min"][k]
    box[end] = sign * (max([far*sign]+[a["box"][end]*sign for a in targets])+1.)
    if settings["kind"]!="extract":
        box[k if sign>0 else k+3] = start
    pad = max(floor, settings["reserve"])
    sweep_rim=item.get("outline_mm") if settings["kind"]=="extract" and k==2 else None
    if sweep_rim:
        shell,dist,pt=_vertical_board(facets,bounds,box,sweep_rim,pad,sign,start)
    else:
        shell,dist,pt = _shell(facets,bounds,box,pad,k,sign,start)
    near = _neighbors(targets,item,box,k,sign,start,sweep_rim)
    conflicts,mount=_body_contacts(targets,item)
    static={"hit":"blocked","inside":"blocked","outside":"unknown"}.get(item["state"],item["state"])
    states = [shell,static]+[h["state"] for h in near]
    boards=[dict(board=r["board"],state=r["state"],margin_mm=r["margin_mm"])
            for r in targets if r.get("outline_mm") and r is not item and
            (not item["board"] or r["board"] in ("",item["board"]))]
    states.extend({"hit":"blocked","inside":"blocked","outside":"unknown"}.get(b["state"],b["state"])
                  for b in boards)
    states.extend(h["state"] for h in conflicts)
    if mount in ("overhang","outside"):
        states.append("unknown")
    state = next(k for k in ("blocked","unknown","tight","touch","clear") if k in states)
    datum = [0.]*3
    datum[u],datum[v],datum[k] = (face[0]+face[2])/2,(face[1]+face[3])/2,start
    result=dict(board=item["board"],ref=item["ref"],source=source,shell=shell,peer_hits=near,state=state,
                body_conflicts=conflicts,mounting=mount,
                travel_mm=dist,point_mm=pt,datum_mm=datum,sweep_mm=box,body_mm=item["box"],
                face_mm=face,required_mm=pad,reference_window_mm=old)
    if boards:
        result["board_fit"]=boards
    if item.get("outline_mm"):
        result["sweep_shape"]="board-z" if sweep_rim else "rectangle"
    return result


def _window(rows):
    from .shared import _snap
    dims = []
    for i in range(4):
        sign = -1 if i<2 else 1
        edge = max(sign*r["window_face_mm"][i]+r["required_mm"] for r in rows)
        # Preserve the reviewed window's height whenever it already covers the requirement.
        if i%2:
            edge = max([edge]+[sign*r["reference_window_mm"][i] for r in rows if r["reference_window_mm"]])
        dims.append(_snap(sign*edge, up=sign>0))
    return dims


def assess(study, ref, *, direction="-Y", kind="face", size=None, offset=(0.,0.), reserve=0., move_b=0., extra=(0.,0.)):
    """Assess alternate boards independently. A shared manual obstacle applies to both."""
    study.verify()
    result=_evaluate(study,_facets(study.mesh),ref,direction=direction,kind=kind,size=size,offset=offset,
                     reserve=reserve,move_b=move_b,extra=extra)
    study.verify()
    return result


def _evaluate(study,facets,ref,*,direction="-Y",kind="face",size=None,offset=(0.,0.),reserve=0.,
              move_b=0.,extra=(0.,0.),only_b=False):
    """The caller verifies the inputs once at each boundary of a transaction."""
    ref = caption(ref,"位号")
    if direction not in ("-X","+X","-Y","+Y","-Z","+Z") or kind not in ("face","tool","extract"):
        raise ValidationError("请选择工作面方向和操作类型。")
    offset = vec(offset,2,"工具中心偏移")
    if kind == "tool":
        size = vec(size,2,"工具宽高",.01,1000)
    elif size is not None or any(offset):
        raise ValidationError("仅自定量规模式能修改宽高与偏移。")
    k = "XYZ".index(direction[1])
    u,v = [i for i in range(3) if i!=k]
    axes = (u,v,k,1 if direction[0]=="+" else -1)
    settings = dict(direction=direction,kind=kind,size=size,offset=offset,extra=vec(extra,2,"窗口总加宽与加高",0.,100.),
                    reserve=val(reserve,"开口单边预留",0.,100.), move_b=val(move_b,"B 版试移",-1000,1000))
    targets = study.report["rows"]
    items = [r for r in targets if r["ref"] == ref]
    if not items or (len(items)>1 and any(not r["board"] for r in items)):
        raise ValidationError("请选择唯一位号，共用物体不能与分版物体同名。")
    move = settings["move_b"]
    if move and (ref=="PCB" or not any(r["board"]=="B" for r in items)):
        raise ValidationError("只能试移 B 版元件，不移动 PCB 或装配基准。")
    if only_b and (ref=="PCB" or not any(r["board"]=="B" for r in items)):
        raise ValidationError("反查需要选择可试移的 B 版元件。")
    counts = Counter(r["state"] for r in targets)
    if move:
        targets = list(targets)
        for i,t in enumerate(targets):
            if t["ref"]==ref and t["board"]=="B":
                box = list(t["box"])
                box[u] += move
                box[u+3] += move
                updated = _row(facets,study.mesh["bounds_mm"],box,study.report["required_mm"])
                counts.subtract([t["state"]])
                counts.update([updated["state"]])
                targets[i] = dict(t,box=box,**updated)
        items = [r for r in targets if r["ref"] == ref]
    rows = []
    for item in items:
        if only_b and item["board"]!="B":
            continue
        profile = _profile(study,item,axes,kind,size,offset)
        face, start, floor, old, origin = profile
        delta = move if item["board"]=="B" else 0.
        # A check with a smaller tool is useful, but cannot waive the native
        # connector's opening or shift the datum twice on the moving board.
        port=profile if kind=="face" else _profile(study,item,axes,"face",None,(0.,0.))
        native,front,minimum,previous,where=port
        if where=="review":
            native[0]+=delta
            native[2]+=delta
            old=previous
            profile=(face,front if kind=="tool" else start,minimum,old,origin)
            aperture=[(min if i<2 else max)(a,b) for i,(a,b) in enumerate(zip(native,face))]
        else:
            aperture=list(face)
        row = _route(study,facets,profile,targets,item,axes,settings)
        row.update(window_face_mm=aperture,static=item["state"],static_margin_mm=item["margin_mm"],
                   fixed_range_mm=None,fixed_margin_mm=None,fixed_ok=None)
        if old:
            pad = row["required_mm"]
            margins = [a-b if i<2 else b-a for i,(a,b) in enumerate(zip(aperture,old))]
            row["fixed_margin_mm"] = min(margins)
            row["fixed_ok"] = min(margins) >= pad-1e-8
            lo, hi = delta+pad-margins[0], delta+margins[2]-pad
            if min(margins[1],margins[3])>=pad-1e-8 and lo<=hi+1e-8:
                row["fixed_range_mm"] = [lo,hi]
        rows.append(row)
    window = _window(rows)
    from .shared import _snap
    for i,a in enumerate(settings["extra"]):
        window[i] = _snap(window[i]-a/2,up=False)
        window[i+2] = _snap(window[i+2]+a/2,up=True)
    return dict(axes="XYZ".replace(direction[1],""), rows=rows, window_mm=window,
                ref=ref,settings=settings,static_counts=dict(+counts),hypothesis=bool(move))
