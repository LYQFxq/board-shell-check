"""Linked board projection, dimensional section and rotatable fixture view."""
from __future__ import annotations

from dataclasses import replace
import math
import tkinter as tk
from tkinter import ttk

from .orbit import orbit_angles
from .rear_map import evaluate
from .plan_report import move_text
from .ui_fit_view import _ring
from .ui_plan_bores import draw_bores, overview_scale
from .ui_precheck import button, note
from .ui_theme import (AMBER, BLUE, GREEN, INK, MUTED, RED, WASH, WHITE,
                       BOLD, SMALL, UNIT)
from .view_controls import Navigation


class PlanView:
    def __init__(self, pane, parent):
        self.pane, self.p = pane, pane.p
        self.job = self.item = self.timer = self.transform = None
        self.mode = "plane"
        self.before = False
        self.cameras = {}
        p = self.p
        top = ttk.Frame(parent)
        top.grid(row=0, column=0, sticky="ew", pady=(0, p(6)))
        self.tabs = {}
        for key, label in (("plane", "正面"), ("section", "上下剖面"), ("orbit", "三维位置")):
            w = button(top, label, lambda k=key: self.select(k), "Choice")
            w.pack(side="left", padx=(0, p(4)))
            self.tabs[key] = w
        self.full = button(top, "全图", lambda: self.navigation.fit())
        self.full.pack(side="right")
        self.toggle = button(top, "看改前", self.switch, "Tint")
        self.toggle.pack(side="right", padx=p(6))
        self.locate = button(top, "定位支点", self.centre_support, "Tint")
        self.locate.pack(side="right")
        self.canvas = c = tk.Canvas(parent, background=WASH, highlightthickness=0,
                                    width=1, height=1, takefocus=True, cursor="crosshair")
        c.grid(row=1, column=0, sticky="nsew")
        self.hint = note(parent)
        self.hint.grid(row=2, column=0, sticky="ew", pady=(p(4), 0))
        self.try_btn = button(c, "试跑三种方案", self.try_demo, "Action")
        self.navigation = Navigation(c, self, "zoom", self.request_draw, spatial=lambda: self.mode == "orbit",
                                     rotate=(self.begin, self.rotate), reset=self.default,
                                     enabled=lambda: bool(self.job))
        c.bind("<Home>", self.navigation.fit)
        c.bind("<Configure>", self.request_draw)
        c.bind("<Button-1>", lambda event: c.focus_set())
        self.reset()
        self.clear()

    def try_demo(self):
        self.pane.pg.demo()
        # Tk retains keyboard focus when the embedded demo button disappears.
        # Leave an edit or a different page alone if the user has already moved on.
        if (not self.try_btn.winfo_manager() and self.canvas.winfo_ismapped()
                and self.try_btn.focus_lastfor() is self.try_btn):
            self.tabs[self.mode].focus_set()

    def default(self):
        # A fit resets the model too. Undoing a long sequence of transforms can
        # leave a half-pixel edge rounded to the other side of the pixel.
        self.transform = None
        self.yaw, self.pitch = 20., 36.
        self.zoom = 1.

    def begin(self, event):
        self.anchor = event.x, event.y, self.yaw, self.pitch

    def rotate(self, event):
        x, y, a, b = self.anchor
        self.yaw, self.pitch = orbit_angles(a, b, event.x-x, event.y-y, sense=-1)
        self.request_draw()

    def reset(self):
        self.cameras.clear()
        self.default()
        self.navigation.clear()
        self.before = False
        self.toggle.configure(text="看改前")

    def select(self, mode):
        self.cameras[self.mode] = (self.yaw, self.pitch, self.zoom, self.navigation.offset)
        self.mode = mode
        self.yaw, self.pitch, zoom, pos = self.cameras.get(mode, (20., 36., 1., (0., 0.)))
        self.navigation.restore(zoom, pos)
        self.header()
        self.request_draw()

    def _critical(self):
        # Start at the limiting original fixture even when the improvement moves
        # the limiting point elsewhere. The two views then use the same area.
        return min(range(len(self.current)), key=lambda i: (
            self.current[i].usable, self.current[i].gap))

    def _scale(self, w, h, sx, sy):
        p = self.p
        return max(.0001, min((w-p(58))/max(sx,.01), (h-p(46))/max(sy,.01)))

    def centre_support(self):
        if not self.job:
            return
        if self.mode != "plane":
            self.select("plane")
        i = self._critical()
        a = self.job.spots[i]
        b = self.spots[i] if self.item else a
        w, h = self.canvas.winfo_width(), self.canvas.winfo_height()
        base = self._scale(w, h, self.x1-self.x0, self.y1-self.y0)
        span = max(1., a.d*2.8 + math.hypot(b.x-a.x, b.y-a.y))
        zoom = min(32., max(1., .8*min(w, h) / span / base))
        k = base*zoom
        self.navigation.restore(zoom, ((self.x0+self.x1-a.x-b.x)*k/2, (a.y+b.y-self.y0-self.y1)*k/2))
        self.canvas.focus_set()
        self.request_draw()

    def switch(self):
        if not self.item:
            return
        self.before = not self.before
        self.header()
        self.request_draw()

    def header(self):
        for key, w in self.tabs.items():
            w.state(["selected" if key == self.mode else "!selected"])
        self.locate.state(["!disabled" if self.job else "disabled"])
        self.toggle.state(["!disabled" if self.item else "disabled"])
        self.toggle.configure(text="看改后" if self.before and self.item else "看改前")
        ink = MUTED
        if not self.job:
            caption = "仅预检支点与高度。完整壳面请从首页导入板与外壳。"
        elif self.mode == "section":
            caption = "竖向按尺寸，横向仅示意。间隙已扣偏差。"
            if not self.before and self.item and self.item["sink_mm"] is not None:
                if self.item["sink_mm"] + float(self.job.dims["base"]) < self.item["stack_mm"] - .0001:
                    caption += "　棕色为更高的其他元件。"
        elif self.mode == "orbit":
            caption = "支点投影与高度参考虚线。中键旋转，Ctrl 加中键平移，滚轮向后放大。"
        else:
            after = self.item and not self.before
            checks = self.updated if after else self.current
            i = min(range(len(checks)), key=lambda j: checks[j].gap)
            check = checks[i]
            if after and self.item["moves"]:
                what = move_text(self.item) + " mm"
            else:
                what = self.job.spots[i].ref
            if check.nearest == "未配对安装孔":
                caption = f"{what}　请核对同心孔。"
                ink = AMBER
            else:
                ink = RED if not check.clear else AMBER if check.pending else INK
                caption = f"{what}　最近 {check.nearest}　净距 {check.gap:+.3f} mm"
                caption += "　有待核孔" if check.pending else "　滚轮放大，中键平移"
        self.hint.configure(text=caption, foreground=ink)

    def clear(self):
        self.job = self.item = self.transform = None
        self.try_btn.place_forget()
        self.canvas.delete("all")
        self.header()

    def empty(self):
        self.clear()
        self.try_btn.place(relx=.5, rely=.48, anchor="center")

    def original(self):
        """Keep the measured board visible when only permission parameters change."""
        self.before = False
        self.item = None
        self.header()
        self.request_draw()

    def update(self, job, item):
        self.transform = None
        reusable = self.job is job
        self.job, self.item = job, item
        self.try_btn.place_forget()
        moves = {m["ref"]: m for m in item["moves"]} if item else {}
        self.spots = tuple(replace(s, x=moves[s.ref]["x_mm"], y=moves[s.ref]["y_mm"])
                           if s.ref in moves else s for s in job.spots)
        if not reusable:
            self.current = evaluate(job.plate, job.spots, job.offset, job.extra)
        self.updated = evaluate(job.plate, self.spots, job.offset, job.extra) if moves else self.current
        self.x0, self.y0 = map(min, zip(*job.plate.outline))
        self.x1, self.y1 = map(max, zip(*job.plate.outline))
        for s in (*job.spots, *self.spots):
            self.x0, self.y0 = min(self.x0, s.x-s.d/2), min(self.y0, s.y-s.d/2)
            self.x1, self.y1 = max(self.x1, s.x+s.d/2), max(self.y1, s.y+s.d/2)
        self.sparse = len(job.plate.marks) > 220
        self.markers = job.plate.marks
        if self.sparse:
            keys = {q.nearest for q in (*self.current, *self.updated)}
            self.markers = tuple(m for m in job.plate.marks if m.ref in keys)[:120]
        self.header()
        self.request_draw()

    def suspend(self):
        if self.timer is not None:
            self.canvas.after_cancel(self.timer)
            self.timer = None

    def request_draw(self, event=None):
        if self.job and self.timer is None:
            self.timer = self.canvas.after(12, self.draw)

    def draw(self):
        self.timer = None
        c, p, job = self.canvas, self.p, self.job
        if job is None or self.pane.pg.tab != 4:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if min(w, h) < 42:
            return
        self.cx = w/2 + self.navigation.offset[0]
        self.cy = h/2 + self.navigation.offset[1]
        item = None if self.before else self.item
        label = "原始位置" if item is None else "试移预览"
        bore_scale = overview_scale(len(job.plate.holes), self.zoom)
        key = (self.mode, w, h, self.yaw, self.pitch, item is not None, bore_scale)
        if self.mode == "section":
            self.transform = None
            c.delete("all")
            self.section(w, h, item)
        else:
            # Canvas transforms are exact for pan and uniform zoom. Keep the
            # expensive bore/mark layer. Only the screen text stays unscaled.
            if self.transform and self.transform[0] == key:
                _, old_zoom, x, y = self.transform
                factor = self.zoom/old_zoom
                if factor != 1:
                    c.scale("model", x, y, factor, factor)
                    c.move("ref", 0., (1-factor)*p(4))
                    c.move("height-label", (1-factor)*p(6), 0.)
                c.move("model", self.cx-x, self.cy-y)
                c.delete("overlay")
            else:
                c.delete("all")
                self.board(w, h, item, self.mode == "orbit", bore_scale)
                c.addtag_all("model")
            self.transform = key, self.zoom, self.cx, self.cy
            self.labels(w, h, item)
        title = c.create_text(p(12), p(9), anchor="nw", text=label, fill=INK, font=BOLD, tags=("view-title","overlay"))
        left, top, right, bottom = c.bbox(title)
        bg = c.create_rectangle(left-p(5), top-p(3), right+p(5), bottom+p(3), fill=WASH, outline="", tags="overlay")
        c.tag_lower(bg, title)

    def board(self, w, h, item, orbit, bore_scale):
        c, p, job = self.canvas, self.p, self.job
        dims = job.dims
        t = float(dims.get("thickness") or 0)
        height = item["height_mm"] if item else float(job.installed) if job.installed else None
        z = height if height is not None else 0.
        head = float(dims.get("head") or 0)
        if height is None:
            head = 0.
        span_z = max(z+t, head, float(dims.get("inner") or 0))
        dx, dy = self.x1-self.x0, self.y1-self.y0
        a, e = (math.radians(self.yaw), math.radians(self.pitch)) if orbit else (0., math.pi/2)
        ca, sa, ce, se = math.cos(a), math.sin(a), math.cos(e), math.sin(e)
        if orbit:
            # Use the same world bounds in every camera angle and for all choices.
            extent = math.hypot(dx, dy)
            sx = sy = max(1., math.hypot(extent, span_z))
        else:
            sx, sy = dx, dy
        k = self.zoom*self._scale(w, h, sx, sy)
        def project(x, y, level):
            i, j = x-(self.x0+self.x1)/2, y-(self.y0+self.y1)/2
            return self.cx + k*(i*ca+j*sa), self.cy + k*((i*sa-j*ca)*se-(level-span_z/2)*ce)

        def points(ring, level):
            return [v for x, y in ring for v in project(x, y, level)]

        face = z+t if se >= 0 else z
        far = z if se >= 0 else z+t
        rim = job.plate.outline
        spots = self.spots if item else job.spots
        checks = self.updated if item else self.current
        def mounts():
            if height is not None:
                for s in sorted(spots, key=lambda u: u.x*sa-u.y*ca):
                    ring = _ring(s.x, s.y, s.d/2, 20)
                    top = z if s.mounted else head
                    if top > 0:
                        low, high = (0., top) if se >= 0 else (top, 0.)
                        c.create_polygon(points(ring, low), fill="#b9c8d8", outline="#70869a", tags="post")
                        for i in range(len(ring)):
                            p0, p1 = ring[i-1], ring[i]
                            c.create_polygon(*project(*p0, 0.), *project(*p1, 0.), *project(*p1, top),
                                             *project(*p0, top), fill="#9fb6ca", outline="", tags="post")
                        c.create_polygon(points(ring, high), fill="#c6d7e5", outline="#60778e", tags="post")
        if orbit:
            if height is not None:
                for level in (0., span_z):
                    c.create_line(points((*rim, rim[0]), level), fill="#8293a1", dash=(5,4), tags="datum")
                x0, y0 = max(rim, key=lambda v: v[0]*ca + v[1]*sa)
                c.create_line(*project(x0, y0, 0.), *project(x0, y0, span_z),
                              fill=MUTED, dash=(3,3), tags="datum")
                xx, yy = project(x0, y0, span_z/2)
                if xx + p(76) < w and abs(ce)*k*span_z > p(26):
                    c.create_text(xx+p(6), yy, text=f"{span_z:g} mm", anchor="w",
                                  fill=MUTED, font=SMALL, tags=("datum","height-label"))
            if se >= 0:
                mounts()
            c.create_polygon(points(rim, far), fill="#24605b", outline="#245c55", tags="edge")
            for i, q in enumerate(rim):
                before = rim[i-1]
                c.create_polygon(*project(*before, far), *project(*q, far),
                                 *project(*q, face), *project(*before, face),
                                 fill="#4d9489", outline="", tags="edge")
        c.create_polygon(points(rim, face), fill="#e1f0eb", outline="#356758", width=p(2), tags="profile")
        # A circle in an orthographic PCB plane projects to an axis-aligned
        # ellipse for any yaw. Keep the layer between the board and its marks.
        holes = ((*project(x, y, face), k*d/2, abs(se)*k*d/2)
                 for x, y, d in job.plate.holes)
        draw_bores(c, holes, self.zoom/bore_scale if bore_scale else None)
        focus = {r.nearest for r in checks if not r.clear}
        # The full board editor handles dense artwork. A preview only draws nearby marks.
        for mark in self.markers:
            x, y = mark.x, mark.y
            a1, a2 = mark.u, mark.v
            tint = AMBER if mark.kind == "待核孔" else RED if mark.ref in focus else "#627b89"
            if a1 or a2:
                ring = [(x+u*a1+mark.r*math.cos(i*math.pi/8),
                         y+v*a2+mark.r*math.sin(i*math.pi/8))
                        for m, (u, v) in enumerate(((1,1),(-1,1),(-1,-1),(1,-1)))
                        for i in range(4*m, 4*m+5)]
                c.create_polygon(points(ring, face), fill=tint, outline="", tags="mark")
            else:
                x, y = project(x, y, face)
                r = k*mark.r
                c.create_oval(x-r, y-abs(se)*r, x+r, y+abs(se)*r, fill=tint, outline="", tags="mark")
        if orbit and se < 0:
            mounts()
        for orig, s, check in zip(job.spots, spots, checks):
            color = GREEN if check.usable else AMBER if check.pending else RED
            if s != orig:
                ring = _ring(orig.x, orig.y, orig.d/2, 32)
                c.create_polygon(points(ring, face), fill="", outline=MUTED, dash=(4, 3),
                                 width=p(1), tags="original")
                c.create_line(*project(orig.x, orig.y, face), *project(s.x, s.y, face),
                              fill=BLUE, arrow="last", width=p(2), tags="travel")
            ring = _ring(s.x, s.y, s.d/2, 32)
            c.create_polygon(points(ring, face), fill="", outline=color, width=p(2), tags="support")
            x, y = project(s.x, s.y, face)
            c.create_text(x, y+abs(se)*k*s.d/2+p(4), text=s.ref, fill=color, font=BOLD,
                          anchor="n", tags="ref")

    def labels(self, w, h, item):
        c, p, job = self.canvas, self.p, self.job
        checks = self.updated if item else self.current
        orbit = self.mode == "orbit"
        if not orbit and self.zoom > 1.1:
            i = self._critical()
            a, b = self.current[i], checks[i]
            ref = job.spots[i].ref
            text = f"{ref}　改前 {a.nearest}　{a.gap:+.3f} mm"
            if item:
                text += f"　改后 {b.nearest}　{b.gap:+.3f} mm"
            label = c.create_text(w-p(12), p(10), anchor="ne", text=text,
                                  fill=INK, font=SMALL, tags=("overlay","detail"), width=max(p(50), w-p(130)))
            x1, y1, x2, y2 = c.bbox(label)
            mask = c.create_rectangle(x1-p(5), y1-p(3), x2+p(5), y2+p(3), fill=WHITE, outline="", tags="overlay")
            c.tag_lower(mask, label)
        if orbit and not item and not job.installed:
            c.create_text(w-p(8), h-p(7), anchor="se", fill=AMBER, font=SMALL,
                          text="原架高未知，仅投影板面", tags=("overlay","unknown"))
        elif self.sparse:
            c.create_text(w-p(8), h-p(7), anchor="se", fill=MUTED, font=SMALL,
                          text="仅显示支点附近标记", tags=("overlay","sparse"))

    def section(self, w, h, item):
        c, p, d = self.canvas, self.p, self.job.dims
        if not d.get("stack") or (item is None and not self.job.installed):
            c.create_text(w/2, h/2, text="请在卡尺选件中补总高并选择原架高。", font=BOLD, fill=AMBER)
            return
        inner, thick, leg, head, error, reserve = (float(d[k]) for k in
                                                  ("inner", "thickness", "leg", "head", "error", "margin"))
        s = item["height_mm"] if item else float(self.job.installed)
        total = item["stack_mm"] if item else float(d["stack"])
        hi = s+thick+total
        top, bottom = inner-hi-error, s-leg-head-error
        size = self.zoom * max(.0001, (h-p(54))/max(inner, hi, .001))
        bw = self.zoom * min(w*.55, 1.6*h)
        x0, x1 = self.cx-bw/2, self.cx+bw/2

        def y(value):
            return self.cy + size*(inner/2-value)

        def rect(start, end, lo, upper, fill, tag):
            a, b = x0+start*bw, x0+end*bw
            c.create_rectangle(a, y(lo), b, y(upper), fill=fill, outline="", tags=tag)
        for a, b in ((0., .1), (.9, 1.)):
            rect(a, b, 0, s, "#8aa4ba", "spacer")
        rect(.18, .82, s+thick, hi, "#91bfe9", "component")
        if item and item["sink_mm"] is not None:
            base = float(d["base"])
            rect(.18, .82, s+thick, s+thick+base, "#667f95", "base")
            if item["sink_mm"]+base < total-.0001:
                rect(.18, .82, s+thick+item["sink_mm"]+base, hi, WASH, "space")
                rect(.69, .82, s+thick, hi, "#9b723b", "other")
        rect(.28, .55, s-leg, s, "#8293a1", "rear")
        rect(.28, .55, 0, head, "#435d74", "head")
        rect(0, 1, s, s+thick, GREEN, "board")
        for a in (0, inner):
            c.create_line(x0-bw*.09, y(a), x1+bw*.09, y(a), fill=INK, width=p(2), tags="case")
        for a, b, gap, label, ref in ((inner, hi, top, "顶隙", "top"), (s-leg, head, bottom, "底隙", "bottom")):
            mid = (y(a) + y(b))/2
            color = GREEN if gap >= reserve-1e-9 else RED
            x = x1+bw*.04
            c.create_line(x, y(a), x, y(b), width=p(3), fill=color, tags=ref)
            c.create_text(x+p(9), mid, anchor="w", text=f"{label} {gap:.3f}", font=SMALL, fill=color, tags=ref)
        c.create_text(x0-p(6), y(s/2), anchor="e", text=f"架高 {s:g}", font=SMALL, fill=INK)
        if abs(y(hi)-y(s+thick)) > p(28) and bw > p(215):
            c.create_text(self.cx-bw*.055, y(hi-total*.32), text=f"总高 {total:g} mm", fill=INK, font=BOLD)
        c.create_text(w-p(8), h-p(6), anchor="se", text=f"内高 {inner:g} mm", font=UNIT, fill=MUTED)
