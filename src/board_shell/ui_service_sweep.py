"""B-only, fixed-shell position scan. Preview never changes the current design."""
import threading
import tkinter as tk
from tkinter import ttk

from .ui_lifetime import watch
from .curve_fit import STATES
from .service import LABEL
from .service_sweep import scan
from .ui_service_form import button,line,label,tag,entry
from .ui_theme import BLUE,FACE,INK,MUTED,WHITE,RED,GREEN,AMBER,WASH

TRACKS=(("original","改版前参考窗"),("reference","共壳方案窗"),("static","本体与壳"),
        ("shell","通道与壳"),("body","本体与邻件"),("peer","通道与邻件"),("overall","当前壳综合"))
COLORS={"clear":"#258171","blocked":"#bd4247","unknown":"#8d98a6","touch":"#bd721b",
        "tight":"#c17b25","outside":"#7a8797","hit":"#bd4247","inside":"#bd4247",None:"#d6e0ec"}


def limits_text(runs):
    if runs is None:
        return "无参考"
    if not runs:
        return "无满足点"
    def fmt(r):
        return f"{r[0]:+g}" if r[0]==r[1] else f"{r[0]:+g} 至 {r[1]:+g}"
    return fmt(runs[0])+(" 等 "+str(len(runs))+" 段" if len(runs)>1 else "")


def controls(w):
    p=w.px
    w.sweep_btn=button(w,w.head,"试移范围",lambda:w.switch("sweep"),"Compact","right")
    w.sleft=left=ttk.Frame(w.left)
    w.sright=right=ttk.Frame(w.right)
    w.trace=w.trace_limits=w.cancel_scan=None
    w.point=0
    w.scan_active=False
    w.sweep_parameters=[]
    w.axis_text=tk.StringVar(w.top)
    w.at_point=tk.StringVar(w.top)
    w.scan_info=tk.StringVar(w.top)
    tag(left,w.axis_text,"Section",pady=p(8))
    label(left,"相对 B 版工程位置　·　mm",anchor="w",pady=p(4))
    for k,default in (("起点","-3"),("终点","2"),("步长","0.1")):
        f=line(left,p(4))
        ttk.Label(f,text=k,width=8,style="Muted.TLabel").pack(side="left")
        v=tk.StringVar(w.top,default)
        w.sweep_parameters.append(v)
        entry(w,f,v).bind("<Return>",lambda e:w.start_scan())
        watch(w.page, v, w.limits_changed)
    f=line(left,p(5))
    w.scan_start=button(w,f,"重新反查",w.start_scan,"Tint",grow=True)
    w.scan_stop=button(w,f,"停止",w.stop_scan,"Compact")
    label(left,"只算采样点，最多 101 个位置",anchor="w",pady=p(2))
    ttk.Separator(left).pack(fill="x",pady=p(10))
    label(left,"所选位置",style="Section",anchor="w",pady=p(3))
    w.pos_text=tk.StringVar(w.top)
    tag(left,w.pos_text,"Blue",pady=p(8))
    f=line(left,p(3))
    w.prev_btn=button(w,f,"上一档",lambda:w.select_sample(w.point-1),grow=True)
    w.next_btn=button(w,f,"下一档",lambda:w.select_sample(w.point+1),grow=True)
    w.apply_sample=button(w,line(left,p(6)),"带回原壳试算",w.use_sample,"Action",grow=True)
    label(left,"只修改试移量。开口需重新试开。",anchor="w",pady=p(2))
    tag(right,w.scan_info,"Strong",pady=p(6))
    w.chart=cv=tk.Canvas(right,bg=WASH,width=1,height=1,highlightthickness=0,takefocus=True)
    cv.pack(fill="both",expand=True,pady=p(3))
    cv.bind("<Configure>",lambda e:w.paint_sweep())
    cv.bind("<Button-1>",w.click_sample)
    cv.bind("<B1-Motion>",w.click_sample)
    cv.bind("<Left>",lambda e:w.select_sample(w.point-1))
    cv.bind("<Right>",lambda e:w.select_sample(w.point+1))
    f=line(right,p(5))
    for text,code in (("满足","clear"),("贴面或余量不足","tight"),("干涉","blocked"),("待核或无依据",None)):
        tk.Label(f,text="■",bg=WHITE,fg=COLORS[code],font=(FACE,10)).pack(side="left")
        label(f,text,side="left",padx=(0,p(10)))
    w.gauge_info=ttk.Label(right,textvariable=w.at_point,width=2,anchor="w",justify="left",style="Strong.TLabel")
    w.gauge_info.pack(fill="x",pady=p(5))
    w.gauge_info.bind("<Configure>",lambda e:w.gauge_info.configure(wraplength=max(220,e.width-p(4))))
    label(right,"参考窗只作投影对比。综合行按当前壳、邻件和已知包络判断，未复核针脚与布线。",anchor="w",pady=p(4))


class Range:
    def range_sync(self,ready,has_b):
        self.scan_stop.state(["!disabled" if self.scan_active and self.busy else "disabled"])
        if not (ready and has_b and self.result and not self.zdirty):
            self.sweep_btn.state(["disabled"])
        if not (ready and self.trace):
            for b in (self.apply_sample,self.prev_btn,self.next_btn):
                b.state(["disabled"])
        elif self.trace:
            if self.point==0:
                self.prev_btn.state(["disabled"])
            if self.point==len(self.trace["samples"])-1:
                self.next_btn.state(["disabled"])

    def show_range(self):
        self.sleft.pack(fill="both",expand=True)
        self.sright.pack(fill="both",expand=True)
        self.axis_text.set("B 版沿 "+self.result["axes"][0]+" 试移")
        if self.trace:
            self.select_sample(self.point)
        else:
            self.start_scan()

    def clear_trace(self):
        self.trace=self.trace_limits=None
        self.at_point.set("")
        self.pos_text.set("等待反查")
        self.scan_info.set("选择一档，检查哪项条件最先不满足")
        self.chart.delete("all")

    def limits_changed(self,*_):
        if not self.active or self.busy or self.syncing:
            return
        self.clear_trace()
        self.headline.set("B 版试移预览")
        self.detail.set("范围尚未复算，原设计保留。")
        self.paths=None
        self.sync()
        self.note("范围已改变，请重新反查。")

    def stop_scan(self):
        if self.cancel_scan:
            self.cancel_scan.set()

    def start_scan(self):
        if self.busy or not self.result or self.tab!="sweep":
            return
        self.clear_trace()
        self.headline.set("B 版试移预览")
        self.detail.set("正在反查，原设计保留。")
        self.scan_active=True
        self.cancel_scan=threading.Event()
        limits=tuple(x.get() for x in self.sweep_parameters)
        ref=self.result["ref"]
        settings=self.result["settings"]
        dynamic=self.job and self.job.proposal
        model=self.job.proposal.window if dynamic else self.study
        def compute():
            self.verify_source()
            return scan(model,ref,*limits,cancelled=self.cancel_scan.is_set,**settings)
        def loaded(data):
            self.trace=data
            self.trace_limits=[float(s) for s in limits]
            if self.paths and self.trace_limits!=self.saved_manifest.get("sweep"):
                self.paths=None
            self.point=min(range(len(data["samples"])),key=lambda i:abs(data["samples"][i]["delta"]-settings["move_b"]))
            self.select_sample(self.point)
            self.note("点选图中任意一档查看。点击带回后回到原壳，不会沿用旧的开窗结论。")
        self.run(compute,loaded,"固定当前壳体，逐档检查 B 版位置、通道和同版邻件…")

    def select_sample(self,i):
        if self.busy or not self.trace:
            return
        data=self.trace
        rows=data["samples"]
        self.point=max(0,min(len(rows)-1,i))
        row=rows[self.point]
        self.pos_text.set(f'{row["delta"]:+g} mm　·　'+("试移" if row["hypothesis"] else "工程位置"))
        current=self.result["settings"]["move_b"]
        self.headline.set(f'试移预览　{row["delta"]:+g} mm')
        self.detail.set(f'当前方案　B 版 {current:+g} mm　/　{self.base_headline}　/　带回后才改动试移量')
        label="固定开窗副本" if self.job and self.job.proposal else "固定原壳"
        self.scan_info.set(f'{label}　/　{len(rows)} 个位置　/　B 版 {data["ref"]}　·　右列为满足条件的采样点范围 mm')
        msg=[f'本体与壳 {STATES[row["static"]]}',f'通道与壳 {LABEL[row["shell"]]}']
        if row["conflicts"]:
            msg.append("本体遇到 "+"、".join(row["conflicts"]))
        if row["peers"]:
            msg.append("通道遇到 "+"、".join(row["peers"])+" "+LABEL[row["peer"]])
        if row["mounting"] in ("overhang","outside"):
            msg.append("核对板边")
        for board in row.get("board_fit",()):
            if board["state"]!="clear":
                msg.append("板框"+STATES[board["state"]])
        margin=[]
        for name,key in (("旧窗","original"),("共壳窗","reference")):
            n=row[key+"_margin"]
            if n is not None:
                text=f"{n:.8f}" if row[key]=="tight" and abs(n-data["required_mm"])<.005 else f"{n:.3f}"
                margin.append(f"{name}余量 {text} mm")
        self.at_point.set("　".join(msg)+("\n"+"　".join(margin) if margin else ""))
        self.sync()
        self.paint_sweep()

    def use_sample(self):
        if not self.busy and self.trace:
            delta=self.trace["samples"][self.point]["delta"]
            self.switch("check")
            self.board="B"
            self.v["move"].set(str(delta))
            self.check()

    def click_sample(self,e):
        if not self.trace or self.busy:
            return
        self.chart.focus_set()
        a=self.px(106)
        width=max(1,self.chart.winfo_width()-self.px(244))
        self.select_sample(int((e.x-a)/width*len(self.trace["samples"])))

    def paint_sweep(self):
        if not self.active or self.tab!="sweep":
            return
        cv,p=self.chart,self.px
        cv.delete("all")
        width,height=cv.winfo_width(),cv.winfo_height()
        if not self.trace or width<p(345) or height<p(150):
            return
        rows=self.trace["samples"]
        a=p(106)
        span=width-p(244)
        cell=span/len(rows)
        top=p(37)
        size=(height-p(72))/len(TRACKS)
        font=(FACE,9)
        first,mid,last=(rows[i]["delta"] for i in (0,len(rows)//2,-1))
        for x,v,anchor in ((a,first,"w"),(a+span,last,"e")):
            cv.create_text(x,height-p(18),anchor=anchor,text=f"{v:+g}",fill=MUTED,font=font)
        if span>p(240) and len(rows)>2:
            cv.create_text(a+span/2,height-p(18),text="按档位显示  /  mm",fill=MUTED,font=font)
        cv.create_text(a-p(9),height-p(18),anchor="e",text="相对位移",fill=MUTED,font=font)
        cv.create_text(a+span+p(10),p(18),anchor="w",text="满足范围",fill=MUTED,font=font)
        for j,(key,title) in enumerate(TRACKS):
            y=top+size*(j+.5)
            half=min(p(15),size*.34)
            cv.create_text(a-p(9),y,anchor="e",text=title,fill=INK,font=font)
            cv.create_text(a+span+p(10),y,anchor="w",text=limits_text(self.trace["runs"][key]),fill=INK,font=font)
            for i,r in enumerate(rows):
                x=a+i*cell
                cv.create_rectangle(x,y-half,x+cell-(1 if cell>3 else 0),y+half,
                                    fill=COLORS[r[key]],outline="")
        x=a+(self.point+.5)*cell
        cv.create_line(x,top-p(6),x,height-p(32),width=p(2),fill=INK)
        cv.create_text(min(a+span-p(17),max(x,a+p(17))),p(18),text=f'{rows[self.point]["delta"]:+g}',
                       font=(FACE,10,"bold"),fill=BLUE)
