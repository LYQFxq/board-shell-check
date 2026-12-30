"""Synchronized assembly views in real XYZ. Wire cuts use the tested STL."""
from __future__ import annotations

from math import cos, sin, radians, hypot, tau
from .ui_theme import BLUE, GREEN, RED, INK, AMBER, MUTED, FACE, WASH, WHITE
from .view_controls import fixed_label

VIEWS = {"assembly":"3D · 当前装配", "before":"3D · 改前原壳", "cutaway":"3D · 纵向剖开"}


def _clip(line, y):
    """Clip a polyline to the back half-space, preserving separate spans."""
    if y is None:
        yield line
        return
    span=[]
    for a,b in zip(line,line[1:]):
        if a[1]>=y:
            if not span:
                span.append(a)
        if (a[1]>=y)!=(b[1]>=y):
            t=(y-a[1])/(b[1]-a[1])
            span.append(tuple(u+t*(v-u) for u,v in zip(a,b)))
        if b[1]>=y:
            span.append(b)
        elif span:
            if len(span)>1:
                yield span
            span=[]
    if len(span)>1:
        yield span


def _rectangle(box):
    x,y,_,u,v,_=box
    return ((x,y),(u,y),(u,v),(x,v))


def _ring(x,y,r,n=16):
    return [(x+r*cos(tau*i/n),y+r*sin(tau*i/n)) for i in range(n)]


def _prism(rim, z0, z1, y):
    """Cut a 2D profile before extrusion. Used only for the display."""
    if y is not None:
        if all(b<y for a,b in rim):
            return
        if any(b<y for a,b in rim):
            rim=[p[:2] for span in _clip([*( (*p,0) for p in rim), (*rim[0],0)], y) for p in span]
    if len(rim)<3:
        return
    top=[(a,b,z1) for a,b in rim]
    bottom=[(a,b,z0) for a,b in rim]
    for i in range(len(rim)):
        yield [bottom[i-1],bottom[i],top[i],top[i-1]],(1 if abs(top[i][0]-top[i-1][0])>.01 else 2)
    yield bottom,2
    yield top,0


def camera_box(models):
    """All stocks and both shell states share a fixed target and unit scale."""
    limits=[]
    for m in models:
        cover=m["cover"]["bounds"]
        limits.append([*cover["min"],*cover["max"]])
        limits.extend(x["box"] for x in m["items"])
        if m["sink"].get("box"):
            limits.append(m["sink"]["box"])
    box=[f(b[j] for b in limits) for j,f in enumerate((min,)*3+(max,)*3)]
    if models[0]["floor_z"] is not None:
        box[2]=min(box[2],models[0]["floor_z"])
    return box


def projection(page, w, h):
    a,e=radians(page.yaw),radians(page.pitch)
    ca,sa,ce,se=cos(a),sin(a),cos(e),sin(e)
    box=page.fit_bounds
    x,y,z=((lo+hi)/2 for lo,hi in zip(box,box[3:]))
    dx,dy,dz=(hi-lo for lo,hi in zip(box,box[3:]))
    diameter=max(1.,hypot(dx,dy,dz))
    k=max(.01,min((w-page.p(48))/diameter,(h-page.p(55))/max(1.,.53*diameter,dz)))*page.zoom
    ox,oy=page.navigation.offset
    ox+=w/2
    oy+=h/2
    def project(q):
        i,j,l=q[0]-x,q[1]-y,q[2]-z
        d=i*sa-j*ca
        return ox+k*(i*ca+j*sa),oy+k*(d*se-l*ce),d*ce+l*se
    return project


def selected(page):
    if page.view=="before":
        return page.original_scene
    return page.active_scene


def draw(page):
    m=selected(page)
    c,p=page.canvas,page.p
    c.delete("all")
    w,h=c.winfo_width(),c.winfo_height()
    if not m or w<95 or h<75:
        return
    project=projection(page,w,h)
    def points(seq):
        return [v for q in seq for v in project(q)[:2]]
    shell=m["cover"]
    cut=shell["cut_y"] if page.view=="cutaway" else None
    board=m["items"][0]
    pcb=board["box"]
    rim=board.get("outline_mm") or _rectangle(pcb)
    z=m["floor_z"]
    if z is not None:
        # The measured datum is a plane, not a reconstructed bottom cover.
        datum=[(*q,z) for q in (*_rectangle(pcb),_rectangle(pcb)[0])]
        for span in _clip(datum,cut):
            c.create_line(points(span),fill="#869bad",dash=(5,4),tags="datum")
    for line in shell["lines"]:
        for span in _clip(line, cut):
            c.create_line(points(span),fill="#9aafc0",tags="cover-contour")
    if cut is None:
        for line in shell["cut"]:
            c.create_line(points(line),fill="#7e98ac",tags="cover-contour")

    faces=[]
    def prism(shape,z0,z1,colors,tag,outline):
        for face,tone in _prism(shape,z0,z1,cut):
            positions=[project(u) for u in face]
            coords=[v for coord in positions for v in coord[:2]]
            depth=sum(row[2] for row in positions)/len(positions)
            faces.append((depth,coords,colors[tone],outline,tag))
    def block(box,*args):
        prism(_rectangle(box),box[2],box[5],*args)

    # The PCB is drawn separately, with mounting holes on its exposed face.
    def paint():
        for _,coords,fill,edge,tag in sorted(faces,key=lambda x:x[0]):
            c.create_polygon(coords,fill=fill,outline=edge,width=1,tags=tag)
        faces.clear()
    pcb_colors=("#7ebfb4","#2c817d","#246267")
    bad=("#e88177","#b64147","#992934")
    clear=("#68b99a","#268566","#12644f")
    blue=("#86add4","#457aaa","#365e86")
    metal=("#b7cadd","#8aa3b8","#657f9c")
    focus=page.fit_focus
    hot=m["sink"].get("ref")
    def devices(upper):
        items=m["items"][1:]
        if len(items)>250:
            # Prioritize flagged references and taller devices in dense layouts.
            items=sorted(items,key=lambda x:(x["ref"] not in needed, -abs(x["box"][5]-x["box"][2])))[:250]
        for item in items:
            ref,box=item["ref"],item["box"]
            if (box[5]>pcb[5]+1e-6)!=upper:
                continue
            palette=bad if ref in issues else clear if ref in changed else blue if ref in (focus,hot) else metal
            edge=RED if ref in issues else INK if ref==focus else palette[2]
            block(box,palette,("device","fit-ref-"+str(order[ref])),edge)
    issues=set(m["issues"])
    changed={x for change in m["changes"] for x in change["refs"]}
    needed=issues|changed|{hot,focus}
    order={item["ref"]:i for i,item in enumerate(m["items"])}
    devices(page.pitch<0)
    paint()
    prism(rim,pcb[2],pcb[5],pcb_colors,"board-body",RED if "PCB" in issues else "#185954")
    paint()
    for a,b,dia in m["holes"]:
        if cut is None or b>=cut:
            level=pcb[2] if page.pitch<0 else pcb[5]
            c.create_polygon(points([(*v,level) for v in _ring(a,b,dia/2)]),fill=WASH,outline=INK,tags="mount-hole")
    devices(page.pitch>=0)
    seats=m["seats"]
    if seats.get("outer_mm"):
        for seat in seats["locations"]:
            a,b=seat["center_mm"]
            top=pcb[5]+seat["gap_mm"]
            prism(_ring(a,b,seats["outer_mm"]*.5,10),pcb[5],top,clear,"stock-spacer","#24725d")
    sink=m["sink"]
    if sink.get("box") and sink.get("requested_mm"):
        box=sink["box"]
        colors=bad if sink.get("status")=="short" else clear if sink.get("status")=="fits" else metal
        block(box,colors,"sink-body",colors[2])
    paint()
    if sink.get("box") and not sink.get("requested_mm"):
        # Calculated free envelope, not a physical heatsink.
        box=sink["box"]
        for face,_ in _prism(_rectangle(box),box[2],box[5],cut):
            c.create_line(points([*face,face[0]]),dash=(4,3),fill=BLUE,tags="free-volume")
    if cut is not None:
        for line in shell["cut"]:
            c.create_line(points(line),fill="#294f73",width=p(2),tags="cut-plane")
    # Witnesses are anchored in world coordinates at every rotation and zoom.
    marks=[]
    for change in m["changes"]:
        x,y=change["center_mm"]
        if cut is not None and y<cut:
            continue
        ref=next((r for r in change["refs"] if r!="PCB"),change["refs"][0])
        marks.append((ref,(x,y,change["new_z_mm"]),GREEN,"changed-zone"))
    for row in m["rows"]:
        ref=row["ref"]
        if ref in issues or (ref==focus and ref not in changed):
            box=row["box"]
            pt=row.get("witness_mm") or ((box[0]+box[3])/2,(box[1]+box[4])/2,box[5])
            if cut is None or pt[1]>=cut:
                marks.append((ref,pt,RED if ref in issues else BLUE,
                              "issue-marker" if ref in issues else "current-marker"))
    if sink.get("status")=="short" and sink.get("witness_mm"):
        marks.append((hot,sink["witness_mm"],RED,"issue-marker"))
    occupied=[]
    for ref,pt,color,tag in sorted(marks,key=lambda x:x[0]!=focus)[:40]:
        x,y,_=project(pt)
        if not (0<x<w and 0<y<h):
            continue
        r=p(8)
        tags=(tag,"fit-ref-"+str(order.get(ref,0)))
        c.create_oval(x-r,y-r,x+r,y+r,outline=WHITE,width=p(4),tags=tags)
        c.create_oval(x-r,y-r,x+r,y+r,outline=color,width=p(2),tags=tags)
        if len(occupied)>=4 or any(abs(x-u)<p(76) and abs(y-v)<p(42) for u,v in occupied):
            continue
        ahead=x<w-p(98)
        x2=x+(p(22) if ahead else -p(22))
        y2=max(p(40),min(y-p(24),h-p(36)))
        c.create_line(x,y-r,x2,y2,fill=color,width=p(1),tags=tags)
        text=ref if len(ref)<11 else ref[:9]+"…"
        fixed_label(c,p,x2,y2,anchor="w" if ahead else "e",text=text,fill=color,font=(FACE,9,"bold"))
        occupied.append((x,y))
    caption="改前原壳" if m["original"] else (
        "当前板位" if m["spacer_mm"] is None else f'隔套 {m["spacer_mm"]:g} mm')
    if cut is not None:
        caption+=f"　·　剖开至 Y = {cut:.2f} mm"
    elif m["original"]:
        caption+=f'　·　板顶 Z = {pcb[5]:.3f} mm'
    else:
        caption+=f'　·　板顶 Z = {pcb[5]:.3f} mm　·　改动 {len(m["changes"])} 处'
    if m["original"]:
        if issues:
            names=list(dict.fromkeys(m["issues"]))
            if focus in names:
                names.remove(focus)
                names.insert(0,focus)
            shown=names[0] if len(names[0])<=10 else names[0][:9]+"…"
            used=1
            for name in names[1:3]:
                if len(shown)+len(name)>14:
                    break
                shown+="、"+name
                used+=1
            count=f" 等 {len(issues)} 项" if len(issues)>used else ""
            caption+=f"　·　受阻  {shown}{count}"
        else:
            caption+="　·　未见干涉"
    else:
        caption+="　·　受阻" if m["blocked"] else "　·　待试装"
    color=RED if m["blocked"] or issues else INK
    fixed_label(c,p,p(10),p(8),anchor="nw",text=caption,fill=color,font=(FACE,9,"bold"))
    legend="上盖截线  /  器件包络"
    if shell["simplified"] or len(m["items"])>251:
        legend="简化显示  /  详见检查表"
    if sink.get("box") and not sink.get("requested_mm"):
        legend+="  /  蓝虚线为散热空间"
    elif sink.get("requested_mm"):
        legend+="  /  散热片占位"
    if w>=p(500):
        fixed_label(c,p,w-p(10),h-p(8),anchor="se",text=legend,fill=MUTED,font=(FACE,9))
