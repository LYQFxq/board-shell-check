"""Positive-axis 2D projection, hit testing and an independent, rotatable occupancy view."""
from itertools import product
import math
from .layout import AXES, FACES, projection, plane, shapes, LABELS
from .layout_dxf import projected,rect
from .layout_reuse import changed_services
from .module_library import box2
from .orbit import frame
from .ui_theme import UNIT, WASH
from .ui_theme import INK, BLUE, BLUE_BG, GREEN, GREEN_BG, RED, RED_BG, AMBER, MUTED, WHITE, FACE


def _wire_overlay(w,clip,to_canvas):
    """The line shows the nominal route. Collision tests use the larger swept volumes."""
    canvas,p=w.canvas,w.px
    if clip.get("trace"):
        coords=[v for point in clip["trace"] for v in to_canvas(point)]
        canvas.create_line(*coords,width=max(p(3),2),fill="#a24b0b",capstyle="round",
                           joinstyle="round",tags="wire-path")
    x,y=to_canvas(clip["xyz"])
    r=p(6)
    canvas.create_oval(x-r,y-r,x+r,y+r,outline="#79380b",width=p(2),fill=WHITE,tags="wire-anchor")
    r=p(2)
    canvas.create_rectangle(x-r,y-r,x+r,y+r,fill="#a24b0b",outline="",tags="wire-anchor")
    if w.iso:
        w.legend.set("圆标为固定线夹   ·   左键旋转，滚轮缩放")
    else:
        w.legend.set(("实线为标称走线   ·   " if clip.get("trace") else "")+"橙色为占位   ·   圆标为固定线夹")


def paint(w,evt=None):
    c=w.canvas
    c.delete("all")
    w.hitboxes=[]
    w.to_uv=w.to_xy=None
    W,H=c.winfo_width(),c.winfo_height()
    if not w.scene or W<60 or H<50:
        return
    air=w.report and w.report.get("cooling")
    show_air=air and w.notebook.select()==str(w.air) and not w.dirty and w.show_fixed.get()
    w.vent_refs={(h["board"],h["ref"]) for port in [air,*air["intakes"]]
                 if w.iso or w.view_face()==port["face"] for h in port["obstructions"]} if show_air else set()
    legend=("中键旋转   ·   Ctrl + 中键平移   ·   双击中键全图" if w.iso else
            "虚线为改前孔窗或预留区   ·   拖动可调件   ·   mm")
    if w.vent_refs:
        legend=(legend+"    ·    橙色为风口预留区内占位" if w.iso else
                "橙色为风口预留区内占位   ·   虚线为改前或 B 版   ·   mm")
    if w.legend.get()!=legend:
        w.legend.set(legend)
    cursor="fleur" if w.iso else "arrow"
    if c.cget("cursor")!=cursor and not getattr(getattr(w,"navigation",None),"drag",None):
        c.configure(cursor=cursor)
    if w.iso:
        _isometric(w,W,H)
        return
    face=w.view_face()
    x,y,X,Y=projection(w.scene["box"],face)
    p=w.px
    from .view_controls import offset,magnification
    dx,dy=offset(c)
    f=magnification(c)*max(.001,min((W-p(62))/(X-x),(H-p(56))/(Y-y)))
    l,t=(W-(X-x)*f)/2+dx,(H-(Y-y)*f)/2+dy
    def pos(u,v):
        return l+(u-x)*f,t+(Y-v)*f
    w.to_xy=pos
    w.to_uv=lambda a,b:((a-l)/f+x,Y-(b-t)/f)
    def shape(s,border,fill="",width=1,dash=(),**kwargs):
        if isinstance(s,dict):
            pts=[q for pt in s["rim"] for q in pos(*pt)]
            return c.create_polygon(*pts,fill=fill,outline=border,width=max(p(width),1),dash=dash,**kwargs)
        a,b,A,B=box2(s)
        fn=c.create_oval if len(s)==3 else c.create_rectangle
        return fn(*pos(a,B),*pos(A,b),fill=fill,outline=border,width=max(p(width),1),dash=dash,**kwargs)
    shape(rect([x,y,X,Y]),"#83a4c4",WHITE,2)
    step=10**round(math.log10(42/f))
    if min(W,H)>p(170):
        for j in (0,1):
            a,b=(x,X) if j==0 else (y,Y)
            for k in range(math.floor(a/step)+1,math.ceil(b/step)):
                c.create_line(*(pos(k*step,y)+pos(k*step,Y) if not j else pos(x,k*step)+pos(X,k*step)),fill="#f0f4f8")
    if w.show_fixed.get():
        for m in w.scene["fixed"]:
            prior=m["board"]=="B"
            active=m["ref"]==w.focused and (not getattr(w,"focus_board","") or m["board"]==w.focus_board)
            hit=(m["board"],m["ref"]) in w.vent_refs
            shape(projected(m,face),RED if active else "#be6009" if hit else "#687e92" if prior else "#92aec3",
                  RED_BG if active else "#fff0c9" if hit else "",2 if active or hit else 1,(3,3) if prior else ())
        for m in w.scene["protected"]:
            if m["face"]==face:
                shape(m["shape"],"#6d7e90","",2)
    report=w.report or {"issues":[],"members":[],"changes":[]}
    bad={q["part"] for q in report["issues"]}|{q["against"].split("/")[0] for q in report["issues"] if not q["board"]}
    active=[]
    for m in sorted(report["members"],key=lambda i:i["id"]==w.selected):
        if m["face"]!=face:
            if w.show_fixed.get() and w.scene["kind"]=="manual":
                shape(rect(projection(m["box"],face)),"#c2ceda","",1,(3,4))
            continue
        bounds=projection(m["box"],face)
        w.hitboxes.append((m["id"],bounds))
        sel=m["id"]==w.selected
        conflict=m["id"] in bad
        color=RED if conflict else BLUE if sel else "#536d86"
        shape(rect(bounds),color,RED_BG if conflict else BLUE_BG if sel else WASH,2 if sel else 1,
              stipple="gray50" if w.show_fixed.get() else "")
        clip=getattr(w,"parts",{}).get(m["part"],{}).get("fixed_clip")
        for b in m["service"]:
            shape(rect(projection(b,face)),"#ebc483" if clip else "#c37b22","#ffe0a6",1,(3,2),
                  stipple="gray50",tags="current-service")
        if clip:
            i,j=AXES[face][:2]
            _wire_overlay(w,clip,lambda pt:pos(pt[i],pt[j]))
        for tag,h in shapes(m):
            shape(h,color,"" if w.show_fixed.get() else WHITE,2)
            a,b=pos(*h[:2])
            r=min(p(5),min(h[2:])*f*.28)
            c.create_line(a-r,b,a+r,b,fill=color)
            c.create_line(a,b-r,a,b+r,fill=color)
        a,b=pos(*m["uv"])
        if m["cuts"]:
            b=min(t+(Y-y)*f-p(9),pos(bounds[0],bounds[1])[1]+p(12))
        text=m["id"]+(" · 锁" if m["locked"] else "")
        if (bounds[2]-bounds[0])*f>=len(text)*p(7):
            active.append((a,b,text,color))
        if sel and "region" in m:
            shape(rect(m["region"]),"#7d4bb8","",1,(4,2))
    if w.show_old.get():
        if not (w.dirty or w.proposal or show_air):
            for item in changed_services(report):
                old=item["old"]
                if old and old["face"]==face and old["service"]:
                    for b in old["service"]:
                        shape(rect(projection(b,face)),"#8542a1","",2,(5,3),tags="prior-service")
                    w.legend.set("接线预留   ·   紫色虚线为改前，橙色填充为当前   ·   mm")
        for change in report["changes"]:
            old=change["old"]
            if old and old["face"]==face:
                shape(old["shape"],"#bb742c","",2,(4,3))
                if change["delta"]:
                    c.create_line(*pos(*old["shape"][:2]),*pos(*change["new"]["shape"][:2]),fill="#a96827",dash=(3,4),arrow="last")
    for a,b,text,color in active:
        tag=c.create_text(a,b,text=text,font=(FACE,9,"bold"),fill=color)
        left,top,right,bottom=c.bbox(tag)
        bg=c.create_rectangle(left-3,top-1,right+3,bottom+1,fill=WHITE,outline="")
        c.tag_lower(bg,tag)
    axes=plane(face)
    c.create_text(W/2,t-p(12),text=f"{axes[0]}   {X-x:g} mm",font=UNIT,fill=MUTED)
    c.create_text(l-p(13),H/2,text=f"{axes[1]}   {Y-y:g} mm",angle=90,font=UNIT,fill=MUTED)
    c.create_text(l,t+(Y-y)*f+p(12),text=f"({x:g}, {y:g})",anchor="w",font=UNIT,fill=MUTED)
    c.create_text(W-l,t+(Y-y)*f+p(12),text="+ "+axes[0],anchor="e",font=UNIT,fill=MUTED)
    if w.focused:
        board=(getattr(w,"focus_board","") or "").strip()
        w.legend.set(f"定位  {board} {w.focused}   /   {w.selected}    ·    实距与余量见下表，单位 mm")
    if w.dirty:
        return
    review=report.get("reuse",{})
    selected=w.focused_cut or next((r for r in review.get("rows",()) if not w.focused and not show_air and r["part"]==w.selected
                  and r["face"]==face and r["status"]=="change" and r["kind"]=="window"),None)
    if selected and selected["face"]==face and w.show_old.get() and not w.proposal:
        old,new=selected["before"],selected["after"]
        color=RED if selected["status"]=="change" else AMBER if selected["status"]=="review" else BLUE
        if old:
            shape(old,AMBER,"",2,(4,3),tags="delta")
        if new:
            shape(new,color,"",2,tags="delta")
        if old and new and selected["shift"]>.0005:
            a,b=pos(*old[:2])
            u,v=pos(*new[:2])
            c.create_line(a,b,u,v,fill=color,width=p(2),arrow="last",tags="delta")
            cx,cy=(a+u)*.5,(b+v)*.5
            bounds=next((projection(m["box"],face) for m in report["members"]
                         if m["id"]==selected["part"] and m["face"]==face),None)
            headroom=max(0,cy-pos(bounds[0],bounds[3])[1]) if bounds else 0
            gap=max((max(old[2:])+max(new[2:]))/4*f,headroom,p(10))+p(17)
            ty=cy-gap if cy-gap>p(18) else cy+gap
            tx=min(W-p(74),max(p(74),cx))
            ty=min(H-p(14),max(p(16),ty))
            c.create_line(cx,cy,tx,ty,fill=color,dash=(2,3),tags="delta")
            name="窗" if selected["kind"]=="window" else "孔"
            tag=c.create_text(tx,ty,text=f'{name}偏移 {selected["shift"]:.3f} mm',
                              font=(FACE,9,"bold"),fill=color,tags="delta")
            ax,ay,bx,by=c.bbox(tag)
            bg=c.create_rectangle(ax-p(5),ay-p(2),bx+p(5),by+p(2),fill=WHITE,outline=color,tags="delta")
            c.tag_lower(bg,tag)
    if w.proposal:
        candidate=next(m for m in w.proposal["report"]["members"] if m["id"]==w.selected)
        if candidate["face"]==face:
            overlay(w,candidate,"preview","#6344a3")
            w.legend.set("紫色虚线为试排预览   ·   实线为已应用位置   ·   mm")


def overlay(w, item, tag, color):
    """Draw real footprints including windows and cable keep-outs without replacing the active model."""
    c,p,pos,face=w.canvas,w.px,w.to_xy,item["face"]
    for feature in [rect(projection(item["box"],face)), *item["holes"], *item["cuts"],
                    *(rect(projection(b,face)) for b in item["service"])]:
        a,b,A,B=box2(feature)
        draw=c.create_oval if len(feature)==3 else c.create_rectangle
        draw(*pos(a,B),*pos(A,b),outline=color,dash=(p(4),p(2)),width=p(2),tags=tag)
    origin=w.selected_row()["uv"]
    if origin!=item["uv"]:
        c.create_line(*pos(*origin),*pos(*item["uv"]),fill=color,arrow="last",width=p(2),tags=tag)


def _isometric(w,W,H):
    c=w.canvas
    box=w.scene["box"]
    from .view_controls import offset
    dx,dy=offset(c)
    center,unit=frame(box,W,H,w.px(18),w.iso_zoom)
    az,el=math.radians(w.yaw),math.radians(w.pitch)
    ca,sa,ce,se=math.cos(az),math.sin(az),math.cos(el),math.sin(el)
    def project(v):
        x,y,z=(v[i]-center[i] for i in range(3))
        depth=x*sa+y*ca
        return (x*ca-y*sa,-(depth*se+z*ce),depth*ce-z*se)
    def points(b):
        return [project(p) for p in product(*zip(b,b[3:]))]
    wall=points(box)
    def xy(pt):
        return W/2+dx+pt[0]*unit,H/2+dy+pt[1]*unit
    def wire(pts,hue,width=1,dash=(),tags=()):
        corners=list(map(xy,pts))
        if not dash and not tags:
            # Four connected paths cover all twelve edges exactly once. Keep
            # dashed overlays separate to restart the pattern on every edge.
            for a,b,d,e in ((0,1,3,7),(3,2,0,4),(6,7,5,1),(5,4,6,2)):
                c.create_line(*corners[a],*corners[b],*corners[d],*corners[e],
                              fill=hue,width=width,joinstyle="round")
            return
        for i in range(8):
            for j in (1,2,4):
                if i&j==0:
                    c.create_line(*corners[i],*corners[i|j],fill=hue,width=width,dash=dash,tags=tags)
    wire(wall,"#7892ad",1,(4,3))
    if w.show_fixed.get():
        for t in w.scene["fixed"]:
            hit=(t["board"],t["ref"]) in w.vent_refs
            hue=RED if w.focused==t["ref"] else "#be6009" if hit else "#a0b2c6" if t["board"]!="B" else "#b7a4bd"
            if t.get("outline_mm"):
                from .service_view import edges
                for a,b in edges(t["box"],t["outline_mm"]):
                    c.create_line(*xy(project(a)),*xy(project(b)),fill=hue,width=w.px(2) if hit else 1)
            else:
                wire(points(t["box"]),hue,w.px(2) if hit else 1)
    if not w.report:
        return
    failed={i["part"] for i in w.report["issues"]}|{i["against"].split("/")[0] for i in w.report["issues"] if not i["board"]}
    def middle(b):
        return [(v+V)/2 for v,V in zip(b,b[3:])]
    order=sorted(w.report["members"],key=lambda m:project(middle(m["box"]))[2],reverse=True)
    labels=[]
    for m in order:
        for b in m["service"]:
            wire(points(b),"#c88a24",1,(3,2),"current-service")
        clip=getattr(w,"parts",{}).get(m["part"],{}).get("fixed_clip")
        if clip:
            _wire_overlay(w,clip,lambda pt:xy(project(pt)))
        vertices=points(m["box"])
        color=RED if m["id"] in failed else BLUE if m["id"]==w.selected else GREEN
        wire(vertices,color,w.px(2) if m["id"]==w.selected else 1)
        a,b=xy(project(middle(m["box"])))
        labels.append((a,b,m["id"],color))
    if w.show_old.get() and not (w.dirty or w.proposal or w.notebook.select()==str(w.air)):
        for item in changed_services(w.report):
            for b in (item["old"] or {}).get("service",()):
                wire(points(b),"#8542a1",w.px(2),(5,3),"prior-service")
                w.legend.set("接线预留   ·   紫色为改前，橙色为当前   ·   拖动旋转，滚轮缩放")
    _callouts(w,W,H,labels)
    if w.proposal:
        proposed=next(m for m in w.proposal["report"]["members"] if m["id"]==w.selected)
        wire(points(proposed["box"]),"#6344a3",w.px(2),(4,3))
        for b in proposed["service"]:
            wire(points(b),"#6344a3",w.px(1),(4,3),"preview-service")
        w.legend.set("紫色虚线为试排预览   ·   左键旋转   ·   滚轮缩放")
    c.create_text(w.px(10),w.px(8),text="占位包络",font=(FACE,9,"bold"),fill=INK,anchor="nw")
    c.create_text(W-w.px(10),w.px(8),text=f"{w.iso_zoom:.0%}",font=(FACE,9,"bold"),fill=INK,anchor="ne")


def _callouts(w,W,H,labels):
    """Prioritise the selected part, then offset overlapping labels with leaders."""
    c,p=w.canvas,w.px
    occupied=[]
    for x,y,name,color in sorted(labels,key=lambda row:row[2]!=w.selected):
        if not (0<=x<=W and 0<=y<=H):
            continue
        tag=c.create_text(x,y,text=name,font=(FACE,9,"bold"),fill=color,tags="part-label")
        a,b,A,B=c.bbox(tag)
        rx,ry=(A-a)/2+p(5),(B-b)/2+p(2)
        cx=min(W-rx-2,max(rx+2,x))
        gap=2*ry+p(4)
        for n in (0,-1,1,-2,2,-3,3,-4,4,-5,5,-6,6,-7,7):
            cy=min(H-ry-2,max(ry+p(26),y+n*gap))
            rect=(cx-rx,cy-ry,cx+rx,cy+ry)
            if rect[0]<0 or rect[1]<p(24) or any(
                rect[0]<u and rect[2]>l and rect[1]<v and rect[3]>t for l,t,u,v in occupied):
                continue
            occupied.append(rect)
            if abs(cy-y)>ry:
                leader=c.create_line(x,y,cx,cy,fill=color,tags="part-leader")
                c.tag_lower(leader,tag)
            c.coords(tag,cx,cy)
            bg=c.create_rectangle(*rect,fill=WHITE,outline=color if name==w.selected else "#d8e2ed",
                                  tags="part-badge")
            c.tag_lower(bg,tag)
            break
        else:
            c.delete(tag)
