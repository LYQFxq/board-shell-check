"""Shared back target and quiet, non-moving selection feedback on all subpages."""
from tkinter import ttk
import tkinter as tk

from .ui_theme import BLUE, WHITE, INK, NAVY, BLUE_BG

STEPS = ("#e1edfb",)


def back_link(owner, header, command, px):
    from .ui_icons import decorate
    header.configure(style="Nav.TFrame", padding=(px(16),px(8)))
    b = owner.back_button = ttk.Button(header, text="返回", command=command, width=4,
                                        cursor="hand2", style="Nav.TButton")
    decorate(b,"back",px,WHITE)
    b.pack(side="left", anchor="n", padx=(0,px(12)))
    if hasattr(owner,"controls") and isinstance(owner.controls,list):
        owner.controls.append(b)
    return b


def _change(widget, state, paint):
    """Paint synchronously, including during keyboard repeat and undo."""
    if getattr(widget,"_choice_state",None) == state:
        return
    widget._choice_state = state
    paint(0)


def choice(button, on, base="Compact.TButton"):
    """Only color changes. Font, padding, and border geometry stay invariant."""
    def paint(i):
        if not on:
            button.configure(style=base)
            return
        name = f"Focus{i}."+base
        style = ttk.Style(button)
        if not style.configure(name,"anchor"):
            color = STEPS[i]
            style.configure(name, background=color, foreground="#094e88", bordercolor=color,
                            anchor="center", lightcolor=color, darkcolor=color)
            fill = [("disabled","#e7eef4"),("pressed","#bddffc"),("active","#cde7ff"),("!disabled",color)]
            style.map(name, background=fill, lightcolor=fill, darkcolor=fill,
                      bordercolor=[("disabled","#d7e2e8"),("!disabled",color)])
        button.configure(style=name)
    _change(button, (base,True) if on else False, paint)


def row_label(label, selected, px):
    """Keep matrix widths stable; a persistent mark stays on the active row."""
    def paint(i):
        label.configure(bg=STEPS[i] if selected else WHITE, fg=BLUE if selected else INK)
        if selected:
            if not hasattr(label,"_bar"):
                label._bar = tk.Frame(label, bg=BLUE, width=px(3), borderwidth=0)
                label._bar.bind("<Button-1>",lambda _e:label.event_generate("<Button-1>"))
            label._bar.place(x=0,y=0,relheight=1.)
        elif hasattr(label,"_bar"):
            label._bar.place_forget()
    _change(label, bool(selected),paint)


def selection_event(event):
    tree = event.widget
    if not isinstance(tree,ttk.Treeview) or not tree.winfo_exists() or not tree.selection():
        return
    if not hasattr(tree,"_base_tree_style"):
        tree._base_tree_style = tree.cget("style") or "Treeview"
    def paint(i):
        name = f"Pick{i}."+tree._base_tree_style
        style = ttk.Style(tree)
        style.map(name,background=[("selected",STEPS[i])],foreground=[("selected","#103e72")])
        tree.configure(style=name)
    _change(tree,tree.selection(),paint)
