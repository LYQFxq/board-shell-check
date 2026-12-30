"""Orthographic check drawings, never a production drawing or a shell rewrite."""
from __future__ import annotations

from .insertion import STAGES


def contents(scene, stage, travel):
    """Return projections at the actual position. Used by the printed and live views."""
    lift = max(0., scene.stroke-travel)
    offset = lift if stage == "board" else 0.
    yield "PCB", "board", scene.outline, scene.height+offset, scene.height+scene.thickness+offset
    for p in scene.boxes:
        if stage == "board" and p.group == "lid":
            continue
        z = p.z + (lift if p.group == stage else 0.)
        yield p.name, p.group, p.points, z, z+p.dz


def bounds(scene):
    xs, ys = zip(*scene.outline)
    left = min((*xs, *(b.x for b in scene.boxes)))
    right = max((*xs, *(b.x+b.dx for b in scene.boxes)))
    front = min((*ys, *(b.y for b in scene.boxes)))
    back = max((*ys, *(b.y+b.dy for b in scene.boxes)))
    bottom = min([0.] + [b.z for b in scene.boxes])
    top = max([scene.inner, scene.height+scene.thickness]+[b.z+b.dz for b in scene.boxes])
    return left, front, bottom, right, back, top


def projection(scene, stage, travel, row=None, side=False):
    """A millimetre-scaled side projection. Object names and distances remain real text."""
    x1, y1, z1, x2, y2, z2 = bounds(scene)
    a, b = (y1, y2) if side else (x1, x2)
    z2 += scene.stroke
    f = min(428/(b-a), 230/(z2-z1))
    def x(v):
        return 240+(v-(a+b)/2)*f
    def y(v):
        return 135-(v-(z1+z2)/2)*f
    def plane(z, color):
        return (f'<line x1="{x(a)-10:.3f}" x2="{x(b)+10:.3f}" y1="{y(z):.3f}" y2="{y(z):.3f}" '
                f'stroke="{color}" stroke-width="2"/>')
    colors = {"board": ("#b4ded0", "#116751"), "fixed": ("#d4dfe9", "#435d77"),
              "lid": ("#cce0f9", "#155fba")}
    focus = {row["moving"], row["fixed"]} if row else set()
    items = [f'<svg viewBox="0 0 480 270" role="img" aria-label="{STAGES[stage]}侧向投影">',
             '<rect width="480" height="270" fill="#f3f7fa"/>',
             plane(0, "#435d77"), plane(scene.height, "#92acac")]
    if stage == "lid":
        items.append(plane(scene.inner+scene.stroke-travel, "#ad2935" if "盖内平面" in focus else "#155fba"))
    for name, group, outline, z, high in sorted(contents(scene, stage, travel), key=lambda b:b[0] in focus):
        coords = [pt[int(side)] for pt in outline]
        fill, stroke = colors[group]
        if name in focus:
            stroke = "#ad2935"
            fill = "#ffcfbe" if name != "PCB" else "#a6d9c5"
        items.append(f'<rect x="{x(min(coords)):.4f}" y="{y(high):.4f}" '
                     f'width="{(max(coords)-min(coords))*f:.4f}" height="{(high-z)*f:.4f}" '
                     f'fill="{fill}" fill-opacity=".84" stroke="{stroke}" stroke-width="1.5"/>')
    return "".join(items)+"</svg>"


def trim_dxf(before, after, amount):
    """AC1015 with XY in board coordinates and a labelled elevation below it."""
    key = before.limit.name
    old, new = (next(b for b in c.scene.boxes if b.name == key) for c in (before, after))
    s = before.scene
    side = before.limit.face.startswith("y")
    axis = "Y" if side else "X"
    left, low, bottom, right, high, top = bounds(s)
    height = max(1., min(5., (right-left)/58))
    base = low - top - height*7
    origin = min(left, low) if side else left
    lines = []

    def put(*args):
        lines.extend(f"{n:.9f}".rstrip("0").rstrip(".") if type(n) is float else str(n) for n in args)

    layers = {"0":7, "BOARD":3, "BEFORE":1, "AFTER":5, "REFERENCE":8, "LABEL":7}
    put(0,"SECTION",2,"HEADER",9,"$ACADVER",1,"AC1015",9,"$INSUNITS",70,4,9,"$MEASUREMENT",70,1,0,"ENDSEC")
    put(0,"SECTION",2,"TABLES",0,"TABLE",2,"LTYPE",5,1,330,0,100,"AcDbSymbolTable",70,1)
    put(0,"LTYPE",5,3,330,1,100,"AcDbSymbolTableRecord",100,"AcDbLinetypeTableRecord",2,"CONTINUOUS",
        70,0,3,"Continuous",72,65,73,0,40,0,0,"ENDTAB",0,"TABLE",2,"LAYER",5,2,330,0,100,
        "AcDbSymbolTable",70,len(layers))
    for n,(name,color) in enumerate(layers.items(), 4):
        put(0,"LAYER",5,f"{n:X}",330,2,100,"AcDbSymbolTableRecord",100,"AcDbLayerTableRecord",
            2,name,70,0,62,color,6,"CONTINUOUS")
    put(0,"ENDTAB",0,"ENDSEC",0,"SECTION",2,"ENTITIES")
    ids = iter(range(64, 256))

    def entity(kind, layer, subclass):
        put(0,kind,5,f"{next(ids):X}",100,"AcDbEntity",8,layer,100,subclass)

    def poly(layer, vertices):
        entity("LWPOLYLINE",layer,"AcDbPolyline")
        put(90,len(vertices),70,1)
        for x,y in vertices:
            put(10,x,20,y)

    def label(text,x,y):
        entity("TEXT","LABEL","AcDbText")
        put(10,x,20,y,30,0,40,height,1,text,100,"AcDbText")

    label("HESUN  /  " + before.identity + ("  EXERCISE" if before.sample else "") +
          "  /  mm   1:1  /  FIT CHECK ONLY", origin, high+height*5)
    label("PLAN  XY  /  PCB OUTLINE AND ONE LOCAL FEATURE", origin, high+height*2)
    poly("BOARD",s.outline)
    points = [p[int(side)] for p in s.outline]
    a, b = min(points), max(points)
    z = base+s.height
    poly("BOARD", ((a,z),(b,z),(b,z+s.thickness),(a,z+s.thickness)))
    for layer, part in (("BEFORE",old),("AFTER",new)):
        poly(layer, part.points)
        u, v = (part.y, part.y+part.dy) if side else (part.x, part.x+part.dx)
        h = base + part.z
        poly(layer, ((u,h),(v,h),(v,h+part.dz),(u,h+part.dz)))
    label(f"ELEVATION  {axis}Z  /  Z DATUM AT DRAWING Y = {base:.6f}",origin, low-height*4)
    for n,part in enumerate((old,new)):
        label(("BEFORE" if not n else "AFTER") + f"  MIN XYZ {part.x:.3f}, {part.y:.3f}, {part.z:.3f}"
              + f"  /  SIZE {part.dx:.3f} x {part.dy:.3f} x {part.dz:.3f}",
              origin,base+bottom-(n+1)*height*2)
    label(f"TRIM {before.limit.face.upper()}  {amount:.3f} mm  /  LOCAL ENVELOPES ONLY  /  DO NOT MACHINE",
          origin,base+bottom-height*6)
    put(0,"ENDSEC",0,"EOF")
    return ("\r\n".join(lines)+"\r\n").encode("ascii")
