"""Assembly sheet for curved-wall checks, using the same navigation as other pages."""
from tkinter import ttk
import tkinter as tk

from .ui_navigation import back_link
from .ui_curve_plot import PAPER, PAINT
from .ui_theme import FACE, MUTED, INK, BORDER, WASH, DIGITS, WHITE, BLUE
from .ui_icons import decorate


def build(w):
    p=w.px
    def strip(parent,style="TFrame",x=0,y=0):
        f=ttk.Frame(parent,padding=(p(x),p(y)),style=style)
        f.pack(fill="x")
        return f
    def btn(parent,label,fn,style="Compact",side="left",stretch=False):
        b=ttk.Button(parent,text=label,style=style+".TButton",command=fn,cursor="hand2")
        glyph={"打开 STL":"open","检查包络":"inspect","导出离线 3D":"export","检查通道":"link"}.get(label)
        if glyph:
            decorate(b,glyph,p,BLUE if style=="Tint" else WHITE)
        b.pack(side=side,padx=(0,p(4)),fill="x" if stretch else "none",expand=stretch)
        w.controls.append(b)
        return b
    def tag(parent,var,style="Muted",pad=4):
        t=ttk.Label(parent,textvariable=var,style=style+".TLabel",width=2)
        t.pack(fill="x",pady=p(pad))
        return t
    def entry(parent,var,width):
        e=ttk.Entry(parent,textvariable=var,width=width,justify="right",font=DIGITS)
        e.pack(side="left",padx=(p(3),p(7)),expand=True,fill="x")
        w.controls.append(e)
    def title(parent,text):
        ttk.Label(parent,text=text,style="Section.TLabel").pack(anchor="w",pady=(p(5),p(6)))
    nav=strip(w.page,"Nav.TFrame")
    back_link(w,nav,w.close,p)
    if getattr(w.app,"brand",None):
        ttk.Label(nav,image=w.app.brand,style="Nav.TLabel").pack(side="left",padx=(0,p(9)))
    ttk.Label(nav,text="曲面试装",style="Title.TLabel").pack(side="left")
    w.samples_picker=ttk.Combobox(nav,state="readonly",width=14,values=list(w.examples.values()))
    w.samples_picker.set("异形板案例")
    w.samples_picker.pack(side="left",padx=p(10))
    w.samples_picker.bind("<<ComboboxSelected>>",w.pick_example)
    w.controls.append(w.samples_picker)
    btn(nav,"打开 STL",w.browse,"Action","right")
    w.demo_buttons={}
    for name,key in (("改柱复查","dome-clear"),("只改内筋","dome-rib"),("监控原壳","dome"),("鼠标侧键","palm")):
        w.demo_buttons[key]=btn(nav,name,lambda v=key:w.load_demo(v),"Nav","right")
    foot=ttk.Frame(w.page,style="Ground.TFrame",padding=(p(16),p(8)))
    foot.pack(side="bottom",fill="x")
    w.status_label=ttk.Label(foot,textvariable=w.status,style="Status.TLabel",width=4,anchor="w")
    w.status_label.pack(side="left",fill="x",expand=True)
    w.status_label.bind("<Configure>",lambda e:w.status_label.configure(wraplength=max(250,e.width-p(6))))
    w.export_btn=btn(foot,"导出离线 3D",w.export,"Action","right")
    w.service_btn=btn(foot,"检查通道",w.service,"Tint","right")
    w.open_btn=btn(foot,"查看报告",w.show,"Tint","right")
    btn(foot,"输出目录",w.folder,"Compact","right")
    w.progress=ttk.Progressbar(w.page,mode="indeterminate")
    w.body=body=ttk.Frame(w.page,style="Ground.TFrame",padding=p(12))
    body.pack(fill="both",expand=True)
    left=ttk.Frame(body,padding=(p(12),p(4)))
    left.pack(side="left",fill="y",padx=(0,p(10)))
    title(left,"01   原模型与分件")
    tag(left,w.file_label,"Strong",3)
    row=strip(left,y=2)
    ttk.Label(row,text="源单位",style="Muted.TLabel").pack(side="left")
    w.unit_box=ttk.Combobox(row,textvariable=w.units,values=("mm","cm","m","inch"),state="readonly",width=5)
    w.unit_box.pack(side="left",padx=p(6))
    btn(row,"重新分件",w.rescan,stretch=True)
    w.extract_btn=btn(row,"另存所选件",w.extract)
    w.picker=ttk.Combobox(left,textvariable=w.part_label,state="readonly",width=35)
    w.picker.pack(fill="x",pady=(p(4),p(1)))
    w.picker.bind("<<ComboboxSelected>>",w.pick_part)
    tag(left,w.extent)
    ttk.Separator(left).pack(fill="x",pady=p(5))
    title(left,"02   装配依据")
    row=strip(left)
    btn(row,"关联两版",w.choose_review,stretch=True)
    btn(row,"读入包络",w.choose_boxes,stretch=True)
    btn(row,"清空依据",w.unbind,stretch=True)
    tag(left,w.basis)
    ttk.Label(left,text="版次 | 位号 | X₀  Y₀  Z₀  X₁  Y₁  Z₁     mm",style="Caption.TLabel").pack(anchor="w")
    editor=ttk.Frame(left)
    editor.pack(fill="both",expand=True,pady=(p(5),p(2)))
    w.text=tk.Text(editor,font=(FACE,9),width=36,height=3,padx=p(5),pady=p(6),
                   wrap="none",undo=True,bd=0,highlightthickness=1,highlightbackground=BORDER,
                   fg=INK,bg=WASH,spacing3=p(4))
    for orient,cmd in (("horizontal",w.text.xview),("vertical",w.text.yview)):
        bar=ttk.Scrollbar(editor,orient=orient,command=cmd)
        if orient=="horizontal":
            bar.pack(side="bottom",fill="x")
            w.text.configure(xscrollcommand=bar.set)
        else:
            bar.pack(side="right",fill="y")
            w.text.configure(yscrollcommand=bar.set)
    w.text.pack(fill="both",expand=True)
    w.text.bind("<<Modified>>",w.text_change)
    w.hint=tk.Label(w.text,bg=WASH,fg=MUTED,font=(FACE,9),justify="left",
                    anchor="nw",padx=p(5),pady=p(4),borderwidth=0,cursor="xterm")
    w.hint.bind("<Button-1>",lambda e:w.text.focus_set())
    for event in ("<FocusIn>","<FocusOut>","<Configure>"):
        w.text.bind(event,w.editor_hint,add="+")
    title(left,"03   统一平移与预留   ·   mm")
    row=strip(left)
    for l,var in zip("XYZ",w.shift):
        ttk.Label(row,text=l,style="Muted.TLabel").pack(side="left")
        entry(row,var,5)
    row=strip(left,y=6)
    ttk.Label(row,text="每面预留",style="Muted.TLabel").pack(side="left")
    entry(row,w.gap,6)
    w.run_btn=btn(row,"检查包络",w.run,"Action",stretch=True)
    right=ttk.Frame(body,padding=(p(12),p(8)))
    right.pack(side="left",fill="both",expand=True)
    row=strip(right,y=2)
    ttk.Label(row,text="内壁定位",style="Section.TLabel").pack(side="left",padx=(0,p(12)))
    w.plane_buttons={k:btn(row,k,lambda a=k:w.set_plane(a)) for k in ("XZ","YZ","XY")}
    btn(row,"复位",lambda:w.set_zoom(1))
    btn(row,"放大此处",lambda:w.set_zoom(3))
    w.crop_btn=btn(row,"按此处框选试打",w.crop,"Tint","right")
    w.frame_btn=btn(row,"选孔骨架",w.frame,"Compact","right")
    w.canvas=tk.Canvas(right,width=1,height=p(162),highlightthickness=0,bg=PAPER)
    w.canvas.pack(fill="both",expand=True,pady=p(6))
    w.canvas.bind("<Configure>",lambda e:w.paint())
    from .view_controls import Navigation
    w.focus_row=False
    def center():
        lift=0 if w.row and w.study else w.px(5)
        return w.canvas.winfo_width()/2,w.canvas.winfo_height()/2+lift
    w.navigation=Navigation(w.canvas,w,"magnification",w.paint,enabled=lambda:not w.busy,
                            center=center,reset=lambda:setattr(w,"focus_row",False))
    w.canvas.bind("<Double-Button-1>",lambda e:w.set_zoom(1))
    w.focus_label=tag(right,w.focus_title,"Strong",1)
    tag(right,w.details,"Muted",2)
    row=strip(right,y=3)
    w.filter_button=ttk.Checkbutton(row,text="仅需处理",command=w.filter_rows,variable=w.problems)
    w.filter_button.pack(side="right")
    ttk.Label(row,textvariable=w.summary,style="Blue.TLabel").pack(side="left")
    wrap=ttk.Frame(right)
    wrap.pack(fill="both",expand=True,pady=(p(3),0))
    columns=(("board","版次",60),("id","对象",124),("state","判断",102),
             ("pad","单面余量",88),("top","首触 Z",84),("difference","顶面差值",92))
    w.table=t=ttk.Treeview(wrap,columns=[k for k,_,_ in columns],show="headings",
                           selectmode="browse",style="Measured.Treeview",height=4)
    for k,text,width in columns:
        align="e" if k in ("pad","top","difference") else "w"
        t.heading(k,text=text,anchor=align)
        t.column(k,width=p(width),anchor=align,minwidth=p(48))
    scroll=ttk.Scrollbar(wrap,command=t.yview,orient="vertical")
    t.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right",fill="y")
    t.pack(fill="both",expand=True)
    for key,col in PAINT.items():
        t.tag_configure(key,foreground=col)
    t.bind("<<TreeviewSelect>>",w.select)
    from .ui_curve_preview import build_previews
    build_previews(w,wrap)
