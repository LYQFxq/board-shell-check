"""Native workstation layout for a linked component study."""
import tkinter as tk
from tkinter import ttk

from .ui_navigation import back_link
from .ui_theme import DIGITS, BLUE
from .ui_icons import decorate
from .ui_theme import FACE, RED, GREEN, AMBER, INK, WASH, WHITE, MUTED, BORDER
from .service_report import MODES


def line(host,pad=0):
    f=ttk.Frame(host)
    f.pack(fill="x",pady=pad)
    return f


def label(host,text,style="Muted",**pack):
    t=ttk.Label(host,text=text,style=style+".TLabel")
    t.pack(**pack)
    return t


def tag(host,var,style="Muted",**pack):
    t=ttk.Label(host,textvariable=var,style=style+".TLabel",width=2,anchor="w")
    t.pack(fill="x",**pack)
    return t


def button(w,host,title,command,style="Compact",side="left",grow=False):
    b=ttk.Button(host,text=title,command=command,cursor="hand2",style=style+".TButton")
    glyph={"导出复核包":"export","检查通道":"inspect","试开副本":"box"}.get(title)
    if glyph:
        decorate(b,glyph,w.px,BLUE if style=="Tint" else WHITE)
    b.pack(side=side,padx=(w.px(4),0) if side=="right" else (0,w.px(3)),
           fill="x" if grow else "none",expand=grow)
    w.controls.append(b)
    return b


def entry(w,host,var,width=6):
    e=ttk.Entry(host,textvariable=var,width=width,justify="right",font=DIGITS)
    e.pack(side="left",fill="x",expand=True,padx=(w.px(5),w.px(3)))
    w.controls.append(e)
    return e


def combo(w,host,var,values,width=9):
    c=ttk.Combobox(host,textvariable=var,values=values,width=width,state="readonly")
    c.pack(side="left",expand=True,fill="x",padx=(w.px(4),w.px(2)))
    w.readonly.append(c)
    return c


def grid(w,host,cols,rows):
    p=w.px
    t=ttk.Treeview(host,columns=[k for k,_,_,_ in cols],selectmode="browse",show="headings",height=rows,style="Measured.Treeview")
    for k,txt,width,anchor in cols:
        t.heading(k,text=txt,anchor=anchor)
        t.column(k,width=p(width),minwidth=p(36),anchor=anchor)
    for key,color in (("bad",RED),("warn",AMBER),("ok",INK),("plain",INK)):
        t.tag_configure(key,foreground=color)
    scroll=ttk.Scrollbar(host,command=t.yview)
    t.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right",fill="y")
    t.pack(fill="both",expand=True)
    return t


def settings(w,left):
    p=w.px
    place=w.v
    def pair(a,k,b,q):
        f=line(left,p(3))
        label(f,a,side="left")
        ea=entry(w,f,place[k],5)
        label(f,b,side="left",padx=(p(7),0))
        eb=entry(w,f,place[q],5)
        return [ea,eb]
    label(left,"元件与方向",style="Section",anchor="w",pady=(p(6),p(7)))
    f=line(left,p(3))
    label(f,"位号",side="left")
    w.ref_box=combo(w,f,place["ref"],(),10)
    w.direct=combo(w,f,place["direction"],("-Y","+Y","-X","+X","-Z","+Z"),4)
    f=line(left,p(4))
    label(f,"检查方式",side="left")
    w.mode_box=combo(w,f,place["mode"],list(MODES.values()),11)
    w.tool_entries=pair("宽度","width","高度","height")
    w.tool_entries+=pair("偏移 U","du","偏移 V","dv")
    tag(left,w.tool_hint,"Muted",pady=p(4))
    ttk.Separator(left).pack(fill="x",pady=p(8))
    f=line(left,p(4))
    ttk.Label(f,textvariable=w.move_title,style="Section.TLabel").pack(side="left")
    w.reset_move=button(w,f,"归零",w.zero_move,"Compact","right")
    f=line(left,p(3))
    w.minus=button(w,f,"− 0.5",lambda:w.nudge(-.5))
    w.move_entry=entry(w,f,place["move"])
    w.plus=button(w,f,"+ 0.5",lambda:w.nudge(.5),"Compact","right")
    w.slider=ttk.Scale(left,from_=-5,to=5,command=w.slide)
    w.slider.pack(fill="x",pady=(p(5),p(2)))
    w.controls.append(w.slider)
    w.slider.bind("<ButtonRelease-1>",lambda e:w.check())
    w.move_entry.bind("<Return>",lambda e:w.check())
    tag(left,w.range_text,"Muted",pady=p(3))
    ttk.Separator(left).pack(fill="x",pady=p(8))
    label(left,"候选开口　·　mm",style="Section",anchor="w",pady=p(3))
    f=line(left,p(3))
    label(f,"窗边最小预留",side="left")
    entry(w,f,place["reserve"])
    pair("加宽","extra_u","加高","extra_v")
    tag(left,w.reserve_hint,"Muted",pady=p(4))
    f=line(left,p(5))
    w.check_btn=button(w,f,"检查通道",w.check,"Tint",grow=True)
    w.model_btn=button(w,f,"试开副本",w.cut,"Action",grow=True)


def header(w):
    nav=w.nav=ttk.Frame(w.page,style="Nav.TFrame")
    nav.pack(fill="x")
    p=w.px
    back_link(w,nav,w.close,p)
    if getattr(w.app,"brand",None):
        ttk.Label(nav,image=w.app.brand,style="Nav.TLabel").pack(side="left",padx=(0,p(9)))
    label(nav,"联动验证","Title",side="left")
    w.identity=ttk.Label(nav,textvariable=w.source_label,style="Version.TLabel",width=1)
    w.identity.pack(side="left",fill="x",expand=True,padx=p(14))
    w.footer=foot=ttk.Frame(w.page,style="Ground.TFrame",padding=(p(16),p(8)))
    foot.pack(side="bottom",fill="x")
    w.export_btn=button(w,foot,"导出复核包",w.export,"Action","right")
    w.status_label=ttk.Label(foot,textvariable=w.status,style="Status.TLabel",width=2,anchor="w")
    w.status_label.pack(side="left",fill="x",expand=True)
    w.status_label.bind("<Configure>",lambda e:w.status_label.configure(wraplength=max(200,e.width-p(10))))
    w.progress=ttk.Progressbar(w.page,mode="indeterminate")


def build(w):
    p=w.px
    header(w)
    w.body=main=ttk.Frame(w.page,style="Ground.TFrame",padding=p(12))
    main.pack(fill="both",expand=True)
    main.rowconfigure(0,weight=1)
    main.columnconfigure(1,weight=1)
    main.columnconfigure(0,minsize=p(267))
    w.left=left=ttk.Frame(main,padding=(p(12),p(8)))
    left.grid(row=0,column=0,sticky="nsew",padx=(0,p(10)))
    w.settings=ttk.Frame(left)
    w.settings.pack(fill="both",expand=True)
    settings(w,w.settings)
    w.right=right=ttk.Frame(main,padding=(p(16),p(12)))
    right.grid(row=0,column=1,sticky="nsew")
    w.head=line(right)
    w.heading=ttk.Label(w.head,textvariable=w.headline,style="Result.TLabel",width=1)
    w.heading.pack(side="left",fill="x",expand=True)
    w.tabs=line(right,p(4))
    w.detail_label=ttk.Label(w.tabs,textvariable=w.detail,style="Muted.TLabel",width=1)
    w.detail_label.pack(side="left",fill="x",expand=True)
    w.panel=panel=ttk.Frame(right)
    panel.pack(fill="both",expand=True)
    w.canvas=tk.Canvas(panel,width=1,height=1,bg=WASH,highlightthickness=0)
    w.canvas.pack(fill="both",expand=True,pady=(p(5),p(7)))
    w.canvas.bind("<Configure>",lambda event:w.draw())
    w.hint_label=tag(panel,w.hint,"Strong",pady=(p(3),p(6)))
    cols=(("board","版本",54,"center"),("state","本体与壳",85,"center"),
          ("port","操作通道",90,"center"),("travel","首触 mm",82,"e"),
          ("peers","邻件与量规",165,"center"),("margin","参考窗余量",100,"e"))
    f=ttk.Frame(panel)
    f.pack(fill="x",pady=p(3))
    w.table=grid(w,f,cols,2)
    w.table.bind("<<TreeviewSelect>>",w.focus_row)
    w.explain=tag(panel,w.explanation,"Muted",pady=(p(7),p(1)))
