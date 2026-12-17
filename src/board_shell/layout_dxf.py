"""Millimetre assembly-space DXF references. Only MOUNT and CUTOUT carry new profiles."""
from collections import defaultdict
import math

from .core import ValidationError
from .layout import AXES, FACES, plane, projection, shapes
from .module_library import box2


LAYERS={"0":7,"INNER":8,"MOUNT":3,"CUTOUT":1,"DIM":7,"CENTERS":4,"ENVELOPE":5,"SERVICE":30,
        "EXISTING":6,"REF_A":-141,"REF_B":-31,"RIB":-9,"CHANGE":-2}


def rect(bounds):
    x,y,X,Y=bounds
    return [(X+x)/2,(Y+y)/2,X-x,Y-y]


def projected(target,face):
    if target.get("outline_mm") and AXES[face][2]==2:
        return {"rim":target["outline_mm"]}
    return target.get("disk") if target.get("disk") and AXES[face][2]==2 else rect(projection(target["box"],face))


def _draw(scene,report,face):
    groups=[]
    expected=[]
    def emit(*items):
        for item in items:
            groups.append(f"{item:.9f}".rstrip("0").rstrip(".") if isinstance(item,float) else str(item))
    emit(0,"SECTION",2,"HEADER",9,"$ACADVER",1,"AC1015",9,"$INSUNITS",70,4,9,"$MEASUREMENT",70,1,0,"ENDSEC")
    emit(0,"SECTION",2,"TABLES",0,"TABLE",2,"LTYPE",5,"1",330,"0",100,"AcDbSymbolTable",70,1)
    emit(0,"LTYPE",5,"3",330,"1",100,"AcDbSymbolTableRecord",100,"AcDbLinetypeTableRecord",2,"CONTINUOUS",70,0,
         3,"Solid line",72,65,73,0,40,0,0,"ENDTAB")
    emit(0,"TABLE",2,"LAYER",5,"2",330,"0",100,"AcDbSymbolTable",70,len(LAYERS))
    for index,(layer,aci) in enumerate(LAYERS.items(),4):
        emit(0,"LAYER",5,f"{index:X}",330,"2",100,"AcDbSymbolTableRecord",100,"AcDbLayerTableRecord",
             2,layer,70,0,62,aci,6,"CONTINUOUS")
    emit(0,"ENDTAB",0,"ENDSEC",0,"SECTION",2,"ENTITIES")
    handle=64
    def entity(kind,layer,tag):
        nonlocal handle
        handle+=1
        emit(0,kind,5,f"{handle:X}",100,"AcDbEntity",8,layer,100,tag)
    def shape(layer,s):
        if isinstance(s,dict):
            entity("LWPOLYLINE",layer,"AcDbPolyline")
            emit(90,len(s["rim"]),70,1)
            for x,y in s["rim"]:
                emit(10,x,20,y)
            return
        if len(s)==3:
            entity("CIRCLE",layer,"AcDbCircle")
            emit(10,s[0],20,s[1],30,0,40,s[2]*.5)
        else:
            x,y,X,Y=box2(s)
            entity("LWPOLYLINE",layer,"AcDbPolyline")
            emit(90,4,70,1,10,x,20,y,10,X,20,y,10,X,20,Y,10,x,20,Y)
        if layer in ("MOUNT","CUTOUT"):
            expected.append((layer,s))
    def line(a,b,c,d):
        entity("LINE","CENTERS","AcDbLine")
        emit(10,a,20,b,30,0,11,c,21,d,31,0)
    def label(s,x,y,h=1.55):
        entity("TEXT","DIM","AcDbText")
        emit(10,x,20,y,30,0,40,float(h),1,s,100,"AcDbText")
    outer=projection(scene["box"],face)
    l,b,r,t=outer
    shape("INNER",rect(outer))
    label(f"REFERENCE  /  {face.upper()}  /  +{plane(face)[0]} +{plane(face)[1]}  /  mm  /  1:1",l,t+4,2)
    label(f"INNER {r-l:.3f} x {t-b:.3f}   MIN ({l:.3f}, {b:.3f})   NOT A FLAT PATTERN",l,b-4)
    label("NEW: MOUNT + CUTOUT   OTHER LAYERS FOR REVIEW ONLY",l,b-7)
    for ref in scene["protected"]:
        if ref["face"]==face:
            shape("EXISTING",ref["shape"])
    for obj in scene["fixed"]:
        shape("REF_"+obj["board"] if obj["board"] else "RIB",projected(obj,face))
    for c in report.get("changes",[]):
        if c["old"] and c["old"]["face"]==face:
            shape("CHANGE",c["old"]["shape"])
    col=r+6
    at=t
    label("FEATURE             U            V        SIZE",col,at)
    for m in report["members"]:
        if m["face"]!=face:
            continue
        shape("ENVELOPE",rect(projection(m["box"],face)))
        for service in m["service"]:
            shape("SERVICE",rect(projection(service,face)))
        at-=4
        label(f'{m["id"]}  |  {m["part"]}  |  {m["turn"]} deg',col,at)
        for tag,s in shapes(m):
            x,y=s[:2]
            name=tag.split("/")[-1]
            layer="MOUNT" if name[0]=="H" else "CUTOUT"
            shape(layer,s)
            half=min(s[2:])*.23
            line(x-half,y,x+half,y)
            line(x,y-half,x,y+half)
            size=f"D{s[2]:g}" if len(s)==3 else f"{s[2]:g} x {s[3]:g}"
            at-=3.1
            label(f"{name}      {x:.4f}     {y:.4f}     {size}",col,at)
    emit(0,"ENDSEC",0,"EOF")
    data=("\r\n".join(groups)+"\r\n").encode("ascii")
    actual=read_features(data)
    if len(expected)!=len(actual) or any(a!=c or len(b)!=len(d) or math.dist(b,d)>1.e-6
                                         for (a,b),(c,d) in zip(expected,actual)):
        raise ValidationError("底图回读与元件孔窗不一致，已停止生成。")
    return data


def read_features(data):
    """Independently re-read only the output profile vocabulary for this DXF writer."""
    err=ValidationError("底图单位或新孔窗实体不完整。")
    rows=data.decode("ascii").splitlines()
    if len(rows)%2 or rows[-2:]!=["0","EOF"] or rows.count("$INSUNITS")!=1:
        raise err
    i=rows.index("$INSUNITS")
    if rows[i+1:i+3]!=["70","4"]:
        raise err
    result=[]
    current=None
    try:
        for code,value in zip(rows[::2],rows[1::2]):
            if code!="0":
                if current:
                    fields[code].append(value)
                continue
            if current and fields["8"] and fields["8"][0] in ("MOUNT","CUTOUT"):
                layer=fields["8"][0]
                x,y=[list(map(float,fields[k])) for k in ("10","20")]
                if current=="CIRCLE" and len(x)==len(y)==1:
                    out=[x[0],y[0],float(fields["40"][0])*2]
                elif current=="LWPOLYLINE" and len(x)==len(y)==4 and fields["70"]==["1"]:
                    if x[0]!=x[3] or x[1]!=x[2] or y[0]!=y[1] or y[2]!=y[3]:
                        raise err
                    out=rect([x[0],y[0],x[2],y[2]])
                else:
                    raise err
                if not all(math.isfinite(n) for n in out) or min(out[2:])<=0:
                    raise err
                result.append((layer,out))
            current,fields=value,defaultdict(list)
    except (TypeError,IndexError,ValueError) as exc:
        raise err from exc
    return result


def drawings(scene,report):
    from .layout_reuse import require_original_panel
    require_original_panel(report)
    if not report["passed"]:
        raise ValidationError("存在未解决的机械问题。可另存方案，不能导出底图。")
    faces={m["face"] for m in report["members"]}
    return {face:_draw(scene,report,face) for face in FACES if face in faces}
