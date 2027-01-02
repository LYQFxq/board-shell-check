"""Compare two sets of measurements or two computed sets of printable parts."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, filedialog

from .core import ValidationError
from .reuse_sheet import BILLABLE, compare, tally, retain_plan, same_name_notice
from .precheck_report import costs, summary
from .trial_reuse import COLUMNS, NOTE, diff, from_file, kit_line, selected, totals
from .ui_theme import INK, BLUE, GREEN, AMBER, RED, MUTED, FACE
from .ui_precheck import button, gridbox, note, access, short


def _describe(doc):
    if not doc:
        return "未设置"
    board=doc.plate.name if doc.plate else "仅卡尺" if doc.dims else "仅散热"
    from .prescreen import pair_options
    pair=pair_options(doc.dims,doc.installed) if doc.dims else None
    h=(f"{pair.chosen.height:g} mm" if pair and pair.chosen else "待量")
    stamp=f" [{doc.plate.digest[:8]}]" if doc.plate and doc.plate.digest else ""
    return f"{short(doc.shell,18)}　{short(board,24)}{stamp}　{len(doc.spots)} 个支点　总架高 {h}"


class ReusePanel:
    def __init__(self,pg):
        self.pg=pg
        self.rows=[]
        self.quotes={}
        p=pg.p
        self.frame=frame=ttk.Frame(pg.page,padding=(p(20),p(14)))
        frame.columnconfigure(0,weight=1)
        frame.rowconfigure(5,weight=1)
        header=ttk.Frame(frame)
        header.grid(row=0,column=0,sticky="ew",pady=(0,p(10)))
        self.pair_key=None
        self.title=ttk.Label(header,text="原件复用清单",style="Subhead.TLabel")
        self.title.pack(side="left")
        self.load_btn=button(header,"读取原版",lambda:pg.open_record(base=True),"Tint")
        self.load_btn.pack(side="right")
        button(header,"更换板图",pg.choose_plate,"Tint").pack(side="right",padx=p(6))
        button(header,"修改尺寸",lambda:pg.select(1),"Tint").pack(side="right")
        self.baseline=ttk.Label(frame,text="",style="Strong.TLabel",width=1)
        self.baseline.grid(row=1,column=0,sticky="ew",pady=p(2))
        self.current=ttk.Label(frame,text="",width=1)
        self.current.grid(row=2,column=0,sticky="ew",pady=p(2))
        tools=ttk.Frame(frame)
        tools.grid(row=3,column=0,sticky="ew",pady=(p(6),p(9)))
        self.check=ttk.Checkbutton(tools,text="已核对同一原点、方向和装配基准",variable=pg.aligned,
                                   command=pg.changed)
        self.check.pack(side="left")
        self.sum=ttk.Label(tools,style="Blue.TLabel")
        self.sum.pack(side="right")
        box=ttk.Frame(frame)
        box.grid(row=5,column=0,sticky="nsew")
        self.grid=gridbox(box,p,[("item","核对项",130,True),("before","原版",218,True),
                           ("after","当前",218,True),("decision","处理",96,False),("cost","行报价 / 元",110,False)])
        self.grid.bind("<<TreeviewSelect>>",self.pick)
        self.grid.bind("<Double-Button-1>",lambda e:self.jump() if self.grid.identify_row(e.y) else None)
        self.grid.bind("<Return>",lambda e:self.jump())
        row=ttk.Frame(frame)
        row.grid(row=6,column=0,sticky="ew",pady=(p(10),p(6)))
        self.quote_btn=button(row,"记入报价",self.accept,"Tint")
        self.quote_btn.pack(side="right")
        self.price=tk.StringVar(row)
        self.entry=ttk.Entry(row,width=12,textvariable=self.price)
        self.entry.pack(side="right",padx=p(7))
        self.entry.bind("<Return>",lambda e:self.accept())
        ttk.Label(row,text="本行合计（元）",style="Muted.TLabel").pack(side="right")
        self.jump_btn=button(row,"定位本项",self.jump,"Tint")
        self.jump_btn.pack(side="left",padx=(0,p(8)))
        self.line=ttk.Label(row,style="Strong.TLabel",width=1)
        self.line.pack(side="left",fill="x",expand=True)
        self.reason=note(frame,"","TLabel")
        self.reason.grid(row=7,column=0,sticky="ew",pady=p(4))
        self.total=ttk.Label(frame,style="Muted.TLabel",width=1)
        self.total.grid(row=8,column=0,sticky="ew",pady=p(3))
        self.plan=note(frame,"","Blue.TLabel")
        self.plan.grid(row=9,column=0,sticky="ew",pady=p(2))

    def jump(self):
        key=next(iter(self.grid.selection()),None)
        if not key:
            return
        if key in ("height","head","sink"):
            self.pg.select(1)
            self.pg.cal.show_heat(False)
            self.pg.cal.inputs[dict(height="stock",head="head",sink="base")[key]].focus_set()
            return
        self.pg.select(0)
        side=self.pg.rear
        index=next((i for i,s in enumerate(self.pg.spots) if s.ref==key),None)
        if index is None:
            side.graph.fit()
        else:
            side.pick(index)
            side.focus()

    def clear_quotes(self):
        self.quotes.clear()

    def pick(self,event=None):
        key=next(iter(self.grid.selection()),None)
        r=next((r for r in self.rows if r.key==key),None)
        access(self.jump_btn,bool(r))
        possible=bool(r and r.action in BILLABLE)
        for w in (self.entry,self.quote_btn):
            access(w,possible)
        self.price.set(self.quotes.get(key,""))
        if not r:
            label="选择核对项" if self.rows else ""
            self.line.configure(text=label,foreground=MUTED)
            return
        values=r.clearance or f"{short(r.before,14)}　→　{short(r.after,14)}"
        self.line.configure(text=f"{r.title}　{values}",foreground=INK)
        self.reason.configure(text=r.note,foreground=AMBER if r.action=="待补量" else INK)

    def accept(self):
        key=next(iter(self.grid.selection()),None)
        if key is None:
            return
        value=self.price.get().strip()
        try:
            tally(self.rows,{key:value})
        except ValidationError as e:
            self.pg.say(e,RED)
            return
        if value:
            self.quotes[key]=value
        else:
            self.quotes.pop(key,None)
        self.grid.set(key,"cost",value or "待报价")
        self.total.configure(text=costs(self.rows,self.quotes))
        self.pg.last=None
        self.pg.sync()
        self.pg.say("修改尺寸、原版或支点会清空报价。",BLUE)

    def render(self):
        last=next(iter(self.grid.selection()),None)
        self.grid.delete(*self.grid.get_children())
        self.rows=[]
        self.plan.grid_remove()
        self.sum.configure(text="")
        self.line.master.grid_remove()
        self.total.grid_remove()
        self.reason.grid(row=4)
        self.baseline.configure(text="原版　"+_describe(self.pg.original))
        self.current.configure(text="当前　尚未准备")
        self.title.configure(text="原件复用清单")
        access(self.check,False)
        try:
            doc=self.pg.job()
            self.current.configure(text="当前　"+_describe(doc))
            if not self.pg.original:
                self.reason.configure(text="先「设为原版」，再换板或改尺寸。也可读取原版记录。",foreground=MUTED)
                self.pick()
                return
            warn=same_name_notice(self.pg.original.plate,doc.plate)
            if warn:
                self.title.configure(text="原件复用清单　·　"+warn)
            access(self.check,bool(doc.plate and self.pg.original.plate))
            self.rows=compare(self.pg.original,doc,aligned=self.pg.aligned.get())
            if not self.rows:
                self.reason.configure(text="散热数据请在「卡尺选件 · 散热核对」或导出报告中查看。",foreground=MUTED)
            alternative=retain_plan(self.pg.original,doc)
            if alternative:
                self.plan.configure(text=alternative.text()+" 仅试算，清单不变。")
                self.plan.grid()
        except ValidationError as exc:
            self.reason.configure(text=str(exc),foreground=AMBER)
            self.pick()
            return
        for row in self.rows:
            tag={"沿用":"ok","待补量":"warn","需改壳":"bad","需换件":"blue"}[row.action]
            if row.attention:
                tag="bad"
            raw=self.quotes.get(row.key,"待报价") if row.action in BILLABLE else "—"
            self.grid.insert("","end",iid=row.key,values=(row.title,row.before,row.after,row.action,raw),tags=(tag,))
        if self.rows:
            self.reason.grid(row=7)
            self.line.master.grid()
            self.total.grid()
            self.sum.configure(text=summary(self.rows))
            self.total.configure(text=costs(self.rows,self.quotes))
            focus=last if last and self.grid.exists(last) else next(
                (r.key for r in self.rows if r.action!="沿用"),self.rows[0].key)
            pair=(id(self.pg.original),id(doc.plate),self.pg.aligned.get())
            if pair!=self.pair_key:
                focus=next((r.key for r in self.rows if r.attention),focus)
                self.pair_key=pair
            self.grid.selection_set(focus)
            self.grid.see(focus)
        self.pick()


class KitPanel:
    def __init__(self,pg):
        self.pg=pg
        self.old=self.now=self.result=None
        self.error=""
        p=pg.p
        self.frame=frame=ttk.Frame(pg.page,padding=(p(20),p(16)))
        frame.columnconfigure(0,weight=1)
        frame.rowconfigure(5,weight=1)
        top=ttk.Frame(frame)
        top.grid(row=0,column=0,sticky="ew",pady=(0,p(10)))
        ttk.Label(top,text="试件重打清单",style="Subhead.TLabel").pack(side="left")
        self.pin_btn=button(top,"把当前档设为原版",self.pin,"Tint")
        self.pin_btn.pack(side="right")
        self.tags=[]
        for i,text in enumerate(("原版","当前"),1):
            place=ttk.Frame(frame)
            place.grid(row=i,column=0,sticky="ew",pady=(p(2),p(6)))
            button(place,f"读取{text}试件",lambda j=i:self.read(j), "Tint").pack(side="right")
            lab=note(place,"","TLabel")
            lab.pack(side="left",fill="x",expand=True)
            self.tags.append(lab)
        box=ttk.Frame(frame)
        box.grid(row=5,column=0,sticky="nsew",pady=p(10))
        self.grid=gridbox(box,p,[(f"c{i}",t,w,i in (0,1,6)) for i,(w,t) in
                            enumerate(zip((155,180,68,68,75,70,140),COLUMNS))])
        self.stats=note(frame,"","Subhead.TLabel")
        self.stats.grid(row=3,column=0,sticky="ew",pady=(p(7),p(5)))
        self.note=note(frame)
        self.note.grid(row=4,column=0,sticky="ew")

    def pin(self):
        if self.now:
            self.old=self.now
            self.pg.last=None
            self.error=""
            self.render()
            self.pg.say("已保留原版。可切换三维档位或读取当前试件。",BLUE)

    def from_scene(self,page):
        self.pg.last=None
        self.now=None
        self.error=""
        try:
            if page.active_scene and page.stock_report:
                self.now=selected(page.stock_report,page.active_scene)
            else:
                raise ValidationError("请选择一档未受阻的装配结果。")
        except ValidationError as exc:
            self.error=str(exc)
        self.render()

    def read(self,slot,path=None):
        path=path or filedialog.askopenfilename(parent=self.pg.root,title="选择试件目录中的「方案对照.json」",
                                             filetypes=[("方案对照","*.json")])
        if not path:
            return
        self.pg.last=None
        self.error=""
        if slot==1:
            self.old=None
        else:
            self.now=None
        self.render()
        def got(pack):
            if slot==1:
                self.old=pack
            else:
                self.now=pack
            self.render()
            if not self.error:
                self.pg.say("已逐件核对导出记录与本地 STL。",GREEN)
        self.pg.work("正在逐件核对试件与记录…",lambda:from_file(path),got)

    def render(self):
        self.grid.delete(*self.grid.get_children())
        self.result=None
        access(self.pin_btn,bool(self.now))
        for label,title,doc in zip(self.tags,("原版","当前"),(self.old,self.now)):
            label.configure(text=title+"　"+(kit_line(doc) if doc else "待选"))
        if self.old and self.now:
            try:
                self.result=diff(self.old,self.now)
                self.error=""
            except ValidationError as exc:
                self.error=str(exc)
        if self.result:
            for r in self.result.rows:
                self.grid.insert("","end",values=r,tags=(("warn" if r[5] else "ok"),))
            self.stats.configure(text=totals(self.result),foreground=INK)
            self.note.grid(row=6)
            self.note.configure(text=NOTE)
        else:
            if self.now:
                helptext="选择原版的「方案对照.json」，或把当前档设为原版。"
            elif self.old:
                helptext="选择当前试件的「方案对照.json」。"
            else:
                helptext="在两套试件目录中各选一份「方案对照.json」，或从三维分析带入。"
            self.stats.configure(text=self.error or helptext,foreground=RED if self.error else BLUE)
            self.note.grid_remove()
        if hasattr(self.pg,"panels"):
            self.pg.sync()
