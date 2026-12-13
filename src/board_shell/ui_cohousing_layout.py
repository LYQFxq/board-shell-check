"""Layout and orthographic comparison of a single front-wall design."""
import tkinter as tk
from tkinter import ttk

from .shared import LOCKS
from .shared_view import number
from .ui_theme import (GROUND, WHITE, INK, MUTED, BLUE, RED, GREEN, WASH, LINE,
                       BLUE_BG, GREEN_BG, RED_BG, FACE, fitted_label)


def _button(w,parent,text,action,style="TButton"):
    b = ttk.Button(parent,text=text,command=action,style=style,cursor="hand2")
    w.controls.append(b)
    return b


def _input(w,block,key,title):
    row = ttk.Frame(block)
    row.pack(fill="x",pady=w.app._px(2))
    name = w.names[key] = tk.StringVar(w.top)
    b = _button(w,row,title,lambda:w.choose(key),"Compact.TButton")
    b.configure(width=7)
    b.pack(side="left",padx=(0,w.app._px(6)))
    if key in ("A","B","assembly","shell"):
        w.source_buttons.append(b)
    fitted_label(w.app,row,name,width=214).pack(side="left",fill="x",expand=True)


def _sidebar(w,body):
    px = w.app._px
    side = ttk.Frame(body,padding=px(14))
    side.grid(row=0,column=0,sticky="nsew",padx=(0,px(12)))
    title = ttk.Frame(side)
    title.pack(fill="x")
    ttk.Label(title,text="01　同基准输入",style="Section.TLabel").pack(side="left")
    _button(w,title,"恢复样例",lambda:w.select_case(w.default),"Ghost.TButton").pack(side="right")
    w.source_buttons = []
    _input(w,side,"case","案例")
    row = ttk.Frame(side)
    row.pack(fill="x",pady=px(2))
    ttk.Label(row,text="改版键",style="Muted.TLabel",width=9).pack(side="left")
    w.variant_box = ttk.Combobox(row,state="readonly",textvariable=w.variant,width=13)
    w.controls.append(w.variant_box)
    w.variant_box.pack(side="left",fill="x",expand=True)
    for key,caption in (("A","A 原板"),("B","B 改板"),("shell","壳 STL"),("assembly","装配"),("cli","EDA")):
        _input(w,side,key,caption)
    ttk.Label(side,text="offset 平移案例　·　rotate 旋转反例",style="Caption.TLabel").pack(anchor="w",pady=(px(3),0))
    ttk.Separator(side).pack(fill="x",pady=px(10))
    ttk.Label(side,text="02　壳体限制　/　mm",style="Section.TLabel").pack(anchor="w")
    grid = ttk.Frame(side)
    grid.pack(fill="x",pady=(px(6),px(8)))
    for col,(label,var) in enumerate((("每侧附加预留",w.extra),("窗宽上限，可空",w.cap))):
        grid.columnconfigure(col,weight=1,uniform="fields")
        pad = (px(5) if col else 0,0 if col else px(5))
        ttk.Label(grid,text=label,style="Muted.TLabel").grid(row=0,column=col,padx=pad,sticky="w")
        box = ttk.Entry(grid,textvariable=var,width=10,font=(FACE,10))
        box.grid(row=1,column=col,padx=pad,pady=(px(3),0),sticky="ew")
        w.controls.append(box)
    for key,title in LOCKS.items():
        row = ttk.Frame(side)
        row.pack(fill="x",pady=px(1))
        b = ttk.Radiobutton(row,variable=w.lock,value=key,text=title,cursor="hand2")
        b.pack(side="left",anchor="w")
        w.controls.append(b)
        w.choices[key] = ttk.Label(row,style="Muted.TLabel",text="待计算")
        w.choices[key].pack(side="right")
    w.read_button = _button(w,side,"读取两版并求解",w.run,"Primary.TButton")
    w.read_button.pack(side="bottom",fill="x",pady=(px(8),0))


def _preview(w,body):
    px = w.app._px
    right = ttk.Frame(body,padding=px(16))
    right.grid(row=0,column=1,sticky="nsew")
    right.columnconfigure(0,weight=1)
    right.rowconfigure(3,weight=1)
    ttk.Label(right,text="03　变更影响　/　统一壳体坐标 X",style="Section.TLabel").grid(row=0,sticky="w")
    fitted_label(w.app,right,w.diff,style="Strong.TLabel",width=620).grid(row=1,sticky="ew",pady=(px(5),px(8)))
    w.head = ttk.Label(right,textvariable=w.summary,style="Result.TLabel")
    w.head.grid(row=2,sticky="w",pady=(0,px(8)))
    w.plot = tk.Canvas(right,width=px(390),height=px(165),bg=WASH,highlightthickness=0)
    w.plot.grid(row=3,sticky="nsew")
    w.plot.bind("<Configure>",lambda _:draw(w))
    fitted_label(w.app,right,w.reverse,style="Blue.TLabel",width=620).grid(row=4,sticky="ew",pady=(px(9),px(4)))
    w.explanation = ttk.Label(right,textvariable=w.detail,font=(FACE,10),justify="left",anchor="nw",
                              wraplength=px(604),width=1)
    w.explanation.grid(row=5,sticky="ew",pady=(0,px(6)))
    w.explanation.bind("<Configure>",lambda e:w.explanation.configure(wraplength=max(px(480),e.width-px(2))))
    ttk.Separator(right).grid(row=6,sticky="ew",pady=(px(3),px(7)))
    ttk.Label(right,text="04　复核明细　/　选定的前窗",style="Section.TLabel").grid(row=7,sticky="w")
    frame = ttk.Frame(right)
    frame.grid(row=8,sticky="ew",pady=(px(6),0))
    w.matrix = []
    for col,text in enumerate(("阶段","安装孔","板框","高度","筋位","前窗","结论")):
        frame.columnconfigure(col,weight=1,uniform="table")
        ttk.Label(frame,text=text,style="Wash.TLabel",anchor="center",padding=(0,px(4))).grid(row=0,column=col,sticky="ew")
    for row,label in enumerate(("原窗 A","原窗 B","改后 A","改后 B"),1):
        cols = []
        for col in range(7):
            cell = tk.Label(frame,text=label if not col else "—",anchor="center",bg=WHITE,
                            fg=INK,pady=px(4),bd=0,font=(FACE,9))
            cell.grid(row=row,column=col,sticky="ew",padx=1,pady=1)
            if col:
                cols.append(cell)
        w.matrix.append(cols)


def build(w):
    px = w.app._px
    top = w.top
    top.configure(bg=GROUND)
    header = ttk.Frame(top,style="Nav.TFrame",padding=(px(16),px(10)))
    header.pack(fill="x")
    if w.app.brand is not None:
        ttk.Label(header,image=w.app.brand,style="Nav.TLabel").pack(side="left",padx=(0,px(9)))
    ttk.Label(header,text="共壳设计",style="Title.TLabel").pack(side="left")
    ttk.Label(header,text="两版 PCB　/　一款直壁壳　/　前窗试件",style="Subtitle.TLabel").pack(side="left",padx=px(14))
    _button(w,header,"返回单板",w.close,"Nav.TButton").pack(side="right")
    _button(w,header,"基准与配对",w.bindings,"Nav.TButton").pack(side="right",padx=(0,px(8)))
    ttk.Label(header,text="本地只读工程　·　静态几何",style="Version.TLabel").pack(side="right",padx=px(14))
    foot = ttk.Frame(top,padding=(px(13),px(9)))
    foot.pack(side="bottom",fill="x")
    w.save_button = _button(w,foot,"导出方案与试件",w.save,"Action.TButton")
    w.open_button = _button(w,foot,"查看评审",w.show)
    w.dir_button = _button(w,foot,"结果目录",lambda:w.show(True))
    for b in (w.save_button,w.open_button,w.dir_button,_button(w,foot,"导出位置",lambda:w.choose("folder"),"Ghost.TButton")):
        b.pack(side="right",padx=(px(6),0))
    fitted_label(w.app,foot,w.status,style="File.TLabel",width=580).pack(side="left",fill="x",expand=True)
    w.meter = ttk.Progressbar(top,mode="indeterminate",length=100)
    w.meter.pack(side="bottom",fill="x")
    body = ttk.Frame(top,style="Ground.TFrame",padding=px(12))
    body.pack(fill="both",expand=True)
    body.columnconfigure(0,minsize=px(342))
    body.columnconfigure(1,weight=1)
    body.rowconfigure(0,weight=1)
    _sidebar(w,body)
    _preview(w,body)
    top.bind("<Control-Return>",lambda _:w.read_button.invoke())


def display(w):
    result = w.result
    ok = result and result["status"]=="pass"
    w.head.configure(foreground=(GREEN if ok else RED) if result else INK)
    w.save_button.configure(text="导出诊断" if result and not ok else "导出方案与试件")
    w.explanation.configure(foreground=RED if result and not ok else INK)
    for key,label in w.choices.items():
        candidate = result["limits"]["solutions"][key] if result else None
        text = "待计算"
        color = MUTED
        if candidate:
            valid = candidate["feasible"]
            text = number(candidate["width_mm"])+" mm" if valid else "开口受限"
            color = BLUE if valid else RED
        label.configure(text=text,foreground=color)
    for (phase,key),row in zip((("before","A"),("before","B"),("after","A"),("after","B")),w.matrix):
        d = result[phase].get(key) if result else None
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
        cells = [count(holes),("通过",True) if d["outline_passed"] else ("越界",False),
                 count(heights),state(local),state(a["port_rows"][0]["status"]),state(d["status"])]
        for cell,(text,good) in zip(row,cells):
            cell.configure(text=text,fg=MUTED if good is None else (GREEN if good else RED),
                           bg=WHITE if good is None else (GREEN_BG if good else RED_BG))
    draw(w)


def draw(w):
    c = w.plot
    px = w.app._px
    c.delete("all")
    width,height = c.winfo_width(),c.winfo_height()
    if width<=1:
        width,height = px(620),px(196)
    def text(x,y,value,fg=INK,anchor="w",strong=False):
        c.create_text(x,y,text=value,fill=fg,font=(FACE,9,"bold" if strong else "normal"),anchor=anchor)
    if not w.result:
        for col in range(px(14),width,px(25)):
            c.create_line(col,0,col,height,fill="#e6eef6")
        text(width/2,height/2-px(12),"选定两版工程和同一壳体，读取后比较前窗",BLUE,"center",True)
        text(width/2,height/2+px(14),"保持安装基准　·　联动校核　·　局部试打",MUTED,"center")
        return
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
