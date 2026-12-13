"""Secondary views use already-transformed source coordinates. Never fit a pose."""
from __future__ import annotations

import math
from .ui_theme import BLUE, RED, AMBER, MUTED, INK, WHITE, BORDER, FACE


def draw_magnifier(app, canvas, w, h, available_x, available_end):
    """Inset with a single true XY scale, placed only in spare horizontal space."""
    px=app._px
    if (not app.viewport.auto_fit or app.dirty or not app.result or
            h<px(198) or app.selected_hole is None):
        return
    row=app.result["rows"][app.selected_hole]
    right=w-available_end-px(48)
    left=available_x-px(62)
    space=max(right,left)
    if space<px(155):
        return
    width=min(space, px(205))
    x1=w-px(20) if right>=left else available_x-px(20)
    x0=x1-width
    y0,y1=px(23),h-px(38)
    cx, cy=(x0+x1)/2,(y0+y1-px(19))/2
    a,b=row.get("pcb_diameter"),row.get("panel_diameter")
    if not a or not b:
        return
    status=row.get("status","pass" if row.get("passed") else "fail")
    color={"fail":RED,"pass":BLUE}.get(status,AMBER)
    canvas.create_rectangle(x0,y0,x1,y1,fill=WHITE,outline=BORDER,tags="magnifier")
    def txt(x,y,text,ink=INK,anchor="center",font=(FACE,9)):
        canvas.create_text(x,y,text=text,fill=ink,anchor=anchor,font=font,tags="magnifier-text")
    name=row["name"]
    if len(name)>11:
        name=name[:8]+"…"
    txt(x0+px(11),y0+px(14),name+"   孔位放大",INK,"w",(FACE,10,"bold"))
    dx,dy=row["dx"],row["dy"]
    rx,ry=max(a,b)+abs(dx),max(a,b)+abs(dy)
    scale=min((width-px(32))/rx,(y1-y0-px(80))/ry)
    pc=(cx+dx*scale/2, cy-dy*scale/2)
    mc=(cx-dx*scale/2, cy+dy*scale/2)
    for (x,y),r,tone,tag in ((mc,b*scale/2,"#61788f","magnifier-panel"),(pc,a*scale/2,color,"magnifier-pcb")):
        dashed=(px(4),px(3)) if tag=="magnifier-panel" else ()
        canvas.create_oval(x-r,y-r,x+r,y+r,outline=tone,width=px(2),dash=dashed,tags=tag)
        line=px(5)
        canvas.create_line(x-line,y,x+line,y,fill=tone,width=px(2),tags=tag)
        canvas.create_line(x,y-line,x,y+line,fill=tone,width=px(2),tags=tag)
    if math.dist(pc,mc)>px(12):
        canvas.create_line(*mc,*pc,fill=color,width=px(1),dash=(px(2),px(2)))
    k="UV" if app.panel_source_mode=="stl" else "XY"
    txt(cx,y1-px(31),f"Δ{k[0]}  {dx:+.4f} mm",color,font=(FACE,9,"bold"))
    txt(cx,y1-px(13),f"Δ{k[1]}  {dy:+.4f} mm",INK)


def draw_section(app,c,w,h):
    """Orthographic view of the actual sliced curves and fitted hole circles."""
    px=app._px
    panel=app.panel or {}
    outlines=[a for a in panel.get("areas",[]) if a.get("points")]
    issues=[a for a in panel.get("unsupported_features",[]) if a.get("points")]
    points=[p for a in outlines+issues for p in a["points"]]
    holes=panel.get("holes",[])
    for hole in holes:
        r=hole["diameter"]/2
        for sign in (-1,1):
            points.append((hole["x"]+r*sign,hole["y"]+r*sign))
    if not points:
        c.create_text(w/2,h/2,text="本截面没有可显示轮廓，请检查轴向与位置。",fill=MUTED)
        return
    lo=[min(p[i] for p in points) for i in (0,1)]
    hi=[max(p[i] for p in points) for i in (0,1)]
    scale=max(1e-8,min((w-px(112))/max(hi[0]-lo[0],1e-6),(h-px(110))/max(hi[1]-lo[1],1e-6)))
    def project(p):
        return w/2+(p[0]-(lo[0]+hi[0])/2)*scale,h/2-(p[1]-(lo[1]+hi[1])/2)*scale
    def flat(item):
        return [v for p in item["points"] for v in project(p)]
    active=app.area_options.get(app.area_var.get())
    for area in sorted(outlines,key=lambda a:a["id"]!=active):
        selected=area["id"]==active
        c.create_polygon(flat(area),outline=BLUE if selected else MUTED,fill="#e6f1fd" if selected else "",
                         width=px(2),tags="section-area")
    for feature in issues:
        coords=flat(feature)
        if len(coords)>=4:
            c.create_line(*coords,*coords[:2],width=px(2),fill=AMBER,dash=(px(5),px(2)),tags="section-unsupported")
    selected=None
    if app.result and not app.dirty and app.selected_hole is not None:
        selected=app.result["rows"][app.selected_hole]["panel_id"]
    for i,hole in enumerate(holes):
        x,y=project((hole["x"],hole["y"]))
        r=max(1,hole["diameter"]*scale/2)
        tone=AMBER if hole.get("quality")=="coarse" else BLUE
        tag=f"section-source-{i}"
        c.create_oval(x-r,y-r,x+r,y+r,fill=WHITE,outline=tone,width=px(2),tags=("section-hole",tag))
        if hole["id"]==selected:
            radius=r+px(5)
            c.create_oval(x-radius,y-radius,x+radius,y+radius,outline=INK,dash=(3,2),tags=("section-focus",tag))
        if len(holes)<=24:
            a,b=(1 if x<w/2 else -1),(1 if y<h/2 else -1)
            c.create_text(x+a*(r+px(6)),y+b*(r+px(6)),text=hole["layer"],fill=tone,
                          anchor=("n" if b>0 else "s")+("w" if a>0 else "e"),font=(FACE,10,"bold"),tags=tag)
        c.tag_bind(tag,"<Button-1>",lambda _,key=hole["id"]:app._section_picked(key))
        c.tag_bind(tag,"<Enter>",lambda _:c.configure(cursor="hand2"))
        c.tag_bind(tag,"<Leave>",lambda _:c.configure(cursor=""))
    opt=app.stl_options
    u,v={"x":"YZ","y":"ZX","z":"XY"}[opt["axis"]]
    c.create_text(px(16),px(14),text=f'{opt["axis"].upper()} = {opt["level_mm"]:g} mm     /     U = {u}    V = {v}',
                  anchor="nw",fill=INK,font=(FACE,10,"bold"))
    c.create_text(w-px(16),px(14),text=f'轮廓 {len(outlines)}    圆孔 {len(holes)}    未支持 {len(issues)}',
                  anchor="ne",fill=AMBER if issues else MUTED,font=(FACE,9))
    c.create_text(w/2,h-px(20),text="点选圆孔可定位已有配对。橙色为粗网格孔或未支持特征，孔号仅在本截面有效。",
                  fill=MUTED,font=(FACE,9),width=w-px(32),justify="center")


def segment_part(item):
    """Interpolate the actual outside portion of a measured edge, if present."""
    line=item.get("segment")
    bounds=item.get("outside_t")
    if line and bounds:
        a,b=line
        return [[u+(v-u)*t for u,v in zip(a,b)] for t in bounds]
    return line
