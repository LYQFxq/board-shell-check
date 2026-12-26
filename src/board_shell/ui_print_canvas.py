"""Linked plan selection and a depth-buffer view of the actual output geometry."""
from __future__ import annotations

import math

from .stl import _cross3
from .ui_trial_preview import TrialPreview
from .view_controls import fixed_label
from .trial_wall import original
from .ui_print_layout import TEAL, BOARD, PALE
from .ui_theme import INK, MUTED, FACE, WHITE, BLUE, GROUND

DARK = "#163d54"
ACCENT = "#0b8076"


def contours(mesh):
    """Never use simplified presentation edges for a measurement."""
    if len(mesh["triangles_mm"]) > 50000:
        return []
    edges = {}
    for tri in mesh["triangles_mm"]:
        normal = _cross3(*tri)
        magnitude = math.hypot(*normal)
        normal = tuple(v/magnitude for v in normal)
        for p,q in zip(tri,tri[1:]+tri[:1]):
            key = tuple(sorted((tuple(p),tuple(q))))
            if key in edges:
                a = edges[key]
                if sum(i*j for i,j in zip(normal,a)) > .999:
                    del edges[key]
            else:
                edges[key] = normal
    return list(edges) if len(edges) <= 3600 else []


def _map(w,width,height):
    k,j = w.projection()
    box = w.part.bounds
    u,U,v,V = box[k],box[k+3],box[j],box[j+3]
    if w.upper:
        wall=w.current_wall()
        u,U,v,V=wall.lo,wall.hi,wall.floor,wall.top
    elif w.mode == "frame":
        for h in w.manual:
            u,U,v,V = min(u,h.u-5),max(U,h.u+5),min(v,h.v-5),max(V,h.v+5)
    scale = min((width-w.px(95))/max(.01,U-u), (height-w.px(128))/max(.01,V-v))
    scale = max(.000001,scale)*w.zoom_scale
    a,b = w.center or ((u+U)/2,(v+V)/2)
    from .view_controls import offset
    dx,dy=offset(w.plan)
    return (width/2+dx-a*scale, height/2+dy+b*scale, scale)


def screen(w,x,y):
    left,top,scale = w.transform
    return left+x*scale, top-y*scale


def world(w,x,y):
    left,top,scale = w.transform
    return (x-left)/scale, (top-y)/scale


def _path(w, points):
    return [c for p in points for c in screen(w,*p)]


def _tag(c,px,x,y,text):
    fixed_label(c,px,x,y,text=text,font=(FACE,9,"bold"),anchor="nw",fill=DARK)


def _dimensions(w, points, color):
    if len(points) < 2:
        return
    c,px = w.plan,w.px
    l,r = min(p[0] for p in points),max(p[0] for p in points)
    b,t = min(p[1] for p in points),max(p[1] for p in points)
    x,y = screen(w,l,b)
    X,Y = screen(w,r,t)
    font = (FACE,9,"bold")
    i,j=w.projection()
    left,base=screen(w,w.part.bounds[i],w.part.bounds[j])
    # A dimension attached to a hidden edge must not float across a detail.
    yy=max(y,base)+px(23)
    if (not w.center and X-x>px(64) and px(4)<=x<X<=c.winfo_width()-px(4)
            and px(38)<=yy<=c.winfo_height()-px(37)):
        for xx in (x,X):
            c.create_line(xx,base+px(4),xx,yy+px(4),fill="#9db3c5")
        c.create_line(x,yy,X,yy,fill=color,width=px(1),arrow="both",arrowshape=(px(5),px(6),px(2)))
        for xx in (x,X):
            c.create_line(xx, yy-px(6), xx, yy+px(6),fill=color)
        mid = (x+X)/2
        c.create_rectangle(mid-px(25),yy-px(9),mid+px(25),yy+px(9),fill=BOARD,outline="")
        c.create_text(mid,yy,text=f"{r-l:.2f}",font=font,fill=color)
    xx=min(x,left)-px(23)
    if (not w.center and y-Y>px(65) and px(32)<=Y<y<=c.winfo_height()-px(28)
            and px(15)<=xx<=c.winfo_width()-px(15)):
        for yy in (y,Y):
            c.create_line(xx-px(4),yy,left-px(4),yy,fill="#9db3c5")
        c.create_line(xx,y,xx,Y,fill=color,width=px(1),arrow="both",arrowshape=(px(5),px(6),px(2)))
        for yy in (y,Y):
            c.create_line(xx-px(5),yy,xx+px(5),yy,fill=color)
        mid = (y+Y)/2
        c.create_rectangle(xx-px(10),mid-px(25),xx+px(10),mid+px(25),outline="",fill=BOARD)
        c.create_text(xx,mid,text=f"{t-b:.2f}",font=font,angle=90,fill=color)


def _hole_pattern(w):
    c,px = w.plan,w.px
    k,j,_ = w.part.axes
    selected = [h for h in w.points if h.label in w.selected]
    if len(selected) > 1:
        points = [h.xy for h in selected]
        m = tuple(sum(p[i] for p in points)/len(points) for i in (0,1))
        order = sorted(points, key=lambda p:math.atan2(p[1]-m[1],p[0]-m[0]))
        lines = ([order] if len(order)==2 else [[p,m] for p in order] if len(order)==3
                 else [order[::2],order[1::2]] if len(order)==4 else [])
        for line in lines:
            c.create_line(_path(w,line),fill="#8bc8c0",width=px(3),capstyle="round")
        _dimensions(w,points,"#426584")
    wall = w.current_wall()
    if wall:
        try:
            span = [float(x.get()) for x in w.span]
            if not all(math.isfinite(x) for x in span):
                raise ValueError
            lo,hi = (-span[1],-span[0]) if wall.side in ("left","back") else span
        except ValueError:
            lo,hi = wall.lo,wall.hi
        def at(a,b):
            return screen(w,*original(wall.side,a,b))
        c.create_line(*at(lo,wall.plane),*at(hi,wall.plane),fill=BLUE,width=px(5),capstyle="round")
        for ring in wall.openings:
            x0,x1 = min(t[0] for t in ring),max(t[0] for t in ring)
            c.create_line(*at(x0,wall.plane),*at(x1,wall.plane),fill="#e28c26",width=px(5))
    _markers(w)
    fixed_label(c,px,px(14),c.winfo_height()-px(15),anchor="w",font=(FACE,9),fill=TEAL,
                  text=f"已选 {len(w.selected)} 孔" + ("    蓝线  立板" if wall else "") +
                       ("    橙线  开口" if wall and wall.openings else ""))


def _markers(w):
    c,px=w.plan,w.px
    w.hit = []
    for h in w.visible_points:
        x,y = screen(w,*h.xy)
        selected = h.label in w.active_set
        radius = max(px(8), h.diameter*w.transform[2]/2+px(3))
        line = (ACCENT if h.origin != "manual" else "#8b58b7") if selected else "#7b93a5"
        w.hit.append((x,y,radius+px(5),h.label))
        c.create_oval(x-radius,y-radius,x+radius,y+radius,fill=WHITE,outline=line,width=px(2))
        n = radius-px(3)
        if selected:
            c.create_oval(x-n,y-n,x+n,y+n,fill=line,outline="")
            c.create_line(x-n*.48,y,x-n*.10,y+n*.4,x+n*.55,y-n*.42,fill=WHITE,width=px(1.7))
        else:
            c.create_line(x-n*.6,y,x+n*.6,y,fill=line)
            c.create_line(x,y-n*.6,x,y+n*.6,fill=line)
        right = x <= c.winfo_width()/2
        dx = (radius+px(14))*(1 if right else -1)
        c.create_rectangle(x+dx-px(13),y-px(10),x+dx+px(13),y+px(10),
                           fill=WHITE,outline="#d5e4ee")
        c.create_text(x+dx,y,text=h.label,fill=line,font=(FACE,9,"bold"))


def _elevation(w):
    c,px = w.plan,w.px
    wall=w.current_wall()
    left,bottom=screen(w,wall.lo,wall.floor)
    right,top=screen(w,wall.hi,wall.top)
    c.create_rectangle(left,top,right,bottom,fill="#e5eef6",outline="#6286a5",width=px(2))
    fixed = {int(h.source_id) for h in wall.bores}
    front=w.trial.report.get("front") if w.trial else None
    for i,loop in enumerate(wall.openings):
        if i in fixed:
            continue
        c.create_polygon(_path(w,loop),fill="#fff7e9",outline="#d48627",width=px(2))
        xs,zs = zip(*loop)
        if not front and (max(xs)-min(xs))*w.transform[2]>px(46):
            c.create_text(*screen(w,(min(xs)+max(xs))/2,(min(zs)+max(zs))/2),text="保留",
                          fill="#995200",font=(FACE,9,"bold"))
    if front:
        for k,record in front["boards"].items():
            a,b,d,e=record["envelope_mm"]
            x0,y0=screen(w,a,b)
            x1,y1=screen(w,d,e)
            color=("#206bc1" if k=="A" else "#00745d") if record["within"] else "#c13644"
            c.create_rectangle(x0,y1,x1,y0,outline=color,width=px(2),dash=(4,2) if k=="B" else ())
            pos=x0 if k=="A" else x1
            yy=top-px(15) if k=="A" else bottom+px(15)
            c.create_line(pos,y1 if k=="A" else y0,pos,yy,fill=color)
            c.create_text(pos+px(6),yy,anchor="w",text=k+f'  {record["gap_mm"]:.2f} mm',fill=color,font=(FACE,9,"bold"))
    c.create_line(left,bottom,right,bottom,fill=BLUE,width=px(3))
    c.create_text(right if front else left,bottom+px(15),anchor="e" if front else "w",
                  text="Z = 0" if front else "底面基准   0.00",fill=BLUE,font=(FACE,9))
    _markers(w)
    _tag(c,px,px(14),px(12),"立板外侧   /   UZ   mm")
    fixed_label(c,px,c.winfo_width()-px(12),px(13),anchor="ne",font=(FACE,9),fill=MUTED,text=f"{w.zoom_scale:.1f}×")
    fixed_label(c,px,px(14),c.winfo_height()-px(15),anchor="w",font=(FACE,9),fill=TEAL,
                  text=f"立孔已选 {len(w.wall_selected)} / {len(wall.bores)}   ·   底面保留 {len(w.selected)} 孔")


def _selection(w):
    c,px = w.plan,w.px
    try:
        b = w.get_box()
    except ValueError:
        return
    i,j = w.projection()
    corners = [(b[i],b[j]),(b[i+3],b[j+3])]
    x,y,X,Y = _path(w,corners)
    c.create_rectangle(x,Y,X,y,outline=BLUE,width=px(2),dash=(px(7),px(3)))
    for a in (x,X):
        for d in (Y,y):
            size=px(4)
            c.create_rectangle(a-size,d-size,a+size,d+size,fill=WHITE,outline=BLUE,width=px(2))
    _dimensions(w,corners,BLUE)
    fixed_label(c,px,px(13),c.winfo_height()-px(15),anchor="w",font=(FACE,9),fill=BLUE,text="蓝框以内保留    ·    可拖出新范围")


def _geometry(w,axis):
    c,px=w.plan,w.px
    section = w.part.section
    if axis == w.part.axes[:2] and section:
        for a in section["areas"]:
            c.create_polygon(_path(w,a["points"]),fill="#e5eef6",outline="#839fb7",width=px(1),tags="trial-part")
        for row in section["holes"]+section["unsupported_features"]:
            c.create_polygon(_path(w,row["points"]),fill=BOARD,outline="#93abc1",tags="trial-part")
    i,j = axis
    if w.lines:
        drawn = set()
        for a,b in w.lines:
            p,q = (a[i],a[j]), (b[i],b[j])
            if p==q or (p,q) in drawn or (q,p) in drawn:
                continue
            drawn.add((p,q))
            c.create_line(*screen(w,*p),*screen(w,*q),fill="#94aec5",width=px(1),tags="trial-part")
    elif axis != w.part.axes[:2] or not section:
        b = w.part.bounds
        c.create_rectangle(*screen(w,b[i],b[j]),*screen(w,b[i+3],b[j+3]),outline=MUTED,dash=(4,2),tags="trial-part")


def plan(w,*,navigation=False):
    c,px = w.plan,w.px
    w.hit = []
    width,height = c.winfo_width(),c.winfo_height()
    previous=getattr(w,"plan_view",None)
    w.plan_view=None
    if not w.part or width < px(115) or height < px(145):
        w.transform=None
        c.delete("all")
        return
    if w.pending_scan:
        w.transform=None
        c.delete("all")
        c.create_text(width/2,height/2,text="重新识别后显示孔位",font=(FACE,11),fill=MUTED)
        return
    axis = w.projection()
    key = id(w.part),id(w.lines),axis,w.mode,width,height
    w.transform = _map(w,width,height)
    plane = "".join("XYZ"[i] for i in axis)
    if navigation and previous and not w.upper and key==previous[0]:
        # The grid is fixed. Re-evaluate selectable holes and labels at screen size.
        from .view_controls import move_drawing
        c.delete("!trial-static")
        move_drawing(c,"trial-part",previous[1],w.transform)
    else:
        c.delete("all")
        for i in range(width//2%px(27),width,px(27)):
            c.create_line(i,0,i,height,fill="#eaf0f6")
        for j in range(height//2%px(27),height,px(27)):
            c.create_line(0,j,width,j,fill="#eaf0f6")
        if w.upper:
            _elevation(w)
            return
        _geometry(w,axis)
        c.addtag_all("trial-static")
    w.plan_view=key,w.transform
    if w.mode == "frame":
        _hole_pattern(w)
    else:
        _selection(w)
    label = "原件选孔" if w.mode == "frame" else "原件框选"
    _tag(c,px,px(14),px(12),label+"   /   "+plane+"   mm")
    fixed_label(c,px,width-px(12),px(13),anchor="ne",font=(FACE,9),fill=MUTED,text=f"{w.zoom_scale:.1f}×")


def model(w):
    c,px=w.model,w.px
    if not hasattr(w, "trial_preview"):
        w.trial_preview = TrialPreview(c)
    width,height = c.winfo_width(),c.winfo_height()
    if not w.trial or width < px(90) or height < px(100):
        w.trial_preview.clear()
        c.delete("all")
    if width < px(90) or height < px(100):
        return
    if not w.trial:
        c.create_text(width/2,height/2-px(14),text="等待生成试件" if not w.busy else "正在计算…",
                      font=(FACE,12,"bold"),fill=MUTED)
        c.create_text(width/2,height/2+px(17),text="核对选区后，按 Ctrl + Enter",font=(FACE,9),fill=MUTED)
        return
    area_w,area_h = width-px(18),height-px(65)
    scale = min(1., math.sqrt(1550000/(area_w*area_h)))
    iw,ih=int(area_w*scale),int(area_h*scale)
    c.delete("!trial-frame")
    w.trial_preview.show(w.trial.triangles, (iw, ih), (width//2,height//2+px(3)),
                         min(px(15),iw//5,ih//5), w.yaw, w.pitch, w.mesh_zoom, w.mesh_nav.offset)
    _tag(c,px,px(14),px(12),"打印试件   /   STL 回读")
    label="中键旋转 · Ctrl+中键平移   " if width>=px(418) else ""
    c.create_text(width-px(13),px(13),anchor="ne",text=label+f"{w.mesh_zoom:.0%}",font=(FACE,9),fill=MUTED)
    c.create_text(width//2,height-px(15),fill=DARK,font=(FACE,9,"bold"),
                  text=" × ".join(f"{n:.2f}" for n in w.trial.report["size_mm"])+"  mm")
