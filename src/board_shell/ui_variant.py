"""Author a trial through explicit fields and a separate local destination."""
from copy import deepcopy
import tkinter as tk
from tkinter import filedialog, ttk

from .ui_lifetime import watch
from .core import ValidationError, _number, check_geometry
from .assembly import assembly_matches_snapshot
from .display import scale_widget_spacing
from .obstacles import normalize_obstacle
from .review_variant import STACK_FIELDS, save_variant, apply_dimensions
from .review import issues
from .ui_theme import WHITE, GREEN, AMBER, RED, MUTED


def edit_variant(app, obstacle_id=None):
    if app.busy:
        return
    if not app.assembly_path or not app.assembly_data:
        app.status_var.set("先载入装配 JSON 或带装配的预设，再调整局部尺寸。")
        app.choose_assembly()
        if not app.assembly_path or not app.assembly_data:
            return
    win = tk.Toplevel(app.root)
    win.withdraw()
    win.title("尺寸试算 · 另存副本")
    win.transient(app.root)
    viewport = tk.Canvas(win, borderwidth=0, highlightthickness=0, bg=WHITE)
    scroll = ttk.Scrollbar(win, orient="vertical", command=viewport.yview)
    viewport.configure(yscrollcommand=scroll.set)
    viewport.pack(side="left", fill="both", expand=True)
    frame = ttk.Frame(viewport, padding=16)
    item = viewport.create_window(0,0, window=frame, anchor="nw")
    try:
        form = VariantForm(app, frame, win.destroy, obstacle_id=obstacle_id)
    except (ValidationError, TypeError, KeyError, AttributeError, IndexError) as exc:
        win.destroy()
        app.status_var.set(f"装配参数不适合试算，请核对原文件。{exc}")
        return
    scale_widget_spacing(win, app.display["scale"])
    win.update_idletasks()
    limit = max(app._px(240), min(win.winfo_screenheight() - app._px(120),
                app.display["available_height"]-app._px(32)))
    viewport.configure(width=frame.winfo_reqwidth(), height=min(limit, frame.winfo_reqheight()))
    def sync(_event=None):
        viewport.configure(scrollregion=viewport.bbox("all"))
        if frame.winfo_reqheight() > viewport.winfo_height():
            if not scroll.winfo_manager():
                scroll.pack(side="right",fill="y",before=viewport)
        else:
            scroll.pack_forget()
            viewport.yview_moveto(0)
    def reveal(event):
        if event.widget is win or not frame.winfo_ismapped():
            return
        top = event.widget.winfo_rooty() - frame.winfo_rooty()
        size = max(1,frame.winfo_height())
        bottom = top + event.widget.winfo_height()
        if top < viewport.canvasy(0):
            viewport.yview_moveto(max(0,top - app._px(28))/size)
        elif bottom > viewport.canvasy(viewport.winfo_height()):
            viewport.yview_moveto((bottom + app._px(16) - viewport.winfo_height())/size)
    frame.bind("<Configure>", sync)
    viewport.bind("<Configure>", lambda e:(viewport.itemconfigure(item,width=e.width),sync()))
    win.bind("<FocusIn>", reveal)
    win.bind("<MouseWheel>", lambda e: viewport.yview_scroll(-1 if e.delta>0 else 1,"units"))
    win.minsize(frame.winfo_reqwidth() + app._px(20), min(limit,app._px(350)))
    win.bind("<Escape>", lambda _event:win.destroy())
    win.deiconify()
    win.grab_set()
    form.selector.focus_set()


class VariantForm:
    def __init__(self, app, parent, close, obstacle_id=None):
        self.app, self.parent, self.close = app, parent, close
        self.snapshot = deepcopy(app.assembly_data)
        self.source = app.assembly_path
        self.obstacles = self.snapshot.get("obstacles", [])
        if not isinstance(self.obstacles, list):
            raise ValidationError("障碍须为列表。")
        for item in self.obstacles:
            normalize_obstacle(item)
        self.values, self.controls, self.captions = {}, {}, {}
        parent.columnconfigure(0, weight=1)
        ttk.Label(parent, text="尺寸试算    /    mm", style="Subhead.TLabel").grid(
            row=0, column=0, sticky="w")
        ttk.Label(parent, text="01   装配堆叠",style="Blue.TLabel").grid(
            row=1,column=0,sticky="w",pady=(14,6))
        stack = ttk.Frame(parent)
        stack.grid(row=2, column=0, sticky="ew")
        for i, (key, name) in enumerate(STACK_FIELDS.items()):
            self.field(stack, key, name, i)
            self.values[key].set(str(self.snapshot.get("stack",{}).get(key,"")))
        ttk.Label(parent,text="02   局部障碍",style="Blue.TLabel").grid(row=3,column=0,sticky="w",pady=(10,6))
        choices = ["仅调整堆叠", "新增障碍"] + ["调整   " + ob["id"] for ob in self.obstacles]
        self.selector = ttk.Combobox(parent, values=choices, state="readonly")
        self.selector.grid(row=4, column=0, sticky="ew", pady=(0,8))
        self.selector.bind("<<ComboboxSelected>>", lambda _event:self.select_object(self.selector.current()))
        local = ttk.Frame(parent)
        local.grid(row=5, column=0, sticky="ew")
        for i,(key,label) in enumerate((("id","障碍编号"),("kind","类型"),("shape","平面形状"),
                                        ("x","中心 X"),("y","中心 Y"),("clearance","要求净距"),
                                        ("z0","下端 Z"),("z1","上端 Z"),("radius","半径"),
                                        ("width","X 方向尺寸"),("depth","Y 方向尺寸"),("basis","尺寸依据"))):
            self.field(local, key, label, i, {"kind":["实体","禁区"],"shape":["圆柱","矩形柱"]}.get(key))
        watch(self.parent, self.values["shape"], self._switch_shape)
        self.note = tk.StringVar()
        self.feedback = ttk.Label(parent, textvariable=self.note, style="Muted.TLabel", wraplength=app._px(505))
        self.feedback.grid(row=6, column=0, sticky="ew", pady=(5,10))
        self.trial=None
        self.preview_text=tk.StringVar()
        self.preview_panel=ttk.Label(parent,textvariable=self.preview_text,style="Hint.TLabel",
                            justify="left",anchor="w",wraplength=app._px(485),padding=app._px(10))
        self.preview_panel.grid(row=7,column=0,sticky="ew",pady=(0,12))
        footer = ttk.Frame(parent)
        footer.grid(row=8, column=0, sticky="ew")
        self.reset = ttk.Button(footer, text="撤销本项修改", command=self.reset_object,style="Ghost.TButton")
        self.reset.pack(side="left")
        ttk.Button(footer, text="另存并载入", command=self.save, style="Action.TButton").pack(side="right")
        self.preview_button=ttk.Button(footer,text="只试算",command=self.preview,style="Tint.TButton")
        self.preview_button.pack(side="right",padx=(0,8))
        ttk.Button(footer, text="取消", command=close).pack(side="right", padx=(0, 8))
        for variable in self.values.values():
            watch(self.parent, variable, self.clear_preview)
        self.clear_preview()
        self.editing = None
        index = next((n+2 for n,o in enumerate(self.obstacles) if o["id"].strip()==obstacle_id),0)
        self.select_object(index)

    def field(self, frame, key, caption, index, options=None):
        row, col = 2*(index//3), index%3
        frame.columnconfigure(col, weight=1, uniform="column")
        gap = (0, 8 if col != 2 else 0)
        self.captions[key] = ttk.Label(frame, text=caption, style="Muted.TLabel")
        self.captions[key].grid(row=row, column=col, sticky="w", padx=gap)
        var = self.values[key] = tk.StringVar()
        widget = (ttk.Combobox(frame, textvariable=var, state="readonly", width=14, values=options)
                  if options else ttk.Entry(frame, width=16, textvariable=var))
        self.controls[key] = widget
        widget.grid(row=row+1, column=col, sticky="ew", padx=gap, pady=(2,6))

    def _local_fields(self):
        return {k:s.get() for k,s in self.values.items() if k not in STACK_FIELDS}

    def reset_object(self):
        self.select_object(self.editing, reset=True)

    def select_object(self, index, *, reset=False):
        if not reset and self.editing is not None and self._local_fields()!=self.initial:
            self.selector.current(self.editing)
            self.feedback.configure(foreground="#875617")
            self.note.set("当前障碍有未保存修改。请先另存，或点击“撤销本项修改”后切换。")
            return
        self.editing = index
        self.selector.current(index)
        item = self.obstacles[index-2] if index>=2 else {}
        source = item.get("source")
        known = (isinstance(source,dict) and source.get("kind") in ("assembly_spec","datasheet","measurement")
                 and isinstance(source.get("title"),str) and source["title"].strip())
        x,y = item.get("center_xy_mm", ("",""))
        z0,z1 = item.get("z_range_mm", ("",""))
        size = item.get("size_xy_mm", ("",""))
        for key, value in dict(id=item.get("id",""), x=x, y=y, z0=z0, z1=z1,
                shape="矩形柱" if item.get("shape")=="rect" else "圆柱",
                kind="禁区" if item.get("kind")=="keepout" else "实体",
                clearance=item.get("required_clearance_mm",""), radius=item.get("radius_mm",""),
                width=size[0], depth=size[1], basis="本地设计试算" if known else "").items():
            self.values[key].set(str(value))
        self.initial = self._local_fields()
        self.reset.state(["!disabled" if index else "disabled"])
        self._switch_shape()
        self.feedback.configure(foreground="#59636c")
        self.note.set("仅修改堆叠，原有障碍与尺寸依据全部保留。" if not index else
                      "未修改的障碍保留原依据。新尺寸按试算值保存。缺少元件 XY 包络时无法确认净距。"
                      if known else "请手动填写新尺寸的依据。未修改的障碍保留原有的资料缺失状态。")

    def _switch_shape(self, *_):
        circle = self.values["shape"].get()=="圆柱"
        for key, widget in self.controls.items():
            if key in STACK_FIELDS:
                continue
            enabled = self.selector.current()>0 and not (key in ("width","depth") and circle
                                                         or key=="radius" and not circle)
            widget.state(["!disabled" if enabled else "disabled"])
            self.captions[key].configure(foreground=MUTED if enabled else "#8296a8")

    def clear_preview(self,*_):
        self.trial=None
        self.preview_panel.configure(foreground=MUTED)
        self.preview_text.set("用上次检查的 PCB 试算新尺寸，不写文件。\n另存会生成独立副本，载入后仍需重新检查。")

    def preview(self):
        """Calculate in memory. Never replace the exportable, original check."""
        self.clear_preview()
        app=self.app
        try:
            if (app.busy or app.dirty or not app.result or not app.config or not app.pcb or not app.panel
                    or app.assembly_path!=self.source or app.assembly_data!=self.snapshot
                    or app.config.get("assembly")!=self.snapshot):
                raise ValidationError("请先完成一次当前装配检查，再打开试算窗口。")
            stack={k:_number(self.values[k].get(),label) for k,label in STACK_FIELDS.items()}
            item,index=self._spec()
            config=deepcopy(app.config)
            config["assembly"]=apply_dimensions(self.snapshot,stack,item,index)
            if not app._sources_current(app.pcb,app.config):
                raise ValidationError("输入已改变，请关闭试算窗口并重新检查。")
            trial=check_geometry(app.pcb,app.panel,config)
            if not app._sources_current(app.pcb,app.config):
                raise ValidationError("输入已改变，请关闭试算窗口并重新检查。")
            before,after=issues(app.result),issues(trial)
            status=trial["status"]
            state={"pass":"当前范围通过","fail":"不通过","incomplete":"资料不足"}[status]
            failures=sum(x["status"]=="fail" for x in after)
            headline=f"仅试算   ·   {state}     问题 {len(before)} → {len(after)} 项"
            if failures and status=="incomplete":
                headline+=f"    含 {failures} 项不通过"
            focus=(item or (self.obstacles[self.editing-2] if self.editing>=2 else {})).get("id")
            rows=trial.get("assembly",{}).get("obstacle_check",{}).get("rows",[])
            picked=[row for row in rows if row["obstacle_id"]==focus]
            detail=""
            focused_row=None
            if picked:
                r=min(picked,key=lambda row:({"fail":0,"incomplete":1,"pass":2}[row["status"]],
                                            row.get("clearance_mm",float("inf"))-row.get("required_clearance_mm",0)))
                focused_row=r
                detail=f'{r["obstacle_id"]} × {r["ref"]}    {r["message"]}'
                if r["kind"] in ("interference","keepout"):
                    detail+=f'    Z 重叠 {r["z_overlap_mm"]:.3f} mm'
                elif "clearance_mm" in r:
                    detail+=f'    净距 {r["clearance_mm"]:.3f} / 要求 {r["required_clearance_mm"]:.3f} mm'
            if after and (after[0]["locate"][0]!="obstacle" or rows[after[0]["locate"][1]] is not focused_row):
                detail+=("\n" if detail else "")+"优先查看   "+after[0]["label"]+"    "+after[0]["note"]
            self.preview_text.set(headline+"\n"+(detail or "保持当前配对，未检出失败或缺失项。")+"   ·   未保存")
            self.preview_panel.configure(foreground={"pass":GREEN,"fail":RED,"incomplete":AMBER}[status])
            self.trial=trial
        except (OSError,ValueError,KeyError,TypeError,IndexError,ArithmeticError) as exc:
            self.preview_text.set(f"未完成试算    {exc}")
            self.preview_panel.configure(foreground=RED)

    def _spec(self):
        index = self.selector.current()
        if index <= 0 or (index >= 2 and self._local_fields()==self.initial):
            return None, None
        def numeric(k):
            return _number(self.values[k].get(), self.captions[k].cget("text"))
        basis = self.values["basis"].get().strip()
        if not basis:
            raise ValidationError("请标明尺寸依据，可填写本地试算。")
        item = {"id": self.values["id"].get().strip(),
                "kind": "solid" if self.values["kind"].get()=="实体" else "keepout",
                "center_xy_mm": [numeric("x"), numeric("y")],
                "z_range_mm": [numeric("z0"), numeric("z1")],
                "required_clearance_mm": numeric("clearance"),
                "source": {"kind":"assembly_spec","title":basis,"notes":"本次另存的试算参数，未作实体测量。"}}
        if self.values["shape"].get()=="圆柱":
            item.update(shape="circle", radius_mm=numeric("radius"))
        else:
            item.update(shape="rect", size_xy_mm=[numeric("width"),numeric("depth")])
        normalize_obstacle(item)
        return item, index-2 if index>=2 else None

    def save(self):
        try:
            stack = {k:_number(self.values[k].get(), label) for k,label in STACK_FIELDS.items()}
            item, index = self._spec()
            parent = filedialog.askdirectory(parent=self.parent.winfo_toplevel(),
                        title="选择试算副本保存位置（自动新建子目录）")
            if (self.app.result and not self.app.dirty and self.app.project_path
                    and not self.app._sources_current(self.app.pcb,self.app.config)):
                raise ValidationError("工程或机械输入已变化，请关闭试算窗口并重新检查。")
            if not parent:
                return
            if self.app.busy or self.app.assembly_path != self.source or self.app.assembly_data != self.snapshot:
                raise ValidationError("装配输入已改变，请关闭窗口并重新选择。")
            new_file = save_variant(parent, self.source, self.snapshot, stack, item, index,
                                    project=self.app.project_path)
        except (ValueError, OSError, KeyError, TypeError) as exc:
            self.clear_preview()
            self.preview_text.set("本次未保存，试算结论已撤回。请核对输入后再试。")
            self.preview_panel.configure(foreground=AMBER)
            if (self.app.assembly_path == self.source and self.app.assembly_data == self.snapshot
                    and not assembly_matches_snapshot(self.source, self.snapshot)):
                self.app._mark_custom_input()
                self.app._show_error("装配输入已改变，请重新检查", "装配 JSON 或侧板已变化。请关闭试算窗口并重新载入。")
            self.note.set(f"无法另存。{exc}")
            self.feedback.configure(foreground="#b5232e")
            return
        self.close()
        if self.app._set_assembly(new_file):
            self.app.status_var.set(f"已载入试算副本 {new_file.parent.name}。请点击检查，重新读取原生工程。")
