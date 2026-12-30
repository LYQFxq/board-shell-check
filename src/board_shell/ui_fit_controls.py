"""Choice controls and one selected scene shared by all stock views."""
from __future__ import annotations

from tkinter import ttk
from .spacer_report import LOCKED_REASONS
from .ui_fit_view import camera_box, VIEWS
from .ui_theme import AMBER, GREEN, RED, MUTED


def _select(page, idx):
    token=str(idx)
    if page.stock_table.selection()!=(token,):
        page.stock_table.selection_set(token)
    page.stock_table.focus(token)
    page.stock_table.see(token)


def _caption(page, row):
    issues="、".join(LOCKED_REASONS[code] for code in row["blocked"])
    film=row["spacer_mm"]
    same=[p for p in page.plans if p["spacer_mm"]==film]
    if issues:
        return f"{film:g} mm 受阻　·　{issues}", RED
    if same:
        return " / ".join(p["title"] for p in same)+"　·　"+same[0]["reason"]+"　·　"+same[0]["cost"], GREEN
    return f"可试 {film:g} mm　·　底隙 {row['bottom_mm']:.3f} mm　·　改动 {row['edits']} 处", MUTED


def select_plan(page, plan):
    if page.busy or page.stock_panel is None:
        return
    h=plan["spacer_mm"]
    if h is None:
        page.notice(plan["title"]+"。"+plan["reason"]+"。当前装配选择保持不变。", AMBER)
        return
    rows=page.stock_report["rows"]
    i=next(i for i,r in enumerate(rows) if r["spacer_mm"]==h)
    page.tabs.select(page.stock_panel)
    _select(page,i)
    follow(page)
    if page.view not in ("assembly","cutaway"):
        page.show_view("assembly")
    page.notice(plan["title"]+"。"+plan["reason"]+"，"+plan["cost"]+"。仅作试装，待实测。",GREEN)


def sync_margins(page, scene):
    """Only refresh the possibly large reference table when it is visible."""
    if getattr(page,"table_scene",None) is scene:
        return
    from .retro_report import state
    report=page.result.report
    rows=scene["rows"] if scene else report["after"]["rows"]
    title=f'本档 {scene["spacer_mm"]:g} mm' if scene else "方案 mm"
    page.table.heading("new",text=title)
    for i,row in enumerate(rows):
        page.table.set(str(i),"new",state(row))
        page.table.item(str(i),tags=("bad",) if row["state"]!="clear" else ())
    page.table_scene=scene


def actions(page, tab, linked, *, automatic):
    p=page.p
    page.scenes=linked["scenes"]
    page.original_scene=linked["original"]
    page.fit_bounds=camera_box([page.original_scene,*page.scenes])
    page.plans=linked["plans"]
    page.auto_stock=automatic
    page.table_scene=None
    page.tabs.tab(1,text="原方案改动")
    page.tabs.tab(2,text="原方案散热")
    page.stock_file=None if automatic else page.last
    page.base_views=list(page.views)
    page.base_names=list(page.view_box.cget("values"))
    page.views=[v for v in page.views if v not in VIEWS]+list(VIEWS)
    names=[("原方案 · "+name[5:]) if name.startswith("3D · ") else name
           for name,key in zip(page.base_names,page.base_views) if key not in VIEWS]
    page.view_box.configure(values=[*names,*VIEWS.values()])
    box=ttk.Frame(tab)
    box.grid(row=0,column=0,sticky="ew",pady=(p(3),p(5)))
    page.plan_buttons=[]
    for i,plan in enumerate(page.plans):
        box.columnconfigure(i,weight=1,uniform="plans")
        size=plan["spacer_mm"]
        flag="受阻" if plan["status"]=="blocked" else "待补"
        if size is not None:
            flag=f"{size:g} mm"
        title=f'{plan["title"]}  {flag}'
        btn=ttk.Button(box,text=title,style="Choice.TButton",
                       command=lambda choice=plan:select_plan(page,choice),cursor="hand2")
        btn.grid(row=0,column=i,sticky="ew",padx=(0,p(6) if i<2 else 0))
        page.plan_buttons.append(btn)
    page.plan_text=ttk.Label(box,text="",style="Muted.TLabel",width=1)
    page.plan_text.grid(row=1,column=0,columnspan=3,sticky="ew",padx=(0,p(94)),pady=(p(3),0))
    from .ui_precheck import button, open_precheck
    page.reuse_btn=button(box,"试件复用",lambda:open_precheck(page.app,3,retro=page),"Choice")
    page.reuse_btn.grid(row=1,column=2,sticky="e")
    page.choice_button=ttk.Button(page.save_btn.master,text="导出本档试件",style="Action.TButton",
                                  command=page.export_choice,cursor="hand2")
    page.choice_button.pack(side="right",before=page.open_btn,padx=(p(6),0))
    page.fit_tools.pack(side="left",after=page.view_box,padx=(p(6),0))
    page.view_hint.pack_forget()
    page.view_box.configure(width=18)
    page.open_btn.configure(text="打开报告" if automatic else "对比报告",style="Tint.TButton")


def detach(page):
    if not getattr(page,"scenes",None):
        return
    if not page._cleared:
        sync_margins(page,None)
    page.table_scene=None
    page.tabs.tab(1,text="改动与待核")
    page.tabs.tab(2,text="散热与空位")
    page.views=page.base_views
    page.view_box.configure(values=page.base_names,width=23)
    page.fit_tools.pack_forget()
    page.view_hint.pack(side="left",fill="x",expand=True,padx=page.p(10))
    page.choice_button.destroy()
    page.choice_button=page.active_scene=page.original_scene=page.fit_focus=None
    page.auto_stock=False
    page.scenes=page.plans=page.plan_buttons=[]
    if page.result and page.result.display:
        attach_pair(page)
    if page.view in VIEWS:
        page.show_view("section" if "section" in page.views else None)


def follow(page, initial=False):
    if not page.scenes or not page.stock_table.selection():
        return
    idx=int(page.stock_table.selection()[0])
    row=page.stock_report["rows"][idx]
    previous=page.active_scene
    scene=page.active_scene=page.scenes[idx]
    if previous is scene and not initial:
        return
    if previous is not scene:
        page.fit_focus=(row.get("closest") or {}).get("ref")
        if page.fit_focus=="PCB":
            page.fit_focus=None
        if not initial:
            if page.last!=page.stock_file:
                page.open_btn.configure(text="对比报告" if page.stock_file else "打开报告")
            page.last=page.stock_file
            page.open_btn.state(["!disabled"] if page.last and not page.busy else ["disabled"])
    info,color=_caption(page,row)
    page.plan_text.configure(text=info,foreground=color)
    for btn,plan in zip(page.plan_buttons,page.plans):
        btn.state(["selected"] if row["spacer_mm"]==plan["spacer_mm"] else ["!selected"])
    if page.tabs.index("current")==0:
        sync_margins(page,scene)
    refresh_access(page)
    if page.view in VIEWS and not initial:
        if page.view=="before" and previous is not scene:
            page.show_view("assembly")
        else:
            page.repaint()
    elif row.get("profile") and "section" in page.views and not page.auto_stock:
        if page.view=="section":
            page.repaint()
        else:
            page.show_view("section")
    elif initial or page.view in page.meshes:
        page.show_view("assembly")
    else:
        page.repaint()


def attach_pair(page):
    page.original_scene,page.active_scene=page.result.display
    page.fit_bounds=camera_box(page.result.display)
    page.fit_tools.pack(side="left",after=page.view_box,padx=(page.p(6),0))
    page.view_hint.pack_forget()
    page.view_box.configure(width=18)


def refresh_access(page):
    if not page.scenes:
        return
    write=page.busy and page.action=="save"
    page.stock_table.state(["disabled"] if write else ["!disabled"])
    for button in page.plan_buttons:
        button.state(["disabled"] if page.busy else ["!disabled"])
    ready=page.active_scene and not page.active_scene["blocked"] and not page.busy
    page.choice_button.state(["!disabled"] if ready else ["disabled"])
    page.reuse_btn.state(["!disabled"] if ready else ["disabled"])
