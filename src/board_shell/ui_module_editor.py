"""In-window editor for reusable user-owned mounting patterns. No CAD application required."""
from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog
import re

from .ui_lifetime import bind_marker, watch
from .core import ValidationError
from .ui_icons import decorate
from .ui_theme import DIGITS, UNIT, INSET, LINE
from .module_import import inspect_module
from .module_library import KINDS, pattern, vec, val, box2
from .ui_theme import BLUE, GREEN, RED, AMBER, INK, MUTED, WASH, NAVY, WHITE, FACE, BLUE_BG

ROLES={"hole":"安装孔","window":"圆窗","rect":"方窗","service":"线束预留","pending":"待确认"}
FORMATS={"hole":"中心 U，V，孔径","window":"中心 U，V，直径","rect":"中心 U，V，宽，高",
         "service":"起点 U V 深度，终点 U V 深度"}


def numbers(text):
    return [s for s in re.split(r"[，,\s×xX]+",text.strip()) if s]


def fmt(items):
    # Editable fields must round-trip. A cosmetic rounding here moves locked parts.
    return "   ".join(str(float(n)).removesuffix(".0") for n in items)


def choose(mapping,text):
    return next(k for k,v in mapping.items() if v==text)


class Editor:
    def __init__(self,parent,px,shelf,saved,cancel,item=None,editing=False,dispatch=None,commit=None):
        self.commit=commit
        self.px,self.shelf,self.saved,self.cancel,self.dispatch=px,shelf,saved,cancel,dispatch
        self.original=item["id"] if item and editing else None
        self.saved_curve={k:item[k] for k in ("pq","pq_source") if item and editing and k in item}
        self.features=[]
        self.frame=f=ttk.Frame(parent,style="Ground.TFrame")
        f.pack(fill="both",expand=True)
        self.vars={}
        self.status=tk.StringVar(f,"编号以英文字母开头。原点在外形中心，深度向壳内为正。DXF 请先填深度。")
        self.mode=tk.StringVar(f,"安装孔")
        self.value=tk.StringVar(f)
        self.hint=tk.StringVar(f)
        self.pitch=tk.StringVar(f,"32  32  3.3")
        self.axis=tk.StringVar(f,"Z")
        header=ttk.Frame(f,padding=(px(14),px(7)))
        header.pack(fill="x")
        def button(host,label,method,style="Compact.",side="left"):
            b=ttk.Button(host,text=label,command=method,style=style+"TButton",cursor="hand2")
            b.pack(side=side,padx=px(3))
            return b
        from .ui_navigation import back_link
        back_link(self,header,cancel,px)
        title=("修正选中件" if editing else "导入工程元件") if commit else ("编辑元件" if editing else "新增元件")
        ttk.Label(header,text=title,style="Title.TLabel").pack(side="left")
        self.save_button=button(header,"保存到我的元件库",self.save,"Action.","right")
        decorate(self.save_button,"check" if commit else "save",px,WHITE)
        self.scan_button=button(header,"识别 STEP / STL / DXF",self.open_file,"Nav.","right")
        decorate(self.scan_button,"open",px,WHITE)
        ttk.Combobox(header,textvariable=self.axis,values=list("ZXY"),state="readonly",width=3).pack(side="right")
        ttk.Label(header,text="识别轴  ",style="Nav.TLabel").pack(side="right")
        self.message=ttk.Label(f,textvariable=self.status,style="Status.TLabel",padding=px(7),anchor="w")
        self.message.pack(side="bottom",fill="x")
        self.message.bind("<Configure>",lambda e:self.message.configure(wraplength=max(e.width-16,380)))
        content=ttk.Frame(f,style="Ground.TFrame")
        content.pack(fill="both",expand=True,padx=px(INSET),pady=(px(INSET),0))
        content.columnconfigure(0,weight=4,uniform="editor")
        content.columnconfigure(1,weight=6,uniform="editor")
        content.rowconfigure(0,weight=1)
        panel=ttk.Frame(content,padding=px(INSET))
        panel.grid(row=0,column=0,sticky="nsew",padx=(0,px(INSET)))
        self.right=right=ttk.Frame(content,padding=px(INSET))
        right.grid(row=0,column=1,sticky="nsew")
        ttk.Label(panel,text="01    安装包络    /    mm",style="Section.TLabel").pack(anchor="w")
        def line(label,values):
            band=ttk.Frame(panel)
            band.pack(fill="x",pady=px(3))
            ttk.Label(band,text=label,width=11,style="Muted.TLabel").pack(side="left")
            for key,initial in values:
                variable=self.vars[key]=tk.StringVar(f,initial)
                if key=="kind":
                    entry=ttk.Combobox(band,textvariable=variable,values=list(KINDS.values()),state="readonly",width=8)
                else:
                    numeric=key in ("u","v","d","flow")
                    entry=ttk.Entry(band,textvariable=variable,width=5,font=DIGITS if numeric else "TkTextFont",
                                    justify="right" if numeric else "left")
                    if key=="flow":
                        self.flow_entry=entry
                entry.pack(side="left",fill="x",expand=True,padx=(px(2),0))
                if key=="id" and self.original:
                    entry.state(["readonly"])
                watch(self.frame, variable, self.preview)
        p=deepcopy(item or dict(name="",kind="other",size=[40,40,10],source="自主设计，按输入尺寸验证。"))
        line("编号 · 类别",[("id",self.original or ""),("kind",KINDS[p["kind"]])])
        line("名称",[("name",p["name"])])
        line("宽 · 高 · 深",[ (k,fmt([n])) for k,n in zip("uvd",p["size"])])
        line("风量 m³/h",[("flow",str(p.get("free_air_m3h",0)))])
        line("尺寸依据",[("source",p["source"])])
        def update_flow(*_):
            self.flow_entry.state(["!disabled" if self.vars["kind"].get()==KINDS["fan"] else "disabled"])
        watch(self.frame, self.vars["kind"], update_flow)
        update_flow()
        ttk.Label(panel,text="深度从面板向内量。风扇自由风量未知时填 0。",style="Muted.TLabel").pack(anchor="w")
        self.canvas=tk.Canvas(panel,bg=WASH,highlightthickness=0,width=10,height=40)
        self.canvas.pack(fill="both",expand=True,pady=px(7))
        self.canvas.bind("<Configure>",self.preview)
        from .view_controls import Navigation
        self.navigation=Navigation(self.canvas,self,None,self.preview)
        every=ttk.Frame(panel)
        every.pack(fill="x")
        ttk.Label(every,text="孔距 U × V × Ø",style="Muted.TLabel").pack(side="left")
        self.array_button=button(every,"加四角孔",self.corners,"Tint.","right")
        ttk.Entry(every,width=8,textvariable=self.pitch,font=DIGITS).pack(fill="x",expand=True,padx=px(5))
        ttk.Label(right,text="02    安装孔、开窗与接线空间",style="Section.TLabel").pack(anchor="w")
        ttk.Label(right,text="点图中编号或表格行核对用途。识别出的圆形需确认或移除。",style="Muted.TLabel").pack(anchor="w",pady=px(5))
        container=ttk.Frame(right)
        container.pack(fill="both",expand=True)
        self.table=table=ttk.Treeview(container,show="headings",columns=("n","role","data"),height=4,selectmode="extended",
                                   style="Measured.Treeview")
        for key,title,w in (("n","序号",52),("role","用途",96),("data","局部坐标与尺寸    /    mm",224)):
            table.heading(key,text=title,anchor="w")
            table.column(key,width=px(w),minwidth=px(26),stretch=(key=="data"),anchor="w")
        from .ui_theme import auto_scrollbar
        container.rowconfigure(0,weight=1)
        container.columnconfigure(0,weight=1)
        table.grid(row=0,column=0,sticky="nsew")
        auto_scrollbar(container,table)
        auto_scrollbar(container,table,"horizontal",row=1,column=0)
        for key,color in (("pending",AMBER),("hole",INK),("service",INK),("window",INK),("rect",INK)):
            table.tag_configure(key,foreground=color)
        table.bind("<<TreeviewSelect>>",self.select)
        actions=ttk.Frame(right)
        actions.pack(fill="x",pady=px(8))
        self.all_holes=button(actions,"待确认项全设为孔",lambda:self.change("hole",True))
        self.to_window=button(actions,"改为圆窗",lambda:self.change("window"))
        button(actions,"改为孔",lambda:self.change("hole"))
        button(actions,"移除选中",lambda:self.change(None),"Ghost.","right")
        self.reset_button=button(actions,"还原",self.reset_row,"Tint.","right")
        ttk.Label(right,textvariable=self.hint,style="Muted.TLabel").pack(anchor="w",pady=px(4))
        bar=ttk.Frame(right)
        bar.pack(fill="x")
        box=ttk.Combobox(bar,textvariable=self.mode,values=[ROLES[k] for k in FORMATS],state="readonly",width=8)
        box.pack(side="left")
        watch(self.frame, self.mode, self.update_hint)
        self.update_hint()
        self.add_button=button(bar,"新增",lambda:self.edit(False),"Tint.","right")
        self.modify_button=button(bar,"改选中行",lambda:self.edit(True),"Compact.","right")
        entry=ttk.Entry(bar,width=8,textvariable=self.value,font=DIGITS)
        entry.pack(fill="x",expand=True,padx=px(4))
        for group,role in (("holes","hole"),("cuts","window"),("service","service")):
            for h in p.get(group,[]):
                self.features.append(("rect" if role=="window" and len(h)==4 else role,h))
        self.refresh()

    def update_hint(self,*_):
        self.hint.set(FORMATS[choose(ROLES,self.mode.get())]+"   ·   数值间用空格或逗号分隔")

    def note(self,text,error=False):
        self.message.configure(foreground=RED if error else INK)
        self.status.set(text)

    def refresh(self,index=None):
        self.table.delete(*self.table.get_children())
        for i,(role,row) in enumerate(self.features):
            self.table.insert("","end",iid=str(i),values=(i+1,ROLES[role],fmt(row)),tags=(role,))
        from tkinter.font import Font
        font=Font(root=self.frame,font=DIGITS)
        width=max([self.px(224),*(font.measure(fmt(row))+self.px(20) for _,row in self.features)])
        self.table.column("data",minwidth=width)
        if index is not None:
            self.table.selection_set(str(index))
        self.read_selection()

    def read_selection(self):
        self.picked=self.table.selection()
        if len(self.picked)==1:
            role,row=self.features[int(self.picked[0])]
            self.mode.set(ROLES["hole" if role=="pending" else role])
            self.value.set(fmt(row))
            self.table.see(self.picked[0])
        else:
            self.value.set("")
        self.loaded=(self.mode.get(),self.value.get())
        self.preview()

    def reset_row(self):
        self.read_selection()
        self.note("已还原当前行，特征表未改动。")

    def has_draft(self):
        mode,value=self.loaded
        return self.value.get().strip()!=value or bool(value) and self.mode.get()!=mode

    def guard_row(self):
        if not self.has_draft():
            return True
        self.note("尺寸尚未写入。请先点“改选中行”或“新增”，也可点“还原”取消本次输入。",True)
        return False

    def select(self,event=None):
        if self.table.selection()==self.picked:
            return
        if not self.guard_row():
            self.table.selection_set(*self.picked)
            if self.picked:
                self.table.see(self.picked[0])
            return
        self.read_selection()

    def change(self,role,all_pending=False):
        if not self.guard_row():
            return
        picks={int(s) for s in self.table.selection()}
        if all_pending:
            picks={i for i,(k,_) in enumerate(self.features) if k=="pending"}
        if not picks:
            self.note("没有待确认圆形。" if all_pending else "请先选择要操作的行。",True)
            return
        if role and any(len(self.features[i][1])!=3 for i in picks):
            self.note("仅支持圆形在孔和圆窗之间切换。",True)
            return
        self.features=[(role if i in picks else old,row) for i,(old,row) in enumerate(self.features)
                       if not (role is None and i in picks)]
        self.refresh()
        self.note(f"已处理 {len(picks)} 项。请核对左侧预览并保存。")

    def corners(self):
        if not self.guard_row():
            return
        try:
            a,b,d=vec(numbers(self.pitch.get()),3,"孔距与孔径",.05,5000)
            if any((x,y) in [(p[0],p[1]) for k,p in self.features if k in ("hole","pending","window")]
                   for x in (-a/2,a/2) for y in (-b/2,b/2)):
                raise ValidationError("四角孔与现有圆心重复。")
            self.features.extend(("hole",[x,y,d]) for y in (-b/2,b/2) for x in (-a/2,a/2))
            self.refresh()
            self.note("已按中心对称生成 4 个安装孔。")
        except ValidationError as exc:
            self.note(str(exc),True)

    def edit(self,replace):
        role=choose(ROLES,self.mode.get())
        try:
            data=vec(numbers(self.value.get()),{"rect":4,"service":6}.get(role,3),ROLES[role])
            if replace:
                sel=self.table.selection()
                if len(sel)!=1:
                    raise ValidationError("修改时请只选一行。")
                if self.has_draft() and sel!=self.picked:
                    raise ValidationError("选中行已改变，请回到原行核对尺寸。")
                self.features[int(sel[0])]=(role,data)
            else:
                self.features.append((role,data))
            self.refresh()
            self.note("已更新预览。保存时将核对外形、孔径和相交情况。")
        except ValidationError as exc:
            self.note(str(exc),True)

    def open_file(self):
        if not self.guard_row():
            return
        path=filedialog.askopenfilename(parent=self.frame,title="选取毫米单件。DXF 深度使用左侧输入值",
            filetypes=[("元件模型","*.step *.stp *.stl *.dxf")])
        if not path:
            return
        self.scan_path(path)

    def scan_path(self,path):
        axis=self.axis.get().lower()
        d=self.vars["d"].get()
        def read():
            return inspect_module(Path(path),axis,d)
        if self.dispatch:
            self.dispatch(read,self.load_scan,"正在识别元件…",lambda msg:self.note(msg,True))
        else:
            try:
                self.load_scan(read())
            except (OSError,ValueError) as exc:
                self.note(str(exc),True)

    def load_scan(self,scan):
        self.saved_curve={}
        self.vars["flow"].set("0")
        for key,n in zip("uvd",scan["size"]):
            self.vars[key].set(fmt([n]))
        self.vars["source"].set(f'{scan["format"]} · {scan["axis"].upper()} 轴 · mm · SHA256 {scan["sha256"]}。尺寸与孔用途由用户确认。')
        self.features=[("pending",h) for h in scan["circles"]]
        self.refresh()
        self.note(f'识别到 {len(self.features)} 处候选圆形。'+" ".join(scan["notes"][:3]))

    def save(self):
        try:
            if any(role=="pending" for role,_ in self.features):
                raise ValidationError("还有待确认的圆形，请指定用途或移除。")
            if not self.guard_row():
                return
            v={k:var.get().strip() for k,var in self.vars.items()}
            data=dict(id=v["id"],name=v["name"],kind=choose(KINDS,v["kind"]),size=[v[k] for k in "uvd"],
                      source=v["source"],holes=[],cuts=[],service=[])
            if data["kind"]=="fan":
                data["free_air_m3h"]=v["flow"]
                data.update(self.saved_curve)
            for role,row in self.features:
                data[{"hole":"holes","service":"service"}.get(role,"cuts")].append(row)
            if self.commit:
                return self.commit(pattern(data))
            self.shelf.save(pattern(data),editing=self.original)
        except (ValueError,OSError) as exc:
            self.note(str(exc),True)
            return
        self.saved(data["id"])

    def preview(self,*_):
        if not hasattr(self,"table"):
            return
        c=self.canvas
        c.delete("all")
        w,h=c.winfo_width(),c.winfo_height()
        if w<50 or h<45:
            return
        try:
            a,b=(val(self.vars[k].get(),"宽高",.05,5000) for k in "uv")
        except ValidationError:
            return
        dx,dy=self.navigation.offset
        cx,cy=w/2+dx,h/2+dy
        scale=self.navigation.value*max(.001,min((w-self.px(56))/a,(h-self.px(46))/b))
        def coords(x,y,X,Y):
            return (cx+x*scale,cy-Y*scale,cx+X*scale,cy-y*scale)
        c.create_rectangle(*coords(-a/2,-b/2,a/2,b/2),fill=BLUE_BG,outline=BLUE,width=self.px(2))
        c.create_line(8,cy,w-8,cy,fill=LINE,dash=(4,4))
        c.create_line(cx,5,cx,h-5,fill=LINE,dash=(4,4))
        colors=dict(pending=AMBER,hole=MUTED,window=GREEN,rect=GREEN,service=MUTED)
        for i,(kind,row) in enumerate(self.features):
            rect=box2(row) if kind!="service" else (row[0],row[1],row[3],row[4])
            pen=c.create_oval if len(row)==3 else c.create_rectangle
            tag="s"+str(i)
            selected=str(i) in self.table.selection()
            color=BLUE if selected else colors[kind]
            pen(*coords(*rect),fill=BLUE if selected and kind=="hole" else WHITE if kind!="service" else "",outline=color,
                dash=(4,2) if kind=="service" else (),width=self.px(3 if selected else 2),tags=tag)
            x,y,X,Y=coords(*rect)
            c.create_text((x+X)/2,y-self.px(3),anchor="s",text=str(i+1),fill=color,font=UNIT,tags=tag)
            bind_marker(c, tag, lambda j=i: self.table.selection_set(str(j)))
        c.create_text(w-self.px(8),h-self.px(4),anchor="se",text=f"U × V    {fmt([a])} × {fmt([b])} mm",fill=NAVY,font=UNIT)
