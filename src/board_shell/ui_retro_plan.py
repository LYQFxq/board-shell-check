"""DPI-aware XY map. Draw a small number of paths, even for dense projected STL rims."""
from __future__ import annotations

from collections import defaultdict

from .ui_theme import INK,BLUE,MUTED,RED,GREEN,WHITE,WASH,FACE
from .view_controls import fixed_label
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


def _inside_label(c,p,name,width,height):
    # Measure the actual glyphs at the current Windows font scale. Character
    # counts badly underestimate CJK labels. Keep both axes inside the part.
    if height<p(10) or width<p(6) or "\n" in name or "\r" in name:
        return False
    face=(FACE,9,"bold")
    actual=int(c.tk.call("font","measure",face,"-displayof",c._w,name))
    if width<actual+p(4):
        return False
    line=int(c.tk.call("font","metrics",face,"-displayof",c._w,"-linespace"))
    return height>=line+p(2)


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
        dx,dy=page.navigation.offset
        return (w/2+dx+k*(a-(xa+xb)/2),h/2+dy-k*(b-(ya+yb)/2))
    def points(ring):
        return [a for q in ring for a in xy(*q)]
    if page.lines:
        for line in page.lines:
            c.create_line(points(line),fill="#92a8bc",width=max(1,p(1)))
    else:
        c.create_rectangle(*xy(*lo[:2]),*xy(*hi[:2]),outline=MUTED,dash=(4,4))
    from .ui_spacer import current_row
    stock=current_row(page)
    selected=() if stock else page.table.selection()
    index=int(selected[0]) if selected else -1
    c.create_polygon(points(b.rim),fill="#d6ebfa",outline=BLUE,width=p(2 if index else 3))
    for a,d,e,f in r.get("frame",{}).get("strips_mm",[]):
        c.create_rectangle(*xy(a,d),*xy(e,f),fill="#8acbb5",outline="",tags=("beam",))
    for ring in r.get("frame",{}).get("rings_mm",[]):
        c.create_line(points([*ring,ring[0]]),fill="#166550",width=p(1))
    for a,d,e,f in r["options"].get("avoid",[]):
        c.create_rectangle(*xy(a,d),*xy(a+e,d+f),fill="#ffe8cc",outline="#b15111",dash=(5,3),width=p(2),
                           tags=("reserve",))
    for feature in r["features"]:
        a,d,e,f=feature["bounds"]
        paint=c.create_oval if feature["kind"]=="boss" else c.create_rectangle
        paint(*xy(a,d),*xy(e,f),fill="#ffdea2",outline="#905d23",width=p(1))
    for a,d,diam in b.holes:
        cx,cy=xy(a,d)
        rad=max(2,k*diam/2)
        c.create_oval(cx-rad,cy-rad,cx+rad,cy+rad,fill=WHITE,outline=INK)
    examining=page.scenes and page.tabs.index("current")==0
    current=page.active_scene if stock or examining else None
    display_rows=current["rows"] if current else r["before"]["rows"]
    for i,row in enumerate(display_rows[1:],1):
        a,d,_,e,f,_=row["box"]
        color=RED if row["state"]!="clear" else "#26658d"
        c.create_rectangle(*xy(a,d),*xy(e,f),fill=color,outline=INK if i==index else color,
                           width=p(3 if i==index else 1),tags=(f"row{i}",))
        ref=row["ref"]
        if i!=index and _inside_label(c,p,ref,(e-a)*k,(f-d)*k):
            c.create_text(*xy((a+e)/2,(d+f)/2),text=ref,fill=WHITE,font=(FACE,9,"bold"),tags=(f"row{i}",))
    t=current["sink"] if current else r["sink"]
    if stock and stock.get("profile"):
        from .tolerance_report import section_data
        t=section_data(page.stock_report,stock)["sink"]
    if t.get("requested_mm") and t.get("box"):
        a,d,_,e,f,_=t["box"]
        c.create_rectangle(*xy(a,d),*xy(e,f),outline=GREEN if t["status"]=="fits" else RED,width=p(2),dash=(5,2))
        if r.get("thermal_section",{}).get("shell"):
            mid=r["thermal_section"]["x"]
            c.create_line(*xy(mid,ya),*xy(mid,yb),fill="#904e25",dash=(7,4),width=p(1))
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
        alt=display_rows[index] if current else r["after"]["rows"][index]
        selected_label(c,p,w,h,k,xb-xa,cx,cy,hit,alt,index)
    if stock:
        if "worst" in stock:
            from .tolerance_report import limiting_point
            ref,point,gap=limiting_point(stock)
        else:
            ref=(stock.get("closest") or {}).get("ref")
            hit=next((v for v in current["rows"] if v["ref"]==ref),{})
            point=hit.get("witness_mm") if hit.get("state") not in ("unknown","inside") else None
            gap=hit.get("margin_mm")
        hint="壳面点待核"
        if point:
            tint=RED if gap is None or gap<page.stock_report["required_mm"]-1e-7 else GREEN
            cx,cy=xy(*point[:2])
            radius=p(8)
            c.create_oval(cx-radius,cy-radius,cx+radius,cy+radius,outline=tint,
                          width=p(2),tags=("stock-witness",))
            c.create_line(cx-p(12),cy,cx+p(12),cy,fill=tint,width=p(2))
            c.create_line(cx,cy-p(12),cx,cy+p(12),fill=tint,width=p(2))
            hint=f'{ref} 壳面点  /  X {point[0]:.3f}　Y {point[1]:.3f} mm'
        fixed_label(c,p,p(10),p(8),anchor="nw",fill=INK,font=(FACE,9),
                    text=f'隔套 {stock["spacer_mm"]:g} mm　·　{hint}')
        fixed_label(c,p,w-p(10),h-p(8),anchor="se",fill=MUTED,font=(FACE,9),text="上 +Y    右 +X")
        return
    fixed_label(c,p,p(10),p(8),anchor="nw",fill=MUTED,font=(FACE,9),
                  text=(f'本档 {current["spacer_mm"]:g} mm' if current else "原壳俯视")+
                       f"   /   板框 {mm(u-x)} × {mm(v-y)} mm")
    fixed_label(c,p,w-p(10),h-p(8),anchor="se",fill=MUTED,font=(FACE,9),text="上 +Y    右 +X")


def section(page):
    from .cooling_section import project
    c,p=page.canvas,page.p
    c.delete("all")
    w,h=c.winfo_width(),c.winfo_height()
    if not page.result or h<p(74) or w<p(180):
        return
    from .ui_spacer import current_row
    stock=current_row(page)
    if stock and stock.get("profile"):
        from .tolerance_report import section_data
        r=section_data(page.stock_report,stock)
    elif stock:
        shape=page.active_scene
        if not shape["section"].get("shell") or not shape["sink"].get("box"):
            fixed_label(c,p,w/2,h/2,anchor="center",fill=MUTED,font=(FACE,10),
                        text=f'隔套 {stock["spacer_mm"]:g} mm · 此档无有效散热片截面，请切换到当前装配')
            return
        r={"thermal_section":shape["section"],"sink":shape["sink"]}
    else:
        r=page.result.report
    t=r["sink"]
    contact=r.get("contact")
    if contact:
        from .contact_report import plot
        rows,edges,shapes=plot(r,w,h,p(20),p(32))
        t=contact
    else:
        rows,edges,cap=project(r,w,h,p(20),p(32))
    # Move geometry only. Information at the edges stays readable.
    dx,dy=page.navigation.offset
    def xy(x,y):
        return w/2+dx+(x-w/2)*page.zoom,h/2+dy+(y-h/2)*page.zoom
    rows=[(name,color,*xy(x,y),*xy(u,v)) for name,color,x,y,u,v in rows]
    edges=[(*xy(x,y),*xy(u,v)) for x,y,u,v in edges]
    if contact:
        shapes=[(name,color,[xy(*pt) for pt in shape]) for name,color,shape in shapes]
    elif cap:
        cap=(*xy(*cap[:2]),*xy(*cap[2:]))
    for name,color,x,y,u,v in rows:
        is_sink=name=="散热片"
        c.create_rectangle(x,y,u,v,fill=color,outline=color,tags=("sink-box" if is_sink else "part",))
        if is_sink:
            for n in range(1,7):
                a=x+(u-x)*n/7
                c.create_line(a,y,a,y+(v-y)*.79,fill=WASH,width=1)
        if name==t["ref"] and _inside_label(c,p,name,u-x,v-y):
            c.create_text((x+u)/2,(y+v)/2,text=name,fill=WHITE,font=(FACE,9,"bold"))
    for line in paths(edges):
        c.create_line([n for point in line for n in point],fill=INK,width=max(1,p(2)),tags=("shell-cut",))
    if contact:
        for name,color,shape in shapes:
            c.create_polygon([n for pt in shape for n in pt],fill=color,outline=color,tags=("pad-face",))
        fixed_label(c,p,p(10),p(8),anchor="nw",fill=MUTED,font=(FACE,9),
                      text=f'贴壳剖面   /   X = {mm(r["thermal_section"]["x"])} mm')
        lo,hi=t["height_mm"]
        info=f'试装块 {lo:.2f}–{hi:.2f} mm' if t["status"]!="pad" else "仅用垫片"
        fixed_label(c,p,w-p(10),h-p(8),anchor="se",fill=INK,font=(FACE,9,"bold"),text=info)
        if h>p(170) and w>p(420):
            x0,y0=shapes[-1][-1][-1]
            other=x0<w*.5
            tx=p(13) if other else w-p(13)
            edge=tx+(p(91) if other else -p(91))
            ty=max(p(55),min(h-p(52),y0+p(22)))
            c.create_line(edge,ty,x0,y0,width=p(1),fill="#96520e")
            c.create_text(tx,ty,anchor="w" if other else "e",fill="#8f490c",font=(FACE,9,"bold"),
                          text=f'垫片 {t["pad"][0]:g} mm')
        return
    _,color,x,y,u,v=rows[-1]
    if cap:
        a,b,d,e=cap
        c.create_line(a-p(8),b,d+p(8),e,fill="#ce720c",width=p(3),dash=(6,2))
    side="w" if (x+u)/2<w/2 else "e"
    left=p(12) if side=="w" else w-p(12)
    label=f'{t["requested_mm"][2]:g} mm'
    tx=x if side=="w" else u
    if min(tx,w-tx)>p(112) and h>p(180):
        ty=max(p(52),min(h-p(55),y+(v-y)/2))
        c.create_text(left,ty-p(11),anchor=side,text="试装总高",fill=MUTED,font=(FACE,9))
        c.create_text(left,ty+p(8),anchor=side,text=label,fill=color,font=(FACE,11,"bold"))
        c.create_line(left+(p(76) if side=="w" else -p(76)),ty,tx,y+(v-y)/2,
                      fill=color,width=p(1))
    if stock:
        i=page.stock_table.selection()[0]
        sink=page.stock_table.set(i,"sink")
        bottom=page.stock_table.set(i,"bottom")
        angle=stock.get("sink_rotation")
        direction=f"　·　散热片 {angle}°" if angle is not None else ""
        fixed_label(c,p,p(10),p(8),anchor="nw",fill=INK,font=(FACE,9),
                    text=f'隔套 {stock["spacer_mm"]:g} mm　/　热源剖面{direction}')
        kind="计入偏差　散热片间隙" if "worst" in stock else "标称　可用高度"
        fixed_label(c,p,w-p(10),h-p(8),anchor="se",fill=RED if stock["blocked"] else GREEN,
                    font=(FACE,9,"bold"),text=f'{kind} {sink}　·　底隙 {bottom} mm')
        return
    fixed_label(c,p,p(10),p(8),anchor="nw",fill=MUTED,font=(FACE,9),
                  text=f'热源剖面   /   X = {mm(r["thermal_section"]["x"])} mm')
    if t.get("height_mm") is not None:
        fixed_label(c,p,w-p(10),h-p(8),anchor="se",fill=INK,font=(FACE,9,"bold"),
                      text=f'含预留上限 {t["height_mm"]:g} mm')
    if w>p(400):
        fixed_label(c,p,p(10),h-p(8),anchor="sw",text="上 +Z    右 +Y",font=(FACE,9),fill=MUTED)
