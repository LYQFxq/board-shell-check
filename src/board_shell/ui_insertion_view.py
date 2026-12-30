"""Explore a computed rigid motion. Scrubbing the drawing never recalculates the fit."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

from .field_drawing import contents, bounds
from .field_report import short_result, mm
from .orbit import orbit_angles
from .ui_precheck import access, button, note, short
from .ui_theme import AMBER, BLUE, GREEN, INK, MUTED, RED, WASH, BOLD, SMALL, UNIT
from .view_controls import Navigation


class MotionView:
    def __init__(self, pane, frame):
        self.p = pane.p
        self.scene = self.base = self.data = self.timer = None
        self.mode, self.stage, self.after, self.travel = "xz", "board", False, 0.
        self.cameras, self.rows, self.index = {}, [], 0
        self.default()
        p = self.p
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)
        top = ttk.Frame(frame)
        top.grid(row=0, column=0, sticky="ew")
        self.phases, self.tabs = {}, {}
        for key, label in (("board", "装板"), ("lid", "合盖")):
            w = self.phases[key] = button(top, label, lambda k=key: self.phase(k), "Choice")
            w.pack(side="left", padx=(0, p(4)))
        self.full = button(top, "全图", lambda: self.navigation.fit())
        self.full.pack(side="right")
        self.local = button(top, "看局部", self.enlarge, "Tint")
        self.local.pack(side="right", padx=p(3))
        self.focusing = False
        for key, label in (("orbit", "三维"), ("yz", "侧视 YZ"), ("xz", "正视 XZ")):
            w = self.tabs[key] = button(top, label, lambda k=key: self.select(k), "Choice")
            w.pack(side="right", padx=(0, p(3)))
        self.title = note(frame, "", "Subhead.TLabel")
        self.title.grid(row=1, column=0, sticky="ew", pady=(p(9), p(8)))
        self.canvas = c = tk.Canvas(frame, background=WASH, highlightthickness=0,
                                    width=1, height=1, takefocus=True, cursor="crosshair")
        c.grid(row=2, column=0, sticky="nsew")
        self.navigation = Navigation(c, self, "zoom", self.request, spatial=lambda: self.mode == "orbit",
                                     rotate=(self.begin, self.rotate), reset=self.default,
                                     enabled=lambda: bool(self.scene))
        c.bind("<Home>", self.navigation.fit)
        c.bind("<Configure>", self.request)
        c.bind("<Button-1>", lambda _: c.focus_set())
        self.starter = button(c, "试一次装入受阻", pane.demo, "Action")
        self.hint = note(frame)
        self.hint.grid(row=3, column=0, sticky="ew", pady=p(5))
        rail = ttk.Frame(frame)
        rail.grid(row=4, column=0, sticky="ew")
        self.start = button(rail, "起点", lambda: self.seek(0))
        self.start.pack(side="left")
        self.end = button(rail, "就位", lambda: self.seek(self.scene.stroke))
        self.end.pack(side="right")
        self.at = ttk.Label(rail, width=17, style="Strong.TLabel", anchor="center")
        self.at.pack(side="right", padx=p(4))
        self.scale = ttk.Scale(rail, from_=0., to=1., orient="horizontal", command=self.slide)
        self.scale.pack(side="left", fill="x", expand=True, padx=p(7))
        line = ttk.Frame(frame)
        line.grid(row=5, column=0, sticky="ew", pady=(p(8), 0))
        self.locate = button(line, "定位首触", self.jump, "Tint")
        self.locate.pack(side="left", padx=(0, p(6)))
        self.selector = ttk.Combobox(line, state="readonly", width=12)
        self.selector.pack(side="left", fill="x", expand=True)
        self.selector.bind("<<ComboboxSelected>>", self.choose)
        self.summary = note(frame, "", "Strong.TLabel")
        self.summary.grid(row=6, column=0, sticky="ew", pady=(p(7), 0))

    def default(self):
        self.yaw, self.pitch, self.zoom = 24., 32., 1.

    def reset(self):
        self.cameras.clear()
        self.default()
        self.navigation.clear()

    def begin(self, event):
        self.anchor = event.x, event.y, self.yaw, self.pitch

    def rotate(self, event):
        x, y, a, b = self.anchor
        self.yaw, self.pitch = orbit_angles(a, b, event.x-x, event.y-y, sense=-1)
        self.request()

    def select(self, mode):
        self.cameras[self.mode] = self.yaw, self.pitch, self.zoom, self.navigation.offset
        self.mode = mode
        self.yaw, self.pitch, value, pos = self.cameras.get(mode, (24., 32., 1., (0., 0.)))
        self.navigation.restore(value, pos)
        self.controls()
        self.request()

    def show(self, base, scene, data, *, after=False, keep=False, empty=""):
        self.focusing = False
        self.base, self.scene, self.data, self.after = base, scene, data, after
        self.starter.place_forget()
        if not data:
            self.rows = []
            self.selector.set("")
            self.summary.configure(text="")
            self.title.configure(text=empty or "先输入板和壳的就位尺寸", foreground=MUTED)
            self.at.configure(text="—")
            if not base:
                self.starter.place(relx=.5, rely=.55, anchor="center")
            self.controls()
            self.request()
            return
        stage = self.stage if keep else (
            "lid" if not data["stages"]["board"]["issues"] and data["stages"]["lid"]["issues"] else "board")
        self.scale.configure(to=scene.stroke)
        self.phase(stage, keep=keep)

    def phase(self, stage, keep=False):
        if not self.data:
            return
        self.stage = stage
        step = self.data["stages"][stage]
        self.rows = step["issues"] or [step["closest"]]
        labels = []
        for i, r in enumerate(self.rows):
            kind = {"clear": "最近", "contact": "接触", "clearance": "侵入预留"}[r["kind"]]
            labels.append(f'{i+1}　{short(r["moving"], 14)}  /  {short(r["fixed"], 14)}　{kind}')
        self.index = self.rows.index(step["first_contact"] or self.rows[0])
        self.selector.configure(values=labels)
        self.selector.current(self.index)
        self.controls()
        self.describe()
        if keep:
            self.seek(self.travel)
        else:
            self.jump()

    def controls(self):
        for k, w in self.phases.items():
            w.state(["selected" if k == self.stage else "!selected"])
            n = len(self.data["stages"][k]["issues"]) if self.data else 0
            w.configure(text=("装板" if k == "board" else "合盖") + (f"  {n} 项" if n else ""))
        for k, w in self.tabs.items():
            w.state(["selected" if k == self.mode else "!selected"])
        for w in (self.scale, self.full, self.local, self.locate, self.start, self.end,
                  *self.phases.values(), *self.tabs.values()):
            access(w, bool(self.scene))
        access(self.selector, bool(self.rows))
        hint = ("中键旋转，Ctrl 加中键平移，滚轮向后放大。" if self.mode == "orbit"
                else "中键平移，滚轮向前放大。投影重叠请切换视图核对。")
        self.hint.configure(text=hint+"  双击中键或 F 回全图。")

    def describe(self):
        row = self.rows[self.index]
        c = row["kind"]
        first = self.data["stages"][self.stage]["first_contact"]
        self.locate.configure(text=("定位首触" if row is first else "定位接触") if c == "contact"
                              else "定位预留" if c == "clearance" else "看终点")
        text = short_result(dict(first_contact=row if c == "contact" else None,
                                 issues=[row] if c != "clear" else [], closest=row))
        color = RED if c == "contact" else AMBER if c == "clearance" else INK
        self.title.configure(text=text, foreground=color)
        gap = f'全程最小 {mm(row["min_gap_mm"])} mm　终点净距 {mm(row["end_gap_mm"])} mm'
        if c == "contact":
            gap += f'　接触段 {mm(row["contact_mm"])} 至 {mm(row["exit_mm"])} mm'
        self.summary.configure(text=gap)

    def choose(self, _):
        idx = self.selector.current()
        if idx >= 0 and self.data:
            self.index = idx
            self.describe()
            self.jump()

    def jump(self):
        if self.rows:
            row = self.rows[self.index]
            target = row["contact_mm"] if row["contact_mm"] is not None else row["reserve_at_mm"]
            self.seek(self.scene.stroke if target is None else target)

    def seek(self, pos):
        if self.scene:
            self.scale.set(min(self.scene.stroke, max(0., pos)))
            self.slide(self.scale.get())

    def slide(self, value):
        if self.scene:
            self.travel = float(value)
            self.at.configure(text=f"下降 {self.travel:.3f} mm")
            self.request()

    def enlarge(self):
        if self.rows:
            self.focusing = True
            if self.rows[self.index]["kind"] != "clear":
                self.jump()
            self.canvas.focus_set()
            self.request()

    def centre(self, row, project, base, w, h):
        # Locate the pair of envelopes. Their projected overlap may not be the
        # actual point of contact on a notched board.
        targets = []
        for name, _, poly, z, top in contents(self.scene, self.stage, self.travel):
            if name in (row["moving"], row["fixed"]):
                xs, ys = zip(*poly)
                targets.append(((min(xs),max(xs)), (min(ys),max(ys)), (z,top)))
        if not targets:
            return
        if len(targets)==1:
            target = targets[0]
            level = target[-1][0 if row["fixed"] == "底面" else 1]
            targets.append((*target[:2], (level,level)))
        mid = [(max(a[0],b[0])+min(a[1],b[1]))/2 for a,b in zip(*targets)]
        px, py = project(*mid)
        span = min(max(b-a for a,b in target) for target in targets)
        zoom = min(32., max(1., .64*min(w,h)/(base*max(8., min(span, 18.)))))
        self.navigation.restore(zoom, (-px*zoom, -py*zoom))

    def request(self, *_):
        if self.timer is None:
            self.timer = self.canvas.after(12, self.draw)

    def close(self):
        if self.timer is not None:
            self.canvas.after_cancel(self.timer)
            self.timer = None

    def draw(self):
        self.timer = None
        c, s, p = self.canvas, self.scene, self.p
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if not s or not self.rows or w<20 or h<20:
            return
        row = self.rows[self.index]
        left, front, low, right, back, high = bounds(self.base)
        high += s.stroke
        dx, dy, dz = right-left, back-front, high-low
        orbit = self.mode == "orbit"
        axis = int(self.mode == "yz")
        a, b = (math.radians(self.yaw), math.radians(self.pitch)) if orbit else (axis*math.pi/2, 0.)
        ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
        sx, sy = (math.hypot(dx, dy, dz),)*2 if orbit else ((dy if axis else dx), dz)
        k = self.zoom * max(.001, min((w-p(82))/sx, (h-p(76))/sy))
        ux, uy = self.navigation.offset
        cx, cy = w/2+ux, h/2+uy
        mx, my, mz = (left+right)/2, (front+back)/2, (low+high)/2
        def point(x, y, z):
            i, j = x-mx, y-my
            return cx+k*(i*ca+j*sa), cy+k*((i*sa-j*ca)*sb-(z-mz)*cb)
        if self.focusing:
            self.focusing = False
            base = k/self.zoom
            self.centre(row, lambda *v: ((point(*v)[0]-cx)/self.zoom, (point(*v)[1]-cy)/self.zoom), base,w,h)
            k = self.zoom*base
            cx, cy = w/2+self.navigation.offset[0], h/2+self.navigation.offset[1]

        def ring(poly, z):
            return [v for x, y in poly for v in point(x, y, z)]
        frame = [(left, front), (right, front), (right, back), (left, back), (left, front)]
        gap = self.travel
        hit = row["contact_mm"] is not None and row["contact_mm"]-1e-7 <= gap <= row["exit_mm"]+1e-7
        ref = row["reserve_at_mm"]
        warn = not hit and ref is not None and abs(ref-gap) < 1e-5
        accent = RED if hit else AMBER if warn else BLUE
        focus = {row["moving"], row["fixed"]}
        lid = s.inner+(s.stroke-gap if self.stage == "lid" else 0.)
        for z, name, color, dash in ((0., "底面", MUTED, None), (s.height, "", "#799889", (4, 4)),
                                      (lid, "盖内平面", BLUE, None)):
            if name == "盖内平面" and self.stage == "board":
                continue
            c.create_line(*ring(frame, z), fill=accent if name in focus else color,
                          width=p(2) if name in focus else 1, dash=dash)
        if s.stroke-gap > .0001:
            if self.stage == "board":
                if orbit:
                    c.create_line(*ring((*s.outline, s.outline[0]), s.height+s.thickness), dash=(5,4),
                                  fill="#6e9688", tags="target")
                else:
                    vals = [pt[axis] for pt in s.outline]
                    mid = my if axis else mx
                    c.create_rectangle(cx+k*(min(vals)-mid), cy-k*(s.height+s.thickness-mz),
                                       cx+k*(max(vals)-mid), cy-k*(s.height-mz),
                                       outline="#6e9688", dash=(5,3), tags="target")
            else:
                c.create_line(*ring(frame, s.inner), dash=(5,4), fill="#809ec5", tags="target")
            if not orbit:
                level = s.height if self.stage == "board" else s.inner
                mark = cx+k*sx/2+p(17)
                y0, y1 = cy-k*(level+s.stroke-gap-mz), cy-k*(level-mz)
                if y1-y0>p(16) and p(20)<mark<w-p(12):
                    c.create_line(mark-p(7),y0,mark+p(7),y0,fill=MUTED, tags="target")
                    c.create_line(mark,y0,mark,y1,arrow="last",fill=MUTED, tags="target")
                    c.create_line(mark-p(7),y1,mark+p(7),y1,fill=MUTED, tags="target")
        colors = {"board": ("#c5e6d9", "#83bbac", GREEN),
                  "fixed": ("#d6e1eb", "#99acc1", "#425a71"),
                  "lid": ("#deebfc", "#96b8e5", BLUE)}
        def depth(item):
            _, _, poly, z, top = item
            x, y = (sum(pt[i] for pt in poly)/len(poly) for i in (0, 1))
            return (x*sa-y*ca)*cb+(z+top)*sb/2
        parts = sorted(contents(s, self.stage, gap), key=depth)
        anchors = {}
        for name, group, poly, z, top in parts:
            fill, edge, outline = colors[group]
            is_focus = name in focus
            if is_focus:
                outline = accent
                if hit:
                    fill = "#ffe0d5" if name != "PCB" else "#b0e0ce"
            weight = p(2) if is_focus else 1
            if not orbit:
                vals = [pt[axis] for pt in poly]
                x = mx if not axis else my
                x0, x1 = cx+k*(min(vals)-x), cx+k*(max(vals)-x)
                y0, y1 = cy-k*(top-mz), cy-k*(z-mz)
                c.create_rectangle(x0,y0,x1,y1, fill=fill, outline=outline, width=weight)
                anchors[name] = (x0, y0, x1, y1)
            else:
                face, far = (top, z) if sb >= 0 else (z, top)
                c.create_polygon(*ring(poly, far), fill=edge, outline=outline)
                if len(poly)<=64:
                    edges = zip(poly, (*poly[1:],poly[0]))
                    for u, v in sorted(edges, key=lambda e: (e[0][0]+e[1][0])*sa-(e[0][1]+e[1][1])*ca):
                        c.create_polygon(*ring((u, v), far), *ring((v, u), face), fill=edge, outline=outline)
                else:
                    for sign in (1, -1):
                        u = max(poly, key=lambda q: sign*(q[0]*ca+q[1]*sa))
                        c.create_line(*point(*u, far), *point(*u, face), fill=outline)
                c.create_polygon(*ring(poly, face), fill=fill, outline=outline, width=weight)
        if self.after:
            # Always outline the original location at the same instant, including
            # negative-end trims whose minimum coordinate moved.
            name = next((a.name for a,b in zip(self.base.boxes, s.boxes) if a!=b), None)
            for nm, _, poly, z, top in contents(self.base, self.stage, self.travel):
                if nm != name:
                    continue
                edge_color = "#a14e18"
                if orbit:
                    for level in (z,top):
                        c.create_line(*ring((*poly, poly[0]), level), dash=(4,4), fill=edge_color, tags="cut")
                else:
                    vals = [a[axis] for a in poly]
                    mid = my if axis else mx
                    c.create_rectangle(cx+k*(min(vals)-mid),cy-k*(top-mz),
                                       cx+k*(max(vals)-mid),cy-k*(z-mz),
                                       outline=edge_color, width=p(1), dash=(4,3), tags="cut")
                c.create_text(w/2,p(10),text="虚线为改前轮廓",font=SMALL,fill=edge_color,anchor="n")
        if not orbit and hit and len(anchors.keys() & focus) == 2:
            x0, y0, x1, y1 = anchors[row["moving"]]
            l, t, r, btm = anchors[row["fixed"]]
            x = (max(x0,l)+min(x1,r))/2
            y = (max(y0,t)+min(y1,btm))/2
            radius = p(10)
            c.create_oval(x-radius, y-radius, x+radius, y+radius, outline=RED, width=p(2))
            c.create_oval(x-2, y-2, x+2, y+2, fill=RED, outline=RED)
        caption = "原状" if not self.after else "试改预览"
        state = ("接触" if hit else "预留边界" if warn else "假定已就位" if abs(gap-s.stroke)<1e-6
                 else "起点" if gap == 0 else "下降中")
        c.create_text(p(12), p(10), text=caption+"  /  "+state, fill=accent if hit or warn else INK,
                      font=BOLD, anchor="nw")
        c.create_text(w-p(12), p(10), text=f"余程 {s.stroke-gap:.3f} mm", fill=INK,
                      font=BOLD, anchor="ne")
        for i, (label, group) in enumerate((("板与随板件", "board"), ("固定件", "fixed"), ("随盖件", "lid"))):
            if self.stage=="board" and group=="lid":
                continue
            x = p((12, 123, 204)[i])
            c.create_rectangle(x, h-p(20), x+p(10), h-p(10), fill=colors[group][0], outline=colors[group][2])
            c.create_text(x+p(16), h-p(15), text=label, fill=MUTED, font=SMALL, anchor="w")
        c.create_text(w-p(12), h-p(15), text=f"{self.zoom:.2f} ×", fill=MUTED, font=UNIT, anchor="e")
