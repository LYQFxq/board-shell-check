"""Edit measured obstacles, inspect both stages and explicitly adopt at most one end trim."""
from __future__ import annotations

from dataclasses import replace
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import ttk, messagebox

from .core import ValidationError
from .field_check import demo_case, demo_lid_case, evaluate
from .field_report import missing_text, mm, PATH_STATUS
from .insertion import FACES, GROUPS, trial_trim
from .prescreen import um
from .ui_field import Panel
from .ui_insertion_view import MotionView
from .ui_lifetime import watch
from .ui_precheck import access, button, gridbox, note, short
from .ui_theme import AMBER, BLUE, GREEN, INK, MUTED, RED


def _calculate(queue, case, amount):
    try:
        result = evaluate(case, amount)
        n = result["selected_mm"]
        preview = trial_trim(case.scene, case.limit, n) if n is not None else None
        queue.put((result, preview, None))
    except Exception as exc:
        queue.put((None, None, str(exc) or "请核对尺寸。"))


class InsertionPanel(Panel):
    def __init__(self, station):
        super().__init__(station)
        self.result = self.case = self.alternative = None
        self.timer = self.poll_id = self.running = self.pending = None
        self.muted = True
        p = self.p
        left = ttk.Frame(self.frame)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, p(14)))
        self.view = MotionView(self, left)
        ttk.Separator(self.frame, orient="vertical").grid(row=0, column=1, sticky="ns")
        right = ttk.Frame(self.frame)
        right.grid(row=0, column=2, sticky="nsew", padx=(p(14), 0))
        right.columnconfigure(0, weight=1, minsize=p(374))
        right.rowconfigure(4, weight=1)
        def line(i, pady=6):
            row = ttk.Frame(right)
            row.grid(row=i, column=0, sticky="ew", pady=(p(pady), 0))
            return row
        self.head = note(right, "", "Subhead.TLabel")
        self.head.grid(row=0, column=0, sticky="ew")
        self.dims = note(right)
        self.dims.grid(row=1, column=0, sticky="ew", pady=(p(5), 0))
        info = line(2)
        self.stroke, self.amount = tk.StringVar(self.root), tk.StringVar(self.root)
        ttk.Label(info, text="垂直行程 mm").pack(side="left")
        self.stroke_input = ttk.Entry(info, textvariable=self.stroke, width=8)
        self.stroke_input.pack(side="left", padx=p(8))
        self.cover = note(info)
        self.cover.pack(side="left", fill="x", expand=True)
        actions = line(3, 10)
        ttk.Label(actions, text="已登记的障碍", style="Section.TLabel").pack(side="left")
        self.remove = button(actions, "删除", self.delete)
        self.edit = button(actions, "编辑", lambda: self.box(True), "Tint")
        self.add = button(actions, "添加", lambda: self.box(False), "Tint")
        for b in (self.add, self.edit, self.remove):
            b.pack(side="right", padx=(p(5), 0))
        table = ttk.Frame(right)
        table.grid(row=4, column=0, sticky="nsew", pady=(p(6), p(4)))
        self.grid = gridbox(table, p, (("name", "名称", 106, True), ("type", "归属", 104, False),
                                       ("size", "长 × 宽 × 高  mm", 150, True)), 3)
        self.grid.bind("<<TreeviewSelect>>", self.pick)
        self.grid.bind("<Double-Button-1>", lambda _: self.box(True))
        self.grid.bind("<Return>", lambda _: self.box(True))
        self.position = note(right)
        self.position.grid(row=5, column=0, sticky="ew")
        checks = line(6, 4)
        self.checks, self.check_btns = {}, []
        ttk.Label(checks, text="已核全", style="Strong.TLabel").pack(side="left")
        for key, label in (("board", "随板件"), ("fixed", "固定件"), ("lid", "随盖件")):
            v = self.checks[key] = tk.BooleanVar(self.root, False)
            w = ttk.Checkbutton(checks, variable=v, text=label)
            w.pack(side="left", padx=(p(9), 0))
            self.check_btns.append(w)
            watch(self.frame, v, self.changed)
        self.missing = note(right)
        self.missing.grid(row=7, column=0, sticky="ew", pady=(p(4),p(8)))
        ttk.Separator(right).grid(row=8, column=0, sticky="ew")
        grant = line(9, 9)
        ttk.Label(grant, text="局部退让", style="Section.TLabel").pack(side="left")
        self.allow = button(grant, "设可改端", self.limit_dialog, "Tint")
        self.allow.pack(side="right")
        self.lock = button(grant, "锁定", lambda: self.set_limit(None))
        self.lock.pack(side="right", padx=p(4))
        self.grant = note(right)
        self.grant.grid(row=10, column=0, sticky="ew", pady=(p(5), 0))
        trial = line(11)
        ttk.Label(trial, text="缩短 mm").pack(side="left")
        self.amount_input = ttk.Entry(trial, textvariable=self.amount, width=7)
        self.amount_input.pack(side="left", padx=p(6))
        self.preview = button(trial, "看试改", self.switch, "Tint")
        self.preview.pack(side="right")
        self.suggestion = note(trial)
        self.suggestion.pack(side="left", fill="x", expand=True)
        bottom = line(12, 8)
        self.adopt_btn = button(bottom, "采用试改并出图", self.adopt, "Action")
        self.adopt_btn.pack(side="right")
        self.advice = note(bottom, "", "Strong.TLabel")
        self.advice.pack(side="left", fill="x", expand=True, padx=(0, p(6)))
        watch(self.frame, self.stroke, self.changed)
        watch(self.frame, self.amount, lambda *_: self.changed(trial=True))
        self.restore(station.case)

    def label(self):
        if not self.case:
            return "独立复查　尚无装入尺寸", False
        return short(self.case.title, 19)+"　"+self.case.identity, self.case.sample

    def ready(self):
        return self.result is not None

    def snapshot(self):
        return self.valid_case

    def restore(self, case, *, dirty=False, reset=True, select=0):
        self.muted = True
        self.case = case
        if reset:
            self.view.reset()
        self.grid.delete(*self.grid.get_children())
        self.amount.set("")
        s = case.scene if case else None
        self.stroke.set(f"{s.stroke:g}" if s else "")
        for key, var in self.checks.items():
            var.set(bool(s and key in s.checked))
        if s:
            x, y = zip(*s.outline)
            self.dims.configure(text=f"板框 {max(x)-min(x):g} × {max(y)-min(y):g}　板厚 {s.thickness:g}　"
                                     f"架高 {s.height:g}　内高 {s.inner:g} mm")
            self.cover.configure(text=f"预留 {s.clearance:g} mm")
            for i, part in enumerate(s.boxes):
                self.grid.insert("", "end", iid=str(i), values=(short(part.name, 11), GROUPS[part.group],
                                 f"{part.dx:g} × {part.dy:g} × {part.dz:g}"))
            if s.boxes:
                self.grid.selection_set(str(min(select, len(s.boxes)-1)))
                self.grid.see(self.grid.selection()[0])
        else:
            self.dims.configure(text="可单独量尺寸，也可选定一档方案后再来检查。")
            self.cover.configure(text="")
        access(self.amount_input, bool(case and case.limit))
        self.muted = False
        self.changed(dirty=dirty, fast=True)

    def inspector(self):
        after = self.view.after
        s = self.case.scene if self.case else None
        limit = self.case.limit if self.case else None
        self.grid.heading("size", text="试改长宽高  mm" if after else "长 × 宽 × 高  mm")
        label = "全部锁定。可选一处固定件或随盖件，只试改一端。"
        if limit:
            index, old = next((i, b) for i, b in enumerate(s.boxes) if b.name == limit.name)
            current = self.alternative.boxes[index] if after else old
            self.grid.set(str(index), "size", f"{current.dx:g} × {current.dy:g} × {current.dz:g}")
            label = f"{short(old.name, 14)}　{FACES[limit.face]}　"
            if after:
                axis = "d"+limit.face[0]
                label += f"原长 {getattr(old,axis):g} → 试改 {getattr(current,axis):g} mm"
            else:
                label += f"最多退 {limit.max_mm:g}　至少留 {limit.keep_mm:g} mm"
        self.grant.configure(text=label, foreground=BLUE if after else MUTED)
        access(self.allow, bool(s and not after and any(b.group!="board" for b in s.boxes)))
        access(self.lock, bool(limit and not after))
        for widget in (self.stroke_input, self.add, *self.check_btns):
            access(widget, bool(s and not after))
        self.pick()

    def pick(self, *_):
        row = self.selected()
        for w in (self.edit, self.remove):
            access(w, row is not None and not self.view.after)
        if row is None:
            text = "按装好后的最小 X、Y、Z 登记位置。"
        else:
            box = (self.alternative if self.view.after else self.case.scene).boxes[row]
            text = (f"{short(box.name, 12)}　最小 XYZ  {box.x:g}, {box.y:g}, {box.z:g} mm　"
                    f"{short(box.source, 12) or '待补来源'}")
        self.position.configure(text=text)

    def selected(self):
        sel = self.grid.selection()
        return int(sel[0]) if sel else None

    def changed(self, *_, dirty=True, trial=False, fast=False):
        if self.muted:
            return
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.result = self.alternative = self.pending = None
        self.touch(self.dirty if trial else dirty)
        self.preview.configure(text="看试改")
        access(self.preview, False)
        access(self.adopt_btn, False)
        self.advice.configure(text="")
        self.missing.configure(text="")
        self.suggestion.configure(text="")
        self.view.show(self.case.scene if self.case else None, None, None,
                       empty="正在核对本次输入…" if self.case else "")
        self.inspector()
        if not self.case:
            self.head.configure(text="等待尺寸", foreground=INK)
            self.tell("点「新建尺寸」量矩形板或沿用已载入的板框。练习数据与本地工程分开。")
            return
        self.head.configure(text="核对装板与合盖…", foreground=BLUE)
        self.tell("核对中。")
        if fast:
            self.calculate()
        else:
            self.timer = self.root.after(125, self.calculate)

    def capture(self):
        stroke = um(self.stroke.get(), "行程", positive=True)/1000
        checked = tuple(k for k, v in self.checks.items() if v.get())
        return replace(self.case, scene=replace(self.case.scene, stroke=stroke, checked=checked))

    def calculate(self):
        self.timer = None
        try:
            case = self.capture()
            amount = um(self.amount.get(), "缩短量", positive=True)/1000 if self.amount.get().strip() else None
        except (ValueError, ValidationError) as err:
            self.fail(str(err))
            return
        self.pending = self.rev, case, amount
        if not self.running:
            self.start()

    def start(self):
        rev, case, amount = self.pending
        self.pending = None
        queue = SimpleQueue()
        self.running = rev, case, queue
        try:
            Thread(target=_calculate, args=(queue, case, amount), daemon=True,
                   name="hesun-path").start()
        except RuntimeError:
            self.running = None
            self.fail("计算未启动，请重试。")
            return
        self.poll_id = self.root.after(18, self.poll)

    def poll(self):
        rev, case, queue = self.running
        try:
            result, alternative, err = queue.get_nowait()
        except Empty:
            self.poll_id = self.root.after(22, self.poll)
            return
        self.running = self.poll_id = None
        if rev == self.rev:
            if err:
                self.fail(err)
            else:
                self.valid_case = case
                self.result, self.alternative = result, alternative
                self.render(False)
                self.station.sync()
        if self.pending:
            self.start()

    def fail(self, text):
        self.head.configure(text="输入需核对", foreground=RED)
        self.missing.configure(text=text, foreground=RED)
        self.view.show(self.case.scene, None, None, empty="请先修正输入，旧结论已撤下。")
        self.tell(text, RED)

    def render(self, after):
        r, case = self.result, self.valid_case
        s = case.scene
        data = r["after" if after else "before"]
        self.view.show(s, self.alternative if after else s, data, after=after, keep=self.view.scene is not None)
        self.inspector()
        status = data["status"]
        title = PATH_STATUS[status]
        if status=="blocked" and data["final_clear"]:
            title = "终点净距够，途中仍受阻"
        self.head.configure(text=("试改后　" if after else "")+title,
                            foreground={"clear": GREEN, "blocked": RED, "pending": AMBER}[status])
        miss = missing_text(data)
        if miss:
            refs = []
            if "top" in data["missing"]:
                refs.append(f"板上 {s.top_mm:g}")
            if "rear" in data["missing"]:
                refs.append(f"板背 {s.rear_mm:g}")
            extra = "。应对应"+"、".join(refs)+" mm" if refs else ""
            self.missing.configure(text="待补　"+short(miss, 67)+extra, foreground=AMBER)
        else:
            self.missing.configure(text="仅核对已列物体。未登记处、斜插和弹性变形需另查。", foreground=MUTED)
        num = r["suggested_mm"]
        self.suggestion.configure(text=(f"最少 {num:g} mm" if num is not None else ""))
        access(self.preview, bool(self.alternative))
        self.preview.configure(text="看改前" if after else "看试改")
        access(self.adopt_btn, self.can_adopt())
        message, color = "原件保持不变", MUTED
        if r["after"]:
            clear = r["after"]["status"] == "clear"
            message = f'退 {r["selected_mm"]:g} mm　'+("可通过" if clear else "仍受阻")
            color = GREEN if clear else RED
        elif case.limit and not miss and status == "blocked":
            message, color = "该端退让仍不足", RED
        elif miss:
            message, color = "先补齐记录", AMBER
        self.advice.configure(text=message, foreground=color)
        if after:
            self.tell("预览中。点「看改前」可编辑原尺寸。采用后仅另存局部复查图，强度、壁厚与加工偏差须另查。", AMBER)
        else:
            reminder = " ".join(case.notes)
            self.tell(reminder or ("装板受阻时，合盖按板已到位单独复查。可拖动行程查看前后位置。"
                                   if status=="blocked" else "零间隙视作接触。请按现场资料核实三组障碍，空组也需确认。"),
                      AMBER if reminder else MUTED)

    def switch(self):
        if self.result and self.alternative:
            self.render(not self.view.after)
            self.station.sync()

    def can_adopt(self):
        if not self.result or not self.view.after or not self.result["after"]:
            return False
        before = self.result["before"]
        return (before["status"] == "blocked" and not before["missing"] and
                self.result["after"]["status"] == "clear")

    def adopt(self):
        if not self.can_adopt():
            return
        limit = self.case.limit
        if messagebox.askokcancel("另存局部复查图",
                f"只缩短 {limit.name} 的 {FACES[limit.face]} {mm(self.result['selected_mm'])} mm。\n"
                "另存输入、复算报告与局部 DXF。请复核强度和工艺后再处理实物。",
                parent=self.root, default="cancel"):
            self.station.export(adopt=True)

    def close(self):
        self.view.close()
        for job in (self.timer, self.poll_id):
            if job is not None:
                self.root.after_cancel(job)

    def demo(self, *, lid=False):
        if self.station.permit("载入合盖练习" if lid else "载入装板练习"):
            self.restore(demo_lid_case() if lid else demo_case()[0])

    def new(self):
        from .ui_obstacle_form import new_case
        if self.station.permit("另建尺寸"):
            new_case(self)

    def box(self, editing):
        from .ui_obstacle_form import edit_box
        idx = self.selected() if editing else None
        if self.case and not self.view.after and (idx is not None or not editing):
            edit_box(self, idx)

    def limit_dialog(self):
        from .ui_obstacle_form import choose_limit
        choose_limit(self)

    def set_limit(self, limit):
        self.change(lambda c: replace(c, limit=limit), self.selected() or 0)

    def change(self, change, select=0):
        try:
            case = change(self.capture())
        except (ValueError, ValidationError) as err:
            self.tell(str(err), RED)
            return
        self.restore(case, dirty=True, reset=False, select=select)

    def delete(self):
        i = self.selected()
        if i is None:
            return
        obj = self.case.scene.boxes[i]
        if messagebox.askokcancel("移除障碍", f"从本次复查移除 {obj.name}？原工程不变。",
                                  parent=self.root, default="cancel"):
            self.change(lambda c: revise_box(c, i, None), i)


def revise_box(case, index, new):
    s = case.scene
    boxes = list(s.boxes)
    touched = set()
    limit = case.limit
    if index is not None:
        old = boxes.pop(index)
        touched.add(old.group)
        if limit and old.name == limit.name:
            limit = None
    if new:
        boxes.insert(len(boxes) if index is None else index, new)
        touched.add(new.group)
    checked = tuple(k for k in s.checked if k not in touched)
    return replace(case, limit=limit, scene=replace(s, boxes=tuple(boxes), checked=checked))
