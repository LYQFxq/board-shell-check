"""Caliper-only selection of total standoff and bare heatsink heights."""
from __future__ import annotations
import tkinter as tk
from tkinter import ttk

from .core import ValidationError
from .prescreen import pair_options,um,HEAT_FIELDS,cooling,surface_change,size_label
from .ui_precheck import button,access,gridbox,note
from .ui_theme import WHITE, WASH, BLUE, MUTED, AMBER, RED, INK, GREEN, SMALL, BOLD

LABELS=(("inner","壳内可用高度 H"),("thickness","板厚 T"),("stack","板上组件总高 A"),
        ("base","芯片、垫片等固定高"),("leg","板背最大突出 P"),("head","内底面至螺钉头顶 B"),
        ("margin","每侧最小预留 M"),("error","每侧总偏差 E"),
        ("stock","基础架高库存"),("washers","可加平垫（选填）"),("sinks","裸散热片库存"))


class CaliperPanel:
    def __init__(self,pg):
        self.pg=pg
        self.mute=False
        self.pair=None
        self.installed=""
        self.valid=True
        self.alternate=None
        self.frame=ttk.Frame(pg.page,padding=pg.p(16))
        self.vars={k:tk.StringVar(self.frame) for k,_ in LABELS}
        for var in self.vars.values():
            var.trace_add("write",self.change)
        self.heat=HeatPanel(pg,self.frame)
        self.showing_heat=False
        self.built=False

    def build(self):
        # Loaded records are validatable and editable without creating all the
        # hidden entries, labels and trees. Reuse the same variables on screen.
        if self.built:
            return
        p=self.pg.p
        self.frame.rowconfigure(0,weight=1)
        self.frame.columnconfigure(2,weight=1)
        entries=ttk.Frame(self.frame)
        entries.grid(row=0,column=0,sticky="ns")
        entries.columnconfigure(1,weight=1,minsize=p(166))
        head=ttk.Frame(entries)
        head.grid(row=0,column=0,columnspan=2,sticky="ew",pady=(0,p(6)))
        ttk.Label(head,text="实量尺寸　mm",style="Subhead.TLabel").pack(side="left")
        button(head,"清空尺寸",self.clear).pack(side="right")
        self.cool_btn=button(head,"散热核对",self.toggle,"Tint")
        self.cool_btn.pack(side="right",padx=p(3))
        self.inputs={}
        for i,(k,text) in enumerate(LABELS,1):
            ttk.Label(entries,text=text).grid(row=i,column=0,sticky="w",pady=p(3),padx=(0,p(10)))
            box=self.inputs[k]=ttk.Entry(entries,textvariable=self.vars[k],width=15)
            box.grid(row=i,column=1,sticky="ew",pady=p(3))
        self.hint=note(entries,"组件总高从板顶量起，留空可反算限高。\n库存用空格隔开，每处可另加一片平垫。")
        self.hint.grid(row=12,column=0,columnspan=2,sticky="ew",pady=(p(10),0))
        self.trybar=ttk.Frame(entries)
        self.trybar.grid(row=13,column=0,columnspan=2,sticky="ew",pady=p(8))
        button(self.trybar,"看原版尺寸",lambda:self.preset(0)).pack(side="left")
        button(self.trybar,"总高加 0.4",lambda:self.preset(1)).pack(side="left",padx=p(4))
        button(self.trybar,"换低头",lambda:self.preset(2)).pack(side="left")
        button(self.trybar,"加垫 0.6",lambda:self.preset(3)).pack(side="left")
        ttk.Separator(self.frame,orient="vertical").grid(row=0,column=1,sticky="ns",padx=p(18))
        self.stock=right=ttk.Frame(self.frame)
        right.grid(row=0,column=2,sticky="nsew")
        right.columnconfigure(0,weight=1)
        right.rowconfigure(2,weight=3)
        right.rowconfigure(4,weight=1)
        self.title=ttk.Label(right,style="Subhead.TLabel",width=1)
        self.title.grid(row=0,column=0,sticky="ew")
        self.desc=note(right)
        self.desc.grid(row=1,column=0,sticky="ew",pady=(p(5),p(10)))
        self.canvas=tk.Canvas(right,bg=WASH,width=1,height=p(155),highlightthickness=0)
        self.canvas.grid(row=2,column=0,sticky="nsew")
        self.canvas.bind("<Configure>",lambda e:self.draw())
        tools=ttk.Frame(right)
        tools.grid(row=3,column=0,sticky="ew",pady=p(6))
        ttk.Label(tools,text="逐档试算",style="Strong.TLabel").pack(side="left")
        self.auto_btn=button(tools,"自动推荐",self.reset_choice)
        self.auto_btn.pack(side="right")
        self.apply_btn=button(tools,"选用此档",self.choose,"Tint")
        self.apply_btn.pack(side="right",padx=p(6))
        self.sink_btn=button(tools,"试用裸片",self.try_sink,"Tint")
        self.sink_btn.pack(side="right")
        box=ttk.Frame(right)
        box.grid(row=4,column=0,sticky="nsew")
        self.grid=gridbox(box,p,[("h","总架高 S",119,False),("lo","板背净距",81,False),
                               ("hi","上方净距",80,False),("cap","组件限高",80,False),
                               ("sinks","可放裸片",120,True),("status","当前总高",104,False)],3)
        self.grid.bind("<<TreeviewSelect>>",self.selection)
        self.grid.bind("<Double-Button-1>",lambda e:self.choose())
        self.why=note(right)
        self.why.grid(row=5,column=0,sticky="ew",pady=(p(6),0))

        self.heat.build(self.frame)
        self.built=True
        self.show_heat(self.showing_heat)

    def toggle(self):
        self.show_heat(not self.showing_heat)

    def show_heat(self,visible):
        self.showing_heat=visible
        if not self.built:
            return
        if visible:
            self.stock.grid_remove()
            self.heat.frame.grid(row=0,column=2,sticky="nsew")
            self.heat.render()
            self.cool_btn.configure(text="返回选件")
            self.pg.say("进排风与表面测温可单独填写。切回选件仍保留本次输入。")
        else:
            self.heat.frame.grid_remove()
            self.stock.grid()
            self.cool_btn.configure(text="散热核对")
            self.pg.say("板背和上方都要留够余量。几何可放下的散热片仍需实测。")

    def values(self):
        d={k:v.get().strip() for k,v in self.vars.items()}
        return d if any(d.values()) else {}

    def set_data(self,d,installed=""):
        self.mute=True
        for k,v in self.vars.items():
            v.set(d.get(k,""))
        self.mute=False
        self.installed=installed if d else ""
        self.render()

    def preset(self,n):
        from .reuse_sheet import practice
        a,b=practice()
        d=dict(a.dims)
        if n>=1:
            d.update(stack="18.2",base="3.9")
        if n>=2:
            d["head"]="1.2"
        if n>=3:
            d.update(b.dims)
        self.set_data(d)
        self.pg.changed()

    def clear(self):
        self.set_data({})
        self.pg.changed()
        self.pg.say("已清空卡尺数据。可直接导出板图，或重新填写尺寸。")

    def change(self,*_):
        if self.mute or self.pg.changing:
            return
        self.installed=""
        self.render()
        self.pg.changed()

    def selected(self):
        row=self.grid.selection()
        if row and self.pair and int(row[0])<len(self.pair.options.rows):
            return self.pair.options.rows[int(row[0])]

    def selection(self,*_):
        row=self.selected()
        self.alternate=None
        if row:
            items=self.pair.by_height[row.height]
            self.alternate=items[0] if items else None
        access(self.apply_btn,bool(row and row.reason in ("待核总高","可试装")))
        access(self.auto_btn,bool(self.installed))
        access(self.sink_btn,self.alternate is not None)
        self.sink_btn.configure(text=f"试用 {self.alternate:g} mm 裸片" if self.alternate is not None else "试用裸片")
        self.draw()

    def choose(self):
        r=self.selected()
        if not r or r.reason not in ("可试装","待核总高"):
            return
        self.installed=f"{r.height:.3f}"
        self.render()
        self.pg.changed()
        self.pg.say("已选用该档。修改尺寸后会按新输入重新推荐。",BLUE)

    def reset_choice(self):
        self.installed=""
        self.render()
        self.pg.changed()

    def try_sink(self):
        r=self.selected()
        if self.alternate is None or not r:
            return
        fixed=um(self.vars["base"].get(),"固定高度")
        self.vars["stack"].set(f"{(fixed+round(self.alternate*1000))/1000:.3f}")
        self.installed=f"{r.height:.3f}"
        self.render()
        self.pg.changed()
        self.pg.say("已按该档可容纳的最高库存裸片与固定高度重算。请继续核对导热与温升。",BLUE)

    def render(self):
        data=self.values()
        self.pair=None
        self.valid=True
        try:
            if data:
                self.pair=pair_options(data,self.installed)
        except ValueError as exc:
            self.valid=False
            problem=str(exc)
        if not self.built:
            return
        self.grid.delete(*self.grid.get_children())
        if self.pg.demo_mode:
            self.trybar.grid()
        else:
            self.trybar.grid_remove()
        self.title.configure(text="先量壳内高度，再试手头零件",foreground=INK)
        self.desc.configure(text="从内底面向上架高，S 增大时，板背更宽裕，上方空间变小。",foreground=MUTED)
        self.why.configure(text="上方净距 = H − T − S − A − E　　板背净距 = S − P − B − E。两侧都要达到 M。")
        if not self.valid:
            self.title.configure(text="尺寸尚不完整",foreground=AMBER)
            self.desc.configure(text=problem,foreground=RED)
        if self.pair is None:
            self.selection()
            return
        pair=self.pair
        opts=pair.options
        c=pair.chosen
        text=[]
        if opts.high is None:
            title=(f"架高 {c.height:g} mm　组件最高 {c.capacity:g} mm" if c else "库存中没有可容纳组件的架高")
            color=BLUE if c else AMBER
            text.append(f"架高至少 {opts.low:g} mm。总高未填，当前只反算空间。")
        elif opts.low>opts.high:
            title=f"单换隔套无解　还差 {opts.low-opts.high:.3f} mm"
            color=RED
            text.append(f"要求架高 ≥ {opts.low:g} mm 且 ≤ {opts.high:g} mm。")
        elif not c:
            title="空间允许，库存无合适档位"
            color=AMBER
            text.append(f"可用总架高 {opts.low:g} 至 {opts.high:g} mm。请核对其他库存。")
        else:
            title=("已选" if self.installed else "建议试装")+f" {c.height:g} mm　上下最小净距 {min(c.top,c.bottom):g} mm"
            color=GREEN
            text.append(f"总架高范围 {opts.low:g} 至 {opts.high:g} mm。")
        if pair.limit is not None and c:
            text.append(f"该档裸片限高 {pair.limit:g} mm。" if pair.limit>=0 else "固定件已超出可用高度。")
        if pair.max_head is not None:
            if pair.max_head>=0:
                text.append(("该档" if c else "理论")+"头顶高度 ≤ "+f"{pair.max_head:g} mm。")
            else:
                text.append("即使去掉头高仍不足。")
        if pair.min_inner is not None and not c:
            text.append(f"按现有突出量，内高至少 {pair.min_inner:g} mm。")
        self.title.configure(text=title,foreground=color)
        self.desc.configure(text="".join(text))
        focus=0
        for i,row in enumerate(opts.rows):
            mark="ok" if row.reason=="可试装" else "blue" if row.reason=="待核总高" else "bad"
            if row==c:
                focus=i
            items=" / ".join(f"{h:g}" for h in pair.by_height[row.height]) or "—"
            self.grid.insert("","end",iid=str(i),values=(size_label(row),f"{row.bottom:g}",
                "待量" if row.top is None else f"{row.top:g}",f"{row.capacity:g}",items,
                row.reason+(" · 选" if row==c else "")),tags=(mark,))
        self.grid.selection_set(str(focus))
        self.grid.see(str(focus))
        self.why.configure(text="总架高为基础件或基础件加一片平垫。选行预览，点「选用此档」确认。裸片另扣固定高，仍需测温。")
        self.selection()

    def draw(self):
        c,p=self.canvas,self.pg.p
        c.delete("all")
        w,h=c.winfo_width(),c.winfo_height()
        if w<p(220) or h<p(84):
            return
        r=self.selected()
        if r:
            v=self.values()
            H,T,P,B=(float(v[k]) for k in ("inner","thickness","leg","head"))
            S=r.height
            A=float(v["stack"]) if v["stack"] else max(0,r.capacity)
            fixed=float(v["base"] or "0")
        else:
            H,T,P,B,S,A,fixed=26,1.6,3,1.4,6,14,3
        extent=max(H,S+T+A,B,.1)
        floor=min(0,S-P)
        scale=(h-p(60 if h>p(115) else 48))/(extent-floor)
        y=lambda value:h-p(25)-(value-floor)*scale
        height=lambda x:max(p(1),x*scale)
        left,right=w*.29,w*.7
        def shape(x,u,b,t,color,stroke="",**kwargs):
            if t>b:
                c.create_rectangle(x,y(t),u,y(t)+height(t-b),fill=color,outline=stroke,**kwargs)
        def label(x,z,tx,ty,text,color=INK):
            ahead=tx>x
            elbow=(right+p(12) if ahead else left-p(12))
            c.create_line(x,y(z),elbow,y(z),tx,ty,fill=MUTED)
            c.create_text(tx+(p(5) if ahead else -p(5)),ty,text=text,font=SMALL,fill=color,
                          anchor="w" if ahead else "e")
        def mm(n):
            return f"  {n:g}" if r else ""
        top_line,mid,bottom_line=max(p(14),.16*h),.51*h,min(h-p(14),.83*h)
        c.create_rectangle(left,y(H)-p(7),right,y(H),fill="#425a71",outline="")
        c.create_rectangle(left,y(0),right,y(0)+p(7),fill="#425a71",outline="")
        c.create_line(left,y(H),left,y(0),fill="#8699ac",width=p(2))
        for x in (w*.345,w*.641):
            shape(x-p(9),x+p(9),0,S,"#b6c7d5","#68839b")
        shape(w*.455,w*.495,0,B,"#8a7553")
        shape(w*.462,w*.488,S-P,S,"#b47730")
        shape(w*.311,w*.68,S,S+T,"#21755e")
        shape(w*.421,w*.586,S+T,S+T+min(A,fixed),"#293c50")
        z=S+T+min(A,fixed)
        peak=S+T+A
        color="#477ea8" if peak<=H else RED
        if r and r.top is None:
            shape(w*.411,w*.596,z,peak,"#deeaf5",BLUE,dash=(3,2))
        elif peak>z:
            shape(w*.411,w*.596,z,z+(peak-z)*.2,color)
            for i in range(8):
                x=w*(.411+i*.0245)
                shape(x,x+w*.013,z,peak,color)
        if B>S-P:
            shape(w*.455,w*.495,S-P,B,RED)
        tx=w*.248
        label(left,H,tx,top_line,"内高 H"+mm(H))
        label(w*.317,S+T*.5,tx,mid,"板厚 T"+mm(T))
        label(w*.344,S*.5,tx,bottom_line,"架高 S"+mm(S),BLUE)
        tx=w*.744
        label(w*.596,peak,tx,top_line,("组件限高" if r and r.top is None else "组件 A")+mm(A),color)
        label(w*.486,S-P,tx,mid,"板背 P"+mm(P))
        label(w*.493,B,tx,bottom_line,"头顶 B"+mm(B))
        if h>p(115):
            text=(f"本行预览　{r.height:g} mm" if r else "测量位置示意")
            c.create_text(w*.5,p(10),text=text,fill=BLUE if r else MUTED,font=SMALL)


class HeatPanel:
    """Optional air calculation and a separately identified measurement at one point."""
    def __init__(self,pg,parent):
        self.pg=pg
        self.valid=True
        self.mute=False
        self.vars={k:tk.StringVar(parent) for k in HEAT_FIELDS}
        for var in self.vars.values():
            var.trace_add("write",self.change)
        self.value=None
        self.frame=None

    def build(self,parent):
        p=self.pg.p
        self.frame=frame=ttk.Frame(parent)
        for k in range(3):
            frame.columnconfigure(k,weight=1,uniform="heat")
        title=ttk.Frame(frame)
        title.grid(row=0,column=0,columnspan=3,sticky="ew",pady=(0,p(6)))
        ttk.Label(title,text="有进排风，先核风量",style="Subhead.TLabel").pack(side="left")
        button(title,"清空散热",self.clear).pack(side="right")
        for n,(k,text) in enumerate(HEAT_FIELDS.items()):
            row=1 if n<3 else 7
            space=(0,p(8) if n%3!=2 else 0)
            ttk.Label(frame,text=text,style="Muted.TLabel").grid(
                row=row,column=n%3,sticky="w",padx=space,pady=p(3))
            ttk.Entry(frame,width=8,textvariable=self.vars[k]).grid(row=row+1,column=n%3,sticky="ew",padx=space)
        self.result=note(frame,"","Strong.TLabel")
        self.result.grid(row=3,column=0,columnspan=3,sticky="ew",pady=(p(12),p(4)))
        note(frame,"仅用于有明确进排风的机壳。可先不填风量，测量时用装机后的有效风量。"
             "空气温升估算无法推断芯片温度。").grid(row=4,column=0,columnspan=3,sticky="ew")
        ttk.Separator(frame).grid(row=5,column=0,columnspan=3,sticky="ew",pady=p(16))
        ttk.Label(frame,text="表面测温，密闭盒也能记",style="Subhead.TLabel").grid(
            row=6,column=0,columnspan=3,sticky="w",pady=(0,p(6)))
        self.measured=note(frame,"","Strong.TLabel")
        self.measured.grid(row=9,column=0,columnspan=3,sticky="ew",pady=(p(12),p(4)))
        note(frame,"同一时刻记录环境与表面温度，如「上盖中心 8 W 30 分」。设为原版后再填当前值。"
             "两版须同一测点、负载和时长，单次读数不能证明已热稳定。").grid(
                 row=10,column=0,columnspan=3,sticky="ew")

    def values(self):
        return {k:v.get().strip() for k,v in self.vars.items() if v.get().strip()}

    def set_data(self,data):
        self.mute=True
        for k,var in self.vars.items():
            var.set(data.get(k,""))
        self.mute=False
        self.render()

    def change(self,*_):
        if self.mute or self.pg.changing:
            return
        self.render()
        self.pg.changed()

    def clear(self):
        self.set_data({})
        self.pg.changed()

    def render(self):
        self.value=None
        self.valid=True
        data=self.values()
        try:
            self.value=cooling(data)
        except ValidationError:
            self.valid=False
        if self.frame is None:
            return
        self.result.configure(text="填发热量和允许空气温升，即可反算风量。",foreground=MUTED)
        self.measured.configure(text="表面温升等于表面温度减环境温度。",foreground=MUTED)

        def section(label,keys):
            try:
                return cooling({k:data[k] for k in keys if k in data})
            except ValidationError as exc:
                self.valid=False
                label.configure(text=str(exc),foreground=RED)
                return None

        air=section(self.result,("watts","rise","flow"))
        surface=section(self.measured,("point","ambient","surface"))
        if air:
            self.result.configure(text=air.ventilation(),foreground=RED if air.air["status"]=="short" else BLUE)
        if surface:
            c=self.value or surface
            old=self.pg.original
            aligned=old and old.shell==self.pg.shell.get().strip()
            delta=surface_change(cooling(old.thermal) if aligned else None,self.value)
            msg=f"表面温升 {c.surface_rise:g} K。"
            if delta is not None:
                msg+=f"当前减原版 {delta:+g} K。"
            elif old and self.valid:
                msg+="两版缺同壳、同测点及同工况的读数，未作差。"
            self.measured.configure(text=msg,foreground=BLUE)
