"""Gather both input files and all unknown mounting values before one analysis."""
from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog

from .fit_request import inspect_inputs, profile_hint
from .retrofit import METHODS
from .ui_theme import RED, AMBER
from .ui_retro_form import DEFAULTS


def _kind(file):
    return {".eprj3":"project",".json":"board",".obj":"model",
            ".zip":"model",".stl":"model"}.get(Path(file).suffix.lower())


class PlanDialog:
    def __init__(self,page,blank=False):
        self.page=page
        self.blank=blank
        self.fields={}
        self.entries={}
        self.suggested=None
        self.sample=not blank and (page.source[0]=="demo" or page.source==("board",page.b_example()))
        self.widgets={}
        p=page.p
        w=self.window=tk.Toplevel(page.page)
        w.withdraw()
        w.title("合榫 · 装配条件")
        w.transient(page.root)
        w.resizable(False,False)
        main=ttk.Frame(w,padding=(p(18),p(14)))
        main.pack(fill="both",expand=True)
        main.columnconfigure(0,weight=1)
        files=ttk.Frame(main)
        files.grid(row=1,column=0,sticky="ew")
        files.columnconfigure(1,weight=1)
        self.in_memory=not blank and page.source[0] in ("demo","snapshot")
        board="" if blank else page.names["board"].get() if self.in_memory else str(page.source[1])
        shell="" if blank else str(page.cover)
        profile="" if blank else str(page.profile or "")
        for i,(key,name,value) in enumerate((("board","电路板",board),("shell","上盖 STL（mm）",shell),
                                              ("profile","同版尺寸表 / OBJ",profile))):
            ttk.Label(files,text=name,style="Muted.TLabel").grid(row=i,column=0,sticky="w",padx=(0,p(10)))
            var=self.fields[key]=tk.StringVar(w,value)
            ent=self.entries[key]=ttk.Entry(files,textvariable=var,width=48)
            ent.grid(row=i,column=1,sticky="ew",pady=p(2))
            ent.xview_moveto(1)
            ttk.Button(files,text="选择",style="Tint.TButton",command=lambda k=key:self.pick(k)
                      ).grid(row=i,column=2,padx=(p(8),0))
        self.widgets["profile"]=files.grid_slaves(row=2)
        self.original=board
        self.hint=ttk.Button(main,text="",style="Compact.TButton",command=self.adopt)
        self.hint.grid(row=2,column=0,sticky="w")
        self.hint.grid_remove()
        vals=DEFAULTS.copy() if blank else {k:v.get() for k,v in page.vars.items()}
        inv={} if blank else page.inventory or {}
        default={**vals, "floor_z":"", "spacers":"", "max_edits":"0", **inv}
        if blank:
            default["mode"]="自动选择"

        def group(row,title,fields):
            ttk.Label(main,text=title,style="Section.TLabel").grid(row=row,column=0,sticky="w",pady=(p(8),p(2)))
            for n,spec in enumerate(fields,1):
                line=ttk.Frame(main)
                line.grid(row=row+n,column=0,sticky="ew",pady=p(2))
                for i,(key,caption) in enumerate(spec):
                    line.columnconfigure(i,weight=1,uniform="form")
                    pad=(0,p(10) if i<len(spec)-1 else 0)
                    ttk.Label(line,text=caption,style="Muted.TLabel").grid(row=0,column=i,sticky="w",padx=pad)
                    var=self.fields[key]=tk.StringVar(w,default[key])
                    if key=="mode":
                        entry=ttk.Combobox(line,textvariable=var,values=("自动选择",*METHODS.values()),
                                           state="readonly",width=10)
                    else:
                        entry=ttk.Entry(line,textvariable=var,width=9)
                    self.entries[key]=entry
                    entry.grid(row=1,column=i,sticky="ew",padx=pad,pady=(p(2),0))
                    self.widgets[key]=line.grid_slaves(column=i)
        group(3,"安装与避让  /  mm",[
            (("mode","板位"),("base","板底 Z"),("thick","板厚"),("mount","模型孔径 · 可空")),
            (("spacers","库存隔套 · 空格分隔"),("floor_z","底盖最高点 Z"),("gap","每面预留"),("max_edits","筋柱改动上限（处）"))])
        group(6,"散热条件",[
            (("power","总发热 W"),("rise","允许温升 K"),("flow","有效风量 m³/h · 可空"),("hot","热源位号 · 可空")),
            (("sw","散热片长 mm"),("sd","宽 mm"),("sh","总高 mm（含垫片）"))])
        self.note=ttk.Label(main,style="Muted.TLabel",wraplength=p(424),justify="left",width=1,
                            text="改动上限填 0 保留原壳。风量留空反算需求，散热片三项可全空。\n自动选位时，工程和装配模型四向对孔，板位记录用原坐标。")
        self.note.grid(row=9,column=0,sticky="ew",pady=(p(9),p(6)))
        # The actual entry widths depend on the font metrics and visible fields.
        # Keep the full message within the form as the input type or DPI changes.
        def fit_note(event):
            width=event.width-p(6)
            if width>p(120) and width!=self.note.winfo_pixels(self.note.cget("wraplength")):
                self.note.configure(wraplength=width)
        self.note.bind("<Configure>",fit_note)
        actions=ttk.Frame(main)
        actions.grid(row=10,column=0,sticky="ew")
        ttk.Button(actions,text="取消",command=self.close,style="Ghost.TButton").pack(side="left")
        self.go=ttk.Button(actions,text="分析装配",style="Action.TButton",command=self.accept)
        self.go.pack(side="right")
        ttk.Button(actions,text="先看板壳干涉",command=lambda:self.accept(geometry=True),
                   style="Tint.TButton").pack(side="right",padx=p(10))
        for group_box in (files, actions, main):
            for child in group_box.winfo_children():
                if isinstance(child, ttk.Button):
                    child.bind("<Return>", lambda e: (e.widget.invoke(), "break")[1])
        self.trace_id=self.fields["board"].trace_add("write",self.update_fields)
        self.update_fields()
        w.protocol("WM_DELETE_WINDOW",self.close)
        w.bind("<Escape>",lambda e:(self.close(),"break")[1])
        w.bind("<Control-Return>",lambda e:(self.accept(),"break")[1])
        self._position()
        w.deiconify()
        w.grab_set()
        self.entries["board" if blank else "spacers"].focus_set()

    def _position(self):
        w,root=self.window,self.page.root
        w.update_idletasks()
        x=root.winfo_rootx()+(root.winfo_width()-w.winfo_reqwidth())//2
        y=root.winfo_rooty()+(root.winfo_height()-w.winfo_reqheight())//2
        w.geometry(f"+{max(0,x)}+{max(28,y)}")

    def update_fields(self,*_):
        path=self.fields["board"].get().strip()
        kind=_kind(path)
        for key,valid in (("profile",("project",)),("base",("project","model")),
                          ("mount",("model",)),("thick",("project",))):
            visible=kind in valid
            for widget in self.widgets[key]:
                widget.grid() if visible else widget.grid_remove()
            entry=self.entries[key]
            if key!="profile":
                entry.master.columnconfigure({"base":1,"thick":2,"mount":3}[key],
                                             weight=int(visible),uniform="form" if visible else "")
        if path!=self.original:
            if self.sample:
                self.sample=False
                for key in ("power","flow","hot","sw","sd","sh","floor_z","spacers"):
                    self.fields[key].set("")
                if self.fields["shell"].get()==str(self.page.demo_cover()):
                    self.fields["shell"].set("")
                self.fields["max_edits"].set("0")
                self.fields["rise"].set(DEFAULTS["rise"])
                self.note.configure(text="已退出示例。核对原壳、底盖高度、隔套及工况。",foreground=AMBER)
            self.fields["profile"].set("")
            self.hint.grid_remove()
            self.fields["mode"].set("自动选择")

    def pick(self,key):
        files={"board":("嘉立创工程、装配模型、裸板或板位记录",("*.eprj3","*.obj","*.zip","*.stl","*.json")),
               "shell":("原壳 · 毫米 STL","*.stl"),"profile":("工程配对尺寸",("*.obj","*.zip","*.csv","*.json"))}
        if key=="profile" and _kind(self.fields["board"].get())!="project":
            self.note.configure(text="先选 .eprj3，再配尺寸表。",foreground=AMBER)
            return
        name=filedialog.askopenfilename(parent=self.window,title=files[key][0],filetypes=[files[key]])
        if not name:
            return
        self.fields[key].set(name)
        self.entries[key].xview_moveto(1)
        if key=="board" and _kind(name)=="project":
            try:
                self.suggested=profile_hint(name)
            except OSError:
                self.suggested=None
            if self.suggested:
                self.hint.configure(text=f"使用同名文件　{self.suggested.name[:42]}")
                self.hint.grid()
                self._position()
        if key=="profile":
            self.hint.grid_remove()

    def adopt(self):
        if self.suggested:
            self.fields["profile"].set(str(self.suggested))
            self.entries["profile"].xview_moveto(1)
            self.hint.grid_remove()

    def close(self,*,accepted=False):
        self.page.plan_form=None
        self.fields["board"].trace_remove("write",self.trace_id)
        self.window.grab_release()
        self.window.destroy()
        if self.blank and not accepted:
            self.page.close()

    def accept(self,*,geometry=False):
        page=self.page
        if page.busy:
            return
        data={k:v.get().strip() for k,v in self.fields.items()}
        board=data.pop("board").strip('"')
        shell=data.pop("shell").strip('"')
        profile=data.pop("profile").strip('"')
        same=self.in_memory and board==self.original
        kind=page.source[0] if same else _kind(board)
        source=page.source if same else (kind,Path(board)) if board else None
        cover=Path(shell) if shell else None
        companion=Path(profile) if profile and kind=="project" else None
        issues=[]
        bad_board=board and (not kind or (not same and not Path(board).is_file()))
        bad_shell=shell and (cover.suffix.lower()!=".stl" or not cover.is_file())
        bad_profile=companion and not companion.is_file()
        if bad_board:
            issues.append("请核对板文件路径及格式")
        if bad_shell:
            issues.append("请选择毫米上盖 STL")
        if bad_profile:
            issues.append("未找到配对尺寸表")
        inv={key:data.pop(key) for key in ("spacers","floor_z","max_edits")}
        edits=inv["max_edits"]
        data["allow"]=edits.isdecimal() and len(edits)<=5 and bool(int(edits))
        if data["mode"]=="自动选择":
            data["mode"]=METHODS["register" if kind in ("model","project") else "fixed"]
        if geometry:
            if not source or not cover or (not same and source[1]==cover):
                issues.append("请分别选择板和上盖")
            data.update(power="",hot="",flow="",sw="",sd="",sh="",allow=False)
        else:
            missing,_=inspect_inputs(dict(source=source,cover=cover,values=data,inventory=inv))
            issues.extend(missing)
        if issues:
            missing=[s.removeprefix("请填写") for s in issues if s.startswith("请填写")]
            messages=[s.rstrip("。") for s in issues if not s.startswith("请填写")]
            if not board and not shell and not geometry:
                messages=[s for s in messages if s not in ("选择 PCB 工程或板模型","选择原壳毫米 STL")]
                messages.insert(0,"选择电路板和上盖 STL（mm）")
            if missing:
                messages.append("补填"+"、".join(missing))
            self.note.configure(text="。".join(dict.fromkeys(messages))+"。",foreground=RED)
            self._position()
            if not board or bad_board:
                self.entries["board"].focus_set()
            elif not cover or bad_shell or source[1]==cover:
                self.entries["shell"].focus_set()
            elif bad_profile:
                self.entries["profile"].focus_set()
            elif not geometry:
                for key in ("spacers", "floor_z", "power", "rise"):
                    if not self.fields[key].get().strip():
                        self.entries[key].focus_set()
                        break
            return
        self.close(accepted=True)
        changed=self.blank or source!=page.source
        if changed:
            page.set_source(*source)
        if cover!=page.cover:
            page.vars["part"].set("")
        page.cover,page.profile=cover,companion
        page.inventory=None if geometry else inv
        page.tolerance_demo=False
        if data["mode"]!=METHODS["fixed"]:
            data.update(x="0",y="0",angle="0")
        page._fill(**data,frame=False,contact=False)
        page._label()
        page._show_panel(0)
        if geometry:
            page.compute()
        else:
            page.analyse()
