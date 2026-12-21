"""Live, reversible fan-system design page. Changes affect only the current plan."""
from copy import deepcopy
from math import ceil
import tkinter as tk
from tkinter import filedialog, ttk

from .ui_lifetime import watch
from .layout_project import make_plan
from .ui_navigation import back_link, choice
from .ui_module_editor import fmt
from .module_library import val
from .thermal import (FLAGS, FILTERS, estimate, read_fan_csv, advice, comparison,
                      loss_advice, speed_advice, upper_limit)
from .thermal_view import (COLORS, axes, series, value, curve_labels, flow_track, flow_label, visible_paths)
from .ui_icons import decorate
from .ui_theme import BLUE, MUTED, AMBER, RED, INK, BORDER, FACE, WHITE, DIGITS, UNIT, LATIN, LINE


class ThermalPage:
    def __init__(self,owner):
        self.owner,self.px=owner,owner.px
        self.dual=owner.scene["kind"]=="dual"
        cooling=owner.report["cooling"]
        fan=next(r for r in owner.rows if r["id"]==cooling["fan"])
        self.part=deepcopy(owner.parts[fan["part"]])
        self.vent=cooling
        self.cap=cooling["opening_mm2"]
        self.values={}
        self.entries={}
        self.result=None
        self.draft=None
        p=self.px
        self.frame=root=ttk.Frame(owner.top,style="Ground.TFrame")
        root.pack(fill="both",expand=True)
        nav=ttk.Frame(root,style="Nav.TFrame",padding=(p(16),p(8)))
        nav.pack(fill="x")
        back_link(self,nav,owner.cancel_editor,p)
        ttk.Label(nav,text="风阻与温升",style="Title.TLabel").pack(side="left",padx=(0,p(15)))
        self.save_button=ttk.Button(nav,text="应用到方案",style="Action.TButton",command=self.apply)
        decorate(self.save_button,"check",p,WHITE)
        self.save_button.pack(side="right")
        self.import_button=ttk.Button(nav,text="导入风扇曲线 CSV",style="Nav.TButton",command=self.import_csv)
        decorate(self.import_button,"open",p,WHITE)
        self.import_button.pack(side="right",padx=p(8))
        ttk.Label(nav,text=f'{fan["id"]}   /   {self.part["name"]}   ·   原曲线自由风量 {cooling["free_air_m3h"]:g} m³/h',
                  style="Version.TLabel").pack(side="left")
        self.status=ttk.Label(root,style="Status.TLabel",width=4)
        self.status.pack(side="bottom",fill="x",padx=p(18),pady=p(7))
        self.status.bind("<Configure>",lambda e:self.status.configure(wraplength=max(200,e.width-p(8))))
        body=ttk.Frame(root,style="Ground.TFrame",padding=(p(12),p(12),p(12),0))
        body.pack(fill="both",expand=True)
        left=ttk.Frame(body,padding=(p(16),p(8)))
        left.pack(side="left",fill="y",padx=(0,p(12)))
        left.columnconfigure(1,weight=1)
        row=0
        def heading(text):
            nonlocal row
            ttk.Label(left,text=text,style="Section.TLabel").grid(row=row,column=0,columnspan=2,sticky="w",pady=(p(6),p(4)))
            row+=1
        def field(k,label,num):
            nonlocal row
            var=self.values[k]=tk.StringVar(root,str(num) if k=="media" else fmt([num]))
            ttk.Label(left,text=label,style="Sheet.TLabel",width=15).grid(row=row,column=0,sticky="w")
            entry=(ttk.Combobox(left,state="readonly",textvariable=var,values=[t[0] for t in FILTERS.values()],width=14)
                   if k=="media" else ttk.Entry(left,width=12,textvariable=var,font=DIGITS,justify="right"))
            entry.grid(row=row,column=1,sticky="ew",pady=p(1))
            self.entries[k]=entry
            row+=1

        s=cooling.get("thermal",{}).get("settings",dict(ambient_c=25,area_mm2=900,media="none",factor=1.,
                ref_m3h=6,loss_pa=6,loss_pa_b=6,watts_b=cooling["watts"]))
        heading("01    工况与目标")
        field("watts","A 热负荷  W" if self.dual else "热负荷  W",cooling["watts"])
        if self.dual:
            field("watts_b","B 热负荷  W",s["watts_b"])
        field("rise","允许温升  K",cooling["rise"])
        field("ambient_c","进风温度  °C",s["ambient_c"])
        field("speed_pct","转速比  %",s.get("speed_pct",100))
        speed=ttk.Frame(left)
        speed.grid(row=row,columnspan=2,sticky="ew",pady=p(2))
        self.speed_buttons={}
        for pct,txt in [(100,"原曲线 100%"),(85,"低速试算 85%")]:
            btn=ttk.Button(speed,text=txt,style="Compact.TButton",
                           command=lambda n=pct:self.values["speed_pct"].set(str(n)))
            btn.pack(side="left",expand=True,fill="x",padx=p(1))
            self.speed_buttons[pct]=btn
        row+=1
        heading("02    外置滤棉")
        field("media","滤材型号",FILTERS[s["media"]][0])
        field("area_mm2","有效面积  mm²",s["area_mm2"])
        field("factor","压降倍率  ×",s["factor"])
        self.size_button=ttk.Button(left,text="按温升目标反推面积",style="Tint.TButton",command=self.resize_filter)
        self.size_button.grid(row=row,columnspan=2,sticky="ew",pady=p(3))
        row+=1
        if self.cap is not None:
            self.cap_button=ttk.Button(left,text=f"取图纸开窗上限   {self.cap:.1f} mm²",style="Compact.TButton",
                                       command=self.use_openings)
            self.cap_button.grid(row=row,columnspan=2,sticky="ew")
            row+=1
        heading("03    其余风阻  ·  不含滤棉")
        field("ref_m3h","参考流量  m³/h",s["ref_m3h"])
        field("loss_pa","A 压降  Pa" if self.dual else "参考压降  Pa",s["loss_pa"])
        if self.dual:
            field("loss_pa_b","B 压降  Pa",s["loss_pa_b"])
        self.import_button.bind("<Enter>",lambda e:self.note("CSV 表头 flow_m3h,pressure_pa，需含两端，电子表格另存为 UTF-8。导入只改变当前方案同型号风扇。"))
        self.import_button.bind("<Leave>",self.refresh)
        right=ttk.Frame(body,padding=(p(16),p(10)))
        right.pack(fill="both",expand=True)
        head=ttk.Frame(right)
        head.pack(fill="x")
        ttk.Label(head,style="Section.TLabel",text="装机工作点与需求风量  /  估算").pack(side="left")
        self.verdict=ttk.Label(head,style="Strong.TLabel")
        self.verdict.pack(side="right")
        self.cards=[None]*(2 if self.dual else 1)
        self.foot=ttk.Label(right,style="Muted.TLabel",width=6)
        self.foot.pack(side="bottom",fill="x",pady=(p(8),0))
        self.foot.bind("<Configure>",lambda e:self.foot.configure(wraplength=max(160,e.width-p(6))))
        self.compare_bar=bar=ttk.Frame(right)
        bar.pack(side="bottom",fill="x",pady=(p(6),0))
        ttk.Label(bar,style="Strong.TLabel",text="同面积温升  ·  K").pack(side="left",padx=(0,p(6)))
        self.variant_buttons={}
        for key in ("150","350","500"):
            btn=ttk.Button(bar,style="Compact.TButton",command=lambda k=key:self.values["media"].set(FILTERS[k][0]))
            btn.pack(side="left",expand=True,fill="x",padx=p(2))
            self.variant_buttons[key]=btn
        for i in reversed(range(len(self.cards))):
            band=ttk.Frame(right,style="Wash.TFrame",padding=(p(12),p(7)))
            band.pack(side="bottom",fill="x",pady=(p(6),0))
            strip=ttk.Frame(band,style="Wash.TFrame")
            strip.pack(fill="x")
            title=ttk.Label(strip,style="Hint.TLabel",font=(FACE,10,"bold"),foreground=INK,width=3)
            flag=ttk.Label(strip,style="Hint.TLabel",font=(FACE,10,"bold"))
            flag.pack(side="right")
            title.pack(side="left",fill="x",expand=True)
            title.bind("<Configure>",lambda e,t=title:t.configure(wraplength=max(180,e.width-p(4))))
            details=ttk.Label(band,style="Hint.TLabel",width=2)
            details.pack(fill="x",pady=(p(3),0))
            details.bind("<Configure>",lambda e,t=details:t.configure(wraplength=max(160,e.width-p(4))))
            self.cards[i]=(title,flag,details)
        self.chart=tk.Canvas(right,bg=WHITE,height=p(100),width=p(200),highlightthickness=0)
        self.chart.pack(fill="both",expand=True,pady=(p(6),0))
        self.chart.bind("<Configure>",self.plot)
        for variable in self.values.values():
            watch(self.frame, variable, self.refresh)
        self.refresh()
        self.entries["watts"].focus_set()

    def note(self,text,color=MUTED):
        self.status.configure(text=text,foreground=color)

    def import_csv(self):
        filename=filedialog.askopenfilename(parent=self.owner.top,title="导入风扇曲线 · flow_m3h,pressure_pa",
                                             filetypes=[("UTF-8 逗号分隔","*.csv")])
        if filename:
            self.load_curve(filename)

    def load_curve(self,filename):
        try:
            points=read_fan_csv(filename,self.part["free_air_m3h"])
        except (OSError,ValueError) as exc:
            self.note(f"未替换原曲线。{exc}",RED)
            return
        self.part.update(pq=points,pq_source=f'用户导入的 {len(points)} 点风扇曲线。请另存型号、供电与测量依据。')
        self.values["speed_pct"].set("100")
        self.note("新曲线已载入草案，转速比重置为 100%。应用后只更新当前方案中的同型号元件。",BLUE)

    def use_openings(self):
        from math import floor
        self.values["area_mm2"].set(str(floor(self.cap*1000)/1000))
        self.note("按全部进风框毛开口之和计算上限。实际有效面积需扣除压边、支撑和遮挡。",AMBER)

    def resize_filter(self):
        if not self.result or not self.result["cases"]:
            return
        areas=[r["min_area_mm2"] for r in self.result["cases"]]
        if all(areas):
            if self.cap is not None and ceil(max(areas))>self.cap:
                self.note(f"按目标至少需要 {ceil(max(areas))} mm²，开窗合计仅 {self.cap:.1f} mm²。请增大进风窗、降低风阻或更换风扇。",RED)
                return
            self.values["area_mm2"].set(str(ceil(max(areas))))
            self.note("已按最不利版本向上取整。此面积不含余量，需核对框架、积尘和实际可用开孔。",AMBER)

    def refresh(self,*args):
        self.result=self.draft=None
        for pct,btn in self.speed_buttons.items():
            choice(btn,False)
        self.size_button.state(["disabled"])
        self.save_button.state(["disabled"])
        for key,btn in self.variant_buttons.items():
            btn.state(["disabled"])
            btn.configure(text="P15/"+key+"   —")
            choice(btn,False)
        for title,flag,details in self.cards:
            title.configure(text="")
            flag.configure(text="")
            details.configure(text="")
        self.foot.configure(text="")
        try:
            values={k:v.get().strip() for k,v in self.values.items()}
            media=next(k for k,(name,*_) in FILTERS.items() if values["media"]==name)
            values["media"]=media
            if self.cap is not None:
                self.cap_button.state(["disabled" if media=="none" else "!disabled"])
            for key in ("area_mm2","factor"):
                self.entries[key].state(["disabled" if media=="none" else "!disabled"])
            if media=="none":
                values.update(factor=1,area_mm2=self.vent["area_mm2"])
            watts=val(values.pop("watts"),"热负荷 W",.01,100000)
            rise=val(values.pop("rise"),"允许温升 K",.1,100)
            result=estimate(self.part,values,watts,rise,self.dual,self.cap)
            self.result=result
            self.draft=dict(fan=self.vent["fan"],depth=self.vent["depth"],watts=watts,rise=rise,system=result["settings"])
        except (ValueError,StopIteration) as exc:
            self.verdict.configure(text="请核对输入",foreground=RED)
            self.note(str(exc) or "请重新选择滤棉。",RED)
            self.plot()
            return
        cases=result["cases"]
        flag=result["status"]
        pct=result["settings"]["speed_pct"]
        if pct in self.speed_buttons:
            choice(self.speed_buttons[pct],True)
        tone=lambda s:RED if s=="short" else (BLUE if s=="estimate" else AMBER)
        self.verdict.configure(text=FLAGS[flag],foreground=tone(flag))
        if flag=="opening":
            self.note(f"有效面积超过图纸上限 {self.cap:.1f} mm²。请减小有效面积或回排布页增加进风框。",RED)
            self.plot()
            return
        if not cases:
            self.note("风量上限不能代替风扇曲线。需导入同型号、同电压的曲线，或从「内置案例」载入散热案例。",AMBER)
            self.plot()
            return
        self.save_button.state(["!disabled"])
        if result["slow_risk"] and flag=="estimate":
            self.verdict.configure(text="当前有余量  ·  "+"、".join(result["slow_boards"])+" 在 85% 转速超温",foreground=AMBER)
        for key,group in comparison(result,rise).items():
            btn=self.variant_buttons[key]
            btn.state(["!disabled"])
            line="   ".join((k+" " if self.dual else "")+value(dt) for k,dt in group.items())
            btn.configure(text=f"P15/{key}    {line}")
            choice(btn, media==key)
        if all(r["min_area_mm2"] for r in cases):
            self.size_button.state(["!disabled"])
        for row,(headline,tag,detail) in zip(cases,self.cards):
            key=row["board"]
            geom=self.vent["projection_pct"][key]
            headline.configure(text=f'{key}   {row["watts"]:g} W     需 {value(row["required_m3h"],3)}    装机 {value(row["flow_m3h"],3)}    '
                                    f'{flow_label(row)} m³/h     温升 {value(row["rise_k"])} K')
            tag.configure(text=FLAGS[row["status"]],foreground=tone(row["status"]))
            if row["flow_m3h"] is None:
                detail.configure(text="面速将超过 2.5 m/s。请增大有效面积或补充滤棉压降数据。")
            else:
                v="" if media=="none" else f'   面速 {row["velocity_ms"]:.2f} m/s'+("（超标称）" if row["over_rated"] else "")
                margin=value(abs(row["margin_k"])).lstrip("+")
                label="超目标" if row["margin_k"]<0 else "温升余量"
                alt=row["comparison"]
                temp=(FLAGS[alt["status"]] if alt["status"] in ("outside","extrapolated") else
                      f'{alt["rise_k"]:.2f} K'+("（超温）" if alt["status"]=="short" else ""))
                capacity=("低速段需补测" if row["status"]=="extrapolated" else f'热负荷上限 {upper_limit(row["max_watts"])} W')
                detail.configure(text=f'静压 {row["pressure_pa"]:.1f} Pa（滤棉 {row["filter_pa"]:.1f} + 其余 {row["path_pa"]:.1f}）{v}   投影 {geom:.2f}%\n'
                                 f'排风 {row["exhaust_c"]:.1f} °C   {label} {margin} K   ·   {advice(row)}   ·   {loss_advice(row)}\n'
                                 f'{capacity}   ·   {speed_advice(row)}   ·   对照 {alt["speed_pct"]:g}% 转速 {temp}')
        ports="   ".join(f'{o["id"]} {o["area_mm2"]:.0f} mm² / 投影 {max(o["projection_pct"].values()):.1f}%' for o in self.vent["intakes"][:3])
        self.foot.configure(text=(ports or "未绑定进风框，图纸面积未核")+"   ·   风量差按原值计算，投影仅示占位，回流与热点待测。\n"+result["source"])
        self.note("按同风扇相似定律估算，转速比与 PWM 占空比不同。热负荷保持输入值。低转速能否稳定运行、实际风量和温升需实测。")
        if not self.owner.report["passed"]:
            self.note("当前仍有机械冲突。此处只比较热工况，返回后请先完成排位。",AMBER)
        elif any(r["status"]=="extrapolated" for r in cases):
            self.note("面速低于 0.5 m/s，图线连接到原点仅供参考，请补充低速段实测。",AMBER)
        elif result["slow_risk"] and flag=="estimate":
            self.note("低速对照超温。点「低速试算 85%」看工作点与热负荷上限。转速比与 PWM 占空比不同。",AMBER)
        elif flag=="border":
            self.note("剩余温升裕量不足 0.5 K。压降或功耗增加时可能超限，请提高裕量并安排实测。",AMBER)
        self.plot()

    def plot(self,*args):
        c,p=self.chart,self.px
        c.delete("all")
        w,h=c.winfo_width(),c.winfo_height()
        if w<p(210) or h<p(90):
            return
        def text(x,y,word,anchor="center",color=MUTED,font=(FACE,9),tag="label"):
            c.create_text(x,y,anchor=anchor,text=word,fill=color,font=font,tags=(tag,))
        data=self.result
        if not data or not data["cases"]:
            text(w/2,h/2,"输入有效参数后显示曲线" if not data else "外贴有效面积超过开窗上限" if data["status"]=="opening" else "需要同型号风扇的静压曲线")
            return
        X,Y=axes(data)
        tracks=h>=p(148)
        count=len(data["cases"])
        L,R,T=p(44),w-p(50),p(32)
        B=h-p(28+count*20 if tracks else 28)
        x=lambda q:L+(R-L)*q/X[-1]
        y=lambda pressure:B-(B-T)*pressure/Y[-1]
        text(0,p(11),"Pa","w",font=(LATIN,9))
        text(w-p(2),B+p(14),"m³/h","e",font=(LATIN,9))
        for i,label in enumerate(curve_labels(data)):
            xx=L+p(108)*i
            options=dict(dash=(p(6),p(4))) if i==2 else {}
            c.create_line(xx,p(11),xx+p(22),p(11),fill=COLORS[i],width=p(2),**options)
            text(xx+p(28),p(11),label,"w",INK,tag="curve_label")
        if tracks and w>=p(535):
            text(R,p(11),"竖线为需求   圆点为装机风量","e")
        for n in X:
            c.create_line(x(n),T,x(n),B,fill=BORDER)
            text(x(n),B+p(14),f"{n:g}",font=UNIT)
        for i,n in enumerate(Y):
            if i and i<len(Y)-1 and (B-T)/(len(Y)-1)<p(18) and i%2:
                continue
            c.create_line(L,y(n),R,y(n),fill=BORDER)
            text(L-p(7),y(n),f"{n:g}","e",font=UNIT)
        for i,(color,pts,mark) in enumerate(series(data,Y[-1])):
            options=dict(dash=(p(6),p(4))) if i==2 else {}
            c.create_line(*[a for q,dp in pts for a in (x(q),y(dp))],width=p(2),fill=color,tags=("curve",),**options)
            if mark:
                u,v,r=x(mark[0]),y(mark[1]),p(5) if i==1 else p(4)
                c.create_line(u,v,u,B,fill=color,dash=(p(4),p(3)))
                c.create_oval(u-r,v-r,u+r,v+r,outline=WHITE,width=p(1),fill=color,tags=("intersection",))
        if tracks:
            for i,row in enumerate(data["cases"]):
                demand,actual,_=flow_track(row)
                cy=B+p(36+i*20)
                color=COLORS[min(i+1,len(visible_paths(data)))]
                text(L-p(7),cy,row["board"],"e",INK)
                c.create_line(L,cy,R,cy,fill=LINE)
                if actual is not None:
                    u,r=x(actual),p(4)
                    c.create_line(L,cy,u,cy,fill=color,width=p(2))
                    c.create_oval(u-r,cy-r,u+r,cy+r,fill=color,outline=WHITE,tags=("actual",))
                if demand is not None:
                    u=x(demand)
                    c.create_line(u,cy-p(7),u,cy+p(7),fill=INK,width=p(2),tags=("demand",))
                else:
                    text(R+p(4),cy,"超范围","w",AMBER,tag="off_scale")

    def apply(self):
        self.refresh()
        if not self.result or not self.result["cases"]:
            return
        w=self.owner
        if not w.guard():
            self.note(w.status.get(),RED)
            return
        try:
            p=w.plan
            lib={**w.parts,self.part["id"]:self.part}
            plan=make_plan(w.scene,lib,w.rows,p["rules"],p["step"],self.draft,w.base,p.get("reuse"))
        except (OSError,ValueError) as exc:
            self.note(str(exc),RED)
            return
        w.cancel_editor()
        if plan!=p:
            options=w.options if "system" in p["cooling"] else []
            w.record()
            w.options=options
            w.set_plan(plan)
            for i,opt in enumerate(options):
                if opt["placements"]==w.rows:
                    w.show_option(i)
                    break
        w.notebook.select(w.air)
        w.note("已应用热工况。导出复核包可保存曲线、两项压降和温升估算。",BLUE)
