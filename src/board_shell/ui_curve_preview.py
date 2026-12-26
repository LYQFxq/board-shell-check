"""Orthogonal mid-sections for a selected shell before there are any fit results."""
from itertools import islice
import tkinter as tk
from tkinter import ttk

from .core import ValidationError
from .ui_curve_plot import segments, PLANE, PAPER, caption_label, section_paths, draw_paths
from .ui_theme import FACE, INK, MUTED, BLUE


def prepare(index,part):
    # Topology, then three exact plane cuts on the worker. Never import demo boxes.
    try:
        mesh=index.choose(part)
    except ValidationError as e:
        return {"error":str(e)}
    b=mesh["bounds_mm"]
    center=[(x+y)/2 for x,y in zip(b["min"],b["max"])]
    result=dict(center=center,bounds=b,id=part,paths={})
    for name,axes in PLANE.items():
        lines=segments(mesh["triangles_mm"],axes,center[axes[2]])
        lines=list(islice(lines,10001))
        result[name]=lines if len(lines)<=10000 else None
        if result[name]:
            result["paths"][name] = section_paths(lines)
    return result


def build_previews(page,parent):
    page.preview_panel=ttk.Frame(parent)
    page.preview_canvases=[]
    for i in range(2):
        cv=tk.Canvas(page.preview_panel,width=1,height=1,highlightthickness=0,
                     bg=PAPER,cursor="hand2")
        cv.pack(side="left",fill="both",expand=True,padx=(0 if i==0 else page.px(6),0))
        cv.bind("<Configure>",lambda e:paint_small(page))
        cv.bind("<Button-1>",lambda e:page.set_plane(e.widget.plane) if hasattr(e.widget,"plane") else None)
        page.preview_canvases.append(cv)


def visible(page):
    data=page.preview
    return (data and "error" not in data and not page.study and page.index and
            page.index.units==page.units.get() and data["id"]==page.picker.current()+1)


def sync_preview(page):
    if visible(page):
        if page.preview_panel.winfo_manager():
            return
        page.preview_panel.place(x=0,y=0,relwidth=1,relheight=1)
        page.preview_panel.lift()
        page.focus_label.configure(foreground=INK)
        page.focus_title.set("外形预览    /    装配未校核")
        b=page.preview["bounds"]
        page.details.set("范围 mm    "+"     ".join(
            f"{k}  {lo:.2f} ～ {hi:.2f}" for k,lo,hi in zip("XYZ",b["min"],b["max"])))
        page.summary.set("其他中心剖面    ·    点击切换主视图")
        page.paint()
    elif page.preview_panel.winfo_manager():
        page.preview_panel.place_forget()
        if not page.study:
            page.focus_title.set("等待检查")
            page.details.set("")
            page.summary.set("")
        page.paint()


def paint_section(page,cv,name,main=False):
    if not visible(page):
        return
    cv.plane=name
    w,h=cv.winfo_width(),cv.winfo_height()
    p=page.px
    if w<p(60) or h<p(48):
        return
    data=page.preview
    u,v,k=PLANE[name]
    b=data["bounds"]
    a,c=(b["max"][j]-b["min"][j] for j in (u,v))
    x,y=data["center"][u],data["center"][v]
    zoom=page.magnification if main else 1.
    scale=zoom*min((w-p(36))/max(a,1e-7),(h-p(44))/max(c,1e-7))
    from .view_controls import offset
    dx,dy=offset(cv) if main else (0.,0.)
    def pt(s,t):
        return w/2+dx+(s-x)*scale,h/2+p(5)+dy+(y-t)*scale
    cv.create_line(p(10),pt(x,y)[1],w-p(10),pt(x,y)[1],dash=(5,4),fill="#ccdbe6",tags=("view-guide",))
    cv.create_line(w/2+dx,p(20),w/2+dx,h-p(5),dash=(5,4),fill="#ccdbe6",tags=("view-guide",))
    if data[name]:
        draw_paths(cv, data["paths"][name], pt, "#124b68", max(1,p(2 if main else 1.4)))
    else:
        cv.create_text(w/2,h/2,text="此中心截面过密或无交线，请换轴查看。",fill=MUTED,
                       font=(FACE,9),width=w-p(18))
    if main and data[name]:
        from .view_controls import fit_hint
        fit_hint(cv,p)
    caption=f"{name}   /   {'XYZ'[k]} = {data['center'][k]:.3f} mm"
    caption_label(cv,p(10),p(7),caption,INK if main else BLUE)
    if main:
        caption_label(cv,w-p(10),p(7),f"中心剖面   ·   {zoom:.1f}×",MUTED,"ne")


def paint_small(page):
    if not visible(page):
        return
    for name,cv in zip((x for x in PLANE if x!=page.plane),page.preview_canvases):
        key = name, cv.winfo_width(), cv.winfo_height()
        if getattr(cv, "_preview_data", None) is page.preview and cv._preview_key == key:
            continue
        cv.delete("all")
        paint_section(page,cv,name)
        cv._preview_data, cv._preview_key = page.preview, key
