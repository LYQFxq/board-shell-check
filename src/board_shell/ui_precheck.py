"""One local workspace for checks that do not require an enclosure model."""
from __future__ import annotations

import os
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
from time import monotonic
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from .core import ValidationError
from .prescreen import um
from .precheck_session import NativeReads
from .reuse_sheet import Job, load_job, save_job, practice
from .ui_theme import (BLUE, AMBER, RED, GREEN, MUTED, INK, FACE, WHITE, GROUND, NAVY,
                       auto_scrollbar)


def short(value,size):
    if len(value)<=size:
        return value
    return value[:size//2]+"…"+value[-(size-size//2-1):]


def button(parent,label,cmd,style="Compact"):
    widget=ttk.Button(parent,text=label,style=style+".TButton" if style else "TButton",
                      command=cmd,cursor="hand2")
    widget.bind("<Return>",lambda e:(e.widget.invoke(),"break")[1])
    return widget


def access(w,on):
    w.state(["!disabled" if on else "disabled"])


def gridbox(frame,p,coldefs,rows=4):
    frame.columnconfigure(0,weight=1)
    frame.rowconfigure(0,weight=1)
    cols=[q[0] for q in coldefs]
    t=ttk.Treeview(frame,columns=cols,show="headings",selectmode="browse",height=rows)
    for k,title,w,stretch in coldefs:
        t.heading(k,text=title,anchor="w")
        t.column(k,width=p(w),stretch=stretch,minwidth=p(min(w,65)),anchor="w")
    t.grid(row=0,column=0,sticky="nsew")
    auto_scrollbar(frame,t)
    auto_scrollbar(frame,t,"horizontal",row=1,column=0)
    for name,color in (("ok",GREEN),("warn",AMBER),("bad",RED),("blue",BLUE)):
        t.tag_configure(name,foreground=color)
    return t


def note(parent,text="",style="Muted.TLabel",lines=2):
    w=ttk.Label(parent,text=text,style=style,width=1,anchor="w",justify="left")
    w.bind("<Configure>",lambda e:w.configure(wraplength=e.width-2) if e.width>20 else None)
    return w


def open_precheck(app,tab=0,retro=None):
    active=getattr(app,"quick_page",None)
    if active:
        active.select(tab)
        return active
    if (app.busy or app.shell_page or app.print_page or app.service_page or app.layout_page
            or app.curve_page or app.bench_page or (app.joint_window and app.joint_window.active)
            or app.settings_dialog or app.stl_dialog or app.retro_page is not retro
            or (retro and retro.busy)):
        return
    page=getattr(app,"precheck_session",None)
    if not page:
        page=app.precheck_session=Precheck(app)
    app.quick_page=page
    page.enter(tab,retro)
    return page


def _read_plate(path,cli,work,ident,session):
    if path.suffix.lower()==".zip":
        from .rear_gerber import read_archive
        return read_archive(path)
    if path.suffix.lower()==".eprj3":
        return session.read(path,cli,work,ident)
    if path.suffix.lower()==".json":
        from .retro_input import read_board
        from .rear_map import from_board
        return from_board(read_board(path))
    raise ValidationError("请选择 EPRJ3、嘉立创生产 ZIP 或 board.json。")


class Precheck:
    def __init__(self,app):
        self.app,self.root,self.p=app,app.root,app._px
        self.busy=self.stale=self.changing=self.exiting=False
        self.plate=self.original=self.last=self.retro=self.source=None
        self.field=None
        self.demo_mode=False
        self.native_reads=NativeReads()
        self.spots=()
        self.aligned=tk.BooleanVar(self.root,value=False)
        self.shell=tk.StringVar(self.root,value="外壳 1")
        self.tab=0
        self.layout=[]
        self.poll_id=None
        p=self.p
        self.page=ttk.Frame(self.root,style="Ground.TFrame")
        self.page.rowconfigure(2,weight=1)
        self.page.columnconfigure(0,weight=1)
        nav=ttk.Frame(self.page,style="Nav.TFrame",padding=(p(12),p(8)))
        nav.grid(row=0,column=0,sticky="ew")
        self.back=button(nav,"返回首页",self.close,"Nav")
        self.back.pack(side="left")
        ttk.Label(nav,text="合榫",style="Title.TLabel").pack(side="left",padx=(p(12),p(6)))
        self.title=ttk.Label(nav,text="装配预检",style="Subtitle.TLabel")
        self.title.pack(side="left",padx=(0,p(10)))
        self.export_btn=button(nav,"导出报告",self.export,"Action")
        self.export_btn.pack(side="right",padx=(p(8),0))
        self.open_btn=button(nav,"打开结果",self.open_last,"Nav")
        self.open_btn.pack(side="right")
        self.save_btn=button(nav,"保存当前",self.save,"Nav")
        self.saved_btn=button(nav,"打开记录",self.open_record,"Nav")
        self.demo_btn=button(nav,"载入示例",self.demo,"Nav")
        for w in (self.save_btn,self.saved_btn,self.demo_btn):
            w.pack(side="right")
        bar=self.bar=ttk.Frame(self.page,padding=(p(16),p(8)))
        bar.grid(row=1,column=0,sticky="ew")
        self.tabs=[]
        for i,text in enumerate(("板背避让","卡尺选件","换板复用","试件复用","方案对比")):
            w=button(bar,text,lambda n=i:self.select(n),"Choice")
            w.pack(side="left",padx=(0,p(8)))
            self.tabs.append(w)
        self.idbar=ttk.Frame(bar)
        self.idbar.pack(side="right")
        self.pin_btn=button(self.idbar,"设为原版",self.pin,"Tint")
        self.pin_btn.pack(side="right",padx=(p(10),0))
        self.name=ttk.Entry(self.idbar,textvariable=self.shell,width=16)
        self.name.pack(side="right")
        ttk.Label(self.idbar,text="外壳编号",style="Muted.TLabel").pack(side="right",padx=p(10))
        bottom=ttk.Frame(self.page,style="Ground.TFrame",padding=(p(16),p(7)))
        bottom.grid(row=3,column=0,sticky="ew")
        self.recover_btn=button(bottom,"继续用上次数据",self.recover,"Tint")
        self.status=ttk.Label(bottom,text="",style="Status.TLabel",anchor="w",width=1)
        self.status.pack(side="left",fill="x",expand=True)
        self.status.bind("<Configure>",lambda e:self.status.configure(wraplength=e.width-4) if e.width>20 else None)
        # A page is built once, when selected or when loading its input.
        # An editor which has never opened has no pending or invalid entries.
        self._rear=self._cal=None
        self.reuse=self.kits=self.plan=None
        self.shell.trace_add("write",self.changed)
        self.initialized=set()

    @property
    def rear(self):
        if self._rear is None:
            from .ui_rear import BoardPanel
            self._rear=BoardPanel(self)
        return self._rear

    @property
    def cal(self):
        if self._cal is None:
            from .ui_caliper import CaliperPanel
            self._cal=CaliperPanel(self)
        return self._cal

    @property
    def _draft(self):
        return self._rear is not None and self._rear.dirty

    def _panel(self,i):
        if i==0:
            return self.rear
        if i==1:
            self.cal.build()
            return self.cal
        if i==2 and self.reuse is None:
            from .ui_reuse import ReusePanel
            self.reuse=ReusePanel(self)
        elif i==3 and self.kits is None:
            from .ui_reuse import KitPanel
            self.kits=KitPanel(self)
        elif i==4 and self.plan is None:
            from .ui_plan import PlanPanel
            self.plan=PlanPanel(self)
        return (self.reuse,self.kits,self.plan)[i-2]

    def shutdown(self):
        if self._rear is not None:
            self._rear.shutdown()
        if self.plan is not None:
            self.plan.shutdown()

    def enter(self,tab,retro):
        self.retro=retro
        self.focus=self.root.focus_get()
        self.layout=[(w,w.pack_info()) for w in self.root.pack_slaves()]
        self.back.configure(text="返回三维" if retro else "返回首页" if self.app.launch_panel in [w for w,_ in self.layout] else "返回上页")
        for w,_ in self.layout:
            w.pack_forget()
        if retro:
            self.bar.grid_remove()
        else:
            self.bar.grid()
        self.page.pack(fill="both",expand=True)
        self.select(0 if self._draft and not retro else tab)
        if self._draft and not retro:
            self.say("保留了上次未提交的支点。请点「应用支点」或「取消修改」。",AMBER)
        if retro:
            self.kits.from_scene(retro)
        self.back.focus_set()

    def close(self,*,exit_app=False):
        if self.busy:
            self.exiting|=exit_app
            self.say("正在完成本次读写，请稍候。"+("完成后退出。" if self.exiting else ""),AMBER)
            return False
        if self.field and not self.field.leave(exiting=exit_app):
            return False
        if self._rear is not None:
            self._rear.suspend()
        if self.plan is not None:
            self.plan.suspend()
        self.page.pack_forget()
        self.app.quick_page=None
        for w,kw in self.layout:
            w.pack(**kw)
        self.layout=[]
        if self.focus and self.focus.winfo_exists():
            self.focus.focus_set()
        self.retro=None
        return True

    def shortcut(self,event):
        if self.field:
            return self.field.shortcut(event)
        if event.keysym=="Escape":
            if self.tab==0 and self.rear.dirty:
                self.rear.cancel()
            else:
                self.close()
        elif event.keysym=="s":
            if self.tab==3:
                self.export()
            else:
                self.save()
        elif event.keysym=="Return" and self.tab==0:
            self.rear.commit()
        return "break"

    def select(self,i):
        if self.busy or (self.retro and i!=3):
            return
        if i!=0 and self._draft and not self.retro:
            self.say("支点坐标尚未提交。请先点「应用支点」或按 Esc 放弃本次输入。",AMBER)
            return
        active=self._panel(i)
        panels=(self._rear,self._cal,self.reuse,self.kits,self.plan)
        if self.tab==0 and i!=0 and self._rear is not None:
            self._rear.suspend()
        if self.tab==4 and i!=4:
            self.plan.suspend()
        if self.tab!=i and (self.tab in (3,4) or i in (3,4)):
            self.last=None
        self.tab=i
        self.export_btn.configure(text="导出本档" if i==4 else "导出报告")
        self.title.configure(text="试件复用" if i==3 else "装配预检")
        for n,(b,panel) in enumerate(zip(self.tabs,panels)):
            b.state(["selected" if n==i else "!selected"])
            if n!=i and panel is not None:
                panel.frame.grid_remove()
        if i==3:
            self.idbar.pack_forget()
            for w in (self.save_btn,self.saved_btn,self.demo_btn):
                w.pack_forget()
        else:
            self.idbar.pack(side="right")
            for w in (self.save_btn,self.saved_btn,self.demo_btn):
                if not w.winfo_manager():
                    w.pack(side="right")
        active.frame.grid(row=2,column=0,sticky="nsew",padx=self.p(12),pady=(self.p(10),0))
        self.say(("正面俯视，X 向右，Y 向上。滚轮跟随鼠标，中键平移，双击中键看全图。",
                  "从壳内底面向上量。总架高含底座、支柱与垫圈，所有尺寸单位为 mm。",
                  "锁定原版后更换板图或修改尺寸。沿用只代表列出的尺寸，实物与温升仍需验证。",
                  "可读取合榫 0.13 和 0.14 导出的试件。仅比较同一原壳、相同单位和分件。",
                  "选择可以移动的支点。换片前请确认原散热组件最高，并输入其他元件最高值。")[i])
        if i in (2,3,4) or i not in self.initialized:
            active.render()
            self.initialized.add(i)
        elif i==0:
            self.rear.resume()
        if i==1 and self.cal.showing_heat:
            self.cal.heat.render()
            self.say("有效风量和表面温度可单独记录。清空尺寸不会删除散热数据。")
        self.sync()

    def say(self,text,color=MUTED):
        if self.field:
            self.field.say(text,color)
            return
        if self.stale and self.tab!=3 and not self.busy and "仍显示上次数据" not in str(text):
            text="读取失败，仍显示上次数据。请重选文件或恢复上次资料。"
            color=RED
        self.status.configure(text=str(text).replace("\n"," ")[:155],foreground=color)

    def changed(self,*_):
        if self.changing:
            return
        self.last=None
        if self.reuse is not None:
            self.reuse.clear_quotes()
        if self.plan is not None:
            self.plan.invalidate()
        if self.tab==1 and self.cal.showing_heat:
            self.cal.heat.render()
        if self.tab==2:
            self.reuse.render()
        self.sync()

    def sync(self):
        if self.field:
            self.field.sync()
            return
        rear,cal=self._rear,self._cal
        ready=(not self.busy and not self.stale and not self._draft and
               (rear is None or rear.valid) and (cal is None or cal.valid and cal.heat.valid))
        shell=self.shell.get().strip()
        ready=bool(ready and shell and shell.isprintable() and len(shell)<=64 and
                   (self.plate or cal and (cal.pair or cal.heat.value)))
        if not self.busy and not self.stale and self.tab!=3:
            if cal is not None and not cal.heat.valid:
                self.say("散热数据尚未填齐。请到「卡尺选件 · 散热核对」补齐或清空散热。",RED)
            elif cal is not None and not cal.valid:
                self.say("卡尺尺寸尚未填齐。请到「卡尺选件」补齐或清空尺寸。",RED)
            elif rear is not None and not rear.valid:
                self.say("请到「板背避让」核对径向偏差和平面预留。",RED)
            elif not shell or len(shell)>64 or not shell.isprintable():
                self.say("外壳编号需填 1 至 64 个可显示字符。",RED)
            elif self.status.cget("text").startswith(("散热数据尚未","卡尺尺寸尚未","请到「板背避让」核对","外壳编号需填")):
                self.say("输入已更新。")
        for w in (self.save_btn,self.pin_btn):
            access(w,ready)
        export=(bool(self.kits.result) and not self.busy if self.tab==3 else
                ready and (not self.original or self.shell.get().strip()==self.original.shell))
        if self.tab==4:
            export=ready and self.plan.result is not None
            self.export_btn.configure(text="导出本档" if not self.plan.result or self.plan.result["can_export_gauge"] else "导出报告")
        access(self.export_btn,export)
        access(self.open_btn,bool(self.last) and not self.busy and (not self.stale or self.tab==3))
        if self.stale and self.tab!=3:
            self.recover_btn.pack(side="right")
        else:
            self.recover_btn.pack_forget()

    def recover(self):
        self.stale=False
        self.rear.render()
        if self.tab==2:
            self.reuse.render()
        if self.tab==4:
            self.plan.invalidate()
        self.say("已恢复上次读到的资料。失败的文件未参与计算。")
        self.sync()

    def job(self):
        if self.stale or self.rear.dirty or not self.rear.valid or not self.cal.valid or not self.cal.heat.valid:
            raise ValidationError("请提交支点，处理错误或恢复上次资料后再保存。")
        name=self.shell.get().strip()
        if not name or len(name)>64 or not name.isprintable():
            raise ValidationError("请填写不超过 64 字的外壳编号。")
        if not (self.plate or self.cal.pair or self.cal.heat.value):
            raise ValidationError("请先读板、填卡尺尺寸或记录散热。")
        return Job(name,self.plate,self.spots,*self.rear.tolerances(),self.cal.values(),self.cal.installed,self.cal.heat.values())

    def put(self,doc,original=None,*,aligned=False,demo=False):
        self.changing=True
        try:
            self.demo_mode=demo
            self.original=original
            self.source=None
            self.stale=False
            self.shell.set(doc.shell)
            self.aligned.set(bool(aligned))
            self.plate=doc.plate
            self.spots=doc.spots
            self.rear.set_data(doc)
            self.cal.heat.set_data(doc.thermal)
            self.cal.set_data(doc.dims,doc.installed)
            self.cal.show_heat(bool(doc.thermal and not doc.dims))
            if self.plan is not None:
                self.plan.configure_board()
        finally:
            self.changing=False
        self.changed()
        self.select(self.tab)

    def demo(self):
        if self.busy:
            return
        if not self.demo_mode and (self.plate or self.cal.values() or self.cal.heat.values() or self.original or self.rear.dirty):
            if not messagebox.askokcancel("载入示例","会替换预检页中未保存的输入，原始设计不受影响。",parent=self.root):
                return
        if self.tab==4:
            from .assembly_choices import demo_job
            job,_,_=demo_job()
            self.put(job,demo=True)
            self.plan.configure_board(demo=True)
            self.plan.compare()
            return
        a,b=practice()
        self.put(b,a,aligned=True,demo=True)
        self.say("自建样例已载入。原版 A 与换板 B 共用支架，试一下移动 S2 或核对 4.6 mm 架高。",BLUE)

    def pin(self):
        if self.busy:
            return
        try:
            doc=self.job()
        except ValidationError as e:
            self.say(e,RED)
            return
        if self.original and not self.demo_mode and not messagebox.askokcancel(
                "设为原版","将用当前输入替换本次预检保留的原版。已保存的文件不变。",parent=self.root):
            return
        self.original=doc
        self.aligned.set(True)
        self.changed()
        self.say("已锁定原版。打开另一版板图会保留支点，卡尺尺寸须重新确认。",GREEN)

    def choose_plate(self):
        choice=filedialog.askopenfilename(parent=self.root,title="选择单板工程、生产包或板位记录",
             filetypes=[("嘉立创工程、生产包或板位记录","*.eprj3 *.zip *.json"),("嘉立创工程","*.eprj3"),
                        ("生产包","*.zip"),("板位记录","*.json")])
        if choice:
            self.read_plate(choice)

    def read_plate(self,path=None,ident=None):
        if self.busy:
            return
        if path is None:
            path=self.app.project_path
            if not path:
                self.say("孔位与板框页还没有选工程。可直接点「打开板图」。",AMBER)
                return
            ident=self.app._selected_pcb_id()
        path=Path(path)
        exe=self.app.exe_var.get().strip()
        work=self.app.runtime_dir/"eda"
        if not exe and path.suffix.lower()==".eprj3":
            import shutil
            exe=shutil.which("lceda-pro.exe") or ""
            if not exe:
                self.say("请先在「更多工具 · 路径与容差」指定嘉立创专业版程序，再打开工程。",RED)
                return

        def show(value):
            if isinstance(value,list):
                if not value:
                    raise ValidationError("工程未读到可用的单块 PCB。")
                menu="\n".join(f'{n+1}. {x.get("name",x.get("id",""))}' for n,x in enumerate(value))
                pick=simpledialog.askinteger("选择板图","请输入板图序号\n"+menu,minvalue=1,maxvalue=len(value),parent=self.root)
                if pick:
                    self.read_plate(path,value[pick-1]["id"])
                else:
                    self.say("已取消，保留上次数据。")
                return
            reused=native and self.native_reads.reused
            if reused and self.plate is value and self.source==path:
                if self.stale:
                    self.recover()
                self.say("已核对工程和关联文件，复用本次板图。原支点与尺寸输入已保留。",GREEN)
                return
            fixed=self.original if not self.demo_mode else None
            keep=not fixed and not self.demo_mode and self.plate is None
            new=Job(self.shell.get().strip() if not self.demo_mode else "外壳 1",
                    value,fixed.spots if fixed else (),
                    fixed.offset if fixed else .25,fixed.extra if fixed else .2,
                    self.cal.values() if keep and self.cal.valid else {},
                    self.cal.installed if keep and self.cal.valid else "",
                    self.cal.heat.values() if keep and self.cal.heat.valid else {})
            self.put(new,fixed)
            self.source=path
            self.select(0)
            origin="工程文件未变，复用本次板图。" if reused else "已读入板图。"
            self.say(origin+("已按原版带入支点。请核对坐标原点、方向和卡尺尺寸。" if fixed else
                     "请放置壳上支点。默认头径、偏差和预留为试算值，须按实物调整。"),AMBER)
        def read():
            board=_read_plate(path,exe,work,ident,self.native_reads)
            if not isinstance(board,list):
                # Build the spatial index off the UI thread before placing any fixing.
                _=board.index
            return board
        native=path.suffix.lower()==".eprj3"
        self.work("正在通过嘉立创读取板图" if native else "正在读取板图…",read,show,
                  reading=True,native=native)

    def open_record(self,path=None,*,base=False):
        if self.busy:
            return
        if not path:
            path=filedialog.askopenfilename(parent=self.root,title="选择合榫原版记录" if base else "打开合榫预检记录",
                                            filetypes=[("合榫预检","*.json")])
        if not path:
            return
        def got(doc):
            if base and (self.plate or self.cal.values() or self.cal.heat.values()) and not self.demo_mode:
                self.original=doc
                self.stale=False
                self.aligned.set(False)
                self.changed()
                self.say("原版已读入。请确认两份记录的外壳编号与平面基准。",AMBER)
            else:
                self.put(doc,doc if base else None,aligned=base,demo=False)
                self.say("已读入原版，可以替换当前板或修改当前尺寸。" if base else "已打开独立记录并重算，未自动关联旧原版。",GREEN)
        def read():
            job=load_job(path)
            if job.plate:
                _=job.plate.index
            return job
        self.work("读取预检记录并复核…",read,got,reading=True)

    def save(self,path=None):
        if self.busy:
            return
        try:
            doc=self.job()
        except ValidationError as e:
            self.say(e,RED)
            return
        if not path:
            path=filedialog.asksaveasfilename(parent=self.root,title="另存当前输入，请使用新文件名",
                   initialfile="合榫预检.json",filetypes=[("合榫预检","*.json")],defaultextension=".json",confirmoverwrite=False)
        if path:
            if Path(path).suffix.lower()!=".json":
                self.say("请使用新的 .json 文件名保存。",RED)
                return
            self.work("保存独立记录…",lambda:save_job(doc,path),lambda _:self.say("当前输入已单独保存。原版与当前一起留存请用「导出报告」。",GREEN))

    def export(self,parent=None):
        if self.busy:
            return
        from .precheck_report import export_folder
        try:
            if self.tab==4:
                if not parent:
                    parent=filedialog.askdirectory(parent=self.root,title="在所选位置创建独立的方案目录")
                if not parent:
                    return
                if self.source:
                    from .input_guard import check_destination
                    check_destination(Path(parent)/"合榫试装",[self.source])
                fn=self.plan.exporter(parent)
                self.work("复算所选方案并核对输出…",fn,self.plan.exported)
                return
            if self.tab==3:
                from .trial_reuse import export_diff
                a,b=self.kits.old,self.kits.now
                if not self.kits.result:
                    raise ValidationError("先读取同一原壳的两套试件。")
                fn=lambda:export_diff(a,b,parent)/"试件复用.html"
            else:
                doc=self.job()
                a=self.original
                flag=self.aligned.get()
                quotes=dict(self.reuse.quotes) if self.reuse is not None else {}
                fn=lambda:export_folder(doc,parent,original=a,aligned=flag,quotes=quotes)/"装配预检.html"
            if not parent:
                parent=filedialog.askdirectory(parent=self.root,title="在所选位置创建独立的报告目录")
            if not parent:
                return
            if self.tab!=3 and self.source:
                from .input_guard import check_destination
                check_destination(Path(parent)/"合榫预检",[self.source])
        except (ValidationError,OSError) as e:
            self.say(e,RED)
            return
        def ready(path):
            self.last=path
            self.say(f"已导出「{path.parent.name}」。点右上方「打开结果」查看报告。",GREEN)
        self.work("正在写入报告与核对资料…",fn,ready)

    def open_last(self):
        if self.last and not self.busy:
            try:
                os.startfile(self.last)
            except OSError:
                self.say(f"无法打开报告，请手动查看 {self.last}",RED)

    def work(self,title,fn,show,*,reading=False,native=False):
        if self.busy:
            return
        self.busy=True
        self.say(title,BLUE)
        self.sync()
        surface=self.field.page if self.field else self.page
        shade=ttk.Frame(surface,padding=self.p(16),style="Wash.TFrame")
        shade.place(relx=.5,rely=.45,anchor="center")
        started=monotonic()
        elapsed=0
        progress=ttk.Label(shade,style="Hint.TLabel",text=title)
        progress.pack()
        if native:
            ttk.Label(shade,style="Muted.TLabel",
                      text="板图没改时，保存后可用「打开记录」快速重算。").pack(pady=(self.p(6),0))
        try:
            shade.grab_set()
            shade.focus_set()
        except tk.TclError:
            shade.destroy()
            self.busy=False
            self.sync()
            self.say("窗口正忙，本次操作未启动。请关闭弹窗后重试。",RED)
            return
        q=SimpleQueue()

        def task():
            try:
                q.put((True,fn()))
            except FileExistsError:
                q.put((False,"文件已存在，请另选新文件名。"))
            except Exception as err:
                q.put((False,str(err) or "读写失败，请核对文件和目录权限。"))

        def poll():
            nonlocal elapsed, poll
            try:
                ok,result=q.get_nowait()
            except Empty:
                seconds=int(monotonic()-started)
                if seconds>elapsed:
                    elapsed=seconds
                    progress.configure(text=f"{title}　已用 {seconds} 秒")
                self.poll_id=self.root.after(32,poll)
                return
            # The retry closure refers to itself and owns the completion
            # callback. Break the cycle on the Tk thread, even for errors,
            # so later workers cannot collect a closed panel's variables.
            poll = None
            self.poll_id=None
            shade.grab_release()
            shade.destroy()
            self.busy=False
            try:
                if not ok:
                    raise ValidationError(result)
                show(result)
            except (ValidationError,ValueError,OSError,KeyError) as err:
                if reading:
                    self.stale=bool(self.plate or self.original or self.cal.values() or self.cal.heat.values())
                    if self.stale:
                        self.rear.access()
                        self.rear.show_focus()
                        if self.tab==4:
                            self.plan.invalidate()
                        if self.tab==2:
                            self.reuse.render()
                self.say(("读取失败，仍显示上次数据。 " if self.stale else "")+str(err),RED)
            self.sync()
            if self.exiting:
                self.root.after_idle(self.app.close)

        try:
            Thread(target=task,name="hesun-precheck",daemon=True).start()
        except RuntimeError:
            q.put((False,"后台任务未启动。请稍后重试。"))
            poll()
            return
        self.poll_id=self.root.after(24,poll)
