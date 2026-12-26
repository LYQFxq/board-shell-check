"""Linked local interference table, plan and interval view."""
import tkinter as tk
from tkinter import ttk

from .obstacles import LABELS
from .ui_review import measured_table
from .ui_variant import edit_variant

from .ui_theme import (BLUE, RED, GREEN, AMBER, MUTED, INK, WASH, WHITE, BORDER, FACE, BOLD)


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
        self.only_risks = tk.BooleanVar(value=False)
        self.full_board=False
        tab = self.tab = ttk.Frame(app.tabs, style="Sheet.TFrame", padding=(0, 10, 0, 0))
        app.tabs.add(tab, text="局部干涉")
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(1, weight=1)
        bar = ttk.Frame(tab, style="Sheet.TFrame")
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.load = app._button(bar, "调整尺寸", lambda: edit_variant(
            app, obstacle_id=self.active[0]["id"] if self.active else None),style="Action.TButton")
        self.load.pack(side="right")
        self.toggle_button=ttk.Button(bar,text="查看全板",command=self.toggle,style="Tint.TButton")
        self.toggle_button.pack(side="right",padx=(0,8))
        ttk.Checkbutton(bar, text="只看问题", style="Sheet.TCheckbutton", variable=self.only_risks,
                        command=self.fill).pack(side="right", padx=(0, 10))
        self.caption = ttk.Label(bar, textvariable=self.summary, style="Strong.TLabel", wraplength=app._px(400))
        self.caption.pack(side="left", fill="x", expand=True)
        panels = self.panels = ttk.Panedwindow(tab, orient="horizontal")
        panels.grid(row=1, column=0, sticky="nsew")
        listing=ttk.Frame(panels)
        listing.columnconfigure(0,weight=1)
        listing.rowconfigure(0,weight=1)
        box, self.table = measured_table(app, listing, [
            ("id","障碍",62,"w"),("ref","对象",50,"w"),("gap","净距 / mm",82,"e"),
            ("required","需留",60,"e"),("status","判定",88,"center")])
        panels.add(listing,weight=5)
        box.grid(row=0,column=0,sticky="nsew")
        self.focus_box=ttk.Frame(listing,style="Wash.TFrame",padding=(12,8))
        self.focus_box.grid(row=1,column=0,sticky="ew",pady=(8,0),padx=(0,6))
        self.focus_box.columnconfigure(0,weight=1)
        self.focus_title=ttk.Label(self.focus_box,style="Hint.TLabel")
        self.focus_title.grid(row=0,column=0,sticky="w")
        self.focus_value=ttk.Label(self.focus_box,style="Result.TLabel",background=WASH)
        self.focus_value.grid(row=1,column=0,sticky="w",pady=(3,1))
        self.focus_text=ttk.Label(self.focus_box,style="Wash.TLabel",wraplength=app._px(276))
        self.focus_text.grid(row=2,column=0,sticky="ew")
        self.focus_box.bind("<Configure>",lambda e:self.focus_text.configure(wraplength=max(100,e.width-app._px(32))))
        listing.bind("<Configure>",lambda e:self.show_finding(e.height))
        self.table.bind("<<TreeviewSelect>>", self.pick)
        self.canvas = tk.Canvas(panels, width=app._px(365), height=app._px(285), bg="#f8fbff",
                                highlightthickness=1, highlightbackground="#dce3e8")
        panels.add(self.canvas, weight=6)
        self.canvas.bind("<Configure>", self.draw)
        from .view_controls import Navigation
        self.plan_center=(0.,0.)
        self.navigation=Navigation(self.canvas,self,None,self.draw,center=lambda:self.plan_center,
                                   enabled=lambda:bool(self.active))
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

    def toggle(self):
        if not self.active:
            return
        self.navigation.clear()
        self.full_board=not self.full_board
        self.toggle_button.configure(text="局部放大" if self.full_board else "查看全板")
        self.draw()

    def show_finding(self,height=None):
        b=self.focus_box
        self.toggle_button.state(["!disabled" if self.active and "xy" in self.active[1] else "disabled"])
        if not self.active or (height or b.master.winfo_height()) < self.app._px(240):
            b.grid_remove()
            return
        ob,target,row=self.active
        tone={"pass":GREEN,"fail":RED,"incomplete":AMBER}[row["status"]]
        self.focus_title.configure(text=f'{ob["id"]}   ×   {target["ref"]}     /     {LABELS[row["kind"]]}')
        if row["kind"] in ("interference","keepout"):
            metric=f'Z 重叠  {number(row["z_overlap_mm"])} mm'
            note="检查两者的高度范围和平面位置。重叠长度仅表示两个高度区间的交集。"
        elif row["kind"]=="clearance":
            metric=f'还差  {number(row["shortfall_mm"])} mm'
            note="包络未穿入。最小净距仍低于要求，请核对装配余量。"
        elif "clearance_mm" in row:
            metric=f'净距  {number(row["clearance_mm"])} mm'
            note="满足当前净距要求。仍需核对图纸公差及未声明的局部结构。"
        else:
            metric="无法判定"
            note=row["message"]
        self.focus_value.configure(text=metric,foreground=tone)
        self.focus_text.configure(text=note)
        b.grid()

    def refresh(self, result):
        self.check = ((result or {}).get("assembly") or {}).get("obstacle_check")
        self.full_board=False
        self.toggle_button.configure(text="查看全板")
        self.active = None
        self.fill()

    def fill(self):
        previous=self.table.selection() if self.active else ()
        self.table.delete(*self.table.get_children())
        self.active = None
        if not self.check:
            if ((self.app.assembly_data or {}).get("obstacles") and self.app.result
                    and (self.app.result.get("assembly") or {}).get("missing")):
                self.summary.set("局部障碍资料不足")
                self.detail.set("已载入障碍。装配堆叠尺寸缺失，请点上方“局部”查看缺项，补齐后重新检查。")
                self.draw()
                return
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
        for n,(idx, row) in enumerate(ordered):
            if self.only_risks.get() and row["passed"]:
                continue
            self.table.insert("", "end", iid=str(idx), values=(
                row["obstacle_id"], row["ref"], number(row.get("clearance_mm")),
                number(row.get("required_clearance_mm")), LABELS[row["kind"]]),
                tags=("alternate" if n%2 and row["status"]=="pass" else row["status"],))
        visible = self.table.get_children()
        if visible:
            self.select(int(previous[0] if previous and previous[0] in visible else visible[0]))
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
        if not self.active or row is not self.active[2]:
            self.navigation.clear()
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
        self.show_finding()
        w, h = max(c.winfo_width(), px(120)), max(c.winfo_height(), px(150))
        if not self.active:
            c.create_text(w/2,h/2-px(24),text="平面与高度联查",font=(FACE,14,"bold"),fill=INK)
            c.create_text(w/2,h/2+px(14),text="选取一行查看平面占位与高度区间" if self.check else "需先载入带障碍尺寸的装配文件并检查。", fill=MUTED,
                          width=w-px(20), justify="center")
            return
        ob, target, row = self.active
        accent = {"fail": RED, "incomplete": AMBER, "pass":"#267549"}[row["status"]]
        c.create_text(px(12),px(10),text="全板定位   /   XY" if self.full_board else "局部占位   /   XY",fill=INK,anchor="nw",font=BOLD)
        c.create_text(w-px(12),px(10),text=f'{target["ref"]}  ×  {ob["id"]}',fill=accent,anchor="ne",font=BOLD)
        if "xy" not in target:
            c.create_text(w/2, h/2, text="占位资料不足，无法绘制目标", width=w-px(20), fill=AMBER)
            return
        # Plan and side bars use separate, explicitly named scales.
        xy_bottom = max(px(75), min(round(h*.62),h-px(126)))
        shapes = [target["xy"], ob["xy"]]
        background=[item["xy"] for item in self.check["targets"] if "xy" in item] if self.full_board else []
        pts = [p for s in shapes+background for p in points(s)]
        lo = [min(p[i] for p in pts) for i in (0, 1)]
        hi = [max(p[i] for p in pts) for i in (0, 1)]
        scale = max(1e-10, min((w-px(52))/max(hi[0]-lo[0], 1e-8),
                               (xy_bottom-px(48))/max(hi[1]-lo[1], 1e-8)))
        self.plan_center=w/2,(xy_bottom+px(24))/2
        scale*=self.navigation.value
        dx,dy=self.navigation.offset
        def screen(p):
            return (self.plan_center[0]+dx+(p[0]-(hi[0]+lo[0])/2)*scale,
                    self.plan_center[1]+dy-(p[1]-(hi[1]+lo[1])/2)*scale)
        for shape in background:
            coords = [v for p in points(shape) for v in screen(p)]
            draw=c.create_polygon if shape["shape"]=="polygon" else c.create_oval
            draw(*coords,fill="#e9f0f6",outline="#9bafc2",width=px(1),tags="local-context")
        for i, shape in enumerate(shapes):
            xy = [v for p in points(shape) for v in screen(p)]
            paint = {"fill": "#e1eef7" if not i else "", "width":px(2), "outline": BLUE if not i else accent,
                     "tags": "local-target" if not i else "local-obstacle"}
            if i:
                paint.update(fill=accent,stipple="gray25",width=px(2))
            if shape["shape"] == "polygon":
                c.create_polygon(*xy, **paint)
            else:
                c.create_oval(*xy, **paint)
        if self.navigation.value!=1. or dx or dy:
            # Keep magnified geometry out of the independent Z diagram.
            c.create_rectangle(0,xy_bottom,w,h,fill="#f8fbff",outline="")
            header=c.create_rectangle(0,0,w,px(30),fill="#f8fbff",outline="")
            for item in c.find_all():
                if c.type(item)=="text":
                    c.tag_raise(item,header)
        if h < px(230) or w < px(210):
            c.create_text(w/2, xy_bottom+px(18), width=w-px(12), fill=INK,
                          text=f'{target["ref"]} / {ob["id"]}    {LABELS[row["kind"]]}')
            return
        c.create_line(px(12), xy_bottom, w-px(12), xy_bottom, fill="#dce3e8")
        c.create_text(px(12),xy_bottom+px(8),text="高度区间   /   Z",fill=INK,anchor="nw",font=BOLD)
        c.create_text(w-px(12),xy_bottom+px(8),text="单位 mm",fill=MUTED,anchor="ne")
        z0 = min(ob["z_range_mm"][0], target["z_range_mm"][0])
        z1 = max(ob["z_range_mm"][1], target["z_range_mm"][1])
        def position(value):
            return px(14)+(value-z0)/max(z1-z0,1e-12)*(w-px(28))
        if row.get("z_overlap_mm",0)>0:
            z_left=position(max(ob["z_range_mm"][0],target["z_range_mm"][0]))
            z_right=position(min(ob["z_range_mm"][1],target["z_range_mm"][1]))
            c.create_rectangle(z_left,xy_bottom+px(46),z_right,h-px(10),fill="#ffe2e6" if row["status"]=="fail" else "#dff2ea",
                               outline="",tags="local-overlap")
        for i, (item, label, color) in enumerate(((target, target["ref"], BLUE),(ob,ob["id"],accent))):
            low, high = item["z_range_mm"]
            y = xy_bottom+px(32)+i*(h-xy_bottom-px(32))*.5
            left,right=position(low),position(high)
            c.create_text(px(12), y, text=f'{label}     {low:.3f} – {high:.3f}', fill=color, anchor="nw")
            c.create_rectangle(px(14),y+px(21),w-px(14),y+px(30),fill="#e3ebf5",outline="")
            c.create_rectangle(left,y+px(21),max(left+1,right),y+px(30),fill=color,outline="",tags="local-z")
