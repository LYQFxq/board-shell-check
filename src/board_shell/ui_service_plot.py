"""Matched orthographic sections. Data are always from the selected real shell."""
from tkinter import font
from .ui_theme import FACE, INK, MUTED, RED, GREEN, AMBER, BLUE, WHITE, WASH, BORDER
from .ui_curve_plot import segments,sections
from .view_controls import fit_hint


def _inside(x,y,X,Y,box):
    """Clip the segment to its panel without moving a vertex onto a fake surface."""
    a,b,c,d=box
    lo,hi=0.,1.
    for t,s,lower,upper in ((x,X-x,a,c),(y,Y-y,b,d)):
        if abs(s)<1.e-12:
            if not lower<=t<=upper:
                return
        else:
            left,right=sorted(((lower-t)/s,(upper-t)/s))
            lo,hi=max(lo,left),min(hi,right)
            if hi<=lo:
                return
    return (x+lo*(X-x),y+lo*(Y-y),x+hi*(X-x),y+hi*(Y-y))


def _mapper(frame,box):
    x,y,X,Y=frame
    a,b,c,d=box
    scale=min((X-x)/max(c-a,.01),(Y-y)/max(d-b,.01))
    cx,cy=(x+X)/2,(y+Y)/2
    def pt(q,r):
        return (cx+(q-(c+a)/2)*scale,cy-(r-(b+d)/2)*scale)
    def rect(values):
        q,r,Q,R=values
        return (*pt(q,R),*pt(Q,r))
    return pt,rect


def _section(w,d,r,frame,mesh):
    cv,p=w.canvas,w.px
    u,v=["XYZ".index(a) for a in d["axes"]]
    k="XYZ".index(d["settings"]["direction"][1])
    axes=(u,k,v)
    face=r["face_mm"]
    path=r["sweep_mm"]
    body=r["body_mm"]
    pos=r["point_mm"] if r["point_mm"] is not None else r["datum_mm"]
    level=max(face[1]+.000001,min(face[3]-.000001,pos[v])) if r["shell"]=="blocked" else pos[v]
    if r["shell"]=="tight":
        level=pos[v]
    contact=next((c for c in r["body_conflicts"] if c["state"]=="blocked"),None)
    if contact:
        x=contact["box_mm"]
        level=(max(body[v],x[v])+min(body[v+3],x[v+3]))/2
    left,top,right,bottom=frame
    main=(left+p(10),top+p(38),right-p(10),bottom-p(33))
    a,b,c,e=main
    gap=max((path[k+3]-path[k])*.08,1)
    scope=[min(body[u],path[u])-gap,min(body[k],path[k])-gap,
           max(body[u+3],path[u+3])+gap,max(body[k+3],path[k+3])+gap]
    aspect=(c-a)/max(1,e-b)
    extra=max(0.,((scope[3]-scope[1])*aspect-(scope[2]-scope[0]))/2)
    scope[0]-=extra
    scope[2]+=extra
    pt,rect=_mapper(main,scope)
    cv.create_text(left+p(12),top+p(15),text=f'{"XYZ"[u]}{"XYZ"[k]} 剖面　{"XYZ"[v]} = {level:.2f}',
                   font=(FACE,10,"bold"),anchor="w",fill=INK)
    def draw_part(item,box,fill,border,weight):
        rim=item.get("outline_mm")
        if rim and v==2:
            from .footprint import cells,edges
            from .curve_fit import _trim
            for t in cells(rim):
                path2=[(*pt(q[u],q[k]),0.) for q in t]
                points=_trim(path2,(a,b,0,c,e,1),(0,1))
                if len(points)>2:
                    cv.create_polygon(*[n for x0,y0,_ in points for n in (x0,y0)],fill=fill,outline="")
            for i,j in edges(rim):
                line=_inside(*pt(i[u],i[k]),*pt(j[u],j[k]),main)
                if line:
                    cv.create_line(*line,fill=border,width=weight)
            return
        spans=sections(rim,v,level) if rim else [(box[u],box[u+3])]
        for x0,x1 in spans:
            L,T,R,B=rect((x0,box[k],x1,box[k+3]))
            if R>a and B>b and L<c and T<e:
                cv.create_rectangle(max(a,L),max(b,T),min(c,R),min(e,B),fill=fill,outline=border,width=weight)

    active={}
    for m in w.study.report["rows"]:
        if m["ref"]==r["ref"] and m["board"]==r["board"]:
            active=m
            continue
        if m["ref"]==r["ref"] or r["board"] and m["board"] not in ("",r["board"]):
            continue
        x=m["box"]
        if x[v]<=level<=x[v+3]:
            draw_part(m,x,"#dce4ea","#8ba3b5",1)
    draw_part(active,body,"#8ebde0","#154f79",p(1))
    projected=[path[u],path[k],path[u+3],path[k+3]]
    if d["settings"]["kind"]=="extract":
        projected[1 if d["settings"]["direction"][0]=="+" else 3]=r["datum_mm"][k]
    regions=[projected]
    if r.get("sweep_shape")=="board-z" and active.get("outline_mm"):
        regions=[[x,projected[1],X,projected[3]] for x,X in sections(active["outline_mm"],v,level)]
    for area in regions:
        cv.create_rectangle(*rect(area),fill="#d7e9fc",outline=BLUE,width=p(1))
    c0=r["datum_mm"][u]
    end=path[k if d["settings"]["direction"][0]=="-" else k+3]
    cv.create_line(*pt(c0,r["datum_mm"][k]),*pt(c0,end),width=p(1),fill=BLUE,arrow="last")
    for x,y,X,Y in segments(mesh["triangles_mm"],axes,level):
        line=_inside(x,y,X,Y,scope)
        if line:
            x,y,X,Y=line
            cv.create_line(*pt(x,y),*pt(X,Y),width=p(2),fill="#365269",capstyle="round")
            for area in regions:
                cut=_inside(x,y,X,Y,area)
                if cut:
                    cv.create_line(*pt(*cut[:2]),*pt(*cut[2:]),width=p(3),fill=RED,capstyle="round")
    if contact:
        b0=contact["box_mm"]
        limits=[max(body[i],b0[i]) for i in (u,k)]+[min(body[i+3],b0[i+3]) for i in (u,k)]
        L,T,R,B=rect(limits)
        cv.create_rectangle(L,T,R,B,outline=RED,fill=RED,width=p(2))
        cx,cy=(L+R)/2,(T+B)/2
        tx=c-p(8) if cx<(a+c)/2 else a+p(8)
        ty=min(e-p(13),max(b+p(16),cy-p(30)))
        cv.create_line(cx,cy,tx,ty,fill=RED,width=p(1))
        cv.create_text(tx,ty-p(3),anchor="se" if tx>cx else "sw",fill=RED,
                       text=contact["ref"][:12]+" 重叠",font=(FACE,9,"bold"))
    elif r["point_mm"] is not None:
        x,y=pt(pos[u],pos[k])
        radius=p(4)
        cv.create_oval(x-radius,y-radius,x+radius,y+radius,fill=RED,outline=WHITE,width=p(1))
    txt="量规穿过壳壁" if r["shell"]=="blocked" else "窗边余量不足" if r["shell"]=="tight" else (
        "壳壁已让开" if r["shell"]=="clear" else "壳壁需复核")
    if contact:
        txt="本体碰到 "+contact["ref"][:12]+"　·　"+txt
    elif r["travel_mm"] is not None:
        txt+=f'　首触 {r["travel_mm"]:.2f} mm'
    cv.create_text((left+right)/2,bottom-p(15),text=txt,
                   fill=RED if contact or r["shell"]=="blocked" else GREEN if r["shell"]=="clear" else AMBER,font=(FACE,9,"bold"))

def _front(w,d,r,frame):
    cv,p=w.canvas,w.px
    l,t,R,B=frame
    cv.create_text(l+p(12),t+p(15),text=d["axes"]+"　开口投影",font=(FACE,10,"bold"),anchor="w",fill=INK)
    window=d["window_mm"]
    old=r["reference_window_mm"]
    scope=window if not old else [min(window[i],old[i]) if i<2 else max(window[i],old[i]) for i in range(4)]
    pt,rect=_mapper((l+p(28),t+p(61),R-p(28),B-p(51)),scope)
    a,b,c,e=rect(window)
    cv.create_rectangle(a,b,c,e,fill=WHITE,outline=GREEN if w.job and w.job.proposal else INK,width=p(2))
    if old:
        cv.create_rectangle(*rect(old),outline=AMBER,dash=(p(4),p(3)),width=p(1))
    if len(d["rows"])>1:
        for row in d["rows"]:
            if row is not r:
                cv.create_rectangle(*rect(row["face_mm"]),outline=MUTED,fill="#e6ebef",width=p(1))
    q,v,Q,V=rect(r["face_mm"])
    cv.create_rectangle(q,v,Q,V,outline=BLUE,fill="#c5def7",width=p(1))
    if len(d["rows"])>1:
        for row in d["rows"]:
            if row is not r:
                cv.create_rectangle(*rect(row["face_mm"]),outline="#4d6981",width=p(1),dash=(p(4),p(3)))
    y=b-p(7)
    cv.create_line(a,y,c,y,arrow="both",fill=INK)
    cv.create_text((a+c)/2,y-p(10),text=f'{window[2]-window[0]:.2f} mm',font=(FACE,9,"bold"),fill=INK)
    if V-v>p(24) and Q-q>p(42):
        cv.create_text((q+Q)/2,(v+V)/2,text=r["board"]+" 版" if r["board"] else "共用",
                       fill="#12426a",font=(FACE,10,"bold"))
    note=f'窗边预留 ≥ {r["required_mm"]:.2f} mm'
    if r["fixed_margin_mm"] is not None:
        diff=r["fixed_margin_mm"]-r["required_mm"]
        note=(f'临界　差 {-diff:.8f} mm' if r["fixed_ok"] is False and abs(diff)<.005 else
              f'共壳窗最小余量 {r["fixed_margin_mm"]:.2f} mm')
    cv.create_text((l+R)/2,B-p(15),text=note,fill=AMBER if r["fixed_ok"] is False else MUTED,font=(FACE,9))


def draw(w):
    if not w.active:
        return
    cv=w.canvas
    w.section_view=None
    cv.delete("all")
    width,height=cv.winfo_width(),cv.winfo_height()
    if w.volume and w.result:
        w.request_frame()
        return
    if width<w.px(260) or height<w.px(125):
        return
    if not w.result:
        cv.create_text(width/2,height/2,text="完成检查后显示工作面与壳壁剖面",fill=MUTED,font=(FACE,11))
        return
    data=w.result
    row=data["rows"][w.index]
    split=round(width*.54)
    mesh=w.job.proposal.window.mesh if w.job and w.job.proposal else w.study.mesh
    cv.create_line(split,0,split,height,fill=WHITE,width=w.px(7),tags=("view-guide",))
    _section(w,data,row,(0,0,split-w.px(3),height),mesh)
    _front(w,data,row,(split+w.px(3),0,width,height))
    if w.scale_plan!=1.:
        cv.scale("all",width/2,height/2,w.scale_plan,w.scale_plan)
    cv.move("all",*w.navigation.offset)
    fit_hint(cv,w.px)
    w.section_view=(width,height,id(w.result),w.index,id(w.job)),_placement(w,width,height)


def _placement(w,width,height):
    dx,dy=w.navigation.offset
    return width/2+dx,height/2+dy,w.scale_plan


def navigate(w):
    """Only move the verified section. Editing a condition still calls draw()."""
    cv=w.canvas
    width,height=cv.winfo_width(),cv.winfo_height()
    last=getattr(w,"section_view",None)
    key=width,height,id(w.result),w.index,id(w.job)
    if not w.active:
        return
    if w.volume or not last or last[0]!=key:
        w.draw()
        return
    from .view_controls import move_drawing
    current=_placement(w,width,height)
    cv.delete("fit-hint")
    move_drawing(cv,"all",last[1],current)
    fit_hint(cv,w.px)
    w.section_view=key,current
