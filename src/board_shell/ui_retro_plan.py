"""DPI-aware XY map. Draw a small number of paths, even for dense projected STL rims."""
from __future__ import annotations

from collections import defaultdict

from .ui_theme import INK,BLUE,MUTED,RED,GREEN,WHITE,WASH,FACE
from .retro_report import mm


def paths(segments):
    around=defaultdict(set)
    for n,(x,y,a,b) in enumerate(segments):
        around[(x,y)].add(n)
        around[(a,b)].add(n)
    pending=set(range(len(segments)))
    while pending:
        first=next(iter(pending))
        chain=[tuple(segments[first][:2])]
        while around[chain[-1]]:
            a=chain[-1]
            i=next(iter(around[a]))
            pending.remove(i)
            xy,uv=tuple(segments[i][:2]),tuple(segments[i][2:])
            b=xy if a==uv else uv
            around[a].discard(i)
            around[b].discard(i)
            chain.append(b)
        yield chain


def selected_label(c,p,w,h,k,span,cx,cy,hit,after,index):
    """Use the free margin instead of writing over the witness point."""
    from .retro_report import state
    if not (0<=cx<=w and 0<=cy<=h):
        return
    left=cx<w/2
    edge=(w-k*span)/2
    pad=p(12)
    ref=hit["ref"]
    if len(ref)>14:
        ref=ref[:13]+"…"
    tags=("callout",f"row{index}")
    color=RED if hit["state"]!="clear" else INK
    if edge<p(138) or h<p(122):
        # At high zoom the table has the two complete measurements.
        x=cx+(p(17) if left else -p(17))
        c.create_text(x,max(p(16),min(h-p(14),cy)),anchor="w" if left else "e",
                      text=ref,fill=INK,font=(FACE,10,"bold"),tags=tags)
        return
    x=pad if left else w-min(edge-p(7),p(154))
    y=min(h-p(86),max(p(34),cy-p(33)))
    lead=x+p(9)+min(p(105),p(9)*len(ref)) if left else x-p(7)
    line_end=cx-p(11) if left else cx+p(11)
    c.create_line(lead,y+p(9),(lead+line_end)/2,y+p(9),line_end,cy,fill=color,
                  width=p(1),tags=(f"row{index}",))
    c.create_text(x,y,text=ref,anchor="nw",font=(FACE,10,"bold"),fill=color,tags=tags)
    for n,(label,row) in enumerate((("原壳",hit),("方案",after))):
        unit=" mm" if row["margin_mm"] is not None else ""
        c.create_text(x,y+p(22+19*n),text=label+"  "+state(row)+unit,anchor="nw",
                      fill=RED if row["state"]!="clear" else INK,font=(FACE,9),tags=tags)


def draw(page):
    page.paint_id=None
    c,p=page.canvas,page.p
    c.delete("all")
    w,h=c.winfo_width(),c.winfo_height()
    data=page.result
    if not data or w<60 or h<60:
        return
    r,b=data.report,data.board
    lo,hi=[r["before"]["bounds_mm"][key] for key in ("min","max")]
    x,y,_,u,v,_=b.pcb["box"]
    xa,ya,xb,yb=min(lo[0],x),min(lo[1],y),max(hi[0],u),max(hi[1],v)
    k=page.zoom*max(.001,min((w-p(46))/(xb-xa),(h-p(46))/(yb-ya)))
    def xy(a,b):
        return (w/2+k*(a-(xa+xb)/2),h/2-k*(b-(ya+yb)/2))
    def points(ring):
        return [a for q in ring for a in xy(*q)]
    if page.lines:
        for line in page.lines:
            c.create_line(points(line),fill="#92a8bc",width=max(1,p(1)))
    else:
        c.create_rectangle(*xy(*lo[:2]),*xy(*hi[:2]),outline=MUTED,dash=(4,4))
    selected=page.table.selection()
    index=int(selected[0]) if selected else -1
    c.create_polygon(points(b.rim),fill="#d6ebfa",outline=BLUE,width=p(2 if index else 3))
    for feature in r["features"]:
        a,d,e,f=feature["bounds"]
        paint=c.create_oval if feature["kind"]=="boss" else c.create_rectangle
        paint(*xy(a,d),*xy(e,f),fill="#ffdea2",outline="#905d23",width=p(1))
    for a,d,diam in b.holes:
        cx,cy=xy(a,d)
        rad=max(2,k*diam/2)
        c.create_oval(cx-rad,cy-rad,cx+rad,cy+rad,fill=WHITE,outline=INK)
    for i,row in enumerate(r["before"]["rows"][1:],1):
        a,d,_,e,f,_=row["box"]
        color=RED if row["state"]!="clear" else "#26658d"
        c.create_rectangle(*xy(a,d),*xy(e,f),fill=color,outline=INK if i==index else color,
                           width=p(3 if i==index else 1),tags=(f"row{i}",))
        ref=row["ref"]
        if i!=index and (e-a)*k>p(7*len(ref)+3) and (f-d)*k>p(16):
            c.create_text(*xy((a+e)/2,(d+f)/2),text=ref,fill=WHITE,font=(FACE,9,"bold"),tags=(f"row{i}",))
    for n,space in enumerate(r["accessory"].get("options",[]),1):
        a,d,_,e,f,_=space["box"]
        c.create_rectangle(*xy(a,d),*xy(e,f),outline=GREEN,width=p(2),dash=(4,3))
        if min(e-a,f-d)*k>p(16):
            c.create_text(*xy((a+e)/2,(d+f)/2),text=str(n),font=(FACE,9,"bold"),fill=GREEN)
    if 0<=index<len(b.items):
        hit=r["before"]["rows"][index]
        if hit["state"]!="clear" and hit["witness_mm"]:
            cx,cy=xy(*hit["witness_mm"][:2])
            rad=p(10)
            c.create_oval(cx-rad,cy-rad,cx+rad,cy+rad,outline=RED,width=p(2))
            c.create_line(cx-rad,cy,cx+rad,cy,fill=RED)
            c.create_line(cx,cy-rad,cx,cy+rad,fill=RED)
        else:
            a,d,_,e,f,_=hit["box"]
            cx,cy=xy((a+e)/2,(d+f)/2)
        selected_label(c,p,w,h,k,xb-xa,cx,cy,hit,r["after"]["rows"][index],index)
    c.create_text(p(10),p(8),anchor="nw",fill=MUTED,font=(FACE,9),
                  text=f"原壳俯视   /   板框 {mm(u-x)} × {mm(v-y)} mm")
    c.create_text(w-p(10),h-p(8),anchor="se",fill=MUTED,font=(FACE,9),text="上 +Y    右 +X")
