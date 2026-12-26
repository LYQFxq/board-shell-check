"""Mechanical references in the original enclosure's XY coordinate system."""
from html import escape
from pathlib import Path
import math
import tempfile

from .core import ValidationError, read_dxf

LAYERS = {"0":7,"DATUM_ONLY":8,"OUTER":5,"OPENING":3,"OLD_POST":30,"BOARD_HOLE":4}


def drawing(f, profile=False):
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
    x,y,_ = f["origin_mm"]
    w,h,_ = f["size_mm"]
    paths = f["rings_mm"] if profile else [[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]]
    for i,ring in enumerate(paths):
        entity("LWPOLYLINE",("OPENING" if i else "OUTER") if profile else "DATUM_ONLY","AcDbPolyline")
        emit(90,len(ring),70,1)
        for a,b in ring:
            emit(10,a,20,b)
    for seat in f["supports"]:
        a,b = seat["center_mm"]
        entity("CIRCLE","OLD_POST" if seat["kind"]=="shell" else "BOARD_HOLE","AcDbCircle")
        emit(10,a,20,b,30,0,40,seat["bore_mm"]/2)
    emit(0,"ENDSEC",0,"EOF")
    raw = ("\r\n".join(groups)+"\r\n").encode("ascii")
    if not profile:
        with tempfile.TemporaryDirectory(prefix="frame-map-") as temp:
            path = Path(temp)/"frame.dxf"
            path.write_bytes(raw)
            holes = read_dxf(path)["holes"]
            if len(holes)!=len(f["supports"]):
                raise ValidationError("孔位图回读数量不符。")
            for hole,seat in zip(holes,f["supports"]):
                if math.dist([hole["x"],hole["y"],hole["diameter"]],[*seat["center_mm"],seat["bore_mm"]])>.001:
                    raise ValidationError("孔位图回读的坐标或直径变化。")
    return raw


def schedule(r):
    frame = r.get("frame")
    if not frame:
        return
    if "reason" in frame:
        yield frame["reason"]
        return
    f = frame
    n = sum(s["kind"]=="shell" for s in f["supports"])
    yield (f'保留原壳 {n} 个柱位，连接 {len(f["supports"])-n} 个板孔。'
           f'梁宽 {f["beam_mm"]} mm，底厚 {f["plate_mm"]:g} mm。')
    yield (f'实体 {f["volume_mm3"]/1000:.2f} cm³。同外廓、同孔柱的整片方案 '
           f'{f["solid_mm3"]/1000:.2f} cm³，体积差 {f["saved_pct"]:.1f}%。未计填充率与支撑。')
    if f["avoided"]:
        yield "支架已绕开 "+"、".join(s["name"] for s in f["avoided"])+"。"
    yield "仅作尺寸试装。请复核螺钉、板下高度、底盖、装入路径及受力。"


def illustration(r):
    f = r.get("frame",{})
    if not f.get("supports"):
        return ""
    x,y,z = f["origin_mm"]
    w,h,H = f["size_mm"]
    scale = min(516/w,336/h)
    def xy(a,b):
        return (round(290+(a-x-w/2)*scale,3),round(200-(b-y-h/2)*scale,3))
    def poly(ring):
        return "M"+"L".join("%g %g"%xy(*p) for p in ring)+"Z"
    lines = ["<h2>支架孔位与避让</h2><div class='grid'><figure>",
             '<svg viewBox="0 0 580 400" role="img" aria-label="支架俯视，编号对应右侧表格">',
             '<path fill="#c4e7dd" stroke="#126857" stroke-width="2" fill-rule="evenodd" d="'+
             " ".join(poly(p) for p in f["rings_mm"])+'"/>']
    for obstacle in f["avoided"]:
        a,b,c,d=obstacle["bounds"]
        lines.append(f'<path fill="#ffe5ce" stroke="#a85218" stroke-dasharray="6 4" d="{poly([(a,b),(c,b),(c,d),(a,d)])}"/>')
    table = ['<div><table><thead><tr><th>支座</th><th>X</th><th>Y</th><th>孔径</th><th>顶面 Z</th></tr></thead><tbody>']
    count = {"shell":0,"pcb":0}
    for s in f["supports"]:
        a,b = s["center_mm"]
        X,Y = xy(a,b)
        k = s["kind"]
        count[k] += 1
        color = "#97511b" if k=="shell" else "#185995"
        key = ("S" if k=="shell" else "P")+str(count[k])
        lines.append(f'<circle cx="{X}" cy="{Y}" r="{s["radius_mm"]*scale}" fill="{color}"/>'
                     f'<circle cx="{X}" cy="{Y}" r="{s["bore_mm"]*.5*scale}" fill="white"/>'
                     f'<text x="{X}" y="{Y+(-22 if Y>200 else 31)}" text-anchor="middle" fill="{color}" font-weight="bold">{key}</text>')
        table.append(f'<tr><td>{key}</td><td>{a:.2f}</td><td>{b:.2f}</td><td>{s["bore_mm"]:.2f}</td>'
                     f'<td>{s["height_mm"]+z:.2f}</td></tr>')
    lines.append('</svg><figcaption>俯视，单位 mm。绿为支架，棕 S 对原柱，蓝 P 对板孔，橙区留空。</figcaption></figure>')
    lines.extend(table)
    lines.append(f'</tbody></table><p>STL 原点在壳内的坐标为（{x:g}，{y:g}，{z:g}）mm。'
                 f'支架尺寸 {w:.2f} × {h:.2f} × {H:.2f} mm。DXF 使用原壳坐标。</p></div></div>')
    if f["avoided"]:
        lines.append("<p>"+"　".join(escape(o["name"])+"（"+", ".join(f"{p:g}" for p in o["bounds"])+"）"
                         for o in f["avoided"])+"。括号内是左下与右上坐标。</p>")
    lines.append("<p>frame.stl 为带台阶的试件。frame.dxf 用矩形范围核对孔位。frame-profile.dxf 含真实平面边界、开窗与孔，另需核对支座高度。</p>")
    return "".join(lines)
