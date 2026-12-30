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

EXAMPLES={"plans":"三方案对比","plans-b":"B 板避让",**SHAPES,"tolerance":"隔套公差","jlc-b":"嘉立创 B 版"}

DEFAULTS=dict(mode=METHODS["fixed"],x="0",y="0",z="0",angle="0",base="8",thick="1.6",
              gap="1",wall="0.9",part="",mount="",drop="0",variant="B",power="",rise="10",flow="",hot="",
              length="",width="",height="",allow=True,sw="",sd="",sh="",frame=False,avoid="",
              contact=False,pt="2",pmin="10",pmax="30",ptol="0.1")


def build(ui):
    p=ui.p
    header=ttk.Frame(ui.page)
    header.pack(fill="x")
    back_link(ui,header,ui.close,p)
    ttk.Label(header,text="外壳与散热",style="Title.TLabel").pack(side="left")
    ttk.Label(header,text="旧壳换板   /   mm",style="Version.TLabel").pack(side="left",padx=p(14))
    ttk.Button(header,text="鼠标与缩放  F1",style="Nav.TButton",command=ui.app._mouse_settings).pack(side="left",padx=p(6))
    ui.review_btn=ui.button(header,"复查已存方案",ui.recheck,"Nav")
    ui.review_btn.pack(side="right")
    ui.choose_case=ttk.Combobox(header,state="readonly",values=list(EXAMPLES.values()),width=12)
    ui.choose_case.pack(side="right",padx=p(10))
    ui.choose_case.bind("<<ComboboxSelected>>",lambda e:ui.example(list(EXAMPLES)[ui.choose_case.current()]))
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
    ui.auto_btn=ui.button(rail,"装配条件与一键分析",ui.configure_plans,"Tint")
    ui.auto_btn.grid(row=1,column=0,sticky="ew",padx=p(12),pady=(p(5),0))
    ui.run_btn=ui.button(rail,"重新试装    Ctrl + Enter",ui.recalculate,"Primary")
    ui.run_btn.grid(row=2,column=0,sticky="ew",padx=p(12),pady=(p(5),p(10)))
    ui.vars={key:(tk.BooleanVar if type(initial) is bool else tk.StringVar)(ui.page,initial)
             for key,initial in DEFAULTS.items()}
    for var in ui.vars.values():
        watch(ui.page,var,ui.invalidate)
    ui.names={k:tk.StringVar(ui.page) for k in ("board","profile","shell")}
    ui.entries={}
    ui.inputs=[]

    ui.pending_panels={}
    def register(title,make):
        panel=ttk.Frame(left)
        left.add(panel,text=title)
        ui.pending_panels[left.index(panel)]=(panel,make)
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
            ui.inputs.append((k,field))
            ui.entries[k]=field

    def first_inputs(panel):
        first,finish=scroll(panel,p)
        label(first,"选板")
        filename(first,"board")
        _,ui.blank_button,_=actions(first,("打开工程",ui.choose_project),("只读板形",ui.choose_blank),("当前 PCB",ui.use_current))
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
    register("板与壳",first_inputs)

    def heat_inputs(panel):
        heat,finish=scroll(panel,p)
        ui.air_mode=ttk.Label(heat,text="贴壳模式已启用。先在贴壳页取消勾选，再试风冷。",style="Blue.TLabel",wraplength=p(256))
        ui.air_mode.pack(anchor="w")
        label(heat,"整机通风")
        line(heat,("power","总发热 W"),("rise","允许温升 K"))
        line(heat,("flow","装壳后有效风量 m³/h"))
        note(heat,"留空可反算所需风量。请勿填风扇的空载风量。")
        label(heat,"散热片试装")
        line(heat,("hot","热源位号"),("drop","允许下移 mm"))
        line(heat,("sw","长"),("sd","宽"),("sh","总高 mm"))
        note(heat,"总高含导热垫、底座和翅片。居中试放两个方向。三项全空时只查同尺寸高度。")
        ui.fit_height=actions(heat,("按可用高度重算",ui.use_height))[0]
        ui.cooling_views=actions(heat,("热源剖面",lambda:ui.show_view("section")),
                                  ("占位块 3D",lambda:ui.show_view("sink-gauge.stl")))
        label(heat,"散热试装板示例")
        ui.cooling_cases=actions(heat,("初始条件",lambda:ui.cooling_demo(False)),
                                 ("调整后",lambda:ui.cooling_demo(True)))
        note(heat,"示例只改变散热片总高和输入风量，数值为试算条件。")
        finish()
    register("风冷",heat_inputs)

    def contact_inputs(panel):
        contact,finish=scroll(panel,p)
        label(contact,"导热块与垫片试装")
        ui.contact_check=ttk.Checkbutton(contact,text="启用贴壳导热，保留原壳",variable=ui.vars["contact"])
        ui.contact_check.pack(anchor="w",pady=(p(2),p(4)))
        note(contact,"用热源顶面对照壳内曲面。启用后暂停风冷试算。")
        line(contact,("hot","热源位号"),("drop","允许下移 mm"))
        line(contact,("pt","垫厚 mm"),("ptol","公差 ±mm"))
        line(contact,("pmin","压缩下限 %"),("pmax","压缩上限 %"))
        note(contact,"示例值只用于演示。请按垫片资料、允许装配力和整机尺寸链填写。")
        ui.contact_cut,ui.contact_view=actions(contact,("贴壳剖面",lambda:ui.show_view("section")),
                                      ("试装块 3D",lambda:ui.show_view("contact-gauge.stl")))
        label(contact,"贴壳导热板示例")
        ui.contact_cases=actions(contact,("公差 ±0.1",lambda:ui.pad_demo("0.1")),
                                 ("公差 ±0.26",lambda:ui.pad_demo("0.26")))
        note(contact,"仅试装尺寸。需另验贴合、固定、绝缘、压紧力与实际温升。")
        finish()
    register("贴壳",contact_inputs)

    def frame_inputs(panel):
        frame,finish=scroll(panel,p)
        label(frame,"保留原柱，连接新板孔")
        ui.frame_check=ttk.Checkbutton(frame,text="免改壳支架",variable=ui.vars["frame"])
        ui.frame_check.pack(anchor="w",pady=(p(4),p(4)))
        note(frame,"启用后保留原壳。若板孔和柱位不同，尝试用连梁绕开背面件。")
        line(frame,("drop","允许下移 mm"),("gap","预留 mm"))
        label(frame,"支架禁入区")
        line(frame,("avoid","左下 X，Y，宽，深  ·  mm"))
        note(frame,"按原壳坐标填写。用分号隔开多块，最多 12 块。留空只绕开已知实体。")
        ui.frame_cases=actions(frame,("留排线位",lambda:ui.try_reserve("38,22,11,10")),
                               ("挡住原柱",lambda:ui.try_reserve("21,21,8,8")))
        note(frame,"两个按钮只用于背面凸台圆板示例。手动修改后按下方计算。")
        ui.frame_view=actions(frame,("查看支架 3D",lambda:ui.show_view("frame.stl")),)[0]
        note(frame,"支架为断电试装件。导出含 STL、孔位图和轮廓 DXF。须复核底盖、紧固与受力。")
        finish()
    register("支架",frame_inputs)

    def other_inputs(panel):
        other,finish=scroll(panel,p)
        label(other,"板厚、孔径与复核版次")
        line(other,("base","板底 Z"),("thick","厚度"),("variant","复核版","A","B"))
        line(other,("mount","筛选安装孔直径 mm · 可留空"))
        note(other,"只读板形、OBJ、ZIP 或裸板 STL 按 ±0.05 mm 筛孔。留空不选孔。请逐孔确认用途。")
        label(other,"手动调整")
        line(other,("x","移 X"),("y","移 Y"),("z","移 Z"))
        line(other,("angle","逆时针旋转 °","0","90","180","270"),("drop","允许下移 mm"))
        note(other,"XY 和旋转限按当前坐标。允许下移时加算半程与下限，需复核底盖、焊脚和接口。")
        label(other,"附加模块找位")
        line(other,("length","长"),("width","宽"),("height","高"))
        note(other,"填入三项后，在板顶找空位。固定原有元件。")
        finish()
    register("坐标",other_inputs)

    right=ttk.Frame(body,padding=p(14))
    right.grid(row=0,column=1,sticky="nsew",padx=(p(12),0))
    right.columnconfigure(0,weight=1)
    right.rowconfigure(2,weight=4)
    right.rowconfigure(3,weight=1)
    top=ttk.Frame(right)
    top.grid(row=0,column=0,sticky="ew")
    ui.save_btn=ui.button(top,"导出方案与试件",ui.save,"Action")
    ui.save_btn.pack(side="right")
    ui.stock_return=ui.button(top,"返回原方案",ui.return_to_trial)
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
    ui.fit_tools=ttk.Frame(tools)
    ui.link_buttons={}
    for code,title in (("before","改前"),("assembly","当前"),("cutaway","剖开")):
        btn=ttk.Button(ui.fit_tools,text=title,command=lambda key=code:ui.show_view(key),
                       style="Choice.TButton",cursor="hand2",padding=(p(7),p(5)))
        btn.pack(side="left",padx=(0,p(2)))
        ui.link_buttons[code]=btn
    ui.compare_btn=ui.button(tools,"隔套对比",ui.compare_inventory)
    ui.compare_btn.pack(side="right",padx=(p(6),0))
    ui.fit_view=ttk.Button(tools,text="适合窗口",style="Compact.TButton",command=lambda:ui.navigation.fit())
    ui.fit_view.pack(side="right")
    ui.view_hint=ttk.Label(tools,style="Muted.TLabel",width=1,anchor="w")
    ui.view_hint.pack(side="left",fill="x",expand=True,padx=p(10))
    ui.canvas=tk.Canvas(plot,highlightthickness=0,bg=WASH,width=1,height=1)
    ui.canvas.pack(fill="both",expand=True)
    from .view_controls import Navigation
    ui.navigation=Navigation(ui.canvas,ui,"zoom",ui.repaint,
        enabled=lambda:bool(ui.result),spatial=lambda:ui.view in ui.meshes or ui.view in ui.link_buttons,
        rotate=(ui.select_map,ui.drag_move,ui.end_drag),
        changed=lambda z:ui.fit_view.configure(text=f"{z:.0%}  ·  全图"))
    ui.canvas.bind("<B1-Motion>",ui.drag_move)
    ui.canvas.bind("<ButtonRelease-1>",ui.end_drag)
    ui.canvas.bind("<Double-Button-1>",lambda e:ui.show_view(ui.view))
    ui.canvas.bind("<Configure>",ui.repaint)
    ui.canvas.bind("<Button-1>",ui.select_map)
    ui.tabs=ttk.Notebook(right)
    ui.tabs.bind("<<NotebookTabChanged>>",ui.tab_changed)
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
            widget.bind("<<TreeviewSelect>>",ui.identify_part)
            auto_scrollbar(tab,widget,"horizontal",row=1,column=0)
        else:
            widget=tk.Text(tab,font=(FACE,10),height=2,width=1,wrap="word",bd=0,padx=p(6),pady=p(4),
                           spacing3=p(4),state="disabled")
            ui.details.append(widget)
        widget.grid(row=0,column=0,sticky="nsew")
        auto_scrollbar(tab,widget)
    ui.open_btn.state(["disabled"])
    ui.save_btn.state(["disabled"])
