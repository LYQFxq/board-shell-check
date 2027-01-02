"""A single first-run task. Keep the editor and its unsaved inputs alive."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .ui_theme import NAVY, WHITE, MUTED, WASH, FACE, INK, GROUND


def navigation(app,bar):
    from .ui_retrofit import open_retro
    app.top_bar=bar
    app.launch_panel=None
    app.quick_page=None
    p=app._px
    style=ttk.Style(bar)
    style.configure("Workspace.TMenubutton",foreground=WHITE,background=NAVY,
                    font=(FACE,10),padding=(p(9),p(6)),arrowcolor=WHITE)
    style.map("Workspace.TMenubutton",background=[("active","#224365")])
    more=app.tool_menu_button=ttk.Menubutton(bar,text="更多工具",style="Workspace.TMenubutton",cursor="hand2")
    tools=app.tool_menu=tk.Menu(more,tearoff=False,font=(FACE,10))
    more.configure(menu=tools)
    more.pack(side="right",padx=(p(6),0))

    def run(name):
        if name in ("装配尺寸","复查旧报告"):
            workspace(app)
        app.module_buttons[name].invoke()
    for name in ("设计工程","共壳设计","曲面试装","局部试打","联动验证",None,
                 "装配尺寸","复查旧报告","路径与容差"):
        if not name:
            tools.add_separator()
        else:
            tools.add_command(label=name,command=lambda item=name:run(item))
    tools.add_separator()
    tools.add_command(label="鼠标与缩放    F1",command=app._mouse_settings)
    tools.add_command(label="单次换板试装    F2",command=lambda:open_retro(app))
    app.workspace_button=app._button(bar,"孔位与板框",lambda:workspace(app),style="Nav.TButton")
    app.workspace_button.pack(side="right",padx=p(4))
    app.launch_button=app._button(bar,"首页",lambda:show_home(app),style="Nav.TButton")
    app.launch_button.pack(side="right",padx=p(4))


def _make(app):
    from .ui_retrofit import open_retro
    from .ui_workspace import illustrate
    p=app._px
    body=app.launch_panel=ttk.Frame(app.root,style="Ground.TFrame",padding=p(16))
    body.columnconfigure(0,weight=1)
    body.rowconfigure(0,weight=3)
    sheet=ttk.Frame(body,padding=(p(28),p(16)))
    sheet.grid(row=0,column=0,sticky="nsew")
    sheet.columnconfigure(0,weight=10,uniform="hero")
    sheet.columnconfigure(1,weight=11,uniform="hero")
    sheet.rowconfigure(0,weight=1)
    task=ttk.Frame(sheet,padding=(p(10),0,p(24),0))
    task.grid(row=0,column=0,sticky="ew")
    task.columnconfigure(0,weight=1)
    ttk.Label(task,text="旧壳换板",font=(FACE,19,"bold"),
              foreground=INK).grid(row=1,column=0,sticky="w",pady=(0,p(12)))
    ttk.Label(task,text="板卡　嘉立创专业版工程、装配模型或板位记录\n上盖　毫米 STL",
              justify="left",foreground=MUTED).grid(row=2,column=0,sticky="w")
    actions=ttk.Frame(task)
    actions.grid(row=3,column=0,sticky="w",pady=(p(20),0))
    app.begin_fit=ttk.Button(actions,text="导入板与外壳",style="Primary.TButton",
                             command=lambda:open_retro(app,"guided"),cursor="hand2")
    app.begin_fit.pack(side="left")
    app.quick_demo=ttk.Button(actions,text="试跑内置案例",style="Tint.TButton",
                               command=lambda:open_retro(app,"plans"),cursor="hand2")
    app.quick_demo.pack(side="left",padx=(p(10),0))
    for b in (app.begin_fit,app.quick_demo):
        b.bind("<Return>",lambda e:(e.widget.invoke(),"break")[1])
    art=tk.Canvas(sheet,highlightthickness=0,width=1,height=1,bg=WASH)
    art.grid(row=0,column=1,sticky="nsew")
    art.bind("<Configure>",lambda e:illustrate(art,e.width,e.height))
    steps=ttk.Frame(sheet)
    steps.grid(row=1,column=0,columnspan=2,sticky="ew",pady=(p(16),p(10)))
    from .ui_precheck import PRECHECK_TABS, open_precheck
    app.quick_tools=[]
    ttk.Separator(steps).grid(row=0,column=0,columnspan=len(PRECHECK_TABS),sticky="ew",pady=(0,p(14)))
    for idx,action in enumerate(PRECHECK_TABS):
        steps.columnconfigure(idx,weight=1,uniform="flow")
        entry=ttk.Button(steps,text=action,command=lambda i=idx:open_precheck(app,i),
                         style="Tint.TButton",cursor="hand2")
        entry.grid(row=1,column=idx,sticky="ew",padx=(0,p(10)) if idx+1<len(PRECHECK_TABS) else 0)
        entry.bind("<Return>",lambda e:(e.widget.invoke(),"break")[1])
        app.quick_tools.append(entry)
    tail=ttk.Frame(body,padding=(p(18),p(12)))
    tail.grid(row=1,column=0,sticky="ew",pady=(p(12),0))
    for title,command in (("旧壳避让案例",lambda:open_retro(app,"plans-b")),
                          ("生成底壳   F3",lambda:app.shell_button.invoke()),
                          ("公差复核",lambda:open_retro(app,"tolerance")),
                          ("鼠标与缩放   F1",app._mouse_settings)):
        tool=ttk.Button(tail,text=title,command=command,style="Compact.TButton",cursor="hand2")
        tool.pack(side="left",padx=p(7))
        tool.bind("<Return>",lambda e:(e.widget.invoke(),"break")[1])
    return body


def show_home(app):
    if app.busy or app.retro_page or app.shell_page or app.launch_panel and app.launch_panel.winfo_manager():
        return
    if not app.launch_panel:
        _make(app)
    app.workspace_layout=[(w,w.pack_info()) for w in app.root.pack_slaves() if w is not app.top_bar]
    for w,_ in app.workspace_layout:
        w.pack_forget()
    app.launch_panel.pack(fill="both",expand=True)
    app.begin_fit.focus_set()


def workspace(app):
    if not app.launch_panel or not app.launch_panel.winfo_manager():
        return
    app.launch_panel.pack_forget()
    for w,options in app.workspace_layout:
        w.pack(**options)
    app.root.focus_set()
