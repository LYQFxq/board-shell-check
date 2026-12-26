"""True mesh-plane segments for locating a result. No hole inference on this view."""
from collections import defaultdict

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


def section_paths(lines):
    """Batch only edges that share an exact endpoint. Keep every original edge."""
    links = defaultdict(list)
    for i, (x, y, u, v) in enumerate(lines):
        links[x, y].append((i, (u, v)))
        links[u, v].append((i, (x, y)))
    used = bytearray(len(lines))
    # Walk open ends first. Closed contours start at an arbitrary vertex.
    paths = []
    for start in sorted(links, key=lambda pt: len(links[pt]) != 1):
        while links[start]:
            path = [start]
            while links[path[-1]] and len(path) < 257:
                i, point = links[path[-1]].pop()
                if not used[i]:
                    used[i] = 1
                    path.append(point)
            if len(path) > 1:
                paths.append(path)
    return paths


def draw_paths(canvas, paths, project, color, width):
    for path in paths:
        coords = [value for point in path for value in project(*point)]
        canvas.create_line(*coords, fill=color, width=width, capstyle="round", joinstyle="round")


def sections(rim,k,level):
    """All closed material intervals of a vertical section, including flat edges."""
    from .footprint import cells, edges
    spans=[]
    for cell in cells(rim):
        hits=[]
        for a,b in edges(cell):
            if a[k]==level:
                hits.append(a[1-k])
            if min(a[k],b[k]) < level < max(a[k],b[k]):
                hits.append(a[1-k]+(level-a[k])*(b[1-k]-a[1-k])/(b[k]-a[k]))
        if hits:
            spans.append((min(hits),max(hits)))
    result=[]
    for x,X in sorted(spans):
        if result and result[-1][1]>=x-1e-8:
            result[-1]=(result[-1][0],max(result[-1][1],X))
        else:
            result.append((x,X))
    return result


def local_overlap(section,row):
    """A local chord through the marked XY slice, never a minimum repair vector."""
    rim=row.get("outline_mm")
    q=row.get("witness_mm")
    if not rim or not q or row["state"]!="hit" or not section:
        return None
    candidates=[]
    for axis in (0,1):
        k=1-axis
        # A surface witness often lies on a silhouette. Probe both sides
        # inside the material and omit chords with unpaired crossings.
        for offset in (-.0001,.0001):
            level=q[k]+offset
            hits=[]
            for edge in section:
                if (edge[k]>level)!=(edge[k+2]>level):
                    ratio=(level-edge[k])/(edge[k+2]-edge[k])
                    hits.append(edge[axis]+ratio*(edge[axis+2]-edge[axis]))
            if len(hits)%2:
                continue
            hits.sort()
            for a,b in zip(hits[::2],hits[1::2]):
                if not a-.0002<=q[axis]<=b+.0002:
                    continue
                for lo,hi in sections(rim,k,level):
                    left,right=max(a,lo),min(b,hi)
                    if left-.0002<=q[axis]<=right+.0002 and right-left>=.001:
                        candidates.append((axis,level,left,right))
    return min(candidates,key=lambda c:c[3]-c[2],default=None)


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
        cv.create_line(i,0,i,h,fill="#e7eef3",tags=("view-guide",))
    for i in range(0,h,pad(32)):
        cv.create_line(0,i,w,i,fill="#e7eef3",tags=("view-guide",))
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
    from .view_controls import offset
    dx,dy=offset(cv)
    if getattr(page,"focus_row",False):
        cx,cy=q[u],q[v]

    def point(x,y):
        return w/2+dx+(x-cx)*s,h/2+dy+(cy-y)*s

    token=page.plane,q[k]
    if page.seg_id!=token:
        page.seg_id=token
        page.section=list(segments(page.study.mesh["triangles_mm"],axes,q[k]))
        page.section_paths = section_paths(page.section)
    gap=doc["required_mm"]

    def material(item,tint,border,weight):
        b=item["box"]
        rim=item.get("outline_mm")
        style=dict(fill=tint,outline=border,width=weight)
        if not rim:
            cv.create_rectangle(*point(b[u],b[v]),*point(b[u+3],b[v+3]),**style)
        elif k==2:
            cv.create_polygon(*[v for p in rim for v in point(*p)],**style)
        else:
            for x,X in sections(rim,k,q[k]):
                cv.create_rectangle(*point(x,b[2]),*point(X,b[5]),**style)

    for target in doc["rows"]:
        if target is row or target["board"] and target["board"]!=(row["board"] or "A"):
            continue
        b=target["box"]
        if b[k]<=q[k]<=b[k+3]:
            material(target,"#d5e2ee","#8099ad",1)
    color=PAINT[row["state"]]
    b=row["box"]
    fill=""
    if b[k]-1e-5<=q[k]<=b[k+3]+1e-5:
        fill={"clear":"#c5ece4","hit":"#ffd6d6","inside":"#ffd6d6"}.get(row["state"],"#ffe6b2")
    material(row,fill,color,pad(2))
    if gap and not row.get("outline_mm"):
        cv.create_rectangle(*point(b[u]-gap,b[v]-gap),*point(b[u+3]+gap,b[v+3]+gap),
                            dash=(pad(5),pad(3)),outline=color,width=pad(1))
    draw_paths(cv, page.section_paths, point, "#194963", max(2,pad(2)))
    x,y=point(q[u],q[v])
    if row["witness_mm"]:
        r=pad(7)
        cv.create_oval(x-r,y-r,x+r,y+r,fill=color,outline="white",width=pad(2))
        cv.create_oval(x-pad(2),y-pad(2),x+pad(2),y+pad(2),fill="white",outline="")
    from .view_controls import fit_hint
    fit_hint(cv,pad)
    note=f"{page.plane}   /   {'XYZ'[k]} = {q[k]:.3f} mm   /   {page.magnification:.1f}×"
    caption_label(cv,pad(12),pad(8),note,INK)
    hint="真实板框" if row.get("outline_mm") else "虚线为预留"
    caption_label(cv,w-pad(12),pad(8),hint+"   ·   滚轮缩放",MUTED,"ne")
    if k==2 and (span:=local_overlap(page.section,row)):
        axis,level,low,high=span
        def endpoint(value):
            return point(level,value) if axis else point(value,level)
        if (high-low)*s>=pad(16):
            for pos in (low,high):
                xx,yy=endpoint(pos)
                dx,dy=(pad(13),0) if axis else (0,pad(13))
                cv.create_line(xx-dx,yy-dy,xx+dx,yy+dy,fill=RED,width=pad(2))
        chord=f"局部 {'XY'[axis]} 向重叠 ≈ {high-low:.3f} mm    /    {low:.3f} 至 {high:.3f}"
        caption_label(cv,pad(12),h-pad(12),chord,RED,"sw")
