"""Limited STEP Part 21 reader for millimetre single solids with planar faces and full circular bores.

Read only connected shell edges. PCURVEs, named points and construction geometry are not holes.
Reject assemblies, scaling, spline, taper and partial arcs. No claim of a general B-rep kernel.
"""
from collections import Counter
import hashlib
import math
import re

from .core import ValidationError
from .module_library import val

ERR="STEP 仅支持毫米、单实体、平面与整圆柱面。请将目标件单独导出为毫米 STL，或手填尺寸。"
TOL=1e-6


def _require(ok):
    if not ok:
        raise ValidationError(ERR)


def _entities(data):
    _require(len(data)<=16*1024**2)
    text=data.decode("latin1")
    text=re.sub(r"'(?:[^']|'')*'|/\*.*?\*/",lambda m:"''" if m[0][0]=="'" else "",text,flags=re.S)
    text=re.sub(r"\s+","",text).upper()
    _require(text.startswith("ISO-10303-21;HEADER;") and text.endswith("ENDSEC;END-ISO-10303-21;")
             and text.count(";DATA;")==1 and text.count("ENDSEC;")==2)
    lines=text.split(";DATA;",1)[1].split("ENDSEC;",1)[0].split(";")
    _require(len(lines)<180000)
    ents={}
    for line in lines:
        if not line:
            continue
        item=re.fullmatch(r"#(\d{1,8})=(.*)",line)
        _require(item and item[1] not in ents and len(item[2])<200000)
        body=item[2]
        kind=body.partition("(")[0]
        refs=re.findall(r"#(\d{1,8})",body)
        _require(kind not in ("NEXT_ASSEMBLY_USAGE_OCCURRENCE","MAPPED_ITEM","REPRESENTATION_MAP",
                 "BREP_WITH_VOIDS","FACETED_BREP","SHELL_BASED_SURFACE_MODEL","CONVERSION_BASED_UNIT",
                 "ITEM_DEFINED_TRANSFORMATION","ORIENTED_CLOSED_SHELL","TESSELLATED_SOLID")
                 and "TRANSFORMATION_OPERATOR" not in body and "CONVERSION_BASED_UNIT(" not in body)
        if "LENGTH_UNIT(" in body:
            _require("SI_UNIT(.MILLI.,.METRE.)" in body)
        ents[item[1]]=kind,refs,body
    return ents


def inspect_step(path,axis="z"):
    raw=path.read_bytes()
    e=_entities(raw)
    def take(i,*kinds):
        _require(i in e and (not kinds or e[i][0] in kinds))
        return e[i][1]
    def one(kind):
        keys=[k for k,record in e.items() if record[0]==kind]
        _require(len(keys)==1)
        return keys[0]
    def point(i,kind="CARTESIAN_POINT"):
        take(i,kind)
        b=e[i][2].split("''",1)
        _require(len(b)==2 and b[1].startswith(",(") and b[1].endswith("))"))
        values=b[1][2:-2].split(",")
        _require(len(values)==3)
        return tuple(val(x,"STEP 坐标",-1e6,1e6) for x in values)
    def axis_at(i):
        refs=take(i,"AXIS2_PLACEMENT_3D")
        _require(len(refs) in (2,3))
        pos=point(refs[0])
        direction=point(refs[1],"DIRECTION")
        k=max(range(3),key=lambda j:abs(direction[j]))
        _require(abs(direction[k])>1e-10 and all(j==k or abs(c)<abs(direction[k])*1e-8 for j,c in enumerate(direction)))
        return pos,k
    def radius(i):
        return val(e[i][2].rsplit(",",1)[1][:-1],"STEP 半径",.025,2500.)
    def vertex(i):
        ref=take(i,"VERTEX_POINT")
        _require(len(ref)==1)
        return point(ref[0])
    def geometry(edge):
        refs=take(edge,"EDGE_CURVE")
        _require(len(refs)==3)
        a,b,curve=refs
        if e[curve][0] in ("SURFACE_CURVE","SEAM_CURVE"):
            curve=take(curve)[0]
        take(curve,"LINE","CIRCLE")
        p,q=vertex(a),vertex(b)
        if e[curve][0]=="LINE":
            _require(math.dist(p,q)>TOL)
            return [p,q],None
        _require(a==b)
        center,k=axis_at(take(curve)[0])
        r=radius(curve)
        _require(abs(p[k]-center[k])<TOL and abs(math.dist(p,center)-r)<TOL)
        bounds=[tuple(v if j==k else v+shift for j,v in enumerate(center)) for shift in (-r,r)]
        return bounds,(center,k,r)

    try:
        solid=one("MANIFOLD_SOLID_BREP")
        shell=one("CLOSED_SHELL")
        rep=take(one("ADVANCED_BREP_SHAPE_REPRESENTATION"))
        _require(take(solid)==[shell] and solid in rep and len(rep)>=2)
        context=rep[-1]
        units=take(context)
        _require("GLOBAL_UNIT_ASSIGNED_CONTEXT(" in e[context][2] and
                 any("LENGTH_UNIT(" in e[i][2] and "SI_UNIT(.MILLI.,.METRE.)" in e[i][2] for i in units))
        faces=take(shell)
        _require(4<=len(faces)<=3000 and len(faces)==len(set(faces)))
        edges=Counter()
        coords=[]
        cylinders=[]
        circles={}
        cap=set()
        for f in faces:
            refs=take(f,"ADVANCED_FACE")
            surf=refs[-1]
            take(surf,"PLANE","CYLINDRICAL_SURFACE")
            plane=e[surf][0]=="PLANE"
            ring=[]
            for bound in refs[:-1]:
                loop=take(bound,"FACE_BOUND","FACE_OUTER_BOUND")
                _require(len(loop)==1)
                parts=take(loop[0],"EDGE_LOOP")
                _require(1<=len(parts)<=4000)
                for ref in parts:
                    edge=take(ref,"ORIENTED_EDGE")[0]
                    edges[edge]+=1
                    _require(edges[edge]<=2)
                    pts,circle=geometry(edge)
                    coords.extend(pts)
                    if circle:
                        circles[edge]=circle
                        ring.append(edge)
                        if plane and len(parts)==1 and len(refs)>2:
                            cap.add(edge)
            if not plane:
                _require(len(ring)==2)
                origin,k=axis_at(take(surf)[0])
                r=radius(surf)
                _require(all(circles[h][1]==k and abs(circles[h][2]-r)<TOL and all(
                    i==k or abs(circles[h][0][i]-origin[i])<TOL for i in range(3)) for h in ring))
                cylinders.append((ring,origin,k,r,e[f][2].endswith(",.F.)")))
        _require(edges and all(n==2 for n in edges.values()))
        lo=[min(c) for c in zip(*coords)]
        hi=[max(c) for c in zip(*coords)]
        k="xyz".index(axis)
        u,v=(k+1)%3,(k+2)%3
        out=[]
        for ring,origin,a,r,inward in cylinders:
            ends=sorted(circles[h][0][a] for h in ring)
            if (not inward or a!=k or not cap.issuperset(ring)
                    or abs(ends[0]-lo[k])>TOL or abs(ends[1]-hi[k])>TOL):
                continue
            if not all(lo[j]+r<origin[j]<hi[j]-r for j in (u,v)):
                continue
            out.append([origin[j]-(lo[j]+hi[j])*.5 for j in (u,v)]+[2*r])
        count=len(cylinders)-len(out)
        return dict(size=[hi[j]-lo[j] for j in (u,v,k)],circles=out,sha256=hashlib.sha256(raw).hexdigest(),
                    notes=["STEP 整圆柱两端须连接相对外平面，请核对安装方向与孔径。",
                           f"忽略 {count} 处非贯通、非同轴或外圆柱。未校验实体制造质量。"])
    except (IndexError,KeyError,TypeError,OverflowError) as exc:
        raise ValidationError(ERR) from exc
