"""PCB to U-shaped tray. Isolated editor, never edits the open inspection."""
from __future__ import annotations

from pathlib import Path
from queue import Empty, Queue
from threading import Thread
import os
import time
import tkinter as tk
from tkinter import ttk, filedialog

from .core import ValidationError, transform_point
from .eda import read_project
from .orbit import orbit_angles
from .u_shell import FIELDS, Settings, candidates, plan
from .u_shell_export import SAMPLES, ensure_current, export, sample, source_notice
from .u_shell_report import mm, dims
from .ui_async_preview import LatestPreviewRenderer
from .ui_bench import scroll
from .ui_lifetime import finish_exit, watch
from .ui_navigation import back_link, choice
from .ui_theme import (WHITE, MUTED, INK, RED, AMBER, GREEN, BLUE, FACE, MONO,
                       auto_scrollbar)
from . import APP_NAME
from . import ui_u_shell_plot as plot


def open_shell(app):
    existing = getattr(app, "shell_page", None)
    if existing:
        return existing
    if (app.busy or app.print_page or app.service_page or app.layout_page
            or app.curve_page or app.bench_page or (app.joint_window and app.joint_window.active)
            or app.settings_dialog or app.stl_dialog):
        return None
    page = ShellPage(app)
    app.shell_page = page
    page.enter()
    return page


class ShellPage:
    def __init__(self, app):
        self.app, self.root, self.p = app, app.root, app._px
        self.page = ttk.Frame(self.root, style="Ground.TFrame")
        self.controls, self.fields, self.vars, self.views = [], {}, {}, {}
        self.busy = self.setting = False
        self.events = Queue()
        self.pcb = self.project = self.demo = self.shell = None
        self.selected, self.items, self.choices = set(), [], []
        self.reference = None
        self.last = self.record = self.image = self.drag = None
        self.worker = self.request = self.paint_id = self.poll_id = None
        self.refine_id = None
        self.angle = tk.IntVar(self.page, 0)
        self.confirmed = tk.BooleanVar(self.page, False)
        self.mode = "solid"
        self.yaw, self.pitch, self.zoom = 18, 49, 1
        self.build()

    def button(self, parent, text, fn, style="Tint"):
        widget = ttk.Button(parent, text=text, command=fn, style=style+".TButton", cursor="hand2")
        self.controls.append(widget)
        return widget

    def build(self):
        p = self.p
        header = ttk.Frame(self.page)
        header.pack(fill="x")
        back_link(self, header, self.close, p)
        ttk.Label(header, text="U 形底壳", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text=APP_NAME+"  /  结构试算", style="Version.TLabel").pack(side="left", padx=p(12))
        self.open_btn = self.button(header, "打开 .eprj3", self.choose, "Nav")
        self.open_btn.pack(side="right")
        self.reload_btn = self.button(header, "重新读取", self.reload, "Nav")
        self.reload_btn.pack(side="right")
        self.sample_buttons = {}
        for name in reversed(SAMPLES):
            btn = self.button(header, name, lambda n=name: self.show_sample(n), "Nav")
            btn.pack(side="right", padx=p(4))
            self.sample_buttons[name] = btn
        ttk.Label(header, text="离线试用", style="Version.TLabel").pack(side="right", padx=p(8))

        footer = ttk.Frame(self.page, style="Ground.TFrame", padding=(p(14),p(6),p(14),p(9)))
        footer.pack(side="bottom",fill="x")
        self.status = ttk.Label(footer, style="Status.TLabel", width=1)
        self.progress = ttk.Progressbar(footer, length=p(120),mode="indeterminate")
        self.status.pack(side="left", fill="x",expand=True)
        ttk.Label(footer,text="F3 返回    /    Ctrl + S 导出",style="Status.TLabel").pack(side="right")

        body=ttk.Frame(self.page, style="Ground.TFrame", padding=(p(12),p(12),p(12),0))
        body.pack(fill="both", expand=True)
        body.rowconfigure(0,weight=1)
        body.columnconfigure(0,weight=1)
        left = ttk.Frame(body,padding=p(16))
        left.grid(row=0,column=0,sticky="nsew")
        right = ttk.Frame(body,width=p(350))
        right.grid(row=0,column=1,sticky="nsew",padx=(p(12),0))
        right.grid_propagate(False)
        right.columnconfigure(0,weight=1)
        right.rowconfigure(0,weight=1)

        self.head = ttk.Label(left, style="Result.TLabel", width=1)
        self.head.pack(fill="x")
        self.source = ttk.Label(left, style="Muted.TLabel", width=1)
        self.source.pack(fill="x", pady=(p(4),p(12)))
        self.switch = ttk.Frame(left)
        self.board_combo = ttk.Combobox(self.switch, state="readonly", width=24)
        self.board_combo.pack(side="left",fill="x",expand=True)
        self.controls.append(self.board_combo)
        self.read_btn = self.button(self.switch,"读取所选 PCB",self.read_choice)
        self.read_btn.pack(side="left",padx=(p(8),0))
        self.nav = ttk.Frame(left)
        self.nav.pack(fill="x",pady=(0,p(10)))
        for key,label in (("solid","立体模型"),("plan","板孔对位"),("flat","展开尺寸")):
            btn=self.button(self.nav,label,lambda key=key:self.view(key),"Compact")
            btn.pack(side="left",padx=(0,p(4)))
            self.views[key]=btn
        self.reset_view = self.button(self.nav,"复位视角",self.fit,"Ghost")
        self.reset_view.pack(side="right")
        self.section = tk.Canvas(left,width=1,height=p(86),bg=WHITE,highlightthickness=0)
        self.section.pack(side="bottom",fill="x",pady=(p(8),0))
        self.section.bind("<Configure>",lambda e:plot.section(self.section,self.shell,p))
        self.detail=ttk.Label(left,style="Muted.TLabel",width=1)
        self.detail.pack(side="bottom",fill="x",pady=(p(10),0))
        self.canvas=tk.Canvas(left,width=1,height=1,bg=plot.PAPER,highlightthickness=0)
        self.canvas.pack(fill="both",expand=True)
        self.canvas.bind("<Configure>",self.schedule)
        self.canvas.bind("<ButtonPress-1>",self.press)
        self.canvas.bind("<B1-Motion>",self.move)
        self.canvas.bind("<ButtonRelease-1>",self.release)
        from .view_controls import Navigation
        self.navigation=Navigation(self.canvas,self,"zoom",self.schedule,
            spatial=lambda:self.mode=="solid",enabled=lambda:self.shell is not None,
            rotate=(self.press,self.move,self.release))
        self.canvas.bind("<Double-Button-1>",self.fit)
        self.canvas.bind("<Key>", self.orbit_key)

        form,finish = scroll(right,p)
        line=ttk.Frame(form)
        line.pack(fill="x")
        ttk.Label(line,text="底壳参数",style="Section.TLabel").pack(side="left")
        ttk.Label(line,text="mm",style="Muted.TLabel").pack(side="left",padx=p(6))
        self.defaults_btn=self.button(line,"恢复默认",self.defaults,"Compact")
        self.defaults_btn.pack(side="right")
        rot=ttk.Frame(form)
        rot.pack(fill="x",pady=(p(6),p(4)))
        ttk.Label(rot,text="PCB 朝向",style="Muted.TLabel").pack(side="left")
        self.rotations={}
        for a,label in ((90,"逆时针 90°"),(0,"原方向")):
            btn=self.button(rot,label,lambda a=a:self.angle.set(a),"Compact")
            btn.pack(side="right",padx=(p(4),0))
            self.rotations[a]=btn
        grid=ttk.Frame(form)
        grid.pack(fill="x")
        for col in range(2):
            grid.columnconfigure(col,weight=1,uniform="field")
        for i,(name,label,default,_,_) in enumerate(FIELDS):
            box=ttk.Frame(grid)
            box.grid(row=i//2,column=i%2,sticky="ew",padx=(0,p(10)) if not i%2 else 0,pady=(p(5),0))
            ttk.Label(box,text=label,style="Muted.TLabel").pack(anchor="w")
            var=self.vars[name]=tk.StringVar(self.page,mm(default))
            field=self.fields[name]=ttk.Entry(box,textvariable=var,width=6,justify="right",font=(MONO,11))
            field.pack(fill="x",pady=(p(2),0))
            self.controls.append(field)
            watch(self.page, var, self.refresh)
        self.flat_label=ttk.Label(grid,style="Blue.TLabel",justify="left",wraplength=p(149))
        self.flat_label.grid(row=2,column=1,sticky="sw",pady=(0,p(2)))
        watch(self.page, self.angle, self.refresh)
        ttk.Separator(form).pack(fill="x",pady=(p(15),p(10)))
        self.count=ttk.Label(form,style="Section.TLabel")
        self.count.pack(anchor="w")
        ttk.Label(form,text="点首列选孔，点孔号定位。坐标来自 PCB。",style="Muted.TLabel").pack(anchor="w",pady=(p(3),p(6)))
        frame=ttk.Frame(form)
        frame.pack(fill="x")
        frame.columnconfigure(0,weight=1)
        self.table=ttk.Treeview(frame,show="headings",columns=("on","label","x","y","d"),
                                height=4,selectmode="browse",style="Measured.Treeview")
        for col,title,size in zip(self.table["columns"],("选","孔号","X","Y","直径"),(36,62,70,70,58)):
            align="center" if col=="on" else ("w" if col=="label" else "e")
            self.table.column(col,width=p(size),minwidth=p(27),anchor=align,stretch=(col!="on"))
            self.table.heading(col,text=title,anchor=align)
        self.table.grid(row=0,column=0,sticky="ew")
        auto_scrollbar(frame,self.table)
        self.table.bind("<Button-1>",self.table_press)
        self.table.bind("<space>",self.toggle)
        self.table.bind("<<TreeviewSelect>>",self.locate)
        self.table.bind("<Return>", self.show_hole)
        self.notice=ttk.Label(form,style="Caption.TLabel",wraplength=p(306),justify="left")
        self.notice.pack(fill="x",pady=(p(6),0))
        finish()

        actions=ttk.Frame(right,padding=(p(12),p(8),p(12),p(12)))
        actions.grid(row=1,column=0,columnspan=2,sticky="ew")
        self.confirm=ttk.Checkbutton(actions,text="已确认所选孔用于安装",variable=self.confirmed,command=self.acknowledge)
        self.confirm.pack(anchor="w",pady=(0,p(5)))
        self.controls.append(self.confirm)
        self.warning=ttk.Label(actions,style="Caption.TLabel",foreground=AMBER,wraplength=p(315),
                               text="孔径沿用 PCB，未核对元件和铜柱。\n加工补偿待确认，不能直接下料。")
        self.warning.pack(fill="x",pady=(0,p(9)))
        self.export_btn=self.button(actions,"导出 STL 与 DXF",self.save,"Primary")
        self.export_btn.pack(fill="x")
        self.links=ttk.Frame(actions)
        self.report_btn=self.button(self.links,"查看尺寸复核",lambda:self.reveal(True))
        self.report_btn.pack(side="left",expand=True,fill="x")
        self.folder_btn=self.button(self.links,"打开目录",lambda:self.reveal(False))
        self.folder_btn.pack(side="right",expand=True,fill="x",padx=(p(6),0))

    def enter(self):
        self.title,self.focus=self.root.title(),self.root.focus_get()
        self.layout=[(w,w.pack_info()) for w in self.root.pack_slaves()]
        for w,_ in self.layout:
            w.pack_forget()
        self.root.title("U 形底壳　·　"+self.title)
        self.page.pack(fill="both",expand=True)
        self.poll_id=self.root.after(35,self.poll)
        self.view("solid")
        if self.app.project_path:
            ident=self.app._selected_pcb_id()
            pcb=self.app.pcb
            if ident and pcb and pcb.get("pcb_id")==ident:
                self.use_current(self.app.project_path,pcb)
            else:
                self.load(self.app.project_path, ident)
        else:
            self.show_sample(next(iter(SAMPLES)))
        self.canvas.configure(takefocus=True,highlightthickness=1,highlightcolor='#a6bfd9',highlightbackground=plot.PAPER)
        self.canvas.focus_set()

    def close(self):
        if self.busy:
            self.message("文件正在处理中，完成后可返回。", AMBER)
            return False
        for timer in (self.paint_id,self.poll_id,self.refine_id):
            if timer:
                self.root.after_cancel(timer)
        if self.worker:
            self.worker.close()
        self.app.shell_page=None
        self.app.destroy_page(self.page)
        for w,options in self.layout:
            w.pack(**options)
        self.root.title(self.title)
        if self.focus and self.focus.winfo_exists():
            self.focus.focus_set()
        else:
            self.root.focus_set()
        return True

    def shortcut(self,event):
        if not self.busy:
            if event.keysym in ("F3","Escape"):
                self.close()
            elif event.keysym=="s":
                self.export_btn.invoke()
            elif event.keysym=="Return":
                self.refresh()
        return "break"

    def message(self,text,color=MUTED):
        self.status.configure(text=str(text).replace("\n"," "),foreground=color)

    def defaults(self):
        self.setting=True
        for key,_,default,_,_ in FIELDS:
            self.vars[key].set(mm(default))
        self.angle.set(0)
        self.setting=False
        self.refresh()

    def reset_source(self,project=None):
        self.drag = None
        self.project,self.demo,self.pcb=project,None,None
        self.choices=[]
        self.reference=None
        self.board_combo.set("")
        self.switch.pack_forget()
        self.confirmed.set(False)
        self.table.delete(*self.table.get_children())
        self.items=[]
        self.selected.clear()
        self.notice.configure(text="")
        self.source.configure(text=project.name if project else "")
        self.refresh()

    def accept(self,pcb,demo=None):
        self.pcb,self.demo=pcb,demo
        self.switch.pack_forget()
        name=next((q.get("name") or q["id"] for q in pcb["pcbs"] if q["id"]==pcb["pcb_id"]),None)
        if name is None:
            raise ValidationError("无法确认 PCB 身份，请重新读取。")
        self.source_name=(f"离线样板  /  {demo}" if demo else f"原生工程  /  {self.project.name}")
        self.source_name+=f"    ·    {name}    ·    {pcb['component_count']} 个元件"
        self.items=candidates(pcb)
        self.selected={h["id"] for h in self.items if h["id"] in pcb["default_selected_hole_ids"]}
        if pcb is self.app.pcb and self.app.hole_selected_vars:
            self.selected={h["id"] for h in self.items if h["id"] in self.app.hole_selected_vars
                           and self.app.hole_selected_vars[h["id"]].get()}
        self.confirmed.set(bool(demo))
        self.notice.configure(text=source_notice(pcb))
        for i,item in enumerate(self.items):
            self.table.insert("","end",iid=str(i),values=self.row(item))
        self.refresh()

    def row(self,h):
        return ("是" if h["id"] in self.selected else "—", h.get("name") or h["id"],
                *(f'{h[k]:.3f}' for k in ("x","y","diameter")))

    def table_press(self,event):
        if self.busy:
            return "break"
        item=self.table.identify_row(event.y)
        if item and self.table.identify_column(event.x)!="#1" and self.mode=="solid":
            self.view("plan")
        if item and self.table.identify_column(event.x)=="#1":
            self.table.selection_set(item)
            self.table.focus(item)
            self.table.focus_set()
            return self.toggle()

    def toggle(self,event=None):
        if not self.busy and self.table.selection():
            i=self.table.selection()[0]
            h=self.items[int(i)]
            self.selected.symmetric_difference_update({h["id"]})
            self.table.item(i,values=self.row(h))
            self.confirmed.set(False)
            self.refresh()
        return "break"

    def locate(self,event=None):
        # TreeviewSelect is queued, even for a checkmark or a programmatic
        # selection. Only an explicit hole click/Enter may change the view.
        if not self.busy and self.mode != "solid":
            self.schedule()

    def show_hole(self, event):
        if not self.busy and self.table.selection() and self.mode == "solid":
            self.view("plan")
        return "break"

    def show_sample(self,name):
        if self.busy:
            return
        self.reset_source()
        try:
            reference=sample(self.app.project_root,"四孔样板") if name=="H3 改孔" else None
            self.accept(sample(self.app.project_root,name),name)
            if reference:
                self.reference=next(h for h in candidates(reference) if h["name"]=="H3")
                index=next(i for i,h in enumerate(self.items) if h["name"]=="H3")
                self.table.selection_set(str(index))
                self.table.focus(str(index))
                self.view("plan")
        except (ValueError,OSError) as exc:
            self.message(exc,RED)

    def choose(self):
        path=filedialog.askopenfilename(title="选择原生 PCB 工程",parent=self.root,
                                       filetypes=[("嘉立创 EDA 专业版","*.eprj3")])
        if path:
            self.load(Path(path))

    def reload(self):
        if self.demo:
            self.load(self.app.project_root/"samples"/SAMPLES[self.demo][1])
        elif self.project:
            self.load(self.project,(self.pcb or {}).get("pcb_id"))

    def read_choice(self):
        i=self.board_combo.current()
        if 0 <= i < len(self.choices):
            self.load(self.project,self.choices[i]["id"])
        else:
            self.message("请选择目标 PCB。",AMBER)

    def load(self,project,ident=None):
        if self.busy:
            return
        self.reset_source(Path(project))
        exe=self.app.exe_var.get()
        if not exe:
            self.error="请返回主界面，在“路径与容差”中指定嘉立创 EDA 专业版程序。"
            self.message(self.error,RED)
            return
        work=self.app.runtime_dir/"eda"
        self.start("read",lambda progress:read_project(exe,project,ident,work,progress,read_single=True))

    def use_current(self,project,pcb):
        self.reset_source(project)
        def validate(progress):
            ensure_current(project,pcb)
            return pcb
        self.start("cache",validate)

    def save(self):
        if self.busy or not self.shell or not self.confirmed.get():
            return
        before=(self.pcb,self.shell)
        folder=filedialog.askdirectory(parent=self.root,title="选择保存位置，自动新建底壳目录",mustexist=True)
        if folder and before[0] is self.pcb and before[1] == self.shell:
            self.save_to(folder)

    def save_to(self,folder):
        if self.busy or not self.shell or not self.confirmed.get():
            return
        pcb,shell,project,demo=self.pcb,self.shell,self.project,self.demo
        self.start("save",lambda progress:export(folder,pcb,shell,project=project,demo=demo))

    def reveal(self,report):
        if not self.last:
            return
        try:
            if report:
                from hashlib import sha256
                path=self.last/"尺寸复核.html"
                for name,digest in self.record["files"].items():
                    if sha256((self.last/name).read_bytes()).hexdigest()!=digest:
                        raise ValidationError("导出文件已更改，请再次导出复核。")
                os.startfile(path)
            else:
                os.startfile(self.last)
        except (OSError,ValueError) as exc:
            self.message(exc,RED)

    def start(self,kind,fn):
        queue=self.events
        def run():
            try:
                result=fn(lambda text:queue.put(("progress",text)))
                queue.put((kind,result))
            except Exception as exc:
                queue.put(("error",str(exc)))
        self.started=time.perf_counter()
        self.elapsed_seconds = -1
        self.busy=True
        self.last=self.record=None
        self.links.pack_forget()
        self.sync()
        self.message({"save":"正在生成并回读 STL、DXF…","cache":"正在核对已读 PCB 与当前工程…",
                      "read":"正在读取原生工程…"}[kind])
        self.progress.pack(side="right",padx=self.p(12))
        self.progress.start(15)
        try:
            Thread(target=run,name="U-shell-files",daemon=True).start()
        except RuntimeError as exc:
            queue.put(("error",str(exc)))

    def acknowledge(self):
        self.sync()
        self.message("已确认所选安装孔，可导出后复核。" if self.confirmed.get() else "请确认选孔后再导出。")

    def sync(self):
        for widget in self.controls:
            widget.state(["disabled"] if self.busy else ["!disabled"])
        self.reload_btn.configure(text="读取原板" if self.demo else "重新读取")
        self.reload_btn.state(["disabled"] if self.busy or not (self.demo or self.project) else ["!disabled"])
        self.export_btn.state(["disabled"] if self.busy or not self.shell or not self.confirmed.get() else ["!disabled"])
        self.confirm.state(["disabled"] if self.busy or not self.shell else ["!disabled"])

    def finish(self,kind,data):
        self.busy=False
        self.progress.stop()
        self.progress.pack_forget()
        self.sync()
        elapsed=time.perf_counter()-self.started
        if not self.shell:
            self.head.configure(text="等待读取 PCB")
        if kind=="error":
            if self.pcb and self.project and "重新读取 PCB" in data:
                self.reset_source(self.project)
            if not self.shell:
                self.error=data
                self.head.configure(text="读取未完成")
                self.schedule()
            self.message(data,RED)
        elif kind=="save":
            self.last,self.record=data
            self.links.pack(fill="x",pady=(self.p(6),0))
            self.message(f"导出并回读完成　·　{len(self.shell.holes)} 孔　·　{elapsed:.2f} 秒　·　{self.last.name}",GREEN)
        elif data.get("pcb_id") is None:
            self.head.configure(text="请选择 PCB")
            self.choices=data["pcbs"]
            self.switch.pack(fill="x",before=self.nav,pady=(0,self.p(10)))
            self.board_combo.configure(values=[self.app._pcb_title(b) for b in self.choices])
            self.error="工程含多块 PCB，请在上方列表选择并读取。"
            self.schedule()
            self.message(self.error,AMBER)
        else:
            self.accept(data)
            if self.shell:
                action="复用已读 PCB" if kind=="cache" else "原生读取"
                self.message(f"{action} {elapsed:.2f} 秒。请核对安装孔用途并勾选确认。",BLUE)

    def poll(self):
        self.poll_id=None
        try:
            while True:
                kind,data=self.events.get_nowait()
                if kind=="progress":
                    self.message(data)
                else:
                    if getattr(self,"_exit_after_job",False):
                        self.busy=False
                        self.progress.stop()
                        if finish_exit(self, kind!="error"):
                            return
                    self.finish(kind,data)
        except Empty:
            pass
        except (ValueError,OSError) as exc:
            self.message(exc,RED)
        if self.busy and not self.shell:
            elapsed = int(time.perf_counter() - self.started)
            if elapsed != self.elapsed_seconds:
                self.elapsed_seconds = elapsed
                self.head.configure(text=f"正在读取 PCB    ·    已用 {elapsed} 秒")
        if self.worker:
            result=self.worker.poll()
            if result and self.current(result.key):
                if result.error:
                    self.message(f"保留轮廓预览，精细绘制失败。{result.error}", RED)
                else:
                    try:
                        image = tk.PhotoImage(master=self.canvas,data=result.value,format="PNG")
                    except tk.TclError as exc:
                        self.message(f"保留轮廓预览，无法显示精细图。{exc}", RED)
                    else:
                        self.canvas.delete("all")
                        self.image = image
                        self.canvas.create_image(self.canvas.winfo_width()/2,self.canvas.winfo_height()/2,
                                                 image=image,tags="solid")
        self.poll_id=self.root.after(35,self.poll)

    def cancel_model(self):
        if self.refine_id:
            self.root.after_cancel(self.refine_id)
            self.refine_id = None
        if self.worker and self.request is not None:
            self.worker.invalidate()
        self.request = None

    def current(self, request):
        return (request is not None and request == self.request and self.mode == "solid"
                and request == (self.shell, self.canvas.winfo_width(), self.canvas.winfo_height(),
                                self.yaw, self.pitch, self.zoom, self.navigation.offset))

    def refine(self, request):
        self.refine_id = None
        if not self.current(request):
            return
        if not self.worker:
            self.worker = LatestPreviewRenderer(plot.render)
        self.worker.submit(request, request)

    def refresh(self,*_):
        if self.setting or self.busy:
            return
        self.last=self.record=None
        self.links.pack_forget()
        self.shell=None
        self.cancel_model()
        for a,btn in self.rotations.items():
            choice(btn,a==self.angle.get())
        self.count.configure(text=f"安装孔   {len(self.selected)} / {len(self.items)}")
        self.head.configure(text="等待读取 PCB" if not self.pcb else "请检查输入")
        self.flat_label.configure(text="展开尺寸\n—")
        self.detail.configure(text="")
        self.error="请打开原生工程或选择离线样板。"
        for field in self.fields.values():
            field.state(["!invalid"])
        if self.pcb:
            try:
                settings=Settings.parse({k:v.get().strip() for k,v in self.vars.items()},self.angle.get())
                ids=[h["id"] for h in self.items if h["id"] in self.selected]
                self.shell=plan(self.pcb,ids,settings)
                self.head.configure(text="外形   "+dims(self.shell.outside)+" mm")
                self.flat_label.configure(text="展开尺寸\n"+dims(self.shell.flat))
                self.source.configure(text=self.source_name+
                                      "    |    板框 "+dims((self.shell.width,self.shell.depth))+" mm")
                self.message(("可直接试调参数。点击“读取原板”可用本机 EDA 重读样件。" if self.demo else "导出时自动复核模型和展开图。") if self.confirmed.get()
                             else "确认所选孔用于安装后即可导出。", MUTED if self.confirmed.get() else AMBER)
            except ValueError as exc:
                self.error=str(exc)
                self.source.configure(text=self.source_name)
                self.message(self.error,RED)
                for key,label,*_ in FIELDS:
                    if self.error.startswith(label):
                        self.fields[key].state(["invalid"])
        self.sync()
        plot.section(self.section,self.shell,self.p)
        if not self.shell:
            self.image = self.drag = None
            self.canvas.delete("all")
        self.schedule(immediate=True)

    def view(self,mode):
        self.drag = None
        if self.mode == mode and self.canvas.find_all():
            self.schedule()
            return
        self.mode=mode
        self.navigation.clear()
        for key,btn in self.views.items():
            choice(btn,key==mode)
        if mode=="solid":
            self.reset_view.pack(side="right")
        else:
            self.reset_view.pack_forget()
        self.canvas.configure(cursor="fleur" if mode=="solid" else "arrow")
        self.cancel_model()
        self.schedule(immediate=True)

    def fit(self,event=None):
        self.drag = None
        self.navigation.clear()
        self.yaw,self.pitch,self.zoom=18,49,1
        self.schedule()

    def orbit_key(self,event):
        if self.mode!="solid":
            return
        name=event.keysym
        if name in ("Left","Right","Up","Down"):
            self.yaw=(self.yaw+{"Left":-10,"Right":10}.get(name,0))%360
            self.pitch=max(-90,min(90,self.pitch+{"Up":10,"Down":-10}.get(name,0)))
        elif name in ("plus","equal","minus","KP_Add","KP_Subtract"):
            self.navigation.zoom_at(*self.navigation.center(),1/1.13 if name in ("minus","KP_Subtract") else 1.13)
            return "break"
        elif name=="Home":
            self.fit()
        else:
            return
        self.schedule()
        return "break"

    def press(self,event):
        self.canvas.focus_set()
        if self.mode=="solid":
            self.drag=event.x,event.y,self.yaw,self.pitch

    def move(self,event):
        if self.drag and self.mode=="solid":
            x,y,yaw,pitch=self.drag
            self.yaw,self.pitch=orbit_angles(yaw,pitch,event.x-x,event.y-y,sense=-1)
            self.schedule()

    def release(self,event):
        if self.drag and self.mode == "solid":
            self.move(event)
        self.drag=None

    def schedule(self,event=None,*,immediate=False):
        if immediate:
            if self.paint_id:
                self.root.after_cancel(self.paint_id)
            self.paint_id = self.root.after_idle(self.paint)
        elif self.paint_id is None:
            self.paint_id=self.root.after(8,self.paint)

    def empty(self,text):
        cv=self.canvas
        cv.delete("all")
        cv.create_text(cv.winfo_width()/2,cv.winfo_height()/2,text=text,fill=MUTED,
                       width=max(50,cv.winfo_width()-self.p(56)),font=(FACE,11),justify="center")

    def paint(self):
        self.paint_id=None
        cv=self.canvas
        w,h=cv.winfo_width(),cv.winfo_height()
        if w<10 or h<10:
            return
        if not self.shell:
            self.empty("正在核对工程，请稍候…" if self.busy else self.error)
            return
        if self.mode=="solid":
            self.detail.configure(text="中键旋转 · Ctrl+中键平移 · 双击中键全图　/　仅底壳")
            request=self.shell,w,h,self.yaw,self.pitch,self.zoom,self.navigation.offset
            if request==self.request:
                return
            self.cancel_model()
            cv.delete("all")
            self.image = None
            plot.live(cv, request)
            self.request=request
            self.refine_id = self.root.after(135, self.refine, request)
        else:
            cv.delete("all")
            self.image = None
            selected=self.table.selection()
            active=self.items[int(selected[0])]["id"] if selected else None
            flat=self.mode=="flat"
            hole=next((h for h in self.shell.holes if h.ident==active),None)
            before=None
            if hole and self.reference and hole.label==self.reference["name"]:
                before=transform_point((self.reference["x"],self.reference["y"]),self.shell.placement())
            plot.plan_view(cv,self.shell,flat,active,self.p,before)
            if hole:
                x=hole.x+(self.shell.shift if flat else 0)
                text=f"{hole.label}     X {x:.3f}     Y {hole.y:.3f}     Φ {hole.diameter:.3f} mm    /    以本图左下角为原点"
                if before:
                    axis="Y" if self.shell.settings.rotation else "X"
                    change=hole.y-before[1] if axis=="Y" else hole.x-before[0]
                    text=f"H3 对比四孔样板    {axis} {change:+.3f} mm    ·    灰虚线为原孔    ·    新孔 X {x:.3f}  Y {hole.y:.3f} mm"
            elif active:
                text="此孔已取消选用，不会在底壳上开孔。"
            else:
                text="虚线为上折中心，纯轮廓文件不含折弯线。" if flat else "蓝色为板框投影，灰色为两侧壁。点右侧孔号查看坐标。"
            self.detail.configure(text=text)
