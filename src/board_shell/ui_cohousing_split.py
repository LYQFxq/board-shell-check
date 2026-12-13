"""Optional side-by-side window. Reuse the same controls, inputs and selected results."""
from tkinter import ttk

from .display import calculate_display_layout, fit_geometry, monitor_area


def controls(w,header,foot):
    px = w.app._px
    w.narrow = w.editing = False
    w.size_button = ttk.Button(header,text="并排  F9",style="Nav.TButton",command=w.toggle_size,cursor="hand2")
    w.size_button.pack(side="left",padx=(px(13),0))
    w.panel_button = ttk.Button(header,text="查看结果",command=w.switch_panel,style="Nav.TButton",cursor="hand2")
    w.foot = foot


def layout(w):
    px = w.app._px
    if w.narrow:
        w.subtitle.pack_forget()
        w.tagline.pack_forget()
        w.size_button.configure(text="展开  F9")
        w.panel_button.configure(text="查看结果" if w.editing else "调整输入",style="Active.TButton")
        if not w.panel_button.winfo_manager():
            w.panel_button.pack(side="left",padx=px(8))
        if w.editing:
            w.review.grid_remove()
            w.side.grid(row=0,column=0,columnspan=2,padx=0,sticky="nsew")
            w.small_info.pack(side="bottom",fill="x",pady=(0,px(2)))
        else:
            w.side.grid_remove()
            w.review.grid(row=0,column=0,columnspan=2,sticky="nsew")
        w.file_status.pack_forget()
        w.file_status.pack(side="bottom",fill="x",pady=(px(3),0),before=w.save_button)
    else:
        w.panel_button.pack_forget()
        w.subtitle.pack(side="left",padx=px(14))
        w.tagline.pack(side="right",padx=px(10))
        w.size_button.configure(text="并排  F9")
        w.side.grid(row=0,column=0,columnspan=1,padx=(0,px(12)),sticky="nsew")
        w.review.grid(row=0,column=1,columnspan=1,sticky="nsew")
        w.small_info.pack_forget()
        w.file_status.pack_forget()
        w.file_status.pack(side="left",fill="x",expand=True)


def resize(w):
    root = w.top
    px = w.app._px
    area = monitor_area(root)
    d = calculate_display_layout(area["width"],area["height"],area["dpi"],area["left"],area["top"])
    if w.narrow:
        if root.state()=="zoomed" and not w.was_zoomed:
            root.state("normal")
            root.update_idletasks()
        root.minsize(min(w.old_minimum[0],d["available_width"]),min(w.old_minimum[1],d["available_height"]))
        root.geometry(fit_geometry(w.old_size,area,w.old_minimum))
        if w.was_zoomed:
            root.state("zoomed")
        w.narrow = w.editing = False
    else:
        w.was_zoomed = root.state()=="zoomed"
        if w.was_zoomed:
            root.state("normal")
            root.update_idletasks()
        w.old_minimum = root.minsize()
        w.old_size = root.geometry()
        w.narrow = True
        w.editing = not w.result and not w.busy and w.view!="bindings"
        width = min(px(738),d["available_width"])
        height = d["height"]
        x = area["left"]+d["available_width"]-width
        root.minsize(min(px(694),width),min(px(760),height))
        root.geometry(f'{width}x{height}+{x}+{d["top"]}')
    layout(w)
