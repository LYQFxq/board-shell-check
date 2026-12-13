"""Linked local interference table, plan and interval view."""
import tkinter as tk
from tkinter import ttk

from .obstacles import LABELS
from .ui_review import measured_table
from .ui_variant import edit_variant

BLUE, RED, AMBER, MUTED, INK = "#176aa3", "#b5232e", "#875617", "#59636c", "#20272d"


def number(value):
    if value is None:
        return "—"
    if 0 < abs(value) < .0005:
        return f"{value:.3g}"
    return f"{value:.3f}"


def points(shape):
    if shape["shape"] == "polygon":
        return shape["points"]
    x, y = shape["center_xy_mm"]
    r = shape["radius_mm"]
    return [(x-r, y-r), (x+r, y+r)]


class ObstacleView:
    def __init__(self, app):
        self.app = app
        self.check = self.active = None
        self.summary = tk.StringVar()
        self.detail = tk.StringVar()
        self.only_risks = tk.BooleanVar(value=True)
        tab = self.tab = ttk.Frame(app.tabs, style="Sheet.TFrame", padding=(0, 10, 0, 0))
        app.tabs.add(tab, text="局部干涉")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        bar = ttk.Frame(tab, style="Sheet.TFrame")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.load = app._button(bar, "调整尺寸", lambda: edit_variant(
            app, obstacle_id=self.active[0]["id"] if self.active else None))
        self.load.pack(side="right")
        ttk.Checkbutton(bar, text="只看问题", style="Sheet.TCheckbutton", variable=self.only_risks,
                        command=self.fill).pack(side="right", padx=(0, 10))
        self.caption = ttk.Label(bar, textvariable=self.summary, style="Sheet.TLabel", wraplength=app._px(425))
        self.caption.pack(side="left", fill="x", expand=True)
        panels = self.panels = ttk.Panedwindow(tab, orient="horizontal")
        panels.grid(row=1, column=0, sticky="nsew")
        box, self.table = measured_table(app, panels, [
            ("id", "障碍", 70, "w"), ("ref","对象",62,"w"), ("gap","净距 / mm",85,"e"),
            ("required","需留",70,"e"), ("status","判定",90,"center")])
        panels.add(box, weight=5)
        self.table.bind("<<TreeviewSelect>>", self.pick)
        self.canvas = tk.Canvas(panels, width=app._px(370), height=app._px(310), bg="#f9fbfc",
                                highlightthickness=1, highlightbackground="#dce3e8")
        panels.add(self.canvas, weight=6)
        self.canvas.bind("<Configure>", self.draw)
        label = ttk.Label(tab, textvariable=self.detail, style="Sheet.TLabel", wraplength=app._px(655),
                          justify="left")
        label.grid(row=2, column=0, sticky="ew", pady=(10, 5))
        scope = ttk.Label(tab, text="PCB 按外框实心包络处理，不扣孔槽。只检查已声明的局部占位，不推断 STL 中的柱、筋或安装路径。",
                          style="Caption.TLabel", wraplength=app._px(655))
        scope.grid(row=3, column=0, sticky="ew")
        tab.bind("<Configure>", lambda e: (
            self.caption.configure(wraplength=max(100, e.width-app._px(310))),
            label.configure(wraplength=max(100, e.width-10)), scope.configure(wraplength=max(100, e.width-10))))
        self.refresh(None)

    def refresh(self, result):
        self.check = (result or {}).get("assembly", {}).get("obstacle_check")
        self.active = None
        if self.check:
            self.only_risks.set(bool(self.check["failed_count"] or self.check["incomplete_count"]))
        self.fill()

    def fill(self):
        self.table.delete(*self.table.get_children())
        self.active = None
        if not self.check:
            self.summary.set("局部障碍待检查" if (self.app.assembly_data or {}).get("obstacles") else "未配置局部障碍")
            self.detail.set("选择带有障碍尺寸的装配 JSON 并重新检查。也可从左侧载入“局部 · 加强筋碰到 C4”试用。")
            self.draw()
            return
        check = self.check
        self.summary.set(f'{len(check["obstacles"])} 个障碍 × {len(check["targets"])} 个对象    '
                         f'不通过 {check["failed_count"]}    待补充 {check["incomplete_count"]}')
        order = {"fail": 0, "incomplete": 1, "pass": 2}
        ordered = sorted(enumerate(check["rows"]), key=lambda pair:(
            order[pair[1]["status"]], pair[1].get("clearance_mm", 0)))
        for idx, row in ordered:
            if self.only_risks.get() and row["passed"]:
                continue
            self.table.insert("", "end", iid=str(idx), values=(
                row["obstacle_id"], row["ref"], number(row.get("clearance_mm")),
                number(row.get("required_clearance_mm")), LABELS[row["kind"]]), tags=(row["status"],))
        visible = self.table.get_children()
        if visible:
            self.select(int(visible[0]))
        else:
            self.detail.set("声明范围内没有不通过项。取消“只看问题”可查看全部净距。")
            self.draw()

    def select(self, index):
        if not self.check or not 0 <= index < len(self.check["rows"]):
            return
        key = str(index)
        if not self.table.exists(key):
            self.only_risks.set(False)
            self.fill()
        self.table.selection_set(key)
        self.table.focus(key)
        self.table.see(key)
        self.pick()

    def pick(self, _event=None):
        picked = self.table.selection()
        if not self.check or not picked or self.app.dirty or self.app.busy:
            return
        row = self.check["rows"][int(picked[0])]
        ob = next(item for item in self.check["obstacles"] if item["id"] == row["obstacle_id"])
        target = next(item for item in self.check["targets"] if item["id"] == row["target_id"])
        self.active = ob, target, row
        first = f'{ob["id"]} × {row["ref"]}    {row["message"]}'
        if "clearance_mm" in row:
            first += (f'    最小净距 {number(row["clearance_mm"])} mm    要求 {number(row["required_clearance_mm"])} mm'
                      f'    平面净距 {number(row["xy_gap_mm"])} mm')
            if row["kind"] in ("interference","keepout"):
                note = f'Z 重叠 {number(row["z_overlap_mm"])} mm。请核对局部避让与元件占位，Z 交集长度不代表最短移出距离。'
            elif row["kind"] == "clearance":
                note = f'包络未穿入，距要求仍差 {number(row["shortfall_mm"])} mm。'
            elif row["kind"] == "touch":
                note = "包络相切。当前要求允许零净距，请复核装配公差。"
            else:
                note = f'竖向净距 {number(row["z_gap_mm"])} mm。仅判断本行声明的局部包络。'
            first += "\n" + note
        self.detail.set(first)
        self.draw()

    def draw(self, _event=None):
        c, px = self.canvas, self.app._px
        c.delete("all")
        w, h = max(c.winfo_width(), px(120)), max(c.winfo_height(), px(150))
        if not self.active:
            c.create_text(w/2, h/2, text="选取一行查看平面占位与高度区间", fill=MUTED,
                          width=w-px(20), justify="center")
            return
        ob, target, row = self.active
        accent = {"fail": RED, "incomplete": AMBER, "pass":"#267549"}[row["status"]]
        c.create_text(px(12), px(10), text="XY 占位   /   mm", fill=INK, anchor="nw")
        if "xy" not in target:
            c.create_text(w/2, h/2, text="占位资料不足，无法绘制目标", width=w-px(20), fill=AMBER)
            return
        # Plan and side bars use separate, explicitly named scales.
        xy_bottom = max(px(75), round(h*.60))
        shapes = [target["xy"], ob["xy"]]
        pts = [p for s in shapes for p in points(s)]
        lo = [min(p[i] for p in pts) for i in (0, 1)]
        hi = [max(p[i] for p in pts) for i in (0, 1)]
        scale = max(1e-10, min((w-px(52))/max(hi[0]-lo[0], 1e-8),
                               (xy_bottom-px(48))/max(hi[1]-lo[1], 1e-8)))
        def screen(p):
            return (w/2+(p[0]-(hi[0]+lo[0])/2)*scale,
                    (xy_bottom+px(24))/2-(p[1]-(hi[1]+lo[1])/2)*scale)
        for i, shape in enumerate(shapes):
            xy = [v for p in points(shape) for v in screen(p)]
            paint = {"fill": "#e1eef7" if not i else "", "width":px(2), "outline": BLUE if not i else accent,
                     "tags": "local-target" if not i else "local-obstacle"}
            if i:
                paint["dash"] = (px(6), px(3))
            if shape["shape"] == "polygon":
                c.create_polygon(*xy, **paint)
            else:
                c.create_oval(*xy, **paint)
        if h < px(230) or w < px(210):
            c.create_text(w/2, xy_bottom+px(18), width=w-px(12), fill=INK,
                          text=f'{target["ref"]} / {ob["id"]}    {LABELS[row["kind"]]}')
            return
        c.create_line(px(12), xy_bottom, w-px(12), xy_bottom, fill="#dce3e8")
        c.create_text(px(12), xy_bottom+px(8), text="Z 高度区间   /   mm", fill=INK, anchor="nw")
        z0 = min(ob["z_range_mm"][0], target["z_range_mm"][0])
        z1 = max(ob["z_range_mm"][1], target["z_range_mm"][1])
        for i, (item, label, color) in enumerate(((target, target["ref"], BLUE),(ob,ob["id"],accent))):
            low, high = item["z_range_mm"]
            y = xy_bottom+px(32)+i*(h-xy_bottom-px(32))*.5
            left, right = [px(12)+(v-z0)/(z1-z0)*(w-px(24)) for v in (low, high)]
            c.create_text(px(12), y, text=f'{label}     {low:.3f} – {high:.3f}', fill=color, anchor="nw")
            c.create_rectangle(left, y+px(19), max(left+1, right), y+px(24), fill=color, outline="", tags="local-z")
