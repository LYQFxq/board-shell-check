"""A single designer workspace. Model selections remain visible next to the print mesh."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import APP_NAME, DESKTOP_BUILD
from .ui_icons import decorate
from .ui_theme import DIGITS, UNIT, BLUE_BG
from .trial_wall import SIDE_NAMES
from .ui_navigation import back_link
from .ui_theme import (WHITE, GROUND, BLUE, INK, MUTED, RED, FACE, BORDER, BOLD,
                       GREEN, GREEN_BG, WASH, fitted_label)

TEAL = "#087b74"
PALE = "#e1f4f0"
BOARD = "#f6f9fc"
VIEWS = {"XY":"俯视 XY", "XZ":"正视 XZ", "YZ":"侧视 YZ"}


def _button(w, parent, text, cmd, style="Compact.TButton"):
    b = ttk.Button(parent,text=text,command=cmd,style=style,cursor="hand2")
    glyph={"打开 STL / DXF":"open","关联共壳":"joint","手工孔":"add",
           "导出 STL 与核验单":"export","生成并核验   Ctrl+Enter":"print"}.get(text)
    if glyph:
        decorate(b,glyph,w.px,INK if style=="Compact.TButton" else WHITE)
    w.controls.append(b)
    return b


def _entry(w, parent, var, width=6):
    e = ttk.Entry(parent, textvariable=var, width=width, justify="right", font=DIGITS)
    w.controls.append(e)
    return e


def _combo(w,parent,var,items,width):
    c = ttk.Combobox(parent,textvariable=var,values=items, state="readonly",width=width,font=(FACE,10))
    w.controls.append(c)
    return c


def _strip(w,frame,choices,callback):
    buttons = {}
    for i, (key,name) in enumerate(choices):
        button = _button(w,frame,name,lambda k=key:callback(k))
        button.grid(row=0,column=i,sticky="ew",padx=(0,w.px(2)))
        frame.columnconfigure(i,weight=1,uniform="opt")
        buttons[key] = button
    return buttons


def _line(w,parent):
    tk.Frame(parent,bg=BORDER,height=w.px(1)).pack(fill="x",pady=w.px(9))


def _frame_panel(w,parent):
    px = w.px
    box = w.frame_fields = ttk.Frame(parent)
    row = ttk.Frame(box)
    row.pack(fill="x",pady=(px(9),px(5)))
    ttk.Label(row,textvariable=w.count,style="Strong.TLabel").pack(side="left")
    for name,action in (("清空",w.select_none),("全选",w.select_all)):
        _button(w,row,name,action,"Ghost.TButton").pack(side="right")
    wrap = ttk.Frame(box)
    wrap.pack(fill="x")
    wrap.columnconfigure(0,weight=1)
    columns = ("label","u","v","d")
    table = w.table = ttk.Treeview(wrap,columns=columns,show="headings",height=4,
                                 selectmode="none",cursor="hand2",style="Print.Treeview")
    for key,title,width in zip(columns,("孔号","X","Y","Ø mm"),(72,68,68,66)):
        align="e" if key!="label" else "w"
        table.column(key,width=px(width),minwidth=px(25),stretch=True,anchor=align)
        table.heading(key,text=title,anchor=align)
    table.tag_configure("on",background=BLUE_BG,foreground=INK,font=UNIT)
    table.tag_configure("off",background=WHITE,foreground=MUTED,font=UNIT)
    table.grid(row=0,column=0,sticky="ew")
    scroll=ttk.Scrollbar(wrap,orient="vertical",command=table.yview)
    def resize(a,b):
        scroll.set(a,b)
        if float(a)>0 or float(b)<1:
            scroll.grid(row=0,column=1,sticky="ns")
        else:
            scroll.grid_remove()
    table.configure(yscrollcommand=resize)
    table.bind("<Button-1>",w.table_pick)
    table.bind("<space>",w.table_toggle)
    row = ttk.Frame(box)
    row.pack(fill="x",pady=(px(5),0))
    w.face_button = _button(w,row,"立板选孔",w.switch_face,"Tint.TButton")
    w.face_button.pack(side="left",padx=(0,px(3)))
    w.add_button = _button(w,row,"手工孔",w.manual_dialog)
    w.add_button.pack(side="left")
    w.remove_button = _button(w,row,"撤销手工",w.undo_manual,"Ghost.TButton")
    w.remove_button.pack(side="left",padx=px(3))
    _line(w, box)
    row = ttk.Frame(box)
    row.pack(fill="x")
    ttk.Label(row,text="随孔组保留立板",style="Strong.TLabel").pack(side="left")
    w.wall_box = _combo(w,row,w.wall_name,["不带立板",*SIDE_NAMES.values()],12)
    w.wall_box.pack(side="right")
    row = ttk.Frame(box)
    row.pack(fill="x",pady=(px(6),0))
    w.span_label = ttk.Label(row,text="X 范围",style="Caption.TLabel")
    w.span_label.pack(side="left")
    w.range_entries = []
    for i,var in enumerate(w.span):
        if i:
            ttk.Label(row,text=" — ",style="Caption.TLabel").pack(side="left")
        entry = _entry(w,row,var,6)
        entry.pack(side="left",padx=(px(4) if not i else 0,0))
        w.range_entries.append(entry)
    w.auto_button = _button(w,row,"自动",w.auto_span,"Ghost.TButton")
    w.auto_button.pack(side="right")
    w.relief_box = ttk.Checkbutton(box,text="立板空白区留交叉筋，保留原开口",variable=w.lighten)
    w.controls.append(w.relief_box)
    w.relief_box.pack(anchor="w",pady=(px(5),0))
    _line(w,box)
    row = ttk.Frame(box)
    row.pack(fill="x")
    ttk.Label(row,text="骨架尺寸",style="Strong.TLabel").pack(side="left")
    _button(w,row,"恢复默认",w.reset_dims,"Ghost.TButton").pack(side="right")
    grid=ttk.Frame(box)
    grid.pack(fill="x",pady=(px(3),0))
    w.post_fields=[]
    for i,(key,text) in enumerate((("rim","环宽"),("web","筋宽"),("thickness","厚度"),
                                   ("compensation","底孔补偿"),("post_height","柱高"),("post_diameter","柱外径"))):
        col = (i%2)*2
        grid.columnconfigure(col+1,weight=1,uniform="entries")
        ttk.Label(grid,text=text,style="File.TLabel").grid(row=i//2,column=col,padx=(px(10) if col else 0,px(6)),sticky="w")
        widget=_entry(w,grid,w.dims[key],5)
        widget.grid(row=i//2,column=col+1,sticky="ew",pady=px(2))
        if key.startswith("post_"):
            w.post_fields.append(widget)
    ttk.Label(box,text="mm　·　柱高 0 不带柱，外径 0 自动",style="Muted.TLabel").pack(anchor="w",pady=(px(4),0))


def _crop_panel(w,parent):
    px = w.px
    box = w.crop_fields = ttk.Frame(parent)
    ttk.Label(box,text="打印范围",style="Section.TLabel").pack(anchor="w",pady=(px(16),px(4)))
    ttk.Label(box,text="在左图拖框，或精确输入三轴范围。",style="Muted.TLabel").pack(anchor="w")
    row = ttk.Frame(box)
    row.pack(fill="x",pady=px(12))
    w.views = _strip(w,row,list(VIEWS.items()),w.change_view)
    grid = ttk.Frame(box)
    grid.pack(fill="x")
    for i,t in enumerate(("轴","最小值","最大值")):
        ttk.Label(grid,text=t,style="Caption.TLabel").grid(row=0,column=i,pady=px(3))
        if i:
            grid.columnconfigure(i,weight=1,uniform="rng")
    for k,t in enumerate("XYZ"):
        ttk.Label(grid,text=t,style="Strong.TLabel").grid(row=k+1,column=0,padx=px(8))
        for i in (0,1):
            _entry(w,grid,w.limits[k+i*3],7).grid(row=k+1,column=1+i,padx=px(3),pady=px(4),sticky="ew")
    ttk.Label(box,textvariable=w.box_size,style="Blue.TLabel").pack(anchor="w",pady=px(8))
    _line(w,box)
    ttk.Label(box,text="快速取范围",style="Strong.TLabel").pack(anchor="w")
    grid = ttk.Frame(box)
    grid.pack(fill="x",pady=px(7))
    for i,(label,action) in enumerate((("完整模型",w.full_box),("前排与立板",w.front_box))):
        grid.columnconfigure(i,weight=1,uniform="opt")
        _button(w,grid,label,action).grid(row=0,column=i,sticky="ew",padx=px(2))
    row=ttk.Frame(box)
    row.pack(fill="x",pady=px(4))
    _button(w,row,"用所选孔定范围",w.by_holes).pack(side="left")
    ttk.Label(row,text="外扩",style="Caption.TLabel").pack(side="left",padx=px(8))
    _entry(w,row,w.border,5).pack(side="left")
    ttk.Label(row,text=" mm",style="Caption.TLabel").pack(side="left")
    w.allow = ttk.Checkbutton(box,text="允许切开孔，剖开的孔不参与核验",variable=w.allow_split)
    w.controls.append(w.allow)
    w.allow.pack(anchor="w",pady=(px(12),px(6)))
    ttk.Label(box,text="直接裁切原件，保留范围内的全部几何。\n手工加孔仅对骨架生效。",style="Muted.TLabel").pack(anchor="w")


def _source(w):
    px = w.px
    bar = w.header = ttk.Frame(w.page,style="Nav.TFrame")
    bar.pack(fill="x")
    back_link(w,bar,w.close,px)
    if getattr(w.app,"brand",None) is not None:
        ttk.Label(bar,image=w.app.brand,style="Nav.TLabel").pack(side="left",padx=(0,px(10)))
    ttk.Label(bar,text=APP_NAME,style="Title.TLabel").pack(side="left")
    ttk.Label(bar,text="  /  局部试打",style="Subtitle.TLabel").pack(side="left")
    ttk.Label(bar,text="v"+DESKTOP_BUILD,style="Version.TLabel").pack(side="left",padx=px(12))
    for label,action in (("立孔样件",w.wall_sample),("示例外壳",w.demo),
                         ("关联共壳",w.choose_review),("打开 STL / DXF",w.choose_stl)):
        _button(w,bar,label,action,"Nav.TButton").pack(side="right",padx=(px(7),0))
    line=w.source_line=ttk.Frame(w.page,padding=(px(16),px(8)))
    line.pack(fill="x")
    w.scan_button = _button(w,line,"重新识别",w.rescan)
    w.scan_button.pack(side="right")
    w.source_inputs=[]
    for key,field in (("截面 mm",_entry(w,line,w.level,11)),
                      ("识别轴",_combo(w,line,w.axis,("Z","X","Y"),3)),
                      ("源单位",_combo(w,line,w.units,("mm","cm","inch","m"),5))):
        field.pack(side="right",padx=(px(5),px(12)))
        ttk.Label(line,text=key,style="Caption.TLabel").pack(side="right")
        w.source_inputs.append(field)
    w.badge = tk.Label(line,text="独立模型",font=(FACE,9,"bold"),bg=PALE,fg=TEAL,padx=px(8),pady=px(3))
    w.badge.pack(side="left",padx=(0,px(10)))
    fitted_label(w.app,line,w.filename,style="Strong.TLabel",width=330).pack(side="left",fill="x",expand=True,padx=(0,px(10)))


def _workspace(w,group):
    px = w.px
    tools = ttk.Frame(group,padding=(px(12),px(8)))
    tools.pack(fill="x")
    row = ttk.Frame(tools)
    row.pack(side="left")
    w.layouts = _strip(w,row,[("both","对照"),("plan","选区"),("mesh","试件")],w.set_layout)
    w.home = _button(w,tools,"复位",w.home_view,"Ghost.TButton")
    w.home.pack(side="right")
    for name,angle in (("顶视",90),("正视",0),("轴测",None)):
        _button(w,tools,name,lambda e=angle:w.orient(e),"Ghost.TButton").pack(side="right")
    w.canvas_wrap = wrap = ttk.Frame(group,style="Rule.TFrame")
    wrap.pack(fill="both",expand=True,padx=px(12),pady=(0,px(10)))
    wrap.columnconfigure(0,weight=1,uniform="views")
    wrap.columnconfigure(1,weight=1,uniform="views")
    wrap.rowconfigure(0,weight=1)
    w.plan = tk.Canvas(wrap,width=1,height=1,highlightthickness=0,bg=BOARD,cursor="crosshair")
    w.model = tk.Canvas(wrap,width=1,height=1,highlightthickness=0,bg=BOARD,cursor="fleur")
    w.plan.grid(row=0,column=0,sticky="nsew",padx=(1,0),pady=1)
    w.model.grid(row=0,column=1,sticky="nsew",padx=(1,1),pady=1)
    w.plan.bind("<Configure>",w.paint_plan)
    w.model.bind("<Configure>",w.request_mesh)
    w.plan.bind("<ButtonPress-1>",w.start_pick)
    w.plan.bind("<B1-Motion>",w.drag_pick)
    w.plan.bind("<ButtonRelease-1>",w.finish_pick)
    w.plan.bind("<Shift-Button-1>",w.manual_at)
    from .view_controls import Navigation
    w.plan_nav=Navigation(w.plan,w,"zoom_scale",w.navigate_plan,
        enabled=lambda:bool(w.part and w.transform and not w.drag2 and not w.busy),
        reset=lambda:setattr(w,"center",None))
    w.plan.bind("<Double-Button-3>",lambda _:w.home_view())
    w.model.bind("<ButtonPress-1>",w.start_orbit)
    w.model.bind("<B1-Motion>",w.orbit)
    w.model.bind("<ButtonRelease-1>",w.end_orbit)
    w.mesh_nav=Navigation(w.model,w,"mesh_zoom",w.request_mesh,
        enabled=lambda:bool(w.trial and not w.busy),spatial=True,
        center=lambda:(w.model.winfo_width()/2,w.model.winfo_height()/2+px(3)),
        rotate=(w.start_orbit,w.orbit,w.end_orbit))
    w.model.bind("<Double-Button-3>",w.home_mesh)
    row=ttk.Frame(group,padding=(px(14),0,px(14),px(10)))
    row.pack(fill="x")
    fitted_label(w.app,row,w.hint,style="Caption.TLabel",width=640).pack(fill="x",expand=True)


def build(w):
    px = w.px
    _source(w)
    foot = w.footer = ttk.Frame(w.page,padding=(px(16),px(8)))
    foot.pack(side="bottom",fill="x")
    w.export_button = _button(w,foot,"导出 STL 与核验单",w.export,"Action.TButton")
    w.export_button.pack(side="right")
    w.open_button = _button(w,foot,"核验单",w.show)
    w.open_button.pack(side="right",padx=px(8))
    w.dir_button = _button(w,foot,"打开目录",lambda:w.show(True))
    w.dir_button.pack(side="right")
    _button(w,foot,"导出位置",w.choose_output,"Ghost.TButton").pack(side="right",padx=px(5))
    w.status_label = fitted_label(w.app,foot,w.status,style="File.TLabel",width=520)
    w.status_label.pack(side="left",fill="x",expand=True)
    w.bar = ttk.Progressbar(w.page,mode="indeterminate")
    body = w.body = ttk.Frame(w.page,style="Ground.TFrame",padding=px(12))
    body.pack(fill="both",expand=True)
    body.columnconfigure(0,minsize=px(327))
    body.columnconfigure(1,weight=1)
    body.rowconfigure(0,weight=1)
    sidebar = w.sidebar = ttk.Frame(body,padding=px(12))
    sidebar.grid(row=0,column=0,sticky="nsew",padx=(0,px(11)))
    buttons = ttk.Frame(sidebar)
    buttons.pack(fill="x")
    w.modes = _strip(w,buttons,[("frame","按孔生成骨架"),("crop","框选原件")],w.change_mode)
    w.generate_button = _button(w,sidebar,"生成并核验   Ctrl+Enter",w.generate,"Primary.TButton")
    w.generate_button.pack(side="bottom",fill="x",pady=(px(6),0))
    panel = ttk.Frame(sidebar)
    panel.pack(fill="both",expand=True)
    _frame_panel(w,panel)
    _crop_panel(w,panel)
    w.frame_fields.pack(fill="both",expand=True)
    right = ttk.Frame(body,style="Ground.TFrame")
    right.grid(row=0,column=1,sticky="nsew")
    result = ttk.Frame(right,padding=(px(16),px(12)))
    result.pack(side="bottom",fill="x",pady=(px(10),0))
    row=ttk.Frame(result)
    row.pack(fill="x")
    w.state_badge = tk.Label(row,font=(FACE,9,"bold"),padx=px(8),pady=px(3))
    w.state_badge.pack(side="right")
    w.headline = fitted_label(w.app,row,w.title,style="Subhead.TLabel",width=540)
    w.headline.pack(side="left",fill="x",expand=True)
    w.detail_widget = fitted_label(w.app,result,w.detail,style="File.TLabel",width=660)
    w.detail_widget.pack(fill="x",pady=(px(5),0))
    w.measures = fitted_label(w.app,result,w.checks,style="File.TLabel",width=660)
    w.measures.pack(fill="x",pady=(px(4),0))
    w.measures.configure(foreground=TEAL)
    group = ttk.Frame(right)
    group.pack(fill="both",expand=True)
    _workspace(w,group)
    w.air = [(child,child.pack_info()["pady"]) for box in (w.frame_fields,w.crop_fields)
             for child in box.pack_slaves() if child.pack_info().get("pady")]
    w.compact = None
    w.page.bind("<Configure>",lambda e:w.fit_height(e.height))
