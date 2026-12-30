"""Locate projected overlap, check an independent shell fixing, or fit a support to a board hole."""
from __future__ import annotations

from dataclasses import replace
from queue import Empty, SimpleQueue
from threading import Thread
import math
import tkinter as tk
from tkinter import ttk

from .core import ValidationError
from .prescreen import um
from .rear_map import Fixture, evaluate, move_choices, AXES
from .ui_precheck import button, access, gridbox, note, short
from .ui_precheck_drawing import Drawing
from .ui_theme import BLUE, AMBER, GREEN, INK, RED, MUTED, SMALL


class BoardPanel:
    def __init__(self,pg):
        self.pg=pg
        self.index=None
        self.results=()
        self.valid=True
        self.dirty=self.mute=False
        self.backup=self.shift=self.timer=self.in_flight=self.queued=None
        self.generation=0
        self.throttle=None
        self.deferred=False
        self.reply=SimpleQueue()
        p=pg.p
        self.frame=ttk.Frame(pg.page,padding=p(14))
        self.frame.columnconfigure(0,weight=1)
        self.frame.rowconfigure(1,weight=1)
        head=ttk.Frame(self.frame)
        head.grid(row=0,column=0,sticky="ew",pady=(0,p(10)))
        self.open_btn=button(head,"打开板图",pg.choose_plate,"Action")
        self.open_btn.pack(side="left")
        self.current_btn=button(head,"用当前工程",pg.read_plate,"Tint")
        self.current_btn.pack(side="left",padx=p(8))
        self.name=ttk.Label(head,text="未读板",style="Strong.TLabel",width=1)
        self.name.pack(side="left",fill="x",expand=True)
        self.graph=Drawing(self,self.frame)
        self.graph.canvas.grid(row=1,column=0,sticky="nsew")
        button(head,"全图",self.graph.fit).pack(side="right")
        self.focus_btn=button(head,"定位",self.focus)
        self.focus_btn.pack(side="right")
        bottom=ttk.Frame(self.frame)
        bottom.grid(row=2,column=0,sticky="ew",pady=(p(6),0))
        self.xy=ttk.Label(bottom,style="Muted.TLabel")
        self.xy.pack(side="right")
        self.loadinfo=ttk.Label(bottom,style="Muted.TLabel")
        self.loadinfo.pack(side="right",padx=p(5))
        self.legend=ttk.Label(bottom,style="Muted.TLabel",width=1,
                              text="正面俯视　·　实线为头径，虚线计入径向偏差与预留")
        self.legend.pack(side="left",fill="x",expand=True)
        self.notes=note(self.frame)
        self.notes.grid(row=3,column=0,sticky="ew",pady=(p(3),0))
        sep=ttk.Separator(self.frame,orient="vertical")
        sep.grid(row=0,rowspan=4,column=1,sticky="ns",padx=p(14))
        tools=ttk.Frame(self.frame,width=p(388))
        tools.grid(row=0,rowspan=4,column=2,sticky="nsew")
        tools.columnconfigure(0,weight=1,minsize=p(372))
        tools.rowconfigure(4,weight=1)
        top=ttk.Frame(tools)
        top.grid(row=0,column=0,sticky="ew")
        ttk.Label(top,text="壳上支点",style="Subhead.TLabel").pack(side="left")
        self.holes_btn=button(top,"试排孔位",self.trial_holes,"Tint")
        self.undo_btn=button(top,"撤销",self.undo)
        self.undo_btn.pack(side="right")
        self.remove_btn=button(top,"删除",self.remove)
        self.remove_btn.pack(side="right")
        self.add_btn=button(top,"新增",self.new,"Tint")
        self.add_btn.pack(side="right",padx=p(3))
        self.inputs={}
        fields=ttk.Frame(tools)
        fields.grid(row=1,column=0,sticky="ew",pady=(p(6),p(4)))
        for i,(key,title,value) in enumerate((("x","中心 X",""),("y","中心 Y",""),("d","头径","5.7"),
                                              ("rad","径向偏差","0.25"),("gap","平面预留","0.2"))):
            col=i%3
            r=(i//3)*2
            fields.columnconfigure(col,weight=1,uniform="xy")
            var=self.inputs[key]=tk.StringVar(fields,value=value)
            ttk.Label(fields,text=title,style="Muted.TLabel").grid(row=r,column=col,sticky="w",pady=(p(4),p(2)))
            box=ttk.Entry(fields,width=7,textvariable=var)
            box.grid(row=r+1,column=col,sticky="ew",padx=(0,p(6) if col!=2 else 0))
            box.bind("<Return>",lambda e:self.commit())
            var.trace_add("write",lambda *args,k=key:self.change(k))
        self.commit_btn=button(fields,"应用支点",self.commit,"Action")
        self.commit_btn.grid(row=3,column=2,sticky="ew")
        self.mount=tk.BooleanVar(fields,value=False)
        choose=ttk.Frame(tools)
        choose.grid(row=2,column=0,sticky="ew",pady=p(3))
        self.lock=ttk.Checkbutton(choose,text="对准安装孔",variable=self.mount,command=lambda:self.change("mount"))
        self.lock.pack(side="left")
        self.mode=ttk.Label(choose,style="Muted.TLabel")
        self.mode.pack(side="left",padx=p(9))
        self.cancel_btn=button(choose,"取消修改",self.cancel)
        self.cancel_btn.pack(side="right")
        ttk.Separator(tools).grid(row=3,column=0,sticky="ew",pady=p(4))
        table=ttk.Frame(tools)
        table.grid(row=4,column=0,sticky="nsew")
        self.table=gridbox(table,p,[("ref","支点",48,False),("near","最近位置",104,True),
                                   ("gap","净距 mm",86,False),("limit","头径上限",83,False)],2)
        self.table.bind("<<TreeviewSelect>>",self.picked)
        self.table.bind("<Double-Button-1>",lambda e:self.focus() if self.table.identify_row(e.y) else None)
        self.table.bind("<Return>",lambda e:self.focus())
        self.message=note(tools,"","Strong.TLabel")
        self.message.grid(row=5,column=0,sticky="ew",pady=(p(8),p(3)))
        self.detail=note(tools)
        self.detail.grid(row=6,column=0,sticky="ew")
        choices=ttk.Frame(tools)
        choices.grid(row=7,column=0,sticky="ew",pady=(p(8),0))
        self.try_btn=button(choices,"试移支点",self.try_shift,"Tint")
        self.try_btn.pack(side="left")
        self.smaller_btn=button(choices,"试用小头径",self.smaller,"Tint")
        self.smaller_btn.pack(side="left",padx=p(8))
        self.apply_info=ttk.Label(choices,text="",style="Muted.TLabel",width=1)
        self.apply_info.pack(side="left",fill="x",expand=True)

    def tolerances(self):
        return tuple(um(self.inputs[k].get(),title)/1000 for k,title in (("rad","径向偏差"),("gap","平面预留")))

    def numbers(self):
        return tuple(um(self.inputs[k].get(),title,positive=k=="d",signed=k!="d")/1000
                     for k,title in (("x","中心 X"),("y","中心 Y"),("d","头径")))

    def set_data(self,doc):
        self.backup=None
        self.mute=True
        self.inputs["rad"].set(f"{doc.offset:g}")
        self.inputs["gap"].set(f"{doc.extra:g}")
        self.mute=False
        self.index=None
        if doc.spots:
            checks=evaluate(doc.plate,doc.spots,doc.offset,doc.extra)
            self.index=min(range(len(checks)),key=lambda i:(checks[i].clear,checks[i].usable,checks[i].gap))
        self.form()
        self.graph.reset=True
        self.xy.configure(text="")
        self.render()

    def form(self):
        f=self.pg.spots[self.index] if self.index is not None else None
        self.mute=True
        self.dirty=False
        self.mount.set(bool(f and f.mounted))
        for k,v in zip(("x","y","d"),(f.x,f.y,f.d) if f else (None,None,5.7)):
            self.inputs[k].set(f"{v:.3f}".rstrip("0").rstrip(".") if v is not None else "")
        self.mute=False
        self.mode.configure(text=("正在编辑 "+f.ref if f else "待新增"))
        self.access()

    def access(self):
        present=self.pg.plate is not None and not self.pg.stale
        access(self.focus_btn,present and self.index is not None)
        if self.pg.plate and self.pg.plate.holes and not self.pg.spots:
            if not self.holes_btn.winfo_manager():
                self.holes_btn.pack(side="right",padx=self.pg.p(3))
        else:
            self.holes_btn.pack_forget()
        access(self.holes_btn,present and self.valid and not self.pg.spots and len(self.pg.plate.holes)<=12
               and not self.inputs["x"].get() and not self.inputs["y"].get())
        if self.pg.stale:
            access(self.try_btn,False)
            access(self.smaller_btn,False)
        access(self.commit_btn,present and self.valid and self.dirty)
        access(self.cancel_btn,self.dirty)
        access(self.add_btn,present and not self.dirty and len(self.pg.spots)<12)
        access(self.remove_btn,present and self.index is not None and not self.dirty)
        access(self.undo_btn,present and self.backup is not None and not self.dirty)

    def focus(self):
        if self.index is not None and self.pg.plate and not self.pg.stale:
            self.graph.locate(self.pg.spots[self.index])

    def trial_holes(self):
        b=self.pg.plate
        if self.pg.stale or not b or self.pg.spots or not 1<=len(b.holes)<=12:
            return
        try:
            d=um(self.inputs["d"].get(),"头径",positive=True)/1000
            self.tolerances()
            items=tuple(Fixture(f"S{i}",round(x,3),round(y,3),d,True)
                        for i,(x,y,_) in enumerate(b.holes,1))
            checks=evaluate(b,items,*self.tolerances())
            if any(q.nearest=="未配对安装孔" for q in checks):
                raise ValidationError("有无法唯一配对的孔，请手动核对。")
        except ValidationError as e:
            self.pg.say(e,RED)
            return
        worst=min(range(len(checks)),key=lambda i:(checks[i].clear,checks[i].usable,checks[i].gap))
        self.update(items,worst)
        self.pg.say(f"试排 {len(items)} 个候选孔，统一外径 {d:g} mm。请删除非安装孔，逐一核实外径和支撑面。",AMBER)

    def change(self,key):
        if self.mute or self.pg.changing:
            return
        if key in ("rad","gap"):
            self.render()
        else:
            self.dirty=True
            self.generation+=1
            self.shift=None
            self.show_focus()
            self.graph.overlay()
            self.access()
        self.pg.changed()

    def draft(self,x,y):
        if self.mount.get():
            holes=self.pg.plate.holes
            h=min(holes,key=lambda v:math.hypot(v[0]-x,v[1]-y),default=None)
            if not h or math.hypot(h[0]-x,h[1]-y)>max(h[2]/2,10/self.graph.eye.scale):
                self.pg.say("请点蓝色孔内，或取消「对准安装孔」检查独立的壳上螺钉。",AMBER)
                return
            x,y=h[:2]
        self.inputs["x"].set(f"{x:.3f}")
        self.inputs["y"].set(f"{y:.3f}")
        self.pg.say("蓝色虚线为草稿。点「应用支点」确认，或按 Esc 放弃。",BLUE)

    def commit(self):
        if self.pg.busy or self.pg.stale or not self.pg.plate or not self.dirty:
            return
        try:
            x,y,d=self.numbers()
            self.tolerances()
            if self.mount.get() and sum(math.hypot(x-u,y-v)<=.002 for u,v,_ in self.pg.plate.holes)!=1:
                raise ValidationError("中心未对准唯一候选孔，请点蓝圈，或取消「对准安装孔」。")
            rows=list(self.pg.spots)
            if self.index is None and len(rows)>=12:
                raise ValidationError("最多核对 12 个支点。请先删除不需要的支点。")
            ref=rows[self.index].ref if self.index is not None else next(
                f"S{i}" for i in range(1,13) if all(s.ref!=f"S{i}" for s in rows))
            item=Fixture(ref,x,y,d,self.mount.get())
            if self.index is not None:
                rows[self.index]=item
            else:
                rows.append(item)
            self.update(tuple(rows),self.index if self.index is not None else len(rows)-1)
        except (ValidationError,ValueError) as exc:
            self.pg.say(exc,RED)
            self.message.configure(text=str(exc),foreground=RED)

    def update(self,items,index):
        self.backup=(self.pg.spots,self.index)
        self.pg.spots=items
        self.index=index
        self.form()
        self.render()
        self.pg.changed()
        self.pg.say("已按当前支点重算。可用「撤销」返回上次位置。仅改变预检草稿。",BLUE)

    def move(self,**change):
        if self.index is not None and not self.dirty:
            a=list(self.pg.spots)
            a[self.index]=replace(a[self.index],**change)
            self.update(tuple(a),self.index)

    def remove(self):
        if self.index is not None:
            items=tuple(s for i,s in enumerate(self.pg.spots) if i!=self.index)
            self.update(items,0 if items else None)

    def undo(self):
        if self.backup:
            self.update(*self.backup)
            self.backup=None
            self.access()
            self.pg.say("已恢复上次支点。")

    def cancel(self):
        self.form()
        self.render()
        self.pg.sync()

    def new(self):
        self.index=None
        self.cancel()
        self.pg.say("在图上点选新位置或输入中心坐标，再点「应用支点」。",BLUE)

    def picked(self,event):
        sel=self.table.selection()
        if sel and int(sel[0])!=self.index and int(sel[0])<len(self.pg.spots):
            if self.dirty:
                self.pg.say("当前支点尚未提交，请先应用或取消修改。",AMBER)
                self.reflect()
                return
            self.pick(int(sel[0]))

    def pick(self,i):
        if self.dirty:
            self.pg.say("先应用或取消当前修改，再选择其他支点。",AMBER)
            return
        self.index=i
        self.form()
        self.reflect()
        self.show_focus()
        self.graph.overlay()

    def reflect(self):
        if self.index is not None and self.table.exists(str(self.index)):
            if self.table.selection()!=(str(self.index),):
                self.table.selection_set(str(self.index))
                self.table.see(str(self.index))
        elif self.table.selection():
            self.table.selection_remove(self.table.selection())

    def smaller(self):
        if self.index is not None and self.results and self.results[self.index].limit>0:
            self.move(d=self.results[self.index].limit)

    def try_shift(self):
        if self.shift and self.index is not None:
            f=self.pg.spots[self.index]
            direction,dist=self.shift
            dx,dy=AXES[direction]
            self.move(x=round(f.x+dx*dist,3),y=round(f.y+dy*dist,3))

    def render(self):
        b=self.pg.plate
        self.valid=True
        self.results=()
        self.table.delete(*self.table.get_children())
        self.name.configure(text=f"{short(b.name,16)}　·　{b.source}" if b else "无需外壳模型")
        info=("蓝圈为候选孔，深色为板背范围，棕色为待核孔。请按实物核对螺钉中心与尺寸。" if not b
              else f"{len(b.holes)} 个候选孔　{sum(m.kind not in ('孔口','待核孔') for m in b.marks)} 处已读标记　"+
                   " ".join(b.notes))
        self.notes.configure(text=info,foreground=AMBER if b and not b.complete else MUTED)
        try:
            off,extra=self.tolerances()
            if b:
                self.results=evaluate(b,self.pg.spots,off,extra)
        except ValidationError as exc:
            self.valid=False
            self.message.configure(text=str(exc),foreground=RED)
        for i,(s,q) in enumerate(zip(self.pg.spots,self.results)):
            tag="bad" if not q.clear else "warn" if not b.complete or q.pending else "ok"
            missing=q.nearest=="未配对安装孔"
            self.table.insert("","end",iid=str(i),values=(s.ref,q.nearest,"—" if missing else f"{q.gap:+.3f}",
                              "—" if missing else f"{q.limit:.2f}"),tags=(tag,))
        self.reflect()
        self.access()
        self.show_focus()
        if self._visible():
            self.graph.show()

    def _visible(self):
        return self.pg.tab==0 and self.pg.app.quick_page is self.pg

    def suspend(self):
        self.graph.suspend()
        if self.throttle:
            self.frame.after_cancel(self.throttle)
            self.throttle=None
        if self.queued:
            self.queued=None
            self.deferred=True

    def resume(self):
        if self.deferred:
            self.show_focus()
        self.graph.show()

    def show_focus(self):
        self.deferred=False
        self.generation+=1
        if self.throttle:
            self.frame.after_cancel(self.throttle)
            self.throttle=None
        self.queued=None
        self.shift=None
        self.apply_info.configure(text="",foreground=MUTED)
        self.try_btn.configure(text="试移支点")
        self.smaller_btn.configure(text="试用小头径")
        access(self.try_btn,False)
        access(self.smaller_btn,False)
        self.detail.configure(text="")
        if self.pg.stale:
            self.message.configure(text="读取失败，当前仍是上次板图",foreground=RED)
            self.detail.configure(text="请重选文件，或点击下方「继续用上次数据」。")
            return
        if not self.valid:
            return
        if self.dirty:
            self.message.configure(text="支点未提交，表格仍为上次结果",foreground=AMBER)
            self.detail.configure(text="核对坐标与头径后应用。输入单位为 mm。")
        elif not self.pg.plate:
            self.message.configure(text="先打开板图，再放螺钉",foreground=INK)
            self.detail.configure(text="可读 .eprj3、Gerber ZIP 或板位 board.json。也可以载入示例。")
        elif self.index is None or not self.results:
            self.message.configure(text="点选图上位置，或输入坐标",foreground=INK)
            if self.pg.plate.holes and len(self.pg.plate.holes)<=12:
                text="点「试排孔位」在全部候选孔试放同径支撑。只核单孔可勾选对准后点蓝圈。"
            else:
                text="选中「对准安装孔」后点蓝圈，检查同心支撑外径。最多核 12 个支点。"
            self.detail.configure(text=text)
        else:
            row=self.results[self.index]
            s=self.pg.spots[self.index]
            if row.nearest=="未配对安装孔":
                self.message.configure(text=s.ref+"　没有对应的安装孔",foreground=RED)
                self.detail.configure(text="请核对孔位和坐标基准，不自动替换为别的安装孔。")
                return
            caption=("投影重叠" if row.gap<0 else "预留不足") if not row.clear else (
                    "支撑面待核" if row.pending and row.pending[0].startswith("支撑面") else "有待核孔" if row.pending else "已读范围满足" if self.pg.plate.complete else "仅核已读范围")
            color=RED if not row.clear else AMBER if row.pending or not self.pg.plate.complete else GREEN
            self.message.configure(text=f"{s.ref}　{caption}　{row.gap:+.3f} mm",foreground=color)
            text=f"最近 {row.nearest[:30]}。"
            if row.pending:
                text+="另核 "+"、".join(row.pending[:3])+"。"
            if not row.clear:
                text+=("外径上限仅针对已读投影。" if row.limit else "单缩头径无解。")
                text+="请复测焊锡高度和轴向间隙。"
                if row.limit>0:
                    self.smaller_btn.configure(text=f"试用 Ø{row.limit:.2f}")
                    access(self.smaller_btn,True)
                if not s.mounted:
                    self.queue_move()
            elif row.gap-self.tolerances()[1]<.05:
                text+="距预留线不足 0.05 mm，需实测偏差。"
            else:
                text+="须复核高度、锁紧与未读到的板背器件。"
            self.detail.configure(text=text)

    def queue_move(self):
        if not self._visible():
            self.deferred=True
            return
        self.apply_info.configure(text="搜索中")
        self.queued=(self.generation,(self.pg.plate,self.pg.spots,self.index,*self.tolerances()))
        self.throttle=self.frame.after(65,self.schedule)

    def schedule(self):
        self.throttle=None
        if self.in_flight is not None or not self.queued:
            return
        gen,args=self.queued
        self.in_flight=gen
        self.queued=None

        def run():
            try:
                self.reply.put((gen,move_choices(*args)))
            except Exception:
                self.reply.put((gen,None))
        try:
            Thread(target=run,name="hesun-check-xy",daemon=True).start()
        except RuntimeError:
            self.in_flight=None
            self.apply_info.configure(text="未启动",foreground=RED)
            self.pg.say("试移计算未启动。请重新选择支点或切回板背避让再试。",RED)
            self.deferred=True
            return
        self.timer=self.frame.after(38,self.take_result)

    def take_result(self):
        try:
            gen,choices=self.reply.get_nowait()
        except Empty:
            self.timer=self.frame.after(38,self.take_result)
            return
        self.in_flight=None
        self.timer=None
        if gen==self.generation and not self.pg.stale:
            if choices:
                self.shift=direction,dist=next(iter(choices.items()))
                self.try_btn.configure(text=f"试移　{direction} {dist:g} mm")
                access(self.try_btn,True)
                self.apply_info.configure(text="步长 0.05")
            else:
                self.apply_info.configure(text="5 mm 内无解" if choices is not None else "需手动复核")
        if not self.throttle:
            self.schedule()

    def shutdown(self):
        self.graph.suspend()
        for item in (self.timer,self.throttle,self.graph.dense.tag):
            if item:
                self.frame.after_cancel(item)
        self.graph.dense.clear()
