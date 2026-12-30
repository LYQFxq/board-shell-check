"""Modal inputs only. Calculations, replay and publication stay outside the event loop."""
from pathlib import Path
import re
import time
import tkinter as tk
from tkinter import filedialog, ttk

from .core import ValidationError
from .input_guard import check_destination
from .spacer_compare import parameters
from .ui_theme import RED, GREEN, auto_scrollbar


class SpacerDialog:
    def __init__(self, page):
        self.page=page
        p=page.p
        example=page.cover==page.demo_cover() and page.source==("board",page.b_example())
        opts=page.result.report["options"]
        demo=page.tolerance_demo and page.cover==page.demo_cover()
        self.can_edit=opts["allow"]
        self.has_sink=bool(opts.get("sink_size"))
        w=self.window=tk.Toplevel(page.page)
        w.withdraw()
        w.title("隔套对比　·　外壳与散热")
        w.transient(page.root)
        w.resizable(False,False)
        form=ttk.Frame(w,padding=p(18))
        form.pack(fill="both",expand=True)
        ttk.Label(form,text="固定安装孔，比较隔套与散热空间",style="Subhead.TLabel").grid(
            row=0,column=0,columnspan=3,sticky="w")
        text=("样例按底盖 Z = 0 试算。实物请量底盖、凸台和背面引脚。" if example else
              "填写原壳坐标下的底盖最高点 Z。局部凸台按最高面保守估算。")
        if demo:
            text="底盖最高点 Z = 3.7 mm。点“只看实高”或“组合偏差”，比较同一组隔套。"
        ttk.Label(form,text=text,style="Muted.TLabel",wraplength=p(665)).grid(
            row=1,column=0,columnspan=3,sticky="w",pady=(p(4),p(10)))
        definitions=[
            ("spacers","可用隔套  mm","4  4.1  4.2" if demo else "2  3  3.5  4  4.5  5"),
            ("floor_z","底盖内表面 Z  mm","3.7" if demo else "0" if example else ""),
            ("max_edits","最多改几处筋柱","1" if opts["allow"] else "0"),
            ("reserve",f"原预留 {float(opts['gap']):g} mm 上再加","0"),
            ("power","整机发热  W",opts["power"]),
            ("rise","允许空气温升  K",opts["rise"]),
            ("flow","有效风量  m³/h",opts["flow"])]
        self.fields={}
        self.entries={}
        for i,(key,label,default) in enumerate(definitions,2):
            ttk.Label(form,text=label).grid(row=i,column=0,sticky="w",padx=(0,p(12)))
            var=self.fields[key]=tk.StringVar(w,"" if default is None else default)
            field=self.entries[key]=ttk.Entry(form,width=23,textvariable=var)
            field.grid(row=i,column=1,sticky="ew",pady=p(3))
            if key=="max_edits" and not opts["allow"]:
                field.state(["disabled"])
        right=ttk.Frame(form)
        right.grid(row=2,column=2,rowspan=7,sticky="nsew",padx=(p(24),0))
        self.locked=tk.BooleanVar(w,demo)
        self.switch=ttk.Checkbutton(right,text="锁定原壳，复核公差（mm）",
                                    variable=self.locked,command=self.toggle)
        self.switch.grid(row=0,column=0,columnspan=2,sticky="w",pady=(0,p(4)))
        if opts.get("module"):
            self.switch.state(["disabled"])
        self.errors={}
        self.optional={}
        for i,(key,label) in enumerate((("height","隔套实高 ±"),("x","定位 X ±"),
                                         ("y","定位 Y ±"),("sink","散热片叠高 +")),1):
            ttk.Label(right,text=label).grid(row=i,column=0,sticky="w",pady=p(3))
            var=self.errors[key]=tk.StringVar(w,"0.05" if demo and (key!="sink" or self.has_sink) else "0")
            field=self.optional[key]=ttk.Entry(right,textvariable=var,width=10)
            field.grid(row=i,column=1,padx=(p(8),0),sticky="ew",pady=p(3))
        desc=("请先移除活动附件，再复核公差。" if opts.get("module") else
              "按整板平移、等高隔套复核。\n风量未知可留空。")
        ttk.Label(right,text=desc,style="Muted.TLabel",wraplength=p(244)).grid(
            row=5,column=0,columnspan=2,sticky="w",pady=(p(5),0))
        self.note=ttk.Label(form,style="Muted.TLabel",wraplength=p(665),justify="left")
        self.note.grid(row=9,column=0,columnspan=3,sticky="ew",pady=p(10))
        buttons=ttk.Frame(form)
        buttons.grid(row=10,column=0,columnspan=3,sticky="ew")
        self.first="spacers" if example or demo else "floor_z"
        self.defaults=({k:v.get() for k,v in self.fields.items()},
                       {k:v.get() for k,v in self.errors.items()},self.locked.get())
        self.saved_edits=self.accepted_edits=self.fields["max_edits"].get()
        if demo:
            ttk.Button(buttons,text="只看实高",command=lambda:self.preset(False)).pack(side="left")
            ttk.Button(buttons,text="组合偏差",command=lambda:self.preset(True)).pack(side="left",padx=p(6))
        self.ok=ttk.Button(buttons,text="计算并另存对比",command=self.accept,style="Action.TButton")
        self.ok.pack(side="right")
        ttk.Button(buttons,text="取消",command=self.close,style="Ghost.TButton").pack(side="right",padx=p(6))
        w.protocol("WM_DELETE_WINDOW",self.close)
        w.bind("<Escape>",self.close)
        w.bind("<Return>",lambda e:self.accept())

    def show(self):
        # Reuse a single withdrawn window, restoring only accepted input.
        w=self.window
        values,errors,locked=self.page.spacer_inputs or self.defaults
        for k,v in values.items():
            self.fields[k].set(v)
        for k,v in errors.items():
            self.errors[k].set(v)
        self.locked.set(locked)
        self.saved_edits=self.accepted_edits if locked else values["max_edits"]
        self.toggle(restoring=True)
        w.update_idletasks()
        root=self.page.root
        x=max(0,root.winfo_rootx()+(root.winfo_width()-w.winfo_reqwidth())//2)
        y=max(0,root.winfo_rooty()+(root.winfo_height()-w.winfo_reqheight())//2)
        w.geometry(f"+{x}+{y}")
        w.deiconify()
        w.grab_set()
        self.entries[self.first].focus_set()

    def preset(self,combined):
        self.locked.set(True)
        for key,var in self.errors.items():
            var.set("0.05" if (combined or key=="height") and (key!="sink" or self.has_sink) else "0")
        self.toggle()

    def toggle(self,*,restoring=False):
        locked=self.locked.get()
        edits=self.entries["max_edits"]
        if locked and not restoring and not edits.instate(["disabled"]):
            self.saved_edits=self.fields["max_edits"].get()
        self.fields["max_edits"].set("0" if locked else self.saved_edits)
        edits.state(["disabled" if locked or not self.can_edit else "!disabled"])
        for key,entry in self.optional.items():
            entry.state(["!disabled" if locked and (key!="sink" or self.has_sink) else "disabled"])
        self.note.configure(text=("按原壳复核，反算标称高度区间。没有合适库存时仅保存报告。" if locked else
                                  "高度用空格或逗号隔开，最多 12 档。风量未知可留空。"),foreground="")

    def close(self,event=None):
        if self.page.spacers is self:
            self.window.grab_release()
            self.window.withdraw()
            self.page.spacers=None
        return "break"

    def accept(self,place=None):
        page=self.page
        values={k:v.get().strip() for k,v in self.fields.items()}
        errors={k:v.get().strip() for k,v in self.errors.items()}
        original=values.copy()
        try:
            if self.locked.get():
                values["tolerance"]=errors
            if not values["max_edits"].isdecimal() or len(values["max_edits"])>5:
                raise ValidationError("最多改动处数请填非负整数。")
            values["max_edits"]=int(values["max_edits"])
            values["spacers"]=re.split(r"[\s,，、;；]+",values["spacers"]) if values["spacers"] else []
            values["flow"]=values["flow"] or None
            params=parameters(**values)
            if page.result.report["required_mm"]+params["reserve"]>20.:
                raise ValidationError("总预留不能超过 20 mm。")
            if not place:
                parent=filedialog.askdirectory(parent=self.window,title="选择保存位置，将新建一个隔套对比文件夹")
                if not parent:
                    return
                place=Path(parent)/time.strftime("隔套对比_%Y%m%d_%H%M%S")
            check_destination(place,[page.cover,*page.guard.get("files",{}),
                                     page.guard.get("project",(None,))[0]])
            if place.exists() or place.is_symlink():
                raise ValidationError("请另选新目录，原方案不会被覆盖。")
        except (ValidationError,OSError) as exc:
            self.note.configure(text=str(exc),foreground=RED)
            return
        self.accepted_edits=self.saved_edits if self.locked.get() else original["max_edits"]
        page.spacer_inputs=original,errors,self.locked.get()
        self.close()
        page.start("compare",dest=place,params=params,guard=page.guard,
                   report={k:v for k,v in page.result.report.items() if k not in ("silhouette","thermal_section")})


def clear_results(page):
    panel=getattr(page,"stock_panel",None)
    if panel is not None:
        from .ui_fit_controls import detach
        detach(page)
        page.tabs.forget(panel)
        panel.destroy()
        page.stock_panel=page.stock_table=page.stock_report=None
        page.stock_return.pack_forget()
        page.save_btn.pack(side="right",before=page.open_btn)
        page.open_btn.configure(text="打开报告",style="Tint.TButton")


def current_row(page):
    """Results only control the drawing while the tolerance tab is visible."""
    if (not getattr(page,"stock_report",None)
            or page.tabs.select()!=str(page.stock_panel)):
        return None
    selected=page.stock_table.selection()
    return page.stock_report["rows"][int(selected[0])] if selected else None


def show_results(page,report,linked,*,automatic=False):
    """Show the same measured values and exclusions as the saved comparison."""
    from .spacer_report import LOCKED_REASONS
    from .curve_fit import STATES
    clear_results(page)
    locked="ranges" in report
    page.stock_report=report
    gap=report["required_mm"]
    selected=report["selected_mm"]
    tab=page.stock_panel=ttk.Frame(page.tabs)
    tab.rowconfigure(1,weight=1)
    tab.columnconfigure(0,weight=1)
    page.tabs.add(tab,text="隔套结果")
    from .ui_fit_controls import actions, follow
    actions(page,tab,linked,automatic=automatic)
    columns=("height","bottom","near","sink","state")
    grid=page.stock_table=ttk.Treeview(tab,columns=columns,show="headings",height=3,selectmode="browse")
    titles=("隔套 mm","底隙 mm","最近板件 mm","散热片间隙 mm" if locked else "散热可用高 mm","结论")
    for k,title,width in zip(columns,titles,(75,78,128,122,185)):
        grid.heading(k,text=title,anchor="w")
        grid.column(k,width=page.p(width),minwidth=page.p(60),anchor="w",stretch=k in ("near","state"))
    grid.tag_configure("blocked",foreground=RED)
    grid.tag_configure("chosen",foreground=GREEN)

    def read(v):
        if v is None:
            return "待核"
        if 1e-9 < abs(v-gap) < .0005:
            return ("< " if v<gap else "> ")+f"{gap:g}"
        return f"{v:.3f}"

    focus=None
    for i,row in enumerate(report["rows"]):
        worst=row.get("worst",{})
        part=worst.get("closest") or row["closest"]
        near="待核"
        if part:
            margin=part["margin_mm"]
            dist=read(margin) if margin is not None else STATES.get(part.get("state"),"待核")
            near=f'{part["ref"]}   {dist}'
        height=row["spacer_mm"]
        if locked:
            sink=read(worst["sink_mm"]) if report["baseline"]["options"].get("sink_size") else "未指定"
        else:
            sink="—" if row["sink_cap_mm"] is None else f'{row["sink_cap_mm"]:g}'
        if row["blocked"]:
            state="、".join(LOCKED_REASONS[k] for k in row["blocked"])
            flags=("blocked",)
        elif selected==height:
            state,flags,focus="建议试装",("chosen",),str(i)
        else:
            state,flags="可选",()
        grid.insert("","end",iid=str(i),values=(f"{height:g}",read(row["bottom_mm"]),near,sink,state),tags=flags)
    grid.grid(row=1,column=0,sticky="nsew")
    auto_scrollbar(tab,grid,row=1,column=1)
    auto_scrollbar(tab,grid,"horizontal",row=2,column=0)
    page.save_btn.pack_forget()
    page.stock_return.pack(side="right",before=page.open_btn)
    page.tabs.select(tab)
    if focus is None:
        offered=(report.get("alternative") or {}).get("spacer_mm")
        rows=report["rows"]
        focus=str(min(range(len(rows)),key=lambda i:(
            rows[i]["spacer_mm"]!=offered,len(rows[i]["blocked"]))))
    grid.selection_set(focus)
    grid.focus(focus)
    grid.see(focus)
    follow(page,initial=True)
    grid.bind("<<TreeviewSelect>>",lambda event:follow(page)
              if getattr(page,"stock_table",None) is grid else None)
