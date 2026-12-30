"""Shared workstation palette, DPI-aware drawing and common controls."""
from __future__ import annotations

from pathlib import Path
import struct
import tkinter as tk
from tkinter import font as tkfont, ttk

from .ui_lifetime import watch

GROUND, WHITE, INK, MUTED = "#eef1f5", "#ffffff", "#172635", "#526477"
BORDER, BLUE, RED, GREEN = "#e3e9ef", "#155fba", "#ad2935", "#116751"
AMBER, NAVY, WASH = "#865309", "#15263b", "#f5f7fa"
BLUE_BG, GREEN_BG, RED_BG, AMBER_BG = "#eaf2fc", "#eef6f3", "#fff0f0", "#fff5df"
LINE = "#c7d1dc"
FACE, LATIN, MONO = "Microsoft YaHei UI", "Segoe UI", "Consolas"
DIGITS, UNIT = (MONO,11), (MONO,10)
GRID, GUTTER, INSET, MARGIN = 4,8,12,16
BODY, SMALL, BOLD = (FACE,10), (FACE,9), (FACE,10,"bold")


def brand_image(master, path, target):
    """Use a complete original PNG frame from our multi-size icon, never resample."""
    try:
        data = Path(path).read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", data)
        if reserved or kind != 1 or not 1 <= count <= 64:
            return None
        available = {}
        for i in range(count):
            w, h, _, _, _, _, length, pos = struct.unpack_from("<BBBBHHII", data, 6+16*i)
            if w == h and pos+length <= len(data) and data[pos:pos+8] == b"\x89PNG\r\n\x1a\n":
                available[w or 256] = data[pos:pos+length]
        if available:
            nearest = min(available, key=lambda size: (abs(size-target), -size))
            return tk.PhotoImage(master=master, data=available[nearest], format="png")
    except (OSError, struct.error, tk.TclError):
        return None


def _flat_tabs(app, style):
    """Keep native keyboard/mouse tab handling with a three-pixel selection line."""
    px = app._px
    edge = px(2)
    # Tk tiles the image centre. A two-pixel centre turns one expose into
    # thousands of blits on Windows. Keep the native element minimum small
    # while covering a typical tab with a single tile at the current DPI.
    minimum = edge*2+2
    width, height = px(150), px(42)
    def tile(bg, line):
        photo = tk.PhotoImage(master=app.root, width=width, height=height)
        photo.put(bg, to=(0,0,width,height))
        photo.put(line, to=(0,height-edge,width,height))
        return photo
    normal, active, selected, focused = app.tab_images = (
        tile(WHITE,WHITE), tile(WASH,LINE), tile(WHITE,BLUE), tile(BLUE_BG,BLUE))
    if "Workbench.tab" not in style.element_names():
        style.element_create("Workbench.tab", "image", normal,
                             ("selected","focus",focused), ("selected",selected), ("active",active),
                             border=edge, sticky="nswe", width=minimum, height=minimum)
    style.layout("TNotebook.Tab", [("Workbench.tab", {"sticky":"nsew","children":[
        ("Notebook.padding", {"sticky":"nsew","children":[("Notebook.label", {"sticky":""})]})]})])
    style.configure("TNotebook", background=WHITE, borderwidth=0, tabmargins=0,
                    bordercolor=WHITE, lightcolor=WHITE, darkcolor=WHITE)
    style.configure("TNotebook.Tab", padding=(px(12),px(6),px(12),px(8)), foreground=MUTED,
                    expand=0, font=BOLD, background=WHITE)
    style.map("TNotebook.Tab", expand=[("selected",0)],
              foreground=[("selected","#094e9b"),("active",INK)])


def install_theme(app):
    root, px = app.root, app._px
    for name in ("TkDefaultFont","TkTextFont","TkMenuFont"):
        tkfont.nametofont(name).configure(family=FACE, size=10)
    tkfont.nametofont("TkFixedFont").configure(family=MONO,size=11)
    root.option_add("*TCombobox*Listbox.font", "TkTextFont")
    root.option_add("*TCombobox*Listbox.background", WHITE)
    root.option_add("*TCombobox*Listbox.selectBackground", BLUE)
    root.option_add("*TCombobox*Listbox.selectForeground", WHITE)
    style = ttk.Style(root)
    style.theme_use("clam")
    for prefix, bg in (("",WHITE),("Sheet.",WHITE),("Ground.",GROUND),("Nav.",NAVY),
                       ("Wash.", WASH),("Rule.",BORDER),("Tint.",BLUE_BG)):
        style.configure(prefix+"TFrame", background=bg)
    for name, fg, bg, font in (
        ("",INK,WHITE,BODY), ("Sheet.",INK,WHITE,BODY), ("Muted.",MUTED,WHITE,SMALL),
        ("Caption.",MUTED,WHITE,SMALL), ("File.",INK,WHITE,SMALL), ("Strong.",INK,WHITE,BOLD),
        ("Blue.",BLUE,WHITE,BOLD), ("Kicker.",BLUE,WHITE,(FACE,9,"bold")),
        ("Section.",INK,WHITE,(FACE,11,"bold")), ("Title.",WHITE,NAVY,(FACE,14,"bold")),
        ("Subtitle.","#d1e3fa",NAVY,(FACE,12)), ("Version.","#c6d3e2",NAVY,(LATIN,10)),
        ("Nav.",WHITE,NAVY,BODY), ("Result.",INK,WHITE,(FACE,16,"bold")),
        ("Status.",MUTED,GROUND,SMALL), ("Wash.",MUTED,WASH,SMALL),
        ("Hint.",INK,WASH,BODY), ("Subhead.",INK,WHITE,(FACE,13,"bold")),
        ("English.",INK,WHITE,(LATIN,10)), ("Metric.",INK,WHITE,DIGITS),
        ("Intro.",INK,WHITE,(FACE,18,"bold")), ("Alert.",AMBER,WHITE,BODY)):
        style.configure(name+"TLabel", foreground=fg, background=bg, font=font)

    def button(prefix,bg,fg,outline,hover,pressed,x,y,font=BODY,disabled=None):
        name = prefix+"TButton"
        style.configure(name,background=bg,foreground=fg,bordercolor=outline,lightcolor=bg,
                        darkcolor=bg,focuscolor=fg,font=font,relief="flat",width=0,
                        borderwidth=1, anchor="center", padding=(px(x),px(y)))
        fills=[("disabled",disabled or WASH),("pressed",pressed),("active",hover)]
        style.map(name, background=fills, darkcolor=fills, lightcolor=fills,
                  bordercolor=[("disabled",disabled or WASH),("focus",fg),("active",hover),("!active",outline)],
                  relief=[("pressed","flat")], foreground=[("disabled","#718398" if not disabled else "#a8bbd0")])
    button("",WASH,INK,WASH,"#e6edf6","#dbe7f4",10,4)
    button("Compact.",WHITE,INK,WHITE,WASH,"#dce8f6",8,4,SMALL)
    # Keep size, font and padding stable while the selected stock/view moves.
    button("Choice.",WHITE,INK,WHITE,WASH,"#dce8f6",8,4,SMALL)
    choice=[("disabled", WASH), ("pressed","#dbe8f8"), ("selected",BLUE_BG), ("active",WASH)]
    style.map("Choice.TButton", background=choice, lightcolor=choice, darkcolor=choice,
              bordercolor=[("disabled",WASH),("focus",BLUE),("selected",BLUE),("active",BORDER)],
              foreground=[("disabled","#718398"),("selected",BLUE)])
    button("Ghost.",WHITE,MUTED,WHITE,WASH,"#dce8f6",8,4)
    button("Tint.",WASH,BLUE,WASH,"#e7eef6","#dbe8f8",10,4,BOLD)
    button("Nav.",NAVY,WHITE,NAVY,"#263c55","#0d1e32",12,6,BODY,NAVY)
    button("Primary.",BLUE,WHITE,BLUE,"#114f9c","#0c4082",16,8,(FACE,11,"bold"))
    button("Action.",BLUE,WHITE,BLUE,"#114f9c","#0c4082",12,6,BOLD)
    for axis in ("Horizontal","Vertical"):
        style.configure(axis+".TSeparator",background=BORDER,lightcolor=BORDER,darkcolor=BORDER,bordercolor=BORDER)
    from .ui_icons import icon
    if "Workbench.drop" not in style.element_names():
        style.element_create("Workbench.drop","image",icon(root,"down",MUTED,px(16)),sticky="e")
    style.layout("TMenubutton",[("Menubutton.padding",{"sticky":"nsew","children":[
        ("Workbench.drop",{"side":"right","sticky":""}),
        ("Menubutton.focus",{"side":"left","sticky":"nswe","children":[
            ("Menubutton.label",{"sticky":"nswe"})]})]})])
    style.configure("TMenubutton",background=WASH,foreground=INK,font=SMALL,arrowsize=px(10),
                    relief="flat",bordercolor=WASH,lightcolor=WASH,darkcolor=WASH,padding=(px(8),px(4)))
    style.map("TMenubutton",background=[("active",BLUE_BG)],foreground=[("active",BLUE)])
    for name, fg, bg in (("Pass.",INK,WASH),("Fail.",RED,RED_BG),("Warn.",AMBER,AMBER_BG),
                         ("Idle.",MUTED,WASH),("Active.",BLUE,BLUE_BG)):
        button(name,bg,fg,bg,"#e3ecf6","#d3e5f9",8,4,SMALL)
    for name in ("TEntry","TCombobox"):
        style.configure(name, padding=(px(6),px(4)), bordercolor=LINE, lightcolor=WHITE, darkcolor=WHITE,
                        arrowsize=px(13),arrowcolor=MUTED,foreground=INK,fieldbackground=WHITE,background=WHITE)
        style.map(name,fieldbackground=[("disabled",WASH),("readonly",WHITE)],
                  background=[("disabled",WASH),("active",BLUE_BG),("readonly",WHITE)],
                  bordercolor=[("invalid",RED),("focus",BLUE),("active","#7fa7d5"),("disabled",BORDER)],
                  foreground=[("disabled","#748495"),("readonly",INK)])
    style.configure("Pair.TCombobox", padding=(px(5),px(2)))
    style.configure("Measured.Treeview",font=DIGITS)
    style.configure("Treeview",background=WHITE,fieldbackground=WHITE,foreground=INK,
                    rowheight=px(30),borderwidth=0,font=BODY, bordercolor=WHITE, lightcolor=WHITE, darkcolor=WHITE)
    style.configure("Treeview.Heading",background=WASH,foreground=MUTED,font=SMALL,
                    bordercolor=WASH,lightcolor=WASH,darkcolor=WASH,padding=(px(4),px(6)),relief="flat")
    style.map("Treeview",background=[("selected","#e1edfb")],
              foreground=[("selected","#103e72")], bordercolor=[("focus",BLUE)])
    style.map("Treeview.Heading",background=[("active",GROUND)],relief=[("active","flat")])
    style.configure("Horizontal.TProgressbar",background=BLUE,troughcolor=WHITE,bordercolor=WHITE,
                    lightcolor=BLUE,darkcolor=BLUE, thickness=px(4))
    for name in ("TCheckbutton","Sheet.TCheckbutton","TRadiobutton"):
        style.configure(name, background=WHITE,foreground=INK,font=SMALL,indicatorcolor=WHITE,
                        indicatorbackground=WHITE, indicatormargin=(0,0,px(5),0))
        style.map(name,background=[("active",WHITE)],foreground=[("disabled",MUTED),("active",BLUE)])
    style.configure("Joint.TRadiobutton",background=WHITE,foreground=INK,font=BODY)
    style.configure("JointSelected.TRadiobutton",background=BLUE_BG,foreground=BLUE,font=BOLD)
    style.map("JointSelected.TRadiobutton",background=[("active",BLUE_BG)])
    style.configure("Focus.TCheckbutton",background=BLUE_BG,foreground=BLUE,font=(FACE,9,"bold"))
    style.map("Focus.TCheckbutton",background=[("active",BLUE_BG)],foreground=[("active",BLUE)])
    style.map("Pair.TCombobox",fieldbackground=[("disabled",WASH),("invalid",RED_BG),("readonly",WHITE)],
              foreground=[("disabled","#748495"),("invalid",RED),("readonly",INK)])
    for axis in ("Horizontal","Vertical"):
        name=axis+".TScrollbar"
        style.configure(name, troughcolor=WASH, background="#b7c9da", bordercolor=WASH, arrowsize=px(12),
                        arrowcolor=MUTED, relief="flat", lightcolor=WASH, darkcolor=WASH,gripcount=0)
        style.map(name, background=[("active","#8da8bf")])
    _checks(app,style)
    # Changing a ttk style queues a theme change for the entire widget tree.
    # Install variants once, then switch only the affected widget.
    color = "#e1edfb"
    fill = [("disabled","#e7eef4"),("pressed","#bddffc"),("active","#cde7ff"),("!disabled",color)]
    for base in ("TButton", "Compact.TButton", "Nav.TButton", "Idle.TButton"):
        name = "Focus0." + base
        style.configure(name, background=color, foreground="#094e88", bordercolor=color,
                        anchor="center", lightcolor=color, darkcolor=color)
        style.map(name, background=fill, lightcolor=fill, darkcolor=fill,
                  bordercolor=[("disabled","#d7e2e8"),("!disabled",color)])
    style.configure("Design.TNotebook.Tab",padding=(px(8),px(4),px(8),px(8)))
    style.configure("Print.Treeview",rowheight=px(26),font=SMALL,background=WHITE,fieldbackground=WHITE)
    style.configure("Compact.Print.Treeview",rowheight=px(23))
    _flat_tabs(app,style)
    style.configure("TPanedwindow",background=GROUND)
    style.configure("Sash",sashthickness=px(6),sashpad=px(1),gripcount=2)


def _checks(app,style):
    """Keep the native keyboard/focus behaviour while replacing the old cross mark."""
    from .ui_icons import icon
    p=app._px
    n=max(10,p(15))
    def tile(fill,edge,mark=False):
        image=tk.PhotoImage(master=app.root,width=n,height=n)
        image.put(edge,to=(0,0,n,n))
        d=max(1,p(1))
        image.put(fill,to=(d,d,n-d,n-d))
        if mark:
            stamp=icon(app.root,"check",WHITE,n)
            image.tk.call(str(image),"copy",str(stamp),"-compositingrule","overlay")
        return image
    off,on,hover,disabled,disabled_on=app.check_images=(
        tile(WHITE,"#95a5b7"),tile(BLUE,BLUE,True),tile(BLUE_BG,BLUE),
        tile(WASH,BORDER),tile("#708296","#708296",True))
    if "Workbench.indicator" not in style.element_names():
        style.element_create("Workbench.indicator","image",off,("disabled","selected",disabled_on),
                             ("disabled",disabled),("selected",on),("active",hover),sticky="w")
    style.layout("TCheckbutton",[("Checkbutton.padding",{"sticky":"nswe","children":[
        ("Workbench.indicator",{"side":"left","sticky":""}),
        ("Checkbutton.focus",{"side":"left","sticky":"nswe","children":[
            ("Checkbutton.label",{"sticky":"nswe"})]})]})])
    style.configure("TCheckbutton",padding=(0,p(2)),focuscolor=BLUE,focusthickness=p(2))


def color_rows(table):
    for tag, fg, bg in (("fail",RED,RED_BG),("incomplete",AMBER,AMBER_BG),("resolved",INK,WHITE),
                        ("alternate",INK,"#f7fafd")):
        table.tag_configure(tag,foreground=fg,background=bg)


def auto_scrollbar(parent, target, orient="vertical", *, row=0, column=1):
    """Only reserve space if Tk reports a non-empty scroll range."""
    vertical = orient=="vertical"
    bar = ttk.Scrollbar(parent, orient=orient, command=target.yview if vertical else target.xview)
    bar.grid(row=row, column=column, sticky="ns" if vertical else "ew")
    def sync(first, last):
        bar.set(first,last)
        if float(first)<=0 and float(last)>=1:
            bar.grid_remove()
        elif not bar.winfo_manager():
            bar.grid()
    target.configure(**{"yscrollcommand" if vertical else "xscrollcommand":sync})
    return bar


def fitted_label(app, parent, variable, *, style="File.TLabel", width=282):
    """Keep one line at narrow sizes, preserve both the file name and extension."""
    label = ttk.Label(parent,style=style,width=1,anchor="w",takefocus=False)
    font = tkfont.Font(root=app.root, font=ttk.Style(app.root).lookup(style,"font"))
    def refresh(*_):
        value = variable.get().replace("\n"," ")
        space = label.winfo_width()-app._px(4)
        if space<10:
            space=app._px(width)
        shown=value
        if font.measure(value)>space:
            lo, hi = 0, len(value)
            while lo+1<hi:
                cut=(lo+hi)//2
                end=min((cut+1)//2,16)
                part=value[:cut-end]+"…"+value[-end:]
                if font.measure(part)>space:
                    hi=cut
                else:
                    lo=cut
            end=min((lo+1)//2,16)
            shown=value[:lo-end]+"…"+(value[-end:] if end else "")
        if str(label["text"])!=shown:
            label.configure(text=shown)
    label.bind("<Configure>",refresh)
    watch(label, variable, refresh)
    refresh()
    return label
