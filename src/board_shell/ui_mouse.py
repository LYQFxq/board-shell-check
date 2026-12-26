"""Per-user mouse response with a local, non-engineering test drawing."""
from __future__ import annotations

import json
import math
from pathlib import Path
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import ttk

from .orbit import orbit_angles
from .ui_theme import BLUE, INK, MUTED, RED, WASH, WHITE, BORDER, SMALL
from .view_controls import DEFAULT_STEPS, Navigation

STEPS = (1.08, 1.13, 1.25, 1.5)
LABELS = ("精细    1.08 倍", "平缓    1.13 倍", "标准    1.25 倍", "快速    1.50 倍")


def read_steps(folder):
    path = Path(folder) / "mouse.json"
    try:
        with path.open("rb") as stream:
            data = stream.read(1025)
        if len(data) <= 1024:
            values = json.loads(data)
            pair = values["drawing"], values["solid"]
            if all(n in STEPS for n in pair):
                return pair
    except (OSError, TypeError, KeyError, ValueError, RecursionError):
        pass
    return DEFAULT_STEPS


def write_steps(folder, pair):
    if len(pair) != 2 or not all(n in STEPS for n in pair):
        raise ValueError("请重新选择滚轮速度。")
    path = Path(folder) / "mouse.json"
    with NamedTemporaryFile(mode="w", encoding="utf8", dir=folder,
                            prefix=".mouse-", suffix=".tmp", delete=False) as out:
        tmp = Path(out.name)
        try:
            json.dump(dict(drawing=pair[0], solid=pair[1]), out)
            out.close()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


class Sample:
    """The preview uses the same mouse bindings and orbit math as the models."""

    def __init__(self, parent, p, solid, initial):
        self.solid = solid
        self.yaw, self.pitch = 27, 37
        title = "三维实体" if solid else "二维图纸"
        ttk.Label(parent, text=title, style="Section.TLabel").pack(anchor="w")
        self.choice = ttk.Combobox(parent, state="readonly", values=LABELS, width=16)
        self.choice.pack(fill="x", pady=(p(6), p(10)))
        self.choice.current(STEPS.index(initial))
        self.canvas = tk.Canvas(parent, width=p(250), height=p(148), bg=WASH,
                                highlightthickness=1, highlightbackground=BORDER)
        self.canvas.pack(fill="both", expand=True)
        self.nav = Navigation(self.canvas, self, None, self.paint, spatial=solid,
                              rotate=(self.begin, self.rotate), step=self.step)
        self.canvas.bind("<Configure>", lambda _: self.paint())
        self.choice.bind("<<ComboboxSelected>>", lambda _: self.nav.fit())
        legend = ("滚轮向后放大，中键拖动旋转\nCtrl + 中键平移\nShift + 中键上下拖动缩放" if solid else
                  "滚轮向前放大，中键拖动平移\n左键保留原来的选点操作\n滚轮对准要看的位置")
        ttk.Label(parent, text=legend, style="Muted.TLabel", justify="left").pack(
            anchor="w", pady=(p(8), 0))

    def step(self):
        return STEPS[self.choice.current()]

    def begin(self, event):
        self.turn = self.yaw, self.pitch, event.x, event.y

    def rotate(self, event):
        a,b,x,y = self.turn
        self.yaw,self.pitch = orbit_angles(a,b,event.x-x,event.y-y,sense=-1)
        self.paint()

    def paint(self):
        c = self.canvas
        width, height = c.winfo_width(), c.winfo_height()
        if width < 5 or height < 5:
            return
        c.delete("all")
        dx,dy = self.nav.offset
        cx,cy = width/2+dx, height/2+dy
        scale = min(width/132, height/(99 if self.solid else 84))*self.nav.value
        if not self.solid:
            outline = [(-44,-26),(44,-26),(44,26),(-30,26),(-44,12)]
            c.create_polygon([(cx+x*scale,cy+y*scale) for x,y in outline],
                             fill="#e4effc", outline=BLUE, width=2)
            for x,y in [(-35,-17),(35,-17),(-26,17),(35,17)]:
                u,v,r = cx+x*scale,cy+y*scale,4*scale
                c.create_oval(u-r,v-r,u+r,v+r,fill=WHITE,outline=BLUE,width=2)
                c.create_line(u-1.5*r,v,u+1.5*r,v,fill=MUTED)
                c.create_line(u,v-1.5*r,u,v+1.5*r,fill=MUTED)
            c.create_rectangle(cx-13*scale,cy-6*scale,cx+13*scale,cy+6*scale,
                               outline=INK,fill=WHITE,width=2)
        else:
            a,b = math.radians(self.yaw),math.radians(self.pitch)

            def point(x,y,z):
                u,v = x*math.cos(a)+y*math.sin(a), y*math.cos(a)-x*math.sin(a)
                return (cx+scale*u, cy-scale*(z*math.cos(b)+v*math.sin(b)),
                        z*math.sin(b)-v*math.cos(b))

            xyz = [point(x,y,z) for z in (-11,11) for x,y in
                   ((-37,-24),(37,-24),(37,24),(-37,24))]
            faces = [((0,1,2,3),"#a6bfd8"),((4,5,6,7),"#cfe4fc"),
                     ((0,1,5,4),"#679fd6"),((1,2,6,5),"#4180be"),
                     ((2,3,7,6),"#679fd6"),((3,0,4,7),"#4180be")]
            for face,color in sorted(faces, key=lambda f:sum(xyz[i][2] for i in f[0])):
                c.create_polygon([xyz[i][:2] for i in face],fill=color,outline="#184775",width=2)
            if self.pitch > 0:
                for x in (-26,26):
                    for y in (-14,14):
                        hole = [point(x+3.6*math.cos(t*math.pi/12),
                                      y+3.6*math.sin(t*math.pi/12),11)[:2] for t in range(24)]
                        c.create_polygon(hole,fill="#275a90",outline=BLUE)
        c.create_text(9,8,anchor="nw",text=f"{self.nav.value:.0%}",fill=INK,font=SMALL)


class MouseDialog:
    def __init__(self, app):
        p = app._px
        self.app = app
        win = self.window = tk.Toplevel(app.root)
        win.withdraw()
        win.title("鼠标与缩放")
        win.transient(app.root)
        win.resizable(False, False)
        frame = ttk.Frame(win, padding=p(18))
        frame.pack(fill="both", expand=True)
        title = ttk.Frame(frame)
        title.pack(fill="x")
        ttk.Label(title, text="鼠标与缩放", style="Subhead.TLabel").pack(side="left")
        ttk.Button(title, text="恢复默认", command=self.restore, style="Compact.TButton").pack(side="right")
        ttk.Label(frame, text="选好每格的缩放倍数，在下方试滚。保存后对所有桌面视图生效。",
                  style="Muted.TLabel").pack(anchor="w", pady=(p(6),p(14)))
        body = ttk.Frame(frame)
        body.pack(fill="x")
        self.previews=[]
        for index in (0,1):
            body.columnconfigure(index, weight=1, uniform="preview")
            panel=ttk.Frame(body)
            panel.grid(row=0,column=index,sticky="nsew",padx=(p(7*index),p(7*(1-index))))
            self.previews.append(Sample(panel,p,bool(index),app.root._wheel_steps[index]))
        self.note=ttk.Label(frame, text="按住 Shift 滚动可微调。双击中键或在画布上按 F 回到全图。",
                            style="Hint.TLabel",wraplength=p(520),justify="left")
        self.note.pack(fill="x",pady=p(14))
        actions=ttk.Frame(frame)
        actions.pack(fill="x")
        ttk.Button(actions, text="保存速度",command=self.save,style="Action.TButton").pack(side="right")
        ttk.Button(actions, text="取消",command=self.close,style="Ghost.TButton").pack(side="right",padx=p(9))
        win.protocol("WM_DELETE_WINDOW",self.close)
        win.bind("<Escape>",self.close)
        win.update_idletasks()
        root=app.root
        x=root.winfo_rootx()+(root.winfo_width()-win.winfo_reqwidth())//2
        y=root.winfo_rooty()+(root.winfo_height()-win.winfo_reqheight())//2
        win.geometry(f"+{max(0,x)}+{max(0,y)}")
        win.deiconify()
        win.grab_set()
        self.previews[0].canvas.focus_set()

    def restore(self):
        for sample,step in zip(self.previews,DEFAULT_STEPS):
            sample.choice.current(STEPS.index(step))
            sample.nav.fit()

    def close(self,event=None):
        self.app.mouse_dialog=None
        self.window.destroy()
        self.previews.clear()
        return "break"

    def save(self):
        pair=tuple(demo.step() for demo in self.previews)
        try:
            write_steps(self.app.runtime_dir, pair)
        except (OSError, ValueError) as exc:
            self.note.configure(text="未能保存。"+str(exc),foreground=RED)
            return
        self.app.root._wheel_steps=pair
        self.close()
