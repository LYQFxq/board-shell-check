"""Revision inspector on the placement page. Navigation never edits the project."""
import tkinter as tk
from tkinter import ttk

from .ui_lifetime import watch
from .design_review import ORDER, review_items
from .layout import FACES
from .layout_reuse import output_allowed
from .ui_navigation import choice
from .ui_icons import decorate
from .ui_theme import BLUE, INK, MUTED, RED, AMBER, WHITE, SMALL, BOLD, UNIT, WASH, auto_scrollbar


class ReviewDesk:
    def __init__(self, w, parent):
        self.w=w
        self.visible=self.linking=False
        self.bad=0
        self.rows={}
        self.items=()
        self.source=self.current=None
        p=w.px
        parent.columnconfigure(0,weight=1)
        parent.rowconfigure(1,weight=1)
        tabs=ttk.Frame(parent)
        tabs.grid(row=0,column=0,sticky="ew",pady=(0,p(8)))
        tabs.columnconfigure((0,1),weight=1,uniform="mode")
        self.library_button=ttk.Button(tabs,text="元件库",command=self.library,cursor="hand2")
        decorate(self.library_button,"layers",p,INK)
        self.library_button.grid(row=0,column=0,sticky="ew")
        self.button=ttk.Button(tabs,text="改版复核",command=self.open,cursor="hand2")
        decorate(self.button,"review",p,INK)
        self.button.grid(row=0,column=1,sticky="ew")
        self.parts=ttk.Frame(parent)
        self.parts.grid(row=1,column=0,sticky="nsew")
        self.panel=f=ttk.Frame(parent)
        f.grid(row=1,column=0,sticky="nsew")
        f.columnconfigure(0,weight=1)
        f.rowconfigure(1,weight=2,minsize=p(136))
        f.rowconfigure(2,weight=3,minsize=p(192))
        head=ttk.Frame(f)
        head.grid(row=0,column=0,sticky="ew",pady=(0,p(8)))
        self.filter=tk.StringVar(w.top,"全部")
        self.picker=ttk.Combobox(head,width=5,textvariable=self.filter,values=("全部",*ORDER),state="readonly")
        self.picker.pack(side="right")
        self.count=ttk.Label(head,style="Strong.TLabel",width=1)
        self.count.pack(side="left",fill="x",expand=True)
        watch(parent, self.filter, self.render)
        self.listing=listing=ttk.Frame(f)
        listing.grid(row=1,column=0,sticky="nsew")
        listing.columnconfigure(0,weight=1)
        listing.rowconfigure(0,weight=1)
        self.table=t=ttk.Treeview(listing,columns=("level","title"),height=4,show="headings",selectmode="browse")
        for col,title,width in (("level","状态",48),("title","复核项",140)):
            t.column(col,anchor="w",width=p(width),minwidth=p(42),stretch=col=="title")
            t.heading(col,text=title,anchor="w")
        for kind,colour in zip(ORDER,(RED,AMBER,INK,MUTED)):
            t.tag_configure(kind,foreground=colour)
        t.grid(row=0,column=0,sticky="nsew")
        auto_scrollbar(listing,t)
        # Deliberately separate the candidate figures from the selectable, committed rows.
        self.compare=ttk.Frame(f)
        self.compare.columnconfigure(0,weight=4)
        self.compare.columnconfigure((1,2),weight=3,uniform="numeric")
        self.stats={}
        for i,key in enumerate(("检查项","需改","机械冲突","孔窗需改","待核")):
            self.compare.rowconfigure(i,weight=1,uniform="stats")
            row=[]
            for j,label in enumerate((key,"当前","预览")):
                cell=ttk.Label(self.compare,text=label,width=1,anchor="e" if j else "w",
                               padding=(p(6),0),background=WASH if not i else WHITE,
                               foreground=MUTED if not i else INK,font=UNIT if i and j else SMALL)
                cell.grid(row=i,column=j,sticky="nsew")
                if j:
                    row.append(cell)
            if i:
                self.stats[key]=row
        t.bind("<<TreeviewSelect>>",self.locate)
        t.bind("<Return>",self.locate)
        t.bind("<Double-1>",self.locate)
        box=ttk.Frame(f)
        box.grid(row=2,column=0,sticky="nsew",pady=p(8))
        box.columnconfigure(0,weight=1)
        box.rowconfigure(0,weight=1)
        self.detail=tk.Text(box,wrap="word",height=5,width=8,font=SMALL,bg="#f5f7fa",fg=INK,padx=p(8),pady=p(8),
                            selectbackground=BLUE,selectforeground=WHITE,highlightthickness=0,
                            relief="flat",borderwidth=0,spacing2=p(2),cursor="xterm",undo=False)
        self.detail.grid(row=0,column=0,sticky="nsew")
        auto_scrollbar(box,self.detail)
        self.detail.tag_configure("heading",font=BOLD,spacing3=p(4))
        self.detail.tag_configure("note",foreground=MUTED,spacing1=p(8))
        self.act=ttk.Button(f,style="Tint.TButton",command=self.perform,cursor="hand2")
        self.act.grid(row=3,column=0,sticky="ew")
        self.library()

    def library(self):
        self.visible=False
        self.panel.grid_remove()
        self.parts.grid()
        choice(self.library_button,True)
        choice(self.button,False)

    def open(self):
        if self.visible and self.source is self.w.report and self.current:
            return
        self.visible=True
        self.parts.grid_remove()
        self.panel.grid()
        choice(self.library_button,False)
        choice(self.button,True)
        self.refresh()

    def reset(self):
        self.source=None
        self.items=()
        self.filter.set("全部")
        self.library()

    def refresh(self):
        w=self.w
        if self.source is not w.report:
            self.source=w.report
            self.items=tuple(review_items(w.scene,w.plan,w.report)) if w.report else ()
        self.bad=sum(a.level=="需改" for a in self.items) if not w.dirty else 0
        suffix=" · 待算" if w.dirty else f" · {self.bad}" if self.bad else ""
        self.button.configure(text="改版复核"+suffix)
        self.render()

    def render(self,*args):
        w=self.w
        pending=w.dirty or w.proposal or not w.report
        if w.proposal and not w.dirty:
            self.listing.grid_remove()
            self.compare.grid(row=1,column=0,sticky="nsew")
        else:
            self.compare.grid_remove()
            self.listing.grid()
        self.picker.state(["disabled" if pending else "!disabled","readonly"])
        self.table.delete(*self.table.get_children())
        self.rows={}
        self.current=None
        if pending:
            self.count.configure(text="待应用" if w.dirty else "试排预览" if w.proposal else "未放置")
            return self.summary()
        # Keep stable row ids. Prefer the part being edited among eligible coupons only.
        order=list(enumerate(self.items))
        trials=[(i,a) for i,a in order if a.kind=="trial"]
        if trials:
            trial=iter(sorted(trials,key=lambda pair:pair[1].part!=w.selected))
            order=[next(trial) if a.kind=="trial" else (i,a) for i,a in order]
        for i,a in order:
            if self.filter.get() not in ("全部",a.level):
                continue
            self.rows[str(i)]=a
            self.table.insert("","end",iid=str(i),values=(a.level,a.title),tags=(a.level,))
        todo=sum(a.level=="待核" for a in self.items)
        self.count.configure(text=f"需改 {self.bad}   待核 {todo}")
        self.summary()

    @staticmethod
    def mark_values(t):
        import re
        t.tag_configure("value",font=UNIT,foreground=INK)
        for match in re.finditer(r"(?<![A-Za-z])[+−-]?[0-9]+[.][0-9]+",t.get("1.0","end-1c")):
            t.tag_add("value",f"1.0+{match.start()}c",f"1.0+{match.end()}c")

    def show(self,title,basis,action="",button="选择复核项",enabled=False):
        t=self.detail
        t.configure(state="normal")
        t.delete("1.0","end")
        t.insert("end",title+"\n","heading")
        # Keep the signed U/V deviations together on narrow rails.
        if "。ΔU " in basis:
            basis=basis.replace("。ΔU ","。\nΔU ").replace("，余量 ","\n余量 ")
        t.insert("end",basis)
        if action:
            action=action.replace("。单处扩窗试算（mm）","。\n扩窗试算（mm）\n").replace(" → ","→")
            t.insert("end","\n"+action,"note")
        self.mark_values(t)
        t.yview_moveto(0)
        t.configure(state="disabled")
        self.act.configure(text=button)
        self.act.state(["!disabled" if enabled else "disabled"])

    def compare_proposal(self):
        w=self.w
        trial=w.proposal
        r=trial["report"]
        items=review_items(w.scene,trial["plan"],r)
        def counts(report,rows):
            reuse=report.get("reuse")
            return (sum(x.level=="需改" for x in rows),len(report["issues"]),
                    reuse["blocking"] if reuse else "—",sum(x.level=="待核" for x in rows))
        first=counts(w.report,self.items)
        second=counts(r,items)
        for key,(a,b),left,right in zip(self.stats,self.stats.values(),first,second):
            a.configure(text=str(left))
            colour=INK if right in (0,"—") else AMBER if key=="待核" else RED
            b.configure(text=str(right),foreground=colour)
        current=w.selected_row()
        offered=next(row for row in trial["plan"]["placements"] if row["id"]==w.selected)
        def pos(row):
            u,v=row["uv"]
            return f'U {u:g}   V {v:g}   {row["turn"]}°'
        basis=f"当前   {pos(current)}\n预览   {pos(offered)}"
        if output_allowed(r):
            basis+="\n应用后可出机械参考图。"
        else:
            basis+="\n应用后仍只能导出问题报告。"
        extra=next((item.title for item in items if item.level=="需改"),None)
        if extra:
            basis+="\n仍需改   "+extra
        self.show(f"{w.selected}   试排预览   /   mm",basis,
                  "中间表格保留当前值。应用后重算，取消则保留原位。",button="等待应用或取消")

    def summary(self):
        w=self.w
        if w.dirty:
            return self.show("修改尚未应用","应用后重算全部约束。撤销可恢复原输入。",button="等待复核")
        if w.proposal:
            return self.compare_proposal()
        if not w.report:
            return self.show("工程内没有元件","从库中放入元件或导入模型，再核对新版与旧壳。",button="打开元件库",enabled=True)
        if not self.rows:
            return self.show("没有对应记录","当前筛选条件下没有复核项。",button="查看全部",enabled=True)
        title="可导出当前底图" if output_allowed(w.report) else "仅可导出问题报告"
        if not w.report.get("reuse"):
            note="未对比旧壳。选择基准工程后，按相同原点与轴向核对。"
        else:
            rows=w.report["reuse"]["rows"]
            note=f'共 {len(rows)} 处孔窗，{len(w.report["issues"])} 条机械冲突。'
            note+="已要求沿用原孔窗。" if w.plan["reuse"].get("required") else "未强制沿用原孔窗。"
        self.show(title,note,"选择一项查看依据与处理方法。温升估算不作为底图放行条件。",
                  "定位第一项",True)

    def clear_link(self):
        if self.linking or not self.current:
            return
        self.current=None
        self.table.selection_remove(*self.table.selection())
        self.summary()

    def follow_result(self,row):
        """Synchronise a deliberate selection, never use a row number from the other table."""
        w=self.w
        if self.linking or not self.visible or self.source is not w.report or not w.report:
            return False
        source=w.report.get("reuse",{}).get("rows",()) if w.show_review else w.report["issues"]
        kinds=("panel","cut") if w.show_review else ("space",)
        for iid,item in self.rows.items():
            if item.kind in kinds and 0<=item.index<len(source) and source[item.index] is row:
                if self.current is not item:
                    self.table.selection_set(iid)
                    self.table.focus(iid)
                    self.table.see(iid)
                    self.locate()
                return self.current is item
        return False

    def locate(self,event=None):
        w=self.w
        selection=self.table.selection()
        if (not selection or w.dirty or w.busy or w.proposal or w.editor or
                self.source is not w.report or not self.visible or self.linking):
            return
        item=self.rows.get(selection[0])
        if item is None or (item is self.current and event and event.type==tk.EventType.VirtualEvent):
            return
        self.linking=True
        try:
            self.current=item
            w.focused=""
            w.focused_cut=None
            w.selection_drag=None
            w.show_fixed.set(True)
            w.show_old.set(True)
            if w.iso:
                w.switch_view()
            w.results.selection_remove(*w.results.selection())
            if item.kind in ("cut","panel","space"):
                w.show_review=item.kind!="space"
                w.fill_results()
                row=(w.report["reuse"]["rows"] if w.show_review else w.report["issues"])[item.index]
                idx=str(w.readout.index(row))
                w.results.see(idx)
                w.results.selection_set(idx)
                w.focus_issue()
            elif item.part:
                w.select_reference(item.part)
            if item.face:
                w.face.set(FACES[item.face])
            w.notebook.select({"trial":w.trial_tab,"air":w.air,"vent":w.air,
                               "datum":w.settings,"scope":w.settings}.get(item.kind,w.inspector))
            w.paint()
            self.describe(item)
            w.note(item.basis,RED if item.level=="需改" else INK)
        finally:
            self.linking=False

    def describe(self,item):
        w=self.w
        row=w.selected_row()
        valid=bool(row and row["id"]==item.part)
        title=f"{item.level}   {item.title}"
        action={"trial":"选用面板小样","datum":"对比旧工程","air":"查看风阻与温升" if w.plan["cooling"] else "设置通风工况",
                "vent":"查看风阻与温升","scope":"载入双板复核","panel":"核对孔窗规则",
                "service":"查看接线预留","impact":"查看装配位置"}.get(item.kind)
        if not action:
            action=("已移除 · 仅供复核" if not valid else "查看固定线夹" if w.clip_binding()
                    else "核对锁定位置" if row["locked"] else "试排此件")
        self.show(title,item.basis,item.action,action,valid or item.kind in ("scope","air","datum","panel","vent"))

    def perform(self):
        w=self.w
        if w.busy or w.dirty or w.proposal or w.editor or self.source is not w.report or not self.visible:
            return
        if not w.report:
            return self.library()
        if not self.rows:
            self.filter.set("全部")
            return
        if not self.current:
            self.table.selection_set(next(iter(self.rows)))
            return
        item=self.current
        if item.kind=="datum":
            return w.compare_dialog()
        if item.kind=="scope":
            return w.review_dialog()
        if item.kind=="panel":
            return w.notebook.select(w.settings)
        if item.kind in ("air","vent"):
            if w.plan["cooling"]:
                return w.open_thermal()
            return w.notebook.select(w.air)
        if not item.part or item.part!=w.selected or not w.selected_row():
            return
        if item.kind=="trial":
            w.notebook.select(w.trial_tab)
            if w.show_review:
                idx=next((k for k,a in enumerate(w.readout) if a["part"]==item.part),None)
                if idx is not None:
                    w.results.yview_moveto(idx/max(1,len(w.readout)))
            w.print_mode.set("带孔窗面板小样")
            return w.note(f"试打对象 {item.part} · {FACES[item.face]}孔窗面板，核对厚度后再导出。",BLUE)
        if item.kind=="service":
            w.service_index=item.index-1
            return w.next_service_change()
        if item.kind=="impact" or w.selected_row()["locked"] or w.clip_binding():
            w.notebook.select(w.inspector)
            if w.clip_binding():
                return w.note("线夹固定在机壳上。更换路径需重新检查走线。",AMBER)
            if w.selected_row()["locked"]:
                w.inputs["locked"].focus_set()
                return w.note("安装位已锁定。核对基准和旋向，确认允许调整后再手动解锁。",AMBER)
            return
        w.explore()
