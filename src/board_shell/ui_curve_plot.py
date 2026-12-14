"""True mesh-plane segments for locating a result. No hole inference on this view."""
from .ui_theme import MUTED, INK, GREEN, AMBER, RED, FACE

PLANE={"XZ":(0,2,1),"YZ":(1,2,0),"XY":(0,1,2)}
PAINT={"hit":RED,"inside":RED,"touch":AMBER,"outside":AMBER,"tight":AMBER,"clear":GREEN,"unknown":AMBER}
PAPER="#f6f9fb"


def segments(triangles, axes, cut):
    u,v,k=axes
    for tri in triangles:
        if (tri[0][k]>cut)==(tri[1][k]>cut)==(tri[2][k]>cut):
            continue
        pair=[]
        a=tri[2]
        for b in tri:
            if (a[k]>cut)!=(b[k]>cut):
                t=(cut-a[k])/(b[k]-a[k])
                pair.extend((a[u]+t*(b[u]-a[u]),a[v]+t*(b[v]-a[v])))
            a=b
        if len(pair)==4:
            yield pair


def center(row):
    b=row["box"]
    return row["witness_mm"] or [(x+y)/2 for x,y in zip(b,b[3:])]


def caption_label(cv,x,y,text,color,anchor="nw"):
    font=(FACE,9,"bold") if anchor=="nw" else (FACE,9)
    item=cv.create_text(x,y,text=text,anchor=anchor,font=font,fill=color)
    left,top,right,bottom=cv.bbox(item)
    bg=cv.create_rectangle(left-3,top-2,right+3,bottom+2,fill=PAPER,outline="")
    cv.tag_lower(bg,item)


def paint(page):
    cv=page.canvas
    cv.delete("all")
    w,h=cv.winfo_width(),cv.winfo_height()
    if w<40 or h<40:
        return
    row=page.row
    pad=page.px
    for i in range(0,w,pad(32)):
        cv.create_line(i,0,i,h,fill="#e7eef3")
    for i in range(0,h,pad(32)):
        cv.create_line(0,i,w,i,fill="#e7eef3")
    if not row or not page.study:
        from .ui_curve_preview import visible,paint_section,paint_small
        if visible(page):
            paint_section(page,cv,page.plane,True)
            paint_small(page)
            return
        if page.study:
            label="当前筛选条件下没有待处理项。"
        elif page.index and page.index.units!=page.units.get():
            label="单位已改变，请重新分件。"
        elif page.preview and "error" in page.preview:
            label=page.preview["error"]
        elif page.index:
            label="请在左侧选择要复核的分件。" if page.picker.current()<0 else "正在准备中心剖面…"
        else:
            label="请打开 STL 模型。"
        cv.create_text(w/2,h/2,text=label,font=(FACE,11,"bold"),fill=MUTED,width=w-pad(40))
        return
    u,v,k=axes=PLANE[page.plane]
    q=center(row)
    doc=page.study.report
    bounds=doc["bounds_mm"]
    lo,hi=bounds["min"],bounds["max"]
    cx,cy=(lo[u]+hi[u])/2,(lo[v]+hi[v])/2
    s=page.magnification*min(max(w-pad(85),20)/(hi[u]-lo[u]),max(h-pad(76),20)/(hi[v]-lo[v]))
    if page.magnification>1.0001:
        cx,cy=q[u],q[v]

    def point(x,y):
        return w/2+(x-cx)*s,h/2+(cy-y)*s

    token=page.plane,q[k]
    if page.seg_id!=token:
        page.seg_id=token
        page.section=list(segments(page.study.mesh["triangles_mm"],axes,q[k]))
    gap=doc["required_mm"]
    for target in doc["rows"]:
        if target is row or target["board"] and target["board"]!=(row["board"] or "A"):
            continue
        b=target["box"]
        if b[k]<=q[k]<=b[k+3]:
            cv.create_rectangle(*point(b[u],b[v]),*point(b[u+3],b[v+3]),
                                fill="#d5e2ee",outline="#8099ad",width=1)
    color=PAINT[row["state"]]
    b=row["box"]
    fill=""
    if b[k]-1e-5<=q[k]<=b[k+3]+1e-5:
        fill={"clear":"#c5ece4","hit":"#ffd6d6","inside":"#ffd6d6"}.get(row["state"],"#ffe6b2")
    cv.create_rectangle(*point(b[u],b[v]),*point(b[u+3],b[v+3]),fill=fill,outline=color,width=pad(2))
    if gap:
        cv.create_rectangle(*point(b[u]-gap,b[v]-gap),*point(b[u+3]+gap,b[v+3]+gap),
                            dash=(pad(5),pad(3)),outline=color,width=pad(1))
    for a,b1,c,d in page.section:
        cv.create_line(*point(a,b1),*point(c,d),fill="#194963",width=max(2,pad(2)),capstyle="round")
    x,y=point(q[u],q[v])
    if row["witness_mm"]:
        r=pad(7)
        cv.create_oval(x-r,y-r,x+r,y+r,fill=color,outline="white",width=pad(2))
        cv.create_oval(x-pad(2),y-pad(2),x+pad(2),y+pad(2),fill="white",outline="")
    note=f"{page.plane}   /   {'XYZ'[k]} = {q[k]:.3f} mm   /   {page.magnification:.1f}×"
    caption_label(cv,pad(12),pad(8),note,INK)
    caption_label(cv,w-pad(12),pad(8),"虚线为预留   ·   滚轮缩放",MUTED,"ne")
