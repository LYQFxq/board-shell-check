"""Fixed-width controls and a flexible projection area. Uses the workstation's native DPI scale."""
import tkinter as tk
from tkinter import ttk

from .ui_lifetime import watch
from .layout import FACES
from .ui_icons import decorate
from .ui_theme import DIGITS, GUTTER, INSET, MARGIN
from .ui_theme import WASH, BLUE, RED, AMBER, GREEN, INK, MUTED, NAVY, WHITE, FACE


def build_steps(w):
    """Construct one group at a time, entirely on the Tk thread."""
    p=w.px
    root=w.page
    def button(holder,label,action,prefix="Compact",side="left",fill=False,*,glyph=None):
        b=ttk.Button(holder,text=label,style=prefix+".TButton",command=action,cursor="hand2")
        if glyph:
            decorate(b,glyph,p,WHITE if prefix in ("Nav","Action") else BLUE if prefix=="Tint" else INK)
        b.pack(side=side,padx=p(2),fill="x" if fill else "none",expand=fill)
        return b
    def line(host,pad=3):
        a=ttk.Frame(host)
        a.pack(fill="x",pady=p(pad))
        return a
    def label(host,s,style="Muted",width=None):
        ttk.Label(host,text=s,style=style+".TLabel",width=width).pack(side="left")
    def combo(host,var,values,width=6,fill=True):
        b=ttk.Combobox(host,values=values,width=width,textvariable=var,state="readonly")
        b.pack(side="left",fill="x" if fill else "none",expand=fill,padx=(0,p(3)))
        return b
    def entry(host,var,width=5):
        numeric=var is not w.v["id"] and var is not getattr(w,"query",None)
        b=ttk.Entry(host,textvariable=var,width=width,justify="right" if numeric else "left",
                    font=DIGITS if numeric else "TkTextFont")
        b.pack(side="left",fill="x",expand=True,padx=(0,p(3)))
        return b
    def check(host,var,s,cmd=None):
        c=ttk.Checkbutton(host,text=s,variable=var,command=cmd)
        c.pack(side="left",padx=(0,p(6)))
        return c
    def grid(host,columns,count):
        t=ttk.Treeview(host,columns=[key for key,_,_ in columns],height=count,selectmode="browse",show="headings")
        for i,(key,s,width) in enumerate(columns):
            align="e" if key in ("gap","more","margin","pos") else "w"
            t.heading(key,text=s,anchor=align)
            t.column(key,anchor=align,width=p(width),stretch=(i==0),minwidth=p(25))
        if "gap" in t["columns"] or "margin" in t["columns"]:
            t.configure(style="Measured.Treeview")
        for tag,color in (("bad",RED),("tight",AMBER),("ok",INK),("neutral",INK)):
            t.tag_configure(tag,foreground=color)
        scroll=ttk.Scrollbar(host,orient="vertical",command=t.yview)
        def sync(lo,hi):
            scroll.set(lo,hi)
            if float(lo)<=0 and float(hi)>=1:
                scroll.pack_forget()
            elif not scroll.winfo_manager():
                scroll.pack(side="right",fill="y",before=t)
        t.configure(yscrollcommand=sync)
        t.pack(fill="both",expand=True)
        return t
    nav=ttk.Frame(root,style="Nav.TFrame",padding=(p(12),p(8)))
    nav.pack(fill="x")
    from .ui_navigation import back_link
    back_link(w,nav,w.close,p)
    if getattr(w.app,"brand",None):
        ttk.Label(nav,image=w.app.brand,style="Nav.TLabel").pack(side="left",padx=(p(12),p(7)))
    label(nav,"设计工程","Title")
    ttk.Label(nav,textvariable=w.scene_label,style="Version.TLabel",width=1).pack(side="left",fill="x",expand=True,padx=p(12))
    w.export_button=button(nav,"导出复核包",w.export_dialog,"Action","right",glyph="export")
    w.service_btn=button(nav,"检查通道",w.service_study,"Nav","right",glyph="link")
    w.bench_btn=button(nav,"装配复核",w.bench_study,"Nav","right")
    w.project_save_as=button(nav,"另存为",lambda:w.save_dialog(True),"Nav","right")
    w.project_save=button(nav,"保存工程",w.save_dialog,"Nav","right",glyph="save")
    w.project_open=button(nav,"打开工程",w.load_dialog,"Nav","right",glyph="open")
    yield
    toolbar=ttk.Frame(root,padding=(p(INSET),p(4)))
    toolbar.pack(fill="x")
    button(toolbar,"新建工程",w.new_dialog,glyph="new")
    w.import_button=button(toolbar,"导入元件模型",w.project_editor,glyph="box")
    button(toolbar,"载入共壳复核",w.review_dialog,glyph="joint")
    w.freeze_button=button(toolbar,"设为旧壳基准",w.freeze,glyph="target")
    w.undo_button=button(toolbar,"撤销",w.undo,glyph="undo")
    w.redo_button=button(toolbar,"重做",w.redo,glyph="redo")
    w.example_menu=ttk.Menubutton(toolbar,text="内置案例",cursor="hand2")
    examples=tk.Menu(w.example_menu,tearoff=False,font=(FACE,10))
    w.example_menu.configure(menu=examples)
    w.example_menu.pack(side="left",padx=p(GUTTER))
    w.examples=examples
    for title,name in (("共壳风扇","lid"),("三面共壳","triad"),("散热案例","thermal"),("七件示例","seven")):
        examples.add_command(label=title,command=lambda key=name:w.sample(key))
    w.folder_button=button(toolbar,"结果目录",w.show_folder,"Ghost","right")
    bar=ttk.Frame(root,padding=(p(MARGIN),p(4)))
    bar.pack(side="bottom",fill="x")
    w.solve_button=button(bar,"全局排位",w.search,"Compact","right")
    w.explore_button=button(bar,"试排选中件",w.explore,"Action","right")
    w.status_label=ttk.Label(bar,textvariable=w.status,style="File.TLabel",width=4)
    w.status_label.pack(side="left",fill="x",expand=True)
    w.status_label.bind("<Configure>",lambda e:w.status_label.configure(wraplength=max(320,e.width-p(10))))
    yield
    body=ttk.Frame(root,style="Ground.TFrame",padding=p(INSET))
    body.pack(fill="both",expand=True)
    body.rowconfigure(0,weight=1)
    body.columnconfigure(0,minsize=p(280))
    body.columnconfigure(1,weight=1)
    body.columnconfigure(2,minsize=p(292))
    from .ui_design_review import ReviewDesk
    rail=ttk.Frame(body,padding=p(INSET),width=p(280))
    rail.grid_propagate(False)
    rail.grid(row=0,column=0,sticky="nsew")
    w.review=ReviewDesk(w,rail)
    yield
    left=w.review.parts
    top=line(left,1)
    label(top,"选择元件","Section")
    w.new_button=button(top,"新增元件",w.new_part,"Tint","right",glyph="add")
    row=line(left,4)
    w.query=tk.StringVar(root)
    label(row,"搜索  ")
    entry(row,w.query,8)
    watch(w.page, w.query, lambda *_:w.refresh_library())
    w.library=combo(line(left,2),w.pick_part,[],12)
    w.library.bind("<<ComboboxSelected>>",lambda e:w.describe())
    ttk.Label(left,textvariable=w.part_label,style="Muted.TLabel",width=8,wraplength=p(215)).pack(fill="x",pady=p(3))
    row=line(left,2)
    button(row,"复制",lambda:w.new_part("copy"),fill=True)
    w.edit_button=button(row,"编辑",lambda:w.new_part("edit"),fill=True)
    more=ttk.Menubutton(row,text="库管理",cursor="hand2")
    more.pack(side="right")
    menu=tk.Menu(more,tearoff=False,font=(FACE,10))
    more.configure(menu=menu)
    for caption,fn in [("从 JSON 追加",w.import_library),("导出自建库",w.export_library),
                       ("刷新自建库",w.reload_library),("打开自建库目录",w.open_library),
                       ("归档选中自建件",w.archive_part)]:
        menu.add_command(label=caption,command=fn)
    w.add_button=button(line(left,4),"放入当前安装面",w.add_part,"Action",fill=True,glyph="add")
    ttk.Separator(left).pack(fill="x",pady=p(5))
    head=line(left,1)
    label(head,"已放置","Section")
    ttk.Label(head,textvariable=w.count,style="Muted.TLabel").pack(side="right")
    buttons=line(left,3)
    buttons.pack_configure(side="bottom")
    w.edit_project_part=button(line(left,2),"修正选中件的孔窗与尺寸",lambda:w.project_editor(True),"Tint",fill=True)
    w.edit_project_part.master.pack_configure(side="bottom")
    w.replace_button=button(buttons,"用库中件替换",w.replace_part,fill=True)
    w.remove_button=button(buttons,"移除",w.remove,fill=True)
    listbox=ttk.Frame(left)
    listbox.pack(fill="both",expand=True,pady=p(4))
    w.table=grid(listbox,[("id","编号",73),("face","面",45),("flag","状态",53)],3)
    w.table.bind("<<TreeviewSelect>>",w.select_row)
    yield
    center=ttk.Frame(body,padding=p(INSET))
    center.grid(row=0,column=1,sticky="nsew",padx=p(INSET))
    head=line(center,1)
    w.face_box=combo(head,w.face,list(FACES.values()),5,False)
    w.face_box.bind("<<ComboboxSelected>>",w.view_changed)
    check(head,w.show_fixed,"占位",w.paint)
    check(head,w.show_old,"改前",w.paint)
    w.view_button=button(head,"轴测",w.switch_view,"Tint","right",glyph="box")
    w.home_button=button(head,"复位",w.home_iso,"Compact","right",glyph="expand")
    w.home_button.state(["disabled"])
    w.info=ttk.Label(center,textvariable=w.summary,style="Strong.TLabel",width=10)
    w.info.pack(fill="x",pady=p(4))
    band=line(center,1)
    w.toggle_review=button(band,"查孔窗",w.switch_results,"Compact","right")
    w.wire_button=button(band,"接线变化",w.next_service_change,"Tint","right")
    w.wire_button.pack_forget()
    w.reuse_label=ttk.Label(band,textvariable=w.reuse_text,style="Muted.TLabel",width=10)
    w.reuse_label.pack(side="left",fill="x",expand=True)
    w.canvas=c=tk.Canvas(center,width=p(180),height=p(108),highlightthickness=0,bg=WASH)
    c.pack(fill="both",expand=True)
    c.bind("<Configure>",w.paint)
    c.bind("<Button-1>",w.press)
    c.bind("<B1-Motion>",w.drag)
    c.bind("<ButtonRelease-1>",w.release)
    from .view_controls import Navigation
    w.plan_zoom=1.
    w.navigation=Navigation(c,w,lambda:"iso_zoom" if w.iso else "plan_zoom",w.navigate,
                            spatial=lambda:w.iso,enabled=lambda:bool(w.scene and not w.busy),
                            rotate=(w.press,w.drag,w.release))
    c.bind("<Double-Button-3>",w.home_iso)
    ttk.Label(center,textvariable=w.legend,style="Muted.TLabel",width=6).pack(fill="x",pady=p(3))
    tree=ttk.Frame(center)
    tree.pack(fill="x")
    w.results=grid(tree,[("name","位置 / 问题",104),("board","版本",56),("ref","约束",80),("gap","实距",72),("more","余量",72)],3)
    w.results.bind("<<TreeviewSelect>>",w.focus_issue)
    w.results.bind("<Double-Button-1>",w.focus_issue)
    w.altrow=opts=line(center,3)
    w.opt_buttons=[button(opts,"方案 "+str(i+1),lambda j=i:w.pick(j),"Compact",fill=True) for i in range(3)]
    w.travel=ttk.Label(center,textvariable=w.choice_label,style="Muted.TLabel",width=5)
    w.travel.pack(fill="x")
    yield
    right=ttk.Frame(body,padding=p(8))
    right.grid(row=0,column=2,sticky="nsew")
    w.notebook=book=ttk.Notebook(right,style="Design.TNotebook")
    book.pack(fill="both",expand=True)
    def page(name):
        f=ttk.Frame(book,padding=p(8))
        book.add(f,text=name)
        return f
    inspector=w.inspector=page("位置")
    moves=w.moves=page("试排")
    w.settings=settings=page("规则")
    air=w.air=page("通风")
    trial=w.trial_tab=page("试打")
    ttk.Label(inspector,textvariable=w.selected_label,style="Blue.TLabel",width=10,wraplength=p(245)).pack(fill="x",pady=p(5))
    w.inputs={}
    def field(parent,text,*keys):
        band=line(parent)
        label(band,text,width=11 if parent is air else 9)
        for key in keys:
            w.inputs[key]=entry(band,w.v[key],4)
    field(inspector,"放置编号","id")
    band=line(inspector)
    label(band,"面与转角",width=9)
    w.inputs["face"]=combo(band,w.v["face"],list(FACES.values()),4)
    w.inputs["turn"]=combo(band,w.v["turn"],["0","90","180","270"],4)
    field(inspector,"中心 U / V","u","v")
    band=line(inspector,5)
    w.inputs["locked"]=check(band,w.v["locked"],"锁定位置")
    w.inputs["rotate"]=check(band,w.v["rotate"],"允许旋转")
    label(line(inspector),"中心范围 U1 V1 U2 V2（选填）")
    w.inputs["region"]=entry(line(inspector,1),w.v["region"])
    w.apply_button=button(line(inspector,5),"应用修改并复核",w.apply,"Action",fill=True)
    ttk.Label(inspector,textvariable=w.details,style="Muted.TLabel",width=12,wraplength=p(237),justify="left").pack(fill="x",pady=p(4))
    yield
    ttk.Label(moves,textvariable=w.selected_label,style="Blue.TLabel",width=10,wraplength=p(240)).pack(fill="x",pady=p(3))
    w.start_moves=button(line(moves,2),"仅搜索此件，固定其他件",w.explore,"Tint",fill=True)
    ttk.Label(moves,textvariable=w.axes_text,style="Muted.TLabel",width=10,wraplength=p(240)).pack(fill="x",pady=p(5))
    band=line(moves,3)
    band.pack_configure(side="bottom")
    w.dismiss_move=button(band,"取消预览",w.cancel_preview,"Compact")
    w.accept_move=button(band,"应用并复核",w.apply_move,"Action",fill=True)
    listing=ttk.Frame(moves,height=p(149))
    listing.pack(fill="x")
    w.move_list=grid(listing,[("goal","候选",71),("pos","U / V",100),("margin","余量",56)],4)
    w.move_list.bind("<<TreeviewSelect>>",w.preview_move)
    w.move_hint=ttk.Label(moves,textvariable=w.advice,style="Muted.TLabel",width=10,wraplength=p(240))
    w.move_hint.pack(fill="x",pady=p(6))
    yield
    label(line(settings),"装配条件   /   mm","Section")
    field(settings,"实体净距","gap")
    field(settings,"侧壁预留","wall")
    field(settings,"孔窗留边","web")
    field(settings,"搜索步长","step")
    field(settings,"内腔 X/Y/Z","x","y","z")
    band=line(settings,4)
    w.compare_button=button(band,"对比旧工程",w.compare_dialog,"Tint")
    w.clear_base_button=button(band,"解除对比",w.clear_baseline)
    field(settings,"孔中心限差","hole")
    field(settings,"窗单边预留","edge")
    w.require_reuse=check(line(settings),w.v["require_reuse"],"必须沿用原孔窗")
    button(line(settings,6),"更新约束并复核",w.apply,"Action",fill=True)
    ttk.Label(settings,text="按同一基准比对。强制沿用时，孔窗不符或待核将停发底图。",style="Muted.TLabel",wraplength=p(236)).pack(fill="x")
    yield
    label(line(air),"风扇与散热","Section")
    w.fan_box=combo(line(air),w.v["fan"],["关闭"],8)
    field(air,"热负荷  W","watts")
    field(air,"温升 K","rise")
    field(air,"风道深度 mm","depth")
    w.thermal_button=button(line(air,3),"风阻与温升",w.open_thermal,"Action",fill=True,glyph="chart")
    button(line(air,3),"复核风口与投影",w.apply,"Tint",fill=True)
    w.air_note=ttk.Label(air,textvariable=w.air_text,style="Muted.TLabel",width=10,wraplength=p(239))
    w.air_note.pack(fill="x")
    label(line(trial),"导出选中件的小样","Section")
    ttk.Label(trial,textvariable=w.selected_label,style="Muted.TLabel",width=8,wraplength=p(235)).pack(fill="x",pady=p(4))
    combo(line(trial),w.print_mode,["仅底图和报告","带孔窗面板小样","仅孔位骨架","两种都要"],8)
    field(trial,"厚度 mm","thickness")
    w.trial_export=button(line(trial,5),"导出复核包",w.export_dialog,"Action",fill=True)
    w.trial_status=tk.StringVar(w.top)
    ttk.Label(trial,textvariable=w.trial_status,style="Muted.TLabel",foreground=AMBER,
              width=10,wraplength=p(232)).pack(fill="x",pady=p(3))
    ttk.Label(trial,text="面板保留孔窗，四边各加 2 mm。骨架验证 1–4 个孔，连筋可能跨窗。\n\n保留立板或裁切原件请用「局部试打」。",style="Muted.TLabel",wraplength=p(232)).pack(fill="x")
    book.bind("<<NotebookTabChanged>>",w.design_tab_changed,add=True)
