"""Shared workstation palette, DPI-aware drawing and common controls."""
from __future__ import annotations

from pathlib import Path
import struct
import tkinter as tk
from tkinter import font as tkfont, ttk

GROUND, WHITE, INK, MUTED = "#edf2f7", "#ffffff", "#142d45", "#50687e"
BORDER, BLUE, RED, GREEN = "#d8e2ed", "#1365bd", "#bb303b", "#087155"
AMBER, NAVY, WASH = "#865306", "#112c46", "#f4f8fc"
BLUE_BG, GREEN_BG, RED_BG, AMBER_BG = "#e7f1ff", "#e3f6ef", "#ffecef", "#fff1d6"
LINE = "#bfcfde"
FACE = "Microsoft YaHei UI"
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
    edge = px(3)
    width = edge*2+2
    def tile(bg, line):
        photo = tk.PhotoImage(master=app.root, width=width, height=width)
        photo.put(bg, to=(0,0,width,width))
        photo.put(line, to=(0,width-edge,width,width))
        return photo
    normal, active, selected, focused = app.tab_images = (
        tile(WHITE,WHITE), tile(WASH,LINE), tile(BLUE_BG,BLUE), tile("#dbeaff",NAVY))
    if "Workbench.tab" not in style.element_names():
        style.element_create("Workbench.tab", "image", normal,
                             ("selected","focus",focused), ("selected",selected), ("active",active),
                             border=edge, sticky="nswe")
    style.layout("TNotebook.Tab", [("Workbench.tab", {"sticky":"nsew","children":[
        ("Notebook.padding", {"sticky":"nsew","children":[("Notebook.label", {"sticky":""})]})]})])
    style.configure("TNotebook", background=WHITE, borderwidth=0, tabmargins=0,
                    bordercolor=WHITE, lightcolor=WHITE, darkcolor=WHITE)
    style.configure("TNotebook.Tab", padding=(px(14),px(5),px(14),px(7)), foreground=MUTED,
                    expand=0, font=BOLD, background=WHITE)
    style.map("TNotebook.Tab", expand=[("selected",0)],
              foreground=[("selected","#094e9b"),("active",INK)])


def install_theme(app):
    root, px = app.root, app._px
    for name in ("TkDefaultFont","TkTextFont","TkMenuFont"):
        tkfont.nametofont(name).configure(family=FACE, size=10)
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
        ("Subtitle.","#d1e3fa",NAVY,(FACE,12)), ("Version.","#aaceef",NAVY,SMALL),
        ("Nav.",WHITE,NAVY,BODY), ("Result.",INK,WHITE,(FACE,16,"bold")),
        ("Status.",MUTED,GROUND,SMALL), ("Wash.",MUTED,WASH,SMALL),
        ("Hint.",INK,WASH,BODY), ("Subhead.",INK,WHITE,(FACE,13,"bold")),
        ("Intro.",INK,WHITE,(FACE,20,"bold")), ("Alert.",AMBER,WHITE,BODY)):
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
    button("",WHITE,INK,LINE,"#e6f0fc","#cce1fa",10,4)
    button("Compact.",WHITE,BLUE,BORDER,BLUE_BG,"#cee0fb",8,3,SMALL)
    button("Ghost.",WHITE,BLUE,WHITE,BLUE_BG,"#cde2fa",8,4)
    button("Tint.",BLUE_BG,"#094f98",BLUE_BG,"#d6e8fe","#c4dbfa",11,4,BOLD)
    button("Nav.","#1c3c5d",WHITE,"#365572","#32597e","#0f253c",12,5,BODY,NAVY)
    button("Primary.",BLUE,WHITE,BLUE,"#0755a9","#063e81",14,8,(FACE,11,"bold"))
    button("Action.",BLUE,WHITE,BLUE,"#0857ae","#063e81",12,5,BOLD)
    for name, fg, bg in (("Pass.",GREEN,GREEN_BG),("Fail.",RED,RED_BG),("Warn.",AMBER,AMBER_BG),
                         ("Idle.",MUTED,WASH),("Active.",BLUE,BLUE_BG)):
        button(name,bg,fg,bg,"#dbeafa","#cddff3",9,3,(FACE,9,"bold"))
    for name in ("TEntry","TCombobox"):
        style.configure(name, padding=(px(6),px(4)), bordercolor=LINE, lightcolor=WHITE, darkcolor=WHITE,
                        arrowsize=px(13),arrowcolor=MUTED,foreground=INK,fieldbackground=WHITE,background=WHITE)
        style.map(name,fieldbackground=[("disabled",WASH),("readonly",WHITE)],
                  background=[("disabled",WASH),("active",BLUE_BG),("readonly",WHITE)],
                  bordercolor=[("invalid",RED),("focus",BLUE),("active","#7fa7d5"),("disabled",BORDER)],
                  foreground=[("disabled","#748495"),("readonly",INK)])
    style.configure("Pair.TCombobox", padding=(px(5),px(2)))
    style.configure("Treeview",background=WHITE,fieldbackground=WHITE,foreground=INK,
                    rowheight=px(29),borderwidth=0,font=BODY, bordercolor=WHITE, lightcolor=WHITE, darkcolor=WHITE)
    style.configure("Treeview.Heading",background=GROUND,foreground="#344f67",font=(FACE,9,"bold"),
                    bordercolor=GROUND, lightcolor=GROUND,darkcolor=GROUND, padding=(px(4),px(5)), relief="flat")
    style.map("Treeview",background=[("selected","#dcecff")],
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
    _flat_tabs(app,style)
    style.configure("TPanedwindow",background=GROUND)
    style.configure("Sash",sashthickness=px(6),sashpad=px(1),gripcount=2)


def color_rows(table):
    for tag, fg, bg in (("fail",RED,RED_BG),("incomplete",AMBER,AMBER_BG),("resolved",GREEN,GREEN_BG),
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
    variable.trace_add("write", refresh)
    refresh()
    return label
