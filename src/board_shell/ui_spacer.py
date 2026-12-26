"""Modal inputs only. Calculations, replay and publication stay outside the event loop."""
from pathlib import Path
import re
import time
import tkinter as tk
from tkinter import filedialog, ttk

from .core import ValidationError
from .input_guard import check_destination
from .spacer_compare import parameters
from .ui_theme import RED


class SpacerDialog:
    def __init__(self, page):
        self.page=page
        p=page.p
        example=page.cover==page.demo_cover() and page.source==("board",page.b_example())
        opts=page.result.report["options"]
        w=self.window=tk.Toplevel(page.page)
        w.withdraw()
        w.title("隔套对比　·　外壳与散热")
        w.transient(page.root)
        w.resizable(False,False)
        form=ttk.Frame(w,padding=p(18))
        form.pack(fill="both",expand=True)
        ttk.Label(form,text="固定安装孔，只比较上下位置",style="Subhead.TLabel").grid(
            row=0,column=0,columnspan=2,sticky="w")
        text=("样例按底盖 Z = 0 试算。实物请量底盖、凸台和背面引脚。" if example else
              "填写原壳坐标下的底盖最高点 Z。局部凸台按最高面保守估算。")
        ttk.Label(form,text=text,style="Muted.TLabel",wraplength=p(424)).grid(
            row=1,column=0,columnspan=2,sticky="w",pady=(p(4),p(10)))
        definitions=[
            ("spacers","可用隔套  mm","2  3  3.5  4  4.5  5"),
            ("floor_z","底盖内表面 Z  mm","0" if example else ""),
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
            field=self.entries[key]=ttk.Entry(form,width=28,textvariable=var)
            field.grid(row=i,column=1,sticky="ew",pady=p(3))
            if key=="max_edits" and not opts["allow"]:
                field.state(["disabled"])
        self.note=ttk.Label(form,style="Muted.TLabel",wraplength=p(430),justify="left",
            text="高度用空格或逗号隔开，最多 12 档。风量未知可留空。没有合格档时仅保存排除原因。")
        self.note.grid(row=9,column=0,columnspan=2,sticky="w",pady=p(10))
        buttons=ttk.Frame(form)
        buttons.grid(row=10,column=0,columnspan=2,sticky="ew")
        self.ok=ttk.Button(buttons,text="计算并另存对比",command=self.accept,style="Action.TButton")
        self.ok.pack(side="right")
        ttk.Button(buttons,text="取消",command=self.close,style="Ghost.TButton").pack(side="right",padx=p(6))
        w.protocol("WM_DELETE_WINDOW",self.close)
        w.bind("<Escape>",self.close)
        w.bind("<Return>",lambda e:self.accept())
        w.update_idletasks()
        root=page.root
        x=max(0,root.winfo_rootx()+(root.winfo_width()-w.winfo_reqwidth())//2)
        y=max(0,root.winfo_rooty()+(root.winfo_height()-w.winfo_reqheight())//2)
        w.geometry(f"+{x}+{y}")
        w.deiconify()
        w.grab_set()
        self.entries["spacers" if example else "floor_z"].focus_set()

    def close(self,event=None):
        self.page.spacers=None
        self.window.destroy()
        return "break"

    def accept(self,place=None):
        page=self.page
        values={k:v.get().strip() for k,v in self.fields.items()}
        try:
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
        self.close()
        page.start("compare",dest=place,params=params,guard=page.guard,
                   report={k:v for k,v in page.result.report.items() if k not in ("silhouette","thermal_section")})
