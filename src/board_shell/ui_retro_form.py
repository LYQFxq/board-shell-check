"""Original controls and the secondary fit/thermal inputs share one scrolling rail."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .retro_board import SHAPES
from .retrofit import METHODS
from .ui_bench import scroll
from .ui_lifetime import watch
from .ui_navigation import back_link
from .ui_theme import MUTED, RED, FACE, WASH, auto_scrollbar

DEFAULTS=dict(mode=METHODS["fixed"],x="0",y="0",z="0",angle="0",base="8",thick="1.6",
              gap="1",wall="0.9",part="",mount="",drop="0",variant="B",power="",rise="10",flow="",hot="",
              length="",width="",height="",allow=True)


def build(ui):
    p=ui.p
    header=ttk.Frame(ui.page)
    header.pack(fill="x")
    back_link(ui,header,ui.close,p)
    ttk.Label(header,text="旧壳换板",style="Title.TLabel").pack(side="left")
    ttk.Label(header,text="监控盒试装   /   mm",style="Version.TLabel").pack(side="left",padx=p(14))
    ui.review_btn=ui.button(header,"复查已存方案",ui.recheck,"Nav")
    ui.review_btn.pack(side="right")
    ui.choose_case=ttk.Combobox(header,state="readonly",values=list(SHAPES.values()),width=12)
    ui.choose_case.pack(side="right",padx=p(10))
    ui.choose_case.bind("<<ComboboxSelected>>",lambda e:ui.example(list(SHAPES)[ui.choose_case.current()]))
    ttk.Label(header,text="换一块试验板",style="Nav.TLabel").pack(side="right")
    body=ttk.Frame(ui.page,style="Ground.TFrame",padding=p(12))
    body.pack(fill="both",expand=True)
    body.columnconfigure(0,minsize=p(326))
    body.columnconfigure(1,weight=1)
    body.rowconfigure(0,weight=1)
    rail=ttk.Frame(body,width=p(326))
    rail.grid(row=0,column=0,sticky="nswe")
    rail.grid_propagate(False)
    rail.rowconfigure(0,weight=1)
    rail.columnconfigure(0,weight=1)
    left=ui.left=ttk.Notebook(rail)
    left.grid(row=0,column=0,sticky="nsew",padx=p(4),pady=(p(4),0))
    ui.run_btn=ui.button(rail,"计算换板方案    Ctrl + Enter",ui.compute,"Primary")
    ui.run_btn.grid(row=1,column=0,sticky="ew",padx=p(12),pady=p(12))
    ui.vars={key:(tk.BooleanVar if type(initial) is bool else tk.StringVar)(ui.page,initial)
             for key,initial in DEFAULTS.items()}
    for var in ui.vars.values():
        watch(ui.page,var,ui.invalidate)
    ui.names={k:tk.StringVar(ui.page) for k in ("board","profile","shell")}
    ui.entries={}

    def tab(title):
        panel=ttk.Frame(left)
        left.add(panel,text=title)
        return scroll(panel,p)
    def label(parent,text):
        ttk.Label(parent,text=text,style="Section.TLabel").pack(anchor="w",pady=(p(9),p(4)))
    def note(parent,text):
        ttk.Label(parent,text=text,style="Muted.TLabel",wraplength=p(266),justify="left").pack(
            fill="x",pady=(p(2),p(5)))
    def filename(parent,name):
        ttk.Label(parent,textvariable=ui.names[name],wraplength=p(268),style="Blue.TLabel",
                  justify="left").pack(fill="x",pady=(0,p(4)))
    def actions(parent,*items):
        row=ttk.Frame(parent)
        row.pack(fill="x",pady=(0,p(5)))
        for i,(title,fn) in enumerate(items):
            row.columnconfigure(i,weight=1,uniform="equal")
            button=ui.button(row,title,fn,"Tint")
            button.configure(padding=(p(2),p(5)))
            button.grid(row=0,column=i,sticky="ew",padx=(0,p(4) if i+1<len(items) else 0))
        return row.winfo_children()
    def line(parent,*spec):
        row=ttk.Frame(parent)
        row.pack(fill="x",pady=(p(2),p(5)))
        for n,(k,title,*choices) in enumerate(spec):
            row.columnconfigure(n,weight=1,uniform="equal")
            pad=(0,p(6) if n+1<len(spec) else 0)
            ttk.Label(row,text=title,style="Muted.TLabel").grid(row=0,column=n,sticky="w",padx=pad)
            if choices:
                field=ttk.Combobox(row,width=3,state="readonly",values=choices,textvariable=ui.vars[k])
            else:
                field=ttk.Entry(row,width=3,textvariable=ui.vars[k])
            field.grid(row=1,column=n,sticky="ew",padx=pad,pady=(p(3),0))
            ui.entries[k]=field

    first,finish=tab("板与外壳")
    label(first,"选板")
    filename(first,"board")
    actions(first,("打开工程",ui.choose_project),("当前 PCB",ui.use_current))
    actions(first,("OBJ / ZIP / STL",ui.choose_model),("读入 JSON",ui.choose_board))
    filename(first,"profile")
    ui.bind_model,ui.forget_model=actions(first,("配 OBJ 或尺寸表",ui.choose_profile),("清除配对",ui.clear_profile))
    label(first,"原壳")
    filename(first,"shell")
    actions(first,("选择毫米 STL",ui.choose_cover),("示例监控壳",ui.reset_cover))
    line(first,("mode","板位",*METHODS.values()),("part","壳件序号，可空"))
    line(first,("gap","预留 mm"),("wall","柱壁下限 mm"))
    ui.allow=ttk.Checkbutton(first,text="尝试调整内筋和螺柱副本",variable=ui.vars["allow"])
    ui.allow.pack(anchor="w",pady=(p(4),p(2)))
    note(first,"保留原件。换板后检查支承、接口、密封和螺钉。")
    finish()
    other,finish=tab("坐标与散热")
    label(other,"板厚、孔径与复核版次")
    line(other,("base","板底 Z"),("thick","厚度"),("variant","复核版","A","B"))
    line(other,("mount","三维板安装孔径 mm · 可留空"))
    note(other,"单独读 OBJ、ZIP 或裸板时按 ±0.05 mm 筛孔。留空不选孔。请逐孔确认用途。")
    label(other,"手动调整")
    line(other,("x","移 X"),("y","移 Y"),("z","移 Z"))
    line(other,("angle","逆时针旋转 °","0","90","180","270"),("drop","允许下移 mm"))
    note(other,"XY 和旋转限按当前坐标。允许下移时加算半程与下限，需复核底盖、焊脚和接口。")
    label(other,"附加模块找位")
    line(other,("length","长"),("width","宽"),("height","高"))
    note(other,"填入三项后，在板顶找空位。固定原有元件。")
    label(other,"空气温升与散热片")
    line(other,("power","发热 W"),("rise","温升 K"),("hot","位号"))
    line(other,("flow","实测有效风量 m³/h，可留空"))
    note(other,"只指定发热位号也可检查散热片高度。风量按整机热负荷估算。")
    finish()

    right=ttk.Frame(body,padding=p(14))
    right.grid(row=0,column=1,sticky="nsew",padx=(p(12),0))
    right.columnconfigure(0,weight=1)
    right.rowconfigure(2,weight=4)
    right.rowconfigure(3,weight=1)
    top=ttk.Frame(right)
    top.grid(row=0,column=0,sticky="ew")
    ui.save_btn=ui.button(top,"导出方案与试件",ui.save,"Action")
    ui.save_btn.pack(side="right")
    ui.open_btn=ui.button(top,"打开报告",ui.open_report)
    ui.open_btn.pack(side="right",padx=p(8))
    ui.head=ttk.Label(top,text="等待计算",style="Result.TLabel",width=1)
    ui.head.pack(side="left",fill="x",expand=True)
    ui.status=ttk.Label(right,style="Muted.TLabel",width=1,anchor="w",justify="left")
    ui.status.grid(row=1,column=0,sticky="ew",pady=(p(4),p(8)))
    ui.status.bind("<Configure>",lambda e:ui.status.configure(wraplength=max(120,e.width-p(8))))
    plot=ttk.Frame(right)
    plot.grid(row=2,column=0,sticky="nsew")
    tools=ttk.Frame(plot)
    tools.pack(fill="x",pady=(0,p(6)))
    ui.view_box=ttk.Combobox(tools,state="disabled",width=23,values=["原壳俯视"])
    ui.view_box.pack(side="left")
    ui.view_box.bind("<<ComboboxSelected>>",lambda e:ui.show_view(ui.views[ui.view_box.current()]))
    ui.view_hint=ttk.Label(tools,style="Muted.TLabel",width=1,anchor="w")
    ui.view_hint.pack(side="left",fill="x",expand=True,padx=p(10))
    ui.canvas=tk.Canvas(plot,highlightthickness=0,bg=WASH,width=1,height=1)
    ui.canvas.pack(fill="both",expand=True)
    ui.canvas.bind("<MouseWheel>",ui.wheel)
    ui.canvas.bind("<B1-Motion>",ui.drag_move)
    ui.canvas.bind("<Double-Button-1>",lambda e:ui.show_view(ui.view))
    ui.canvas.bind("<Configure>",ui.repaint)
    ui.canvas.bind("<Button-1>",ui.select_map)
    ui.tabs=ttk.Notebook(right)
    ui.tabs.grid(row=3,column=0,sticky="nsew",pady=(p(9),0))
    for index,title in enumerate(("位号与预留","改动与待核","散热与空位")):
        tab=ttk.Frame(ui.tabs)
        tab.columnconfigure(0,weight=1)
        tab.rowconfigure(0,weight=1)
        ui.tabs.add(tab,text=title)
        if index==0:
            widget=ui.table=ttk.Treeview(tab,columns=("ref","old","new","pt"),show="headings",
                                        selectmode="browse",height=3)
            for key,name,width in zip(widget["columns"],("位号","原壳 mm","方案 mm","原壳参考点 X，Y，Z"),(80,142,142,232)):
                widget.heading(key,text=name,anchor="w")
                widget.column(key,width=p(width),minwidth=p(50),anchor="w")
            widget.tag_configure("bad",foreground=RED)
            widget.bind("<<TreeviewSelect>>",ui.repaint)
            auto_scrollbar(tab,widget,"horizontal",row=1,column=0)
        else:
            widget=tk.Text(tab,font=(FACE,10),height=2,width=1,wrap="word",bd=0,padx=p(6),pady=p(4),
                           spacing3=p(4),state="disabled")
            ui.details.append(widget)
        widget.grid(row=0,column=0,sticky="nsew")
        auto_scrollbar(tab,widget)
    ui.open_btn.state(["disabled"])
    ui.save_btn.state(["disabled"])
