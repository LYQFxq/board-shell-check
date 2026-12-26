"""Main window regions, first-run workflow and direct links to measured items."""
import tkinter as tk
from tkinter import ttk

from . import DESKTOP_BUILD
from .ui_theme import WHITE, INK, MUTED, WASH, FACE, BLUE, GUTTER, INSET, MARGIN, brand_image
from .ui_icons import decorate


def command_bar(app):
    from .ui_cohousing import open_study
    from .ui_print import open_print
    from .ui_layout import open_layout
    from .ui_curve import open_curve
    from .ui_service import open_service
    bar=ttk.Frame(app.root, style="Nav.TFrame", padding=(MARGIN,GUTTER))
    bar.pack(fill="x")
    app.brand=brand_image(app.root,app.project_root/"assets"/"workbench.ico",app._px(32))
    if app.brand is not None:
        ttk.Label(bar, image=app.brand,style="Nav.TLabel").pack(side="left",padx=(0,INSET))
    ttk.Label(bar,text="钣金协同工作台",style="Title.TLabel").pack(side="left")
    tk.Frame(bar,bg="#527292",width=app._px(1),height=app._px(19)).pack(side="left",padx=MARGIN)
    ttk.Label(bar,text="板壳校核",style="Subtitle.TLabel").pack(side="left")
    from .ui_updates import controller
    app.update_btn=app._button(bar,"v"+DESKTOP_BUILD+" 更新",lambda:controller(app).open(),
                               style="Nav.TButton",takefocus=False,padding=(app._px(5),app._px(3)))
    app.update_btn.pack(side="left",padx=GUTTER)
    glyphs={"设计工程":"layout","联动验证":"link","曲面试装":"curve","局部试打":"print","共壳设计":"joint"}
    app.module_buttons={}
    for text,fn in (("路径与容差",app._settings),("装配尺寸",app.choose_assembly),
                    ("复查旧报告",app._choose_reference),("局部试打",lambda:open_print(app)),
                    ("曲面试装",lambda:open_curve(app)),("设计工程",lambda:open_layout(app,sample="empty")),("共壳设计",lambda:open_study(app)),("联动验证",lambda:open_service(app))):
        btn=app._button(bar,text,fn,style="Nav.TButton")
        btn.configure(padding=(6,6),cursor="hand2")
        if text in glyphs:
            decorate(btn,glyphs[text],app._px,WHITE)
        app.module_buttons[text]=btn
        btn.pack(side="right",padx=(4,0))
        if text=="联动验证":
            app.service_button=btn
        if text=="曲面试装":
            app.curve_button=btn
        if text=="设计工程":
            app.layout_button=btn


def section(parent,index,caption):
    band=ttk.Frame(parent)
    ttk.Label(band,text=index,style="Blue.TLabel").pack(side="left",padx=(0,GUTTER))
    ttk.Label(band,text=caption,style="Section.TLabel").pack(side="left")
    return band


def scope_strip(app, sheet):
    band = ttk.Frame(sheet)
    band.grid(row=2,column=0,sticky="ew",pady=(0,8))
    app.scope_buttons={}
    for name in ("hole","outline","height","port","obstacle","model"):
        button=ttk.Button(band, text="—",style="Idle.TButton",cursor="hand2",
                          command=lambda key=name:open_scope(app,key))
        button.pack(side="left",padx=(0,6))
        app.scope_buttons[name]=button
    app.scope_var.trace_add("write",lambda *_:update_scope(app))
    update_scope(app)


def update_scope(app):
    result=app.result if not app.dirty and not app.busy else None
    assembly=(result or {}).get("assembly") or {}
    def group(rows,configured):
        if not configured:
            return "未配置","Idle"
        if not result:
            return "待检查","Idle"
        states={r.get("status") for r in rows}
        if "fail" in states:
            return "不通过","Fail"
        if states=={"pass"}:
            return "通过","Pass"
        return "资料不足","Warn"
    if result:
        holes=result.get("rows",[])
        def status(row):
            return row.get("status","pass" if row.get("passed") else "fail")
        count=sum(status(row)=="pass" for row in holes)
        states={status(row) for row in holes}
        failures=sum(status(r)=="fail" for r in holes)
        pending=len(holes)-count-failures
        if failures:
            hole=(f"{failures} 项超差"+(f" · {pending} 待核" if pending else ""),"Fail")
        elif pending:
            hole=(f"{pending} 项待核","Warn")
        else:
            hole=(f"{count}/{len(holes)} 通过","Pass") if count else ("未选检","Idle")
        outline={True:("通过","Pass"),False:("不通过","Fail")}.get(result.get("outline_passed"),("待核","Warn"))
    else:
        hole=outline=("待检查","Idle")
    has_assembly=bool(assembly) if result else bool(app.assembly_data)
    height=group(assembly.get("height_rows",[]),has_assembly)
    if assembly.get("stack_passed") is False:
        height=("不通过","Fail")
    port=group(assembly.get("port_rows",[]),has_assembly)
    local=assembly.get("obstacle_check") or {}
    obstacle=group(local.get("rows",[]), bool(local) if result else bool((app.assembly_data or {}).get("obstacles")))
    if result and not local and (app.assembly_data or {}).get("obstacles"):
        obstacle=("资料不足","Warn")
    for key,title,(text,style) in (("hole","孔位",hole),("outline","板框",outline),("height","高度",height),
                                   ("port","接口",port),("obstacle","局部",obstacle)):
        b=app.scope_buttons[key]
        b.configure(text=f"{title}  {text}",style=style+".TButton")
        b.state(["disabled" if app.busy else "!disabled"])
    model = app.scope_buttons["model"]
    if result and result.get("mechanical_issues"):
        model.configure(text="截面  待核",style="Warn.TButton")
        model.pack(side="left",padx=(0,6))
    else:
        model.pack_forget()
    if hasattr(app,"check_button"):
        update_action(app)


def open_scope(app,key):
    if app.busy:
        return
    view={"hole":app.hole_tab,"outline":app.hole_tab,"height":app.assembly_tab,
          "port":app.assembly_tab,"obstacle":app.obstacle_view.tab,"model":app.model_tab}
    app.tabs.select(view[key])
    if app.dirty or not app.result:
        return
    layer=app.result.get("assembly") or {}
    if (key in ("height","port","obstacle") and layer.get("missing")
            and (key!="obstacle" or (app.assembly_data or {}).get("obstacles"))):
        app.locate_result("stack",0)
        return
    for i,item in enumerate(app.problems):
        kind,_=item["locate"]
        if kind==key or (key=="height" and kind=="stack"):
            app.problem_cursor=i-1
            app.next_issue()
            return
    if key=="outline":
        app.locate_result(key,0)
    elif key=="hole" and app.result.get("rows"):
        app.locate_result(key,0)
    elif key=="obstacle":
        rows=app.obstacle_view.table.get_children()
        if rows:
            app.locate_result(key,int(rows[0]))
    elif layer.get(key+"_rows"):
        app.locate_result(key,0)
    elif key in ("height","port") and not layer:
        app.status_var.set("本次只校核二维几何。选择装配尺寸并重新检查，才能判断高度与接口。")


def update_action(app):
    if app.busy:
        text="正在读取…"
    elif app.project_path is None:
        text="选择原生工程"
    elif not app.pcbs:
        text="读取 PCB 清单"
    elif app._selected_pcb_id() is None:
        text="请选择目标 PCB"
    elif not app.panel:
        text="选择机械输入"
    elif not app.pcb:
        text="读取孔位并建立配对"
    elif app.dirty:
        text="确认配对并检查"
    else:
        text="重新读取并检查"
    app.check_button.configure(text=text)


def advance(app):
    if app.busy:
        return
    if not app.project_path:
        app.choose_project()
    elif not app.pcbs:
        app.read_project_list()
    elif not app._selected_pcb_id():
        app.pcb_combo.focus_set()
        app.status_var.set("请从清单中选择唯一的目标 PCB，核对名称与编号。")
    elif not app.panel:
        app.tabs.select(app.hole_tab)
        app.choose_mechanical()
    else:
        app.run_check()


def start_panel(app):
    """No sample data or calculated result is drawn on the start screen."""
    panel=app.start_panel=ttk.Frame(app.hole_tab)
    panel.grid(row=0,column=0,sticky="nsew")
    panel.columnconfigure(0,weight=1)
    panel.rowconfigure(0,weight=1)
    intro=ttk.Frame(panel, style="Wash.TFrame",padding=(INSET,GUTTER))
    intro.grid(row=0,column=0,sticky="nsew")
    intro.rowconfigure(0,weight=1)
    intro.columnconfigure(0,weight=6,uniform="intro")
    intro.columnconfigure(1,weight=5,uniform="intro")
    art=tk.Canvas(intro,width=1,height=1,bg=WASH,highlightthickness=0)
    art.grid(row=0,column=0,sticky="nsew")
    art.bind("<Configure>", lambda e:illustrate(art,e.width,e.height))
    message=ttk.Frame(intro,style="Wash.TFrame")
    message.grid(row=0,column=1,sticky="w",padx=(8,0))
    ttk.Label(message,text="PCB 与底板对位",background=WASH,style="Intro.TLabel").pack(anchor="w",pady=(0,INSET))
    how=ttk.Label(message,style="Hint.TLabel",text="输入 1:1 毫米 DXF 或 STL 截面。\n按图纸设置原点、旋向和孔中心容差。",
                  justify="left",wraplength=app._px(320))
    how.pack(anchor="w")
    intro.bind("<Configure>",lambda e:how.configure(wraplength=max(160,round(e.width*5/11)-app._px(36))))
    actions=ttk.Frame(message,style="Wash.TFrame")
    actions.pack(anchor="w",pady=(MARGIN,GUTTER))
    open_file=app._button(actions,"打开 .eprj3",lambda:app.choose_project(),style="Action.TButton")
    decorate(open_file,"open",app._px,WHITE).pack(side="left")
    app.start_shell=app._button(actions,"生成底壳  F3",lambda:app.shell_button.invoke(),style="Tint.TButton")
    app.start_shell.pack(side="left",padx=(GUTTER,0))
    tools=ttk.Frame(message,style="Wash.TFrame")
    tools.pack(anchor="w")
    from .ui_retrofit import open_retro
    app.home_retro=app._button(tools,"旧壳换板  F2",lambda:app.start_retro.invoke(),
                              style="Tint.TButton",takefocus=False)
    app.home_retro.pack(side="left")
    app.home_cooling=app._button(tools,"外壳与散热",lambda:open_retro(app,"cool"),
                                 style="Action.TButton",takefocus=True)
    def enter_cooling(event):
        event.widget.invoke()
        return "break"
    app.home_cooling.bind("<Return>",enter_cooling)
    app.home_cooling.pack(side="left",padx=(GUTTER,0))
    caption=ttk.Frame(panel)
    caption.grid(row=1,column=0,sticky="ew",pady=(MARGIN,GUTTER))
    ttk.Label(caption,text="内置案例",style="Section.TLabel").pack(side="left")
    app.home_mouse=app._button(caption,"鼠标与缩放  F1",app._mouse_settings,style="Compact.TButton",takefocus=False)
    app.home_mouse.pack(side="right")
    ttk.Label(caption,text="以载入后的实际结果为准",style="Caption.TLabel").pack(side="left",padx=(12,0))
    samples=ttk.Frame(panel)
    samples.grid(row=2,column=0,sticky="ew",pady=(0,5))
    app.sample_shortcuts={}
    valid={item["id"] for item in app.sample_cases}
    for key,text,description in (
            ("h3-offset","H3 孔位偏移","沿 X 轴右移 2 mm"),
            ("stl-right-v-notch","底板凹口越界","Z = −1.5 mm 截面 · 4 孔"),
            ("local-rib","加强筋与 C4 干涉","比较加强筋与电容的 Z 向净距")):
        if key not in valid:
            continue
        index=len(app.sample_shortcuts)
        samples.columnconfigure(index,weight=1,uniform="demos")
        link=app._button(samples,text=text,style="Tint.TButton",command=lambda value=key:app.load_sample(value))
        decorate(link,("target","layers","box")[index],app._px,BLUE)
        link.grid(row=0,column=index,sticky="ew",padx=(0,GUTTER))
        app.sample_shortcuts[key]=link
        ttk.Label(samples,text=description,style="Caption.TLabel").grid(row=1,column=index,pady=(GUTTER,0),padx=(0,GUTTER))
    app.plot_panes.grid_remove()


def illustrate(c,w,h):
    """A labelled schematic drawn at native device resolution, no imported bitmaps."""
    c.delete("all")
    if w<40 or h<50:
        return
    scale=min(w/432,h/330)
    def p(x,y,z=0):
        return w*.49+(x-y)*.87*scale,h*.52+((x+y)*.46-z)*scale
    def lines(points,**attrs):
        c.create_line(*(v for point in points for v in point),**attrs)
    def poly(points,fill,edge):
        c.create_polygon(*(v for point in points for v in point),fill=fill,outline=edge,width=max(1,scale*1.25))
    def body(x1,y1,x2,y2,z,depth,fill,edge,wall):
        points=[p(x,y,z) for x,y in ((x1,y1),(x2,y1),(x2,y2),(x1,y2))]
        low=[p(x,y,z-depth) for x,y in ((x1,y1),(x2,y1),(x2,y2),(x1,y2))]
        for i in (1,2):
            poly([points[i],points[i+1],low[i+1],low[i]],wall,edge)
        poly(points,fill,edge)
    def round_hole(x,y,z,r,fill,edge):
        a,b=p(x,y,z)
        c.create_oval(a-r*scale,b-r*.55*scale,a+r*scale,b+r*.55*scale,
                      fill=fill,outline=edge,width=max(1,1.25*scale))
    body(-117,-84,117,84,-46,10,"#dee9f3","#7294b3","#c1d6e9")
    holes=((-82,-54),(82,-54),(-82,54),(82,54))
    for x,y in holes:
        round_hole(x,y,-46,8,WHITE,"#617f99")
        lines([p(x,y,-46),p(x,y,38)],fill="#4981b6",dash=(4,3))
    body(-96,-69,96,69,39,6,"#1668a9","#084d85","#104f87")
    for x,y in holes:
        round_hole(x,y,39,7,WASH,"#b5dffc")
    for i in range(5):
        path=[(-78,-32+i*6),(-51-i*3,-32+i*6),(-36-i*3,-9+i*6),(-14,-9+i*6)]
        lines([p(x,y,40) for x,y in path], fill="#6cb9ed",width=max(1,scale*1.4))
    for i in range(6):
        lines([p(4+5*i,15,40),p(4+5*i,36,40),p(27+5*i,53,40)],fill="#7abdea",width=max(1,scale*1.3))
        round_hole(27+5*i,53,40,1.8,"#cae4fd","#cae4fd")
    for i in range(8):
        for y in (-28,21):
            body(-20+6*i,y,-17+6*i,y+8,42,1,"#addefe","#7cb9e7","#bee0f9")
    body(-23,-21,28,23,54,13,"#214665","#072b49","#113658")
    body(-69,22,-38,42,52,12,"#e9f4ff","#85afd4","#aacbe5")
    for x,y in ((50,-37),(50,-12),(75,-13)):
        body(x-6,y-7,x+6,y+7,49,9,"#b9dcf5","#6998c4","#6092bf")
    lines([p(82,54,43),p(82,54,73)],fill="#71b3e8",dash=(4,3))
    round_hole(82,54,74,10,"","#1680ce")
    c.create_text(w*.06,h*.94,text="装配关系示意",anchor="sw",fill=MUTED,font=(FACE,9))
