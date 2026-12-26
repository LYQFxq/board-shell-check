"""A paired operations page. It never mutates the open design or its source."""
from datetime import datetime
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from .ui_lifetime import watch
from .bench import prepare, evaluate, alternative
from .bench_fit import (ACTIONS, HEAD, NAMES, RESULTS, EDGES, blank, inspect, rebase,
                        legacy_reference)
from .bench_geometry import FIELDS, STEPS, example
from .bench_print import recommendation
from .bench_record import export, replay, entry, rows, label, mm, worst, STATE, DOCUMENT
from .layout_scene import review_scene
from .service_project import fingerprint
from .ui_theme import WHITE, RED, AMBER, MUTED, GREEN, WASH, INK, DIGITS, UNIT, auto_scrollbar
from .ui_navigation import back_link, choice
from .ui_bench_plot import draw


def _prepare_bench(results, cancelled, scene, plan, folder, demo):
    """Only model data crosses this boundary. Tk and source guards stay on the UI thread."""
    try:
        if scene is None:
            scene = review_scene(folder)
        if cancelled.is_set():
            return
        base = prepare(scene, plan)
        if cancelled.is_set():
            return
        cfg = example()
        # Outside the demonstration fixture never silently add a second rib.
        if not demo:
            cfg["rib"] = False
        result = base, evaluate(base, cfg), alternative(base, cfg)
    except Exception as exc:
        results.put((None, str(exc) or "无法核对装配资料，请检查来源文件。"))
    else:
        results.put((result, None))


def open_bench(app, *, scene=None, plan=None, review=None, guard=None):
    if getattr(app, "bench_page", None):
        return
    try:
        if guard:
            guard()
        stamp = fingerprint([scene, plan]) if scene is not None else None
    except (ValueError, OSError) as exc:
        messagebox.showerror("无法打开装配复核", str(exc), parent=app.root)
        return
    page = BenchPage(app, guard)
    app.bench_page = page
    page.enter(scene, plan, review, stamp)
    return page


def button(parent, title, fn, style="Tint"):
    return ttk.Button(parent, text=title, command=fn, cursor="hand2", style=style+".TButton")


def scroll(tab, px):
    tab.grid_columnconfigure(0, weight=1)
    tab.grid_rowconfigure(0, weight=1)
    cv = tk.Canvas(tab, bg=WHITE, width=1, height=1, highlightthickness=0)
    cv.grid(row=0, column=0, sticky="nsew")
    auto_scrollbar(tab, cv)
    frame = ttk.Frame(cv, padding=px(12))
    window = cv.create_window(0, 0, anchor="nw", window=frame)
    cv.bind("<Configure>", lambda e: cv.itemconfigure(window, width=e.width))
    frame.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
    def wheel(e):
        if frame.winfo_height() > cv.winfo_height():
            cv.yview_scroll(-1 if e.delta > 0 else 1, "units")
        return "break"
    def follow(e):
        y = e.widget.winfo_rooty()-frame.winfo_rooty()
        top = cv.canvasy(0)
        if y < top or y+e.widget.winfo_height() > top+cv.winfo_height():
            cv.yview_moveto(max(0, y-px(40))/max(1, frame.winfo_height()))
    def finish(w):
        if not isinstance(w, (ttk.Treeview, ttk.Scrollbar)):
            w.bind("<MouseWheel>", wheel)
        if isinstance(w, (ttk.Entry, ttk.Button, ttk.Checkbutton, ttk.Treeview)):
            w.bind("<FocusIn>", follow, add=True)
        for child in w.winfo_children():
            finish(child)
    return frame, lambda: finish(cv)


class BenchPage:
    def __init__(self, app, guard):
        self.app, self.guard = app, guard
        self.top, self.p = app.root, app._px
        self.busy = True
        self.base = self.report = None
        self.results = SimpleQueue()
        self.cancelled = Event()
        self.poll_id = None
        self.form = blank()
        self.loading = self.dirty = self.changed = False
        self.page = ttk.Frame(self.top, style="Ground.TFrame")
        self.path = None
        self.vars, self.fields, self.board_buttons = {}, {}, {}

    def enter(self, scene, plan, review, stamp):
        self.title, self.focus = self.top.title(), self.top.focus_get()
        self.layout = [(w, w.pack_info()) for w in self.top.pack_slaves()]
        for w, _ in self.layout:
            w.pack_forget()
        self.top.title("装配复核　·　"+self.title)
        self.page.pack(fill="both", expand=True)
        self.nav = ttk.Frame(self.page, style="Nav.TFrame")
        self.nav.pack(fill="x")
        back_link(self, self.nav, self.close, self.p)
        ttk.Label(self.nav, text="装配复核", style="Title.TLabel").pack(side="left")
        self.back_button.focus_set()
        self.notice = ttk.Label(self.page, text="正在核对两版资料和壳体模型，可随时返回", style="Status.TLabel")
        self.notice.pack(anchor="w", padx=self.p(20), pady=self.p(20))
        self.stamp = stamp
        self.owner = self.app.layout_page if scene is not None else None
        self.started = monotonic()
        self.seconds = 0
        demo = scene is None and review is None
        folder = review or self.app.project_root/"samples/layout/dual"
        args = self.results, self.cancelled, scene, plan, folder, demo
        try:
            Thread(target=_prepare_bench, args=args, daemon=True, name="bench-read").start()
        except RuntimeError as exc:
            self.fail(str(exc))
            return
        self.poll_id = self.page.after(20, self.poll)

    def fail(self, message):
        self.close()
        messagebox.showerror("无法打开装配复核", message, parent=self.top)

    def poll(self):
        self.poll_id = None
        if self.app.bench_page is not self:
            return
        try:
            result, error = self.results.get_nowait()
        except Empty:
            seconds = int(monotonic() - self.started)
            if seconds > self.seconds:
                self.seconds = seconds
                self.notice.configure(text=f"正在核对两版资料和壳体模型，已用 {seconds} 秒，可随时返回")
            self.poll_id = self.page.after(24, self.poll)
            return
        if error:
            return self.fail(error)
        base = result[0]
        try:
            # A delayed read must not silently attach to a replacement plan or changed files.
            if self.owner and (self.app.layout_page is not self.owner or
                               self.owner.scene is not base.scene or self.owner.plan is not base.plan):
                raise ValueError("排布工程已切换，请重新打开装配复核。")
            if self.stamp is not None and self.stamp != fingerprint([base.scene, base.plan]):
                raise ValueError("排布内容已改变，请重新打开装配复核。")
            if self.guard:
                self.guard()
            base.verify()
        except (ValueError, OSError) as exc:
            return self.fail(str(exc))
        self.base, self.report, self.suggestion = result
        self.key, self.board = worst(self.report)
        self.notice.destroy()
        self.build()
        self.populate()
        self.refresh()
        self.busy = False
        self.table.focus_set()

    def confirm(self, msg):
        return messagebox.askyesno("装配复核", msg, parent=self.top, default="no")

    def close(self):
        if self.app.bench_page is not self:
            return True
        if (self.dirty or self.changed) and not self.confirm("工单有未保存的更改。放弃更改并返回？"):
            return False
        self.cancelled.set()
        if self.poll_id is not None:
            self.page.after_cancel(self.poll_id)
            self.poll_id = None
        self.busy = False
        self.app.bench_page = None
        self.app.destroy_page(self.page)
        for w, options in self.layout:
            w.pack(**options)
        self.top.title(self.title)
        if self.focus and self.focus.winfo_exists():
            self.focus.focus_set()
        else:
            self.top.focus_set()
        return True

    def shortcut(self, event):
        if event.keysym == "F4":
            self.close()
        elif self.busy:
            return "break"
        elif event.keysym == "Return":
            self.calculate()
        elif event.keysym == "s":
            self.save_btn.invoke()
        return "break"

    def note(self, text, color=MUTED):
        self.status.configure(text=text, foreground=color)

    def warn(self, exc):
        self.note(str(exc), RED)
        return False

    def validate(self):
        if self.guard:
            self.guard()
        self.base.verify()

    def build(self):
        p = self.p
        nav = self.nav
        source = "双板排布" if self.base.plan else "两版共壳"
        ttk.Label(nav, text=f"{source}　/　J1 双位端子", style="Version.TLabel").pack(side="left", padx=p(16))
        self.save_btn = button(nav, "另存工单与试件", self.save_dialog, "Action")
        self.save_btn.pack(side="right")
        button(nav, "读入工单", self.read_dialog, "Nav").pack(side="right", padx=p(8))
        self.status = ttk.Label(self.page, text="尺寸单位 mm　·　前窗投影与操作路径分开判定", style="Status.TLabel")
        self.status.pack(side="bottom", fill="x", padx=p(16), pady=(0,p(8)))
        center = ttk.Frame(self.page, style="Ground.TFrame", padding=p(12))
        center.pack(fill="both", expand=True)
        center.columnconfigure(0, weight=1)
        center.columnconfigure(1, minsize=p(340))
        center.rowconfigure(0, weight=1)
        left = ttk.Frame(center, padding=p(16))
        left.grid(row=0, column=0, sticky="nsew", padx=(0,p(12)))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=3)
        left.rowconfigure(4, weight=1)
        title = ttk.Frame(left)
        title.grid(row=0, column=0, sticky="ew")
        self.head = ttk.Label(title, style="Subhead.TLabel")
        self.head.pack(side="left", fill="x", expand=True)
        for k in "BA":
            b = button(title, f" {k} 版 ", lambda k=k: self.select(self.key, k), "Compact")
            b.pack(side="right", padx=(p(4),0))
            self.board_buttons[k] = b
        self.canvas = tk.Canvas(left, bg=WASH, highlightthickness=0, width=1, height=p(135))
        self.canvas.grid(row=1, column=0, sticky="nsew", pady=p(8))
        self.canvas.bind("<Configure>", lambda e: draw(self))
        from .view_controls import Navigation
        self.plan_zoom=1.
        self.navigation=Navigation(self.canvas,self,"plan_zoom",lambda:draw(self),
                                   enabled=lambda:bool(self.report and not self.busy))
        self.detail = ttk.Label(left, style="Strong.TLabel")
        self.detail.grid(row=2, column=0, sticky="ew")
        line = ttk.Frame(left)
        line.grid(row=3, column=0, sticky="ew", pady=(p(4),p(4)))
        self.cause = ttk.Label(line, style="Caption.TLabel")
        self.cause.pack(side="left", fill="x", expand=True)
        self.try_btn = button(line, "试算", self.try_next)
        self.try_btn.pack(side="right")
        pane = ttk.Frame(left)
        pane.grid(row=4, column=0, sticky="nsew")
        pane.rowconfigure(0, weight=1)
        pane.columnconfigure(0, weight=1)
        cols = ("step", "A", "B", "diff", "limit")
        self.table = t = ttk.Treeview(pane, columns=cols, show="headings", height=7, selectmode="browse")
        t.grid(row=0, column=0, sticky="nsew")
        for k, name, width in zip(cols, ("工序", "A 净距", "B 净距", "变化 B−A", "限制对象"), (115,78,78,90,120)):
            anchor = "w" if k in ("step","limit") else "e"
            t.heading(k, text=name, anchor=anchor)
            t.column(k, width=p(width), minwidth=p(64), anchor=anchor)
        t.tag_configure("bad", foreground=RED)
        t.tag_configure("ok", foreground=INK)
        t.bind("<<TreeviewSelect>>", self.picked)
        t.bind("<ButtonRelease-1>", self.clicked)
        auto_scrollbar(pane,t)
        auto_scrollbar(pane,t,"horizontal",row=1,column=0)
        rail = ttk.Frame(center, width=p(348), height=1)
        rail.grid(row=0,column=1,sticky="nsew")
        rail.pack_propagate(False)
        self.tabs = ttk.Notebook(rail)
        self.tabs.pack(fill="both", expand=True)
        for heading, build in (("改版影响", self.impact), ("操作条件", self.settings), ("实测回填", self.feedback)):
            tab = ttk.Frame(self.tabs)
            self.tabs.add(tab,text=heading)
            f, finish = scroll(tab, p)
            build(f)
            finish()

    def impact(self, f):
        self.infos = {}
        def section(k, heading):
            ttk.Label(f, text=heading, style="Section.TLabel").pack(anchor="w", pady=(self.p(8), self.p(4)))
            lbl = ttk.Label(f, wraplength=self.p(288), justify="left")
            lbl.pack(anchor="w", fill="x", pady=(0, self.p(8)))
            self.infos[k] = lbl
        section("move", "端子位置")
        section("window", "前窗余量")
        section("assembly", "操作与排布")
        if self.report["issues"]:
            rows = self.report["issues"]
            bad = sum(x["level"]=="需改" for x in rows)
            ttk.Label(f,text=f"设计工程　需改 {bad}　待核 {len(rows)-bad}",style="Strong.TLabel",
                      foreground=RED if bad else AMBER).pack(anchor="w",pady=(self.p(12),self.p(4)))
            pane = ttk.Frame(f)
            pane.pack(fill="x")
            pane.columnconfigure(0, weight=1)
            t = self.issue_table = ttk.Treeview(pane,columns=("item",),show="tree",height=min(4,len(rows)),selectmode="browse")
            t.column("#0",width=self.p(56),stretch=False)
            t.column("item",width=self.p(198))
            for i, issue in enumerate(rows):
                t.insert("", "end",iid=str(i),text=issue["level"],values=(issue["title"],))
            t.grid(row=0,column=0,sticky="ew")
            auto_scrollbar(pane,t)
            auto_scrollbar(pane,t,"horizontal",row=1,column=0)
            t.selection_set("0")
            t.focus("0")
            t.bind("<Double-1>",lambda e:self.follow_issue())
            t.bind("<Return>",lambda e:self.follow_issue())
            button(f,"返回并定位所选问题",self.follow_issue).pack(anchor="w",pady=self.p(4))
        section("job", "样件处理")
        button(f, "修改操作条件", lambda:self.tabs.select(1)).pack(anchor="w", pady=self.p(8))
        self.ref_id = ttk.Label(f, style="Caption.TLabel")
        self.ref_id.pack(anchor="w")

    def follow_issue(self):
        layout = self.app.layout_page
        if not layout or not self.issue_table.selection():
            return
        issue = self.report["issues"][int(self.issue_table.selection()[0])]
        if not self.close():
            return
        desk = layout.review
        desk.open()
        desk.filter.set("全部")
        for iid, item in desk.rows.items():
            if all(getattr(item,k)==v for k,v in issue.items()):
                desk.table.selection_set(iid)
                desk.table.see(iid)
                desk.table.focus(iid)
                return
        layout.note("原问题已发生变化，请重新查看当前复核项。",AMBER)

    def settings(self, f):
        p = self.p
        toggles = {"rib": "增加固定横筋（至腔顶）", "lid_open": "开盖操作，移走盖上部件",
                   "confirmed": "已核对工装、尺寸和装配条件"}
        def flag(k):
            self.vars[k] = v = tk.BooleanVar(f)
            ttk.Checkbutton(f,text=toggles[k],variable=v).pack(anchor="w", pady=p(4))
        bar = ttk.Frame(f)
        bar.pack(fill="x")
        self.apply_btn = button(bar, "重新计算", self.calculate, "Action")
        self.apply_btn.pack(side="left")
        button(bar, "撤回编辑", self.restore, "Ghost").pack(side="right")
        flag("lid_open")
        flag("confirmed")
        self.rib_entries = []
        for index,(key, title, *_) in enumerate(FIELDS):
            if index in (0,4,8,11):
                if index == 11:
                    flag("rib")
                else:
                    ttk.Label(f, text={0:"端子和导线",4:"螺丝刀",8:"退刀与净距"}[index],
                              style="Strong.TLabel").pack(anchor="w",pady=(p(8),p(4)))
                frame = ttk.Frame(f)
                frame.pack(fill="x")
                frame.columnconfigure(0,weight=1)
                frame.columnconfigure(1,weight=1)
                n = 0
            row, col = divmod(n,2)
            ttk.Label(frame,text=title,style="Caption.TLabel").grid(row=2*row,column=col,sticky="w",pady=(p(4),0))
            self.vars[key] = v = tk.StringVar(f)
            e = ttk.Entry(frame,width=7,textvariable=v,justify="right",font=DIGITS)
            e.grid(row=2*row+1,column=col,sticky="ew",padx=(0,p(8)))
            if index >= 11:
                self.rib_entries.append(e)
            n += 1
        for key, v in self.vars.items():
            watch(self.page, v, lambda *_, key=key:self.edit(key))
        ttk.Label(f,text="横移为带方向的 X 位移。调参只影响工单，不会修改 PCB 或外壳。",wraplength=p(284),
                  style="Caption.TLabel").pack(anchor="w",pady=p(12))
        button(f,"应用并重算",self.calculate,"Action").pack(anchor="w")

    def feedback(self, f):
        p = self.p
        self.fit_title = ttk.Label(f, style="Section.TLabel")
        self.fit_title.pack(anchor="w")
        self.fit_summary = ttk.Label(f, wraplength=p(284), style="Caption.TLabel")
        self.fit_summary.pack(anchor="w", pady=(p(4),p(8)))
        self.identity = {}
        for key, title in zip((*HEAD,"error"), (*NAMES,"合成误差 E")):
            line = ttk.Frame(f)
            line.pack(fill="x", pady=p(2))
            ttk.Label(line,text=title,width=13).pack(side="left")
            self.fields[key] = v = tk.StringVar(f)
            edit = ttk.Entry(line,width=8,textvariable=v)
            edit.pack(side="left",fill="x",expand=True)
            if key in HEAD:
                self.identity[key] = edit
                edit.bind("<FocusOut>", lambda e:self.lock_identity(), add=True)
        self.reset_fit = button(f,"更换样件或量具",self.new_fit,"Ghost")
        self.reset_fit.pack(anchor="w", pady=(p(4),0))
        ttk.Label(f,text="每次重新定位，填四边投影余量（遮挡填负值）。",
                  wraplength=p(284),style="Caption.TLabel").pack(anchor="w",pady=p(8))
        table = ttk.Frame(f)
        table.pack(fill="x")
        for j, heading in enumerate(("次",*EDGES)):
            ttk.Label(table,text=heading,anchor="center").grid(row=0,column=j,sticky="ew")
            if j:
                table.columnconfigure(j,weight=1)
        for i in range(3):
            ttk.Label(table,text=str(i+1),width=2).grid(row=i+1,column=0)
            for j in range(4):
                self.fields[i,j] = v = tk.StringVar(f)
                ttk.Entry(table,width=3,font=UNIT,textvariable=v,justify="right").grid(
                    row=i+1,column=j+1,padx=p(2),pady=p(2),sticky="ew")
        self.fields["seated"] = v = tk.BooleanVar(f)
        ttk.Checkbutton(f,text="三次均按同一基准定位",variable=v).pack(anchor="w",pady=p(8))

        ops = ttk.Frame(f)
        ops.pack(fill="x")
        for j,key in enumerate(ACTIONS):
            self.fields[key] = v = tk.StringVar(f)
            ops.columnconfigure(j,weight=1)
            ttk.Label(ops,text=STEPS[key],style="Caption.TLabel").grid(row=0,column=j,sticky="w")
            combo = ttk.Combobox(ops,textvariable=v,width=4,values=tuple(RESULTS.values()),state="readonly")
            combo.grid(row=1,column=j,sticky="ew",padx=(0,p(4)))
        ttk.Label(f,text="试配备注 / 照片编号",style="Caption.TLabel").pack(anchor="w",pady=(p(8),p(4)))
        self.fields["note"] = tk.StringVar(f)
        ttk.Entry(f,textvariable=self.fields["note"]).pack(fill="x")
        for v in self.fields.values():
            watch(self.page, v, self.measured)
        button(f,"对照 0.9.1 骨架表",self.legacy,"Ghost").pack(anchor="w",pady=p(8))

    def lock_identity(self):
        started = self.form["boards"] != blank()["boards"]
        for k, widget in self.identity.items():
            if self.top.focus_get() is not widget:
                widget.state(["readonly" if started and self.form[k].strip() else "!readonly"])

    def new_fit(self):
        if self.form == blank() or not self.confirm("更换样件或量具将清空 A、B 两版的读数和试配记录，保留装配条件。已保存的工单不变。继续？"):
            return
        self.form = blank()
        self.changed = True
        self.load_measurements()
        self.note("已开始新批次，请重新填写两版实测记录。")

    def edit(self, key):
        if self.loading:
            return
        self.dirty = True
        if key != "confirmed" and self.vars["confirmed"].get():
            self.vars["confirmed"].set(False)
        self.rib_state()
        self.save_btn.state(["disabled"])
        self.try_btn.state(["disabled"])
        self.head.configure(text="操作条件已更改，待重算", foreground=AMBER)
        self.note("当前图表为上次结果。按 Ctrl+Enter 重算，或撤回编辑。", AMBER)

    def rib_state(self):
        for e in self.rib_entries:
            e.state(["!disabled" if self.vars["rib"].get() else "disabled"])

    def restore(self):
        self.populate()
        self.refresh()
        self.note("已恢复上次计算的操作条件。")

    def populate(self):
        self.loading = True
        try:
            for k, v in self.vars.items():
                x = self.report["settings"][k]
                v.set(x if isinstance(x,bool) else str(x).removesuffix(".0"))
            self.rib_state()
            self.dirty = False
            self.save_btn.state(["!disabled"])
            self.load_measurements()
        finally:
            self.loading = False

    def load_measurements(self):
        before, self.loading = self.loading, True
        try:
            e = self.form["boards"][self.board]
            for k,v in self.fields.items():
                if k in HEAD:
                    v.set(self.form[k])
                elif k in ACTIONS:
                    v.set(RESULTS[e["actions"][k]])
                elif isinstance(k,tuple):
                    v.set(e["readings"][k[0]][k[1]])
                else:
                    v.set(e[k])
        finally:
            self.loading = before
        self.fit_update()

    def measured(self, *_):
        if self.loading:
            return
        self.changed = True
        e = self.form["boards"][self.board]
        for k,v in self.fields.items():
            if k in HEAD:
                self.form[k] = v.get()
            elif k in ACTIONS:
                e["actions"][k] = next((id for id,s in RESULTS.items() if s==v.get()), "")
            elif isinstance(k,tuple):
                e["readings"][k[0]][k[1]] = v.get()
            else:
                e[k] = v.get()
        self.fit_update()

    def fit_update(self):
        self.lock_identity()
        try:
            m = inspect(self.report, self.form)[self.board]
            self.fit_title.configure(text=f'{self.board} 版　前窗{m["state"]}　·　操作{m["trial"]}')
            text = (f'含误差 {mm(m["low"])} 至 {mm(m["high"])} mm' if "low" in m else m["reason"])
            self.fit_summary.configure(text=text,foreground=RED if m["state"]=="不足" or m["trial"]=="受阻" else MUTED)
        except ValueError as exc:
            self.fit_title.configure(text=self.board+" 版　读数待核")
            self.fit_summary.configure(text=str(exc),foreground=RED)

    def calculate(self, cfg=None):
        try:
            self.validate()
            if cfg is None:
                cfg = {k:v.get() for k,v in self.vars.items()}
            report = evaluate(self.base,cfg)
            suggested = alternative(self.base, cfg)
            form = rebase(self.report,report,self.form)
            if form != self.form and not self.confirm("操作条件改变，需要清空旧的进线、进刀、退刀试配状态。保留窗口读数和备注，继续？"):
                return False
        except (OSError,ValueError) as exc:
            return self.warn(exc)
        self.changed |= report["settings"] != self.report["settings"]
        self.report, self.suggestion, self.form = report, suggested, form
        self.key,self.board = worst(report)
        self.populate()
        self.refresh()
        self.note("已按两版重算。原 PCB 与模型未修改。" if not cfg["confirmed"] else "已按确认的操作条件重算。")
        return True

    def try_next(self):
        if self.suggestion and not self.dirty:
            s = self.suggestion
            self.calculate(dict(self.report["settings"], **{s["key"]:s["value"]}, confirmed=False))

    def refresh(self):
        self.table.delete(*self.table.get_children())
        r = self.report
        a,b = r["boards"].values()
        for key in rows(r):
            x,y = entry(a,key),entry(b,key)
            target = min((x,y),key=lambda s:s["margin"])
            self.table.insert("", "end", iid=key, values=(label(key),mm(x["clearance"]),mm(y["clearance"]),
                              mm(y["clearance"]-x["clearance"]),target["object"]),
                              tags=("bad" if target["status"]=="blocked" else "ok",))
        ch = r["changes"]
        dx = ch["changed"][0]["dx_mm"]
        self.infos["move"].configure(text=f'J1　X {dx:+.3f} mm　·　两引脚随动\n板框与 {ch["mounts_kept"]} 个安装孔保持，另 {ch["unchanged_parts"]} 件未移。')
        w, old = r["window"], r["original"]
        def side(b):
            return min(b["revised"].values())
        self.infos["window"].configure(text=(
            f'窗宽 {old[2]-old[0]:.2f} → {w[2]-w[0]:.2f} mm\n'
            f'B 版原窗右余量 {mm(b["original"]["right"])} mm\n'
            f'共窗最小值　A {side(a):.3f}　B {side(b):.3f}\n要求 ≥ {mm(r["required"])} mm'))
        count = len(a["blocked"])+len(b["blocked"])
        plan = ("排布未通过，请返回处理" if not r["mechanical"] else
                f"带入 {len(self.base.members)} 件，移走 {len(r['removed'])} 件" if self.base.plan else "仅板上件，未带入额外排布")
        self.infos["assembly"].configure(text=f'{plan}\n{"已核尺寸" if r["settings"]["confirmed"] else "尺寸待核"}　·　{count} 项受阻\n'
            f'{"开盖" if r["settings"]["lid_open"] else "未开盖"}　/　{"含附加横筋" if r["rib"] else "无附加横筋"}',
            foreground=RED if not r["mechanical"] else INK)
        self.infos["job"].configure(text="两版共用一件前窗试件，不含附加横筋。\n改窗需换件，改刀具只重试操作。")
        self.ref_id.configure(text="前窗  "+r["trial_sha256"][:16])
        self.try_btn.state(["!disabled"])
        self.table.selection_set(self.key)
        self.table.see(self.key)
        self.select(self.key,self.board)

    def clicked(self, event):
        row, col = self.table.identify_row(event.y), self.table.identify_column(event.x)
        if row and col in ("#2","#3"):
            self.select(row, "A" if col=="#2" else "B")

    def picked(self, _):
        ids = self.table.selection()
        if ids and ids[0] != self.key:
            self.select(ids[0], self.board)

    def select(self, key, board):
        self.key, self.board = key, board
        if self.table.selection() != (key,):
            self.table.selection_set(key)
        for k,b in self.board_buttons.items():
            choice(b, k == board)
        row = entry(self.report["boards"][board],key)
        fail = row["status"] == "blocked"
        if not self.dirty:
            state = STATE[row["status"]] if fail or self.report["settings"]["confirmed"] else "试算满足 · 待核"
            self.head.configure(text=f'{board} 版　{label(key)}　/　{state}',
                                foreground=RED if fail else INK)
        if fail and self.suggestion:
            self.try_btn.configure(text=recommendation(self.suggestion).split("（")[0],command=self.try_next)
        elif self.report["status"]=="blocked" and not fail:
            self.try_btn.configure(text="定位最小余量",command=lambda:self.select(*worst(self.report)))
        else:
            self.try_btn.configure(text="查看条件",command=lambda:self.tabs.select(1))
        self.detail.configure(text=f'净距 {mm(row["clearance"])}　　要求 {mm(row["required"])}　　'
                              f'{"不足" if fail else "富余"} {mm(abs(row["margin"]))} mm',
                              foreground=RED if fail else INK)
        hits = f'　等 {len(row["hits"])} 处' if len(row["hits"])>1 else ""
        self.cause.configure(text=f'{row["part"]}　/　{row["object"]}{hits}')
        self.load_measurements()
        draw(self)

    def save_dialog(self):
        parent = filedialog.askdirectory(parent=self.top,title="选择存放位置，将创建独立工单目录")
        if parent:
            self.save(Path(parent)/datetime.now().strftime("装配复核_%Y%m%d_%H%M%S"))

    def save(self, path):
        if self.dirty:
            return self.warn("操作条件尚未应用。请先重算或撤回编辑。")
        try:
            self.validate()
            export(self.base,self.report["settings"],self.form,path)
        except (ValueError,OSError) as exc:
            return self.warn(exc)
        self.path, self.changed = Path(path), False
        self.note("已核对工单、报告与前窗试件　"+str(path), GREEN)
        return True

    def read_dialog(self):
        path = filedialog.askopenfilename(parent=self.top, title="读入原工单",filetypes=[("装配工单",DOCUMENT),("JSON","*.json")])
        if path:
            self.read(path)

    def read(self, path):
        try:
            self.validate()
            doc = replay(self.base,path)
        except (ValueError,OSError) as exc:
            return self.warn(exc)
        if (self.dirty or self.changed) and not self.confirm("当前修改还未保存。改为查看所选工单？"):
            return False
        self.report,self.form,self.suggestion = doc["result"],doc["form"],doc["suggestion"]
        self.key,self.board = worst(self.report)
        self.populate()
        self.refresh()
        self.changed = False
        self.path = Path(path).parent
        self.note("已重算并核对工单　"+str(path),GREEN)
        return True

    def legacy(self):
        path = filedialog.askopenfilename(parent=self.top,title="查看旧骨架表，仅读取对应窗型",filetypes=[("JSON","*.json")])
        if path:
            try:
                self.validate()
                text = legacy_reference(path,self.report)
            except (ValueError,OSError) as exc:
                return self.warn(exc)
            messagebox.showinfo("旧表对照",text,parent=self.top)
