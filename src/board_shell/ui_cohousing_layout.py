"""Layout and orthographic comparison of a single front-wall design."""
import tkinter as tk
from tkinter import ttk

from .shared import LOCKS
from .ui_icons import decorate
from .ui_theme import DIGITS
from .ui_navigation import back_link, choice, row_label
from .ui_cohousing_plot import idle, elevations, local_plot
from .joint_clearance import joint_state
from .ui_cohousing_split import controls
from .shared_view import number
from .ui_theme import (WHITE, INK, MUTED, BLUE, RED, GREEN, WASH, LINE,
                       BLUE_BG, GREEN_BG, RED_BG, FACE, fitted_label)


def _button(w,parent,text,action,style="TButton"):
    b = ttk.Button(parent,text=text,command=action,style=style,cursor="hand2")
    glyph={"读取两版并求解":"inspect","基准与配对":"settings","导出方案与试件":"export"}.get(text)
    if glyph:
        decorate(b,glyph,w.app._px,WHITE)
    w.controls.append(b)
    return b


def _input(w,block,key,title):
    row = ttk.Frame(block)
    row.pack(fill="x",pady=w.app._px(1))
    name = w.names[key] = tk.StringVar(w.top)
    b = _button(w,row,title,lambda:w.choose(key),"Compact.TButton")
    b.configure(width=7)
    b.pack(side="left",padx=(0,w.app._px(6)))
    if key in ("A","B","assembly","shell"):
        w.source_buttons.append(b)
    fitted_label(w.app,row,name,style="Sheet.TLabel",width=238).pack(side="left",fill="x",expand=True)


def _sidebar(w,body):
    px = w.app._px
    side = w.side = ttk.Frame(body,padding=(px(12),px(8)))
    side.grid(row=0,column=0,sticky="nsew",padx=(0,px(12)))
    title = ttk.Frame(side)
    title.pack(fill="x")
    ttk.Label(title,text="01　同基准输入",style="Section.TLabel").pack(side="left")
    _button(w,title,"恢复样例",lambda:w.select_case(w.default),"Ghost.TButton").pack(side="right")
    w.next_variant_button = _button(w,title,"下一工况",w.next_variant,"Compact.TButton")
    w.next_variant_button.pack(side="right",padx=px(2))
    w.source_buttons = []
    _input(w,side,"case","案例")
    row = ttk.Frame(side)
    row.pack(fill="x",pady=px(2))
    ttk.Label(row,text="工况",style="Strong.TLabel",width=8).pack(side="left")
    w.variant_box = ttk.Combobox(row,state="readonly",textvariable=w.variant_name,width=14,font=(FACE,10))
    w.variant_box.bind("<<ComboboxSelected>>",w.pick_variant)
    w.controls.append(w.variant_box)
    w.variant_box.pack(side="left",fill="x",expand=True)
    for key,caption in (("A","A 原板"),("B","B 改板"),("shell","壳 STL"),("assembly","装配"),("cli","EDA")):
        _input(w,side,key,caption)
    ttk.Label(side,text="切换工况将重置输入文件和限制",style="Muted.TLabel").pack(anchor="w",pady=(px(3),0))
    ttk.Frame(side,style="Rule.TFrame",height=px(1)).pack(fill="x",pady=px(8))
    ttk.Label(side,text="02　壳体限制　/　mm",style="Section.TLabel").pack(anchor="w")
    grid = ttk.Frame(side)
    grid.pack(fill="x",pady=(px(4),px(4)))
    w.entries = []
    for col,(label,var) in enumerate((("每侧附加预留",w.extra),("窗宽上限，可空",w.cap))):
        grid.columnconfigure(col,weight=1,uniform="fields")
        pad = (px(5) if col else 0,0 if col else px(5))
        ttk.Label(grid,text=label,style="Muted.TLabel").grid(row=0,column=col,padx=pad,sticky="w")
        box = ttk.Entry(grid,textvariable=var,width=10,font=DIGITS,justify="right")
        box.grid(row=1,column=col,padx=pad,pady=(px(3),0),sticky="ew")
        w.controls.append(box)
        w.entries.append(box)
    w.radios = {}
    w.lock_rows = {}
    for key,title in LOCKS.items():
        row = ttk.Frame(side)
        row.pack(fill="x",pady=px(1))
        w.lock_rows[key] = row
        b = ttk.Radiobutton(row,variable=w.lock,value=key,text=title,cursor="hand2")
        b.pack(side="left",anchor="w")
        w.controls.append(b)
        w.radios[key] = b
        w.choices[key] = ttk.Label(row,style="Sheet.TLabel",text="待计算",cursor="hand2")
        w.choices[key].pack(side="right")
        for target in (row,w.choices[key]):
            target.bind("<Button-1>",lambda _evt,button=b:button.invoke())
    w.read_button = _button(w,side,"读取两版并求解",w.run,"Primary.TButton")
    w.read_button.pack(side="bottom",fill="x",pady=(px(8),0))
    w.small_info = ttk.Frame(side,style="Wash.TFrame",padding=px(5))
    w.small_summary = ttk.Label(w.small_info,textvariable=w.summary,style="Hint.TLabel",font=(FACE,10,"bold"))
    w.small_summary.pack(anchor="w")
    w.small_detail = fitted_label(w.app,w.small_info,w.detail,style="Hint.TLabel",width=610)
    w.small_detail.pack(fill="x")


def _preview(w,body):
    px = w.app._px
    right = w.review = ttk.Frame(body,padding=px(16))
    right.grid(row=0,column=1,sticky="nsew")
    right.columnconfigure(0,weight=1)
    right.rowconfigure(3,weight=1)
    band = ttk.Frame(right)
    band.grid(row=0,column=0,sticky="ew",pady=(0,px(2)))
    ttk.Label(band,text="03　变更影响",style="Section.TLabel").pack(side="left")
    w.tabs = {}
    for key,name in (("local","局部净距"),("ranges","范围对比"),("B","B 版前窗"),("A","A 版前窗")):
        w.tabs[key] = _button(w,band,name,lambda mode=key:w.select_view(mode),"Idle.TButton")
        w.tabs[key].pack(side="right",padx=(px(5),0))
    fitted_label(w.app,right,w.diff,style="Strong.TLabel",width=620).grid(row=1,sticky="ew",pady=(px(3),px(5)))
    w.head = ttk.Label(right,textvariable=w.summary,style="Result.TLabel")
    w.head.grid(row=2,sticky="w",pady=(0,px(7)))
    w.plot = tk.Canvas(right,width=px(390),height=px(135),bg=WASH,highlightthickness=0)
    w.plot.grid(row=3,sticky="nsew")
    w.plot.bind("<Configure>",lambda _:draw(w))
    from .view_controls import Navigation
    w.plot_view=None
    w.navigation=Navigation(w.plot,w,None,lambda:draw(w),enabled=lambda:bool(w.result and not w.busy))
    w.binding_panel = ttk.Frame(right,style="Wash.TFrame",padding=px(7))
    w.binding_textbox = tk.Text(w.binding_panel,wrap="char",width=15,height=3,bg=WASH,fg=INK,font=(FACE,10),
                                padx=px(7),pady=px(4),relief="flat",highlightthickness=0,spacing3=px(2))
    bar = ttk.Scrollbar(w.binding_panel,command=w.binding_textbox.yview)
    w.binding_textbox.config(yscrollcommand=bar.set)
    bar.pack(side="right",fill="y")
    w.binding_textbox.pack(fill="both",expand=True)
    fitted_label(w.app,right,w.reverse,style="Blue.TLabel",width=620).grid(row=4,sticky="ew",pady=(px(9),px(4)))
    w.explanation = ttk.Label(right,textvariable=w.detail,font=(FACE,10),justify="left",anchor="nw",
                              wraplength=px(604),width=1)
    w.explanation.grid(row=5,sticky="ew",pady=(0,px(6)))
    w.explanation.bind("<Configure>",lambda e:w.explanation.configure(wraplength=max(px(480),e.width-px(2))))
    ttk.Frame(right,style="Rule.TFrame",height=px(1)).grid(row=6,sticky="ew",pady=(px(4),px(8)))
    meta = ttk.Frame(right)
    meta.grid(row=7,sticky="ew")
    ttk.Label(meta,text="04　复核明细",style="Section.TLabel").pack(side="left")
    w.find_button = _button(w,meta,"定位问题   F8",w.next_problem,"Compact.TButton")
    w.find_button.pack(side="right")
    ttk.Label(meta,text="点筋位看净距，点前窗看开口",style="Muted.TLabel").pack(side="right",padx=px(9))
    frame = ttk.Frame(right)
    frame.grid(row=8,sticky="ew",pady=(px(6),0))
    w.matrix = []
    w.row_names = []
    for col,text in enumerate(("阶段","安装孔","板框","高度","筋位","前窗","结论")):
        frame.columnconfigure(col,weight=1,uniform="table")
        ttk.Label(frame,text=text,style="Wash.TLabel",anchor="center",padding=(0,px(4))).grid(row=0,column=col,sticky="ew")
    for row,label in enumerate(("原窗 A","原窗 B","候选 A","候选 B"),1):
        cols = []
        for col in range(7):
            cell = tk.Label(frame,text=label if not col else "—",anchor="center",bg=WHITE,
                            fg=INK,pady=px(3),bd=0,font=(FACE,10))
            cell.grid(row=row,column=col,sticky="ew",padx=1,pady=1)
            cell.bind("<Button-1>",lambda _e,index=row-1,j=col:w.inspect_row(index,j))
            if col:
                cols.append(cell)
            else:
                w.row_names.append(cell)
        w.matrix.append(cols)


def build(w):
    px = w.app._px
    top = w.page
    header = ttk.Frame(top,style="Nav.TFrame")
    header.pack(fill="x")
    back_link(w,header,w.close,px)
    if w.app.brand is not None:
        ttk.Label(header,image=w.app.brand,style="Nav.TLabel").pack(side="left",padx=(0,px(9)))
    ttk.Label(header,text="共壳设计",style="Title.TLabel").pack(side="left")
    foot = ttk.Frame(top,padding=(px(12),px(8)))
    controls(w,header,foot)
    w.subtitle = ttk.Label(header,text="两版 PCB　/　一款直壁壳　/　前窗试件",style="Subtitle.TLabel")
    w.subtitle.pack(side="left",padx=px(14))
    w.binding_button = _button(w,header,"基准与配对",w.bindings,"Nav.TButton")
    w.binding_button.pack(side="right",padx=(0,px(8)))
    w.bench_button = _button(w,header,"装配复核",w.bench_study,"Nav.TButton")
    w.bench_button.pack(side="right",padx=(0,px(8)))
    w.pin_button = ttk.Button(header,text="临时置顶",command=w.toggle_pin,style="Nav.TButton",cursor="hand2")
    w.pin_button.pack(side="right",padx=(0,px(8)))
    w.tagline = ttk.Label(header,text="只读工程　·　静态几何",style="Version.TLabel")
    w.tagline.pack(side="right",padx=px(10))
    foot.pack(side="bottom",fill="x")
    w.save_button = _button(w,foot,"导出方案与试件",w.save,"Action.TButton")
    w.open_button = _button(w,foot,"查看评审",w.show)
    w.dir_button = _button(w,foot,"结果目录",lambda:w.show(True))
    w.print_button = _button(w,foot,"选孔试打",w.print_study,"Tint.TButton")
    w.layout_button = _button(w,foot,"元件排布",w.layout_study,"Tint.TButton")
    w.service_button = _button(w,foot,"检查通道",w.service_study,"Tint.TButton")
    for b in (w.save_button,w.service_button,w.print_button,w.layout_button,w.open_button,w.dir_button,_button(w,foot,"导出位置",lambda:w.choose("folder"),"Ghost.TButton")):
        b.pack(side="right",padx=(px(6),0))
    w.file_status = fitted_label(w.app,foot,w.status,style="File.TLabel",width=580)
    w.file_status.pack(side="left",fill="x",expand=True)
    w.meter = ttk.Progressbar(top,mode="indeterminate",length=100)
    body = w.body = ttk.Frame(top,style="Ground.TFrame",padding=px(12))
    body.pack(fill="both",expand=True)
    body.columnconfigure(0,minsize=px(355))
    body.columnconfigure(1,weight=1)
    body.rowconfigure(0,weight=1)
    _sidebar(w,body)
    _preview(w,body)


def display(w):
    result = w.result
    ok = result and result["status"]=="pass"
    blocked = result and not ok
    color = (GREEN if ok else RED) if result else INK
    w.head.configure(foreground=color)
    w.small_summary.configure(foreground=color)
    reading = w.busy and w.action=="read"
    saving = w.busy and w.action=="save"
    w.read_button.configure(text="正在读取…" if reading else ("重新读取两版" if w.pair else "读取两版并求解"))
    w.save_button.configure(text="正在导出…" if saving else ("导出诊断" if blocked else "导出方案与试件"))
    w.explanation.configure(foreground=RED if blocked or w.summary.get()=="等待修正" else INK)
    if w.busy and not w.meter.winfo_manager():
        w.meter.pack(side="bottom",fill="x",before=w.body)
    elif not w.busy:
        w.meter.pack_forget()
    for key,button in w.tabs.items():
        choice(button, key==w.view, "Idle.TButton")
        button.state(["disabled"] if w.busy or not result else ["!disabled"])
    if w.view=="bindings":
        w.binding_button.configure(text="返回图示")
        w.plot.grid_remove()
        w.binding_panel.grid(row=3,column=0,sticky="nsew")
        t = w.binding_textbox
        t.configure(state="normal")
        t.delete("1.0","end")
        t.insert("1.0",w.binding_text())
        t.configure(state="disabled")
    else:
        w.binding_button.configure(text="基准与配对")
        w.binding_panel.grid_remove()
        w.plot.grid()
    problems = bool(result and (result["local_basis"] in ("missing","conflict") or
                    any(not d["passed"] for phase in ("before","after") for d in result[phase].values())))
    w.find_button.state(["!disabled"] if problems and not w.busy else ["disabled"])
    for key,label in w.choices.items():
        candidate = result["limits"]["solutions"][key] if result else None
        text = "待计算"
        color = MUTED
        if candidate:
            valid = candidate["feasible"]
            text = number(candidate["width_mm"])+" mm" if valid else "开口受限"
            delta = w.shortage(candidate)
            if delta:
                text = "超上限 "+number(delta,6)+" mm"
            color = BLUE if valid else RED
        chosen = key==w.lock.get()
        w.lock_rows[key].configure(style="Tint.TFrame" if chosen else "TFrame",cursor="hand2")
        w.radios[key].configure(style="JointSelected.TRadiobutton" if chosen else "Joint.TRadiobutton")
        label.configure(text=text,foreground=color,background=BLUE_BG if chosen else WHITE)
    for index,row in enumerate(w.matrix):
        phase = "before" if index<2 else "after"
        key = "AB"[index%2]
        d = result[phase].get(key) if result else None
        clicked = d and w.selection==index
        for cell in [w.row_names[index],*row]:
            cell.configure(cursor="hand2" if d and not w.busy else "")
        row_label(w.row_names[index], clicked, w.app._px)
        if not d:
            for cell in row:
                cell.configure(text="—",fg=MUTED,bg=WHITE)
            continue
        a = d["assembly"]
        holes = d["rows"]
        heights = a["height_rows"]
        local = a.get("obstacle_check",{}).get("status","not-configured")
        if result["local_basis"]=="confirmed-none":
            local = "confirmed-none"
        def count(items):
            n = sum(h["passed"] for h in items)
            return f"{n} / {len(items)}", n==len(items) and bool(items)
        def state(item):
            return {"pass":("通过",True),"fail":("异常",False),"not-configured":("未设",None),
                    "confirmed-none":("已声明无",None)}.get(item,("待核",False))
        missing = result["local_basis"] in ("missing","conflict")
        overall = joint_state(d,result["local_basis"])
        cells = [count(holes),("通过",True) if d["outline_passed"] else ("越界",False),
                 count(heights),state("unknown" if missing else local),state(a["port_rows"][0]["status"]),state(overall)]
        for cell,(text,good) in zip(row,cells):
            cell.configure(text=text,fg=MUTED if good is None else (GREEN if good else RED),
                           bg=WHITE if good is None else (GREEN_BG if good else RED_BG))
    draw(w)


def draw(w):
    # Both comparison panes use the same affine view transform.
    nav=getattr(w,"navigation",None)
    identity=(id(w.result),w.view)
    if nav and w.plot_view!=identity:
        nav.clear()
        w.plot_view=identity
    _draw(w)
    if nav and w.result:
        cv=w.plot
        if nav.value!=1.:
            cv.scale("all",*nav.center(),nav.value,nav.value)
        cv.move("all",*nav.offset)


def _draw(w):
    c = w.plot
    px = w.app._px
    c.delete("all")
    if w.view=="bindings":
        return
    if not w.result:
        return idle(w)
    if w.view in ("A","B"):
        return elevations(w)
    if w.view=="local":
        return local_plot(w)
    width,height = c.winfo_width(),c.winfo_height()
    if width<=1:
        width,height = px(620),px(196)
    def text(x,y,value,fg=INK,anchor="w",strong=False):
        c.create_text(x,y,text=value,fill=fg,font=(FACE,9,"bold" if strong else "normal"),anchor=anchor)

    r = w.result
    limits = r["limits"]
    old = limits["original"]
    data = [("原前窗",old[0],old[2],WHITE,INK)]
    gap = limits["required_mm"]
    for key in ("A","B"):
        port = limits["boards"][key]["port"]
        u,_,v,_ = port["envelope_uz_mm"]
        if port["orientation_passed"]:
            data.append((key+" 含预留",u-gap,v+gap,BLUE_BG,BLUE))
        else:
            data.append((key+" 朝向异常",None,None,RED_BG,RED))
    new = r["selected"]["window"]
    if new:
        data.append(("候选窗",new[0],new[2],GREEN_BG if r["status"]=="pass" else RED_BG,
                     GREEN if r["status"]=="pass" else RED))
    x0,x1 = px(92),width-px(92)
    low = min(i[1] for i in data if i[1] is not None)-.4
    high = max(i[2] for i in data if i[2] is not None)+.4
    def x(value):
        return x0+(x1-x0)*(value-low)/(high-low)
    step = (height-px(32))/len(data)
    for index,(title,a,b,bg,fg) in enumerate(data):
        y = step*(index+.5)+px(6)
        text(px(10),y,title,fg,strong=True)
        if a is None:
            text(x0,y,"请先检查接口方向和凹入深度",RED)
            continue
        half = min(step*.34,px(14))
        c.create_rectangle(x(a),y-half,x(b),y+half,fill=bg,outline=fg,width=px(1))
        if x(b)-x(a)>px(120):
            text((x(a)+x(b))/2,y,number(a,4)+"  —  "+number(b,4),fg,"center")
        text(width-px(11),y,number(b-a)+" mm",fg,"e")
    for edge in (old[0],old[2]):
        c.create_line(x(edge),px(6),x(edge),height-px(25),fill=LINE,dash=(4,3))
    text(px(10),height-px(13),f'基准虚线为原开口两侧。每侧净距 {number(limits["base_mm"])} + {number(limits["reserve_mm"])} = {number(gap)} mm',MUTED)
