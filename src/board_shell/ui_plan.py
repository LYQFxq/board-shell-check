"""Extension of the native precheck sheet. Project data stay read-only during trials."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import ttk

from .assembly_choices import GOALS, plan_job
from .core import ValidationError
from .joint_plan import Travel
from .plan_report import AXIS, STATUS, move_text, reasons
from .prescreen import um
from .ui_precheck import access, button, gridbox, note
from .ui_theme import AMBER, BLUE, GREEN, INK, MUTED, RED


def _calculate(out, request):
    job, moves, other, sealed = request
    try:
        data = plan_job(job, moves, other_height=other, sealed=sealed)
    except Exception as exc:
        out.put((False, str(exc) or "请检查支点方向与尺寸。"))
    else:
        out.put((True, data))


def _run_export(path, request, goal):
    from .plan_pack import export_plan
    job, moves, other, sealed = request
    result = export_plan(job, moves, path, other_height=other, goal=goal, sealed=sealed)
    return path/"方案对比.html", result


class PlanPanel:
    def __init__(self, pg):
        from .ui_plan_view import PlanView
        self.pg, self.p = pg, pg.p
        p = pg.p
        self.revision = 0
        self.pending = self.running = self.timer = self.poll_id = None
        self.job = self.request = self.result = None
        self.goal = "margin"
        self.muted = False
        self.frame = ttk.Frame(pg.page, padding=p(14))
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(0, weight=1)
        left = ttk.Frame(self.frame)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, p(12)))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        self.view = PlanView(self, left)
        table = ttk.Frame(left)
        table.grid(row=3, column=0, sticky="ew", pady=(p(8), 0))
        self.grid = gridbox(table, p, (
            ("goal", "选法", 98, False), ("moves", "支点移动 mm", 132, True),
            ("height", "架高", 70, False), ("sink", "裸片", 70, False),
            ("top", "顶隙 / 底隙", 110, True), ("reserve", "余量", 92, False)), 3)
        self.grid.bind("<<TreeviewSelect>>", self.pick)
        follow = ttk.Frame(left)
        follow.grid(row=4, column=0, sticky="ew", pady=(p(8), 0))
        self.follow = {}
        for key, label in (("heat", "温升对照"), ("path", "检查装入")):
            action = button(follow, label, lambda k=key: self.bench(k), "Tint")
            action.pack(side="right", padx=(p(6), 0))
            self.follow[key] = action
        self.detail = note(follow, "", "Strong.TLabel")
        self.detail.pack(side="left", fill="x", expand=True)

        ttk.Separator(self.frame, orient="vertical").grid(row=0, column=1, sticky="ns")
        right = ttk.Frame(self.frame, width=p(326))
        right.grid(row=0, column=2, sticky="nsew", padx=(p(14), 0))
        right.columnconfigure(0, weight=1, minsize=p(317))
        right.rowconfigure(7, weight=1)
        head = ttk.Frame(right)
        head.grid(row=0, column=0, sticky="ew")
        ttk.Label(head, text="允许移动的支点", style="Section.TLabel").pack(side="left")
        button(head, "改支点", lambda: pg.select(0), "Tint").pack(side="right")
        rows = ttk.Frame(right)
        rows.grid(row=1, column=0, sticky="ew", pady=(p(6), p(8)))
        self.refs, self.directions, self.lengths, self.controls = [], [], [], []
        for i, label in enumerate(("自由支点", "方向", "最大行程 mm")):
            rows.columnconfigure(i, weight=1)
            ttk.Label(rows, text=label, style="Muted.TLabel").grid(row=0, column=i, sticky="w")
        for i in range(2):
            ref, direction, length = [tk.StringVar(pg.root, value=v) for v in ("固定", "向下", "2")]
            combo = ttk.Combobox(rows, textvariable=ref, state="readonly", width=6, values=["固定"])
            axis = ttk.Combobox(rows, textvariable=direction, state="readonly", width=6,
                                values=list(AXIS.values()))
            distance = ttk.Entry(rows, textvariable=length, width=8)
            for col, w in enumerate((combo, axis, distance)):
                w.grid(row=i+1, column=col, sticky="ew", padx=(0, p(6) if col<2 else 0), pady=p(2))
            self.refs.append(ref)
            self.directions.append(direction)
            self.lengths.append(length)
            self.controls.append((combo, axis, distance))
        self.can_swap = tk.BooleanVar(pg.root, False)
        self.other = tk.StringVar(pg.root)
        self.sealed = tk.BooleanVar(pg.root, False)
        swap = ttk.Frame(right)
        swap.grid(row=2, column=0, sticky="ew")
        ttk.Checkbutton(swap, text="可换片", variable=self.can_swap).pack(side="left")
        self.other_entry = ttk.Entry(swap, textvariable=self.other, width=7)
        self.other_entry.pack(side="right")
        ttk.Label(swap, text="其他最高件 mm", style="Muted.TLabel").pack(side="right", padx=p(6))
        self.bounds = note(right)
        self.bounds.grid(row=3, column=0, sticky="ew", pady=(p(6), p(8)))
        heat_row = ttk.Frame(right)
        heat_row.grid(row=4, column=0, sticky="ew")
        ttk.Label(heat_row, text="散热核对", style="Section.TLabel").pack(side="left")
        ttk.Checkbutton(heat_row, text="密闭盒", variable=self.sealed).pack(side="left", padx=p(8))
        button(heat_row, "改工况", lambda: self.edit(True), "Tint").pack(side="right")
        self.air = note(right)
        self.air.grid(row=5, column=0, sticky="ew", pady=(p(6), p(8)))
        self.notice = note(right, "", "Strong.TLabel")
        self.notice.grid(row=6, column=0, sticky="ew", pady=(p(6), p(4)))
        self.advice = note(right)
        self.advice.grid(row=7, column=0, sticky="new")
        actions = ttk.Frame(right)
        actions.grid(row=8, column=0, sticky="ew", pady=(p(6), 0))
        button(actions, "改尺寸与库存", lambda: self.edit(False), "Tint").pack(side="left")
        self.calculate = button(actions, "重新比较", self.compare, "Action")
        self.calculate.pack(side="right")
        for v in (*self.refs, *self.directions, *self.lengths, self.can_swap, self.other, self.sealed):
            v.trace_add("write", self.on_option)
        self._enable()

    def bench(self, key):
        from .ui_field import begin_field
        begin_field(self, key)

    def edit(self, heat):
        self.pg.select(1)
        self.pg.cal.show_heat(heat)

    def _enable(self):
        for ref, (_, axis, length) in zip(self.refs, self.controls):
            access(axis, ref.get() != "固定")
            access(length, ref.get() != "固定")
        access(self.other_entry, self.can_swap.get())

    def configure_board(self, demo=False):
        self.muted = True
        try:
            self.goal = "margin"
            for i in range(2):
                self.refs[i].set("S2" if demo and not i else "固定")
                self.directions[i].set("向下")
                self.lengths[i].set("4" if demo and not i else "2")
            self.can_swap.set(demo)
            self.other.set("16.6" if demo else "")
            self.sealed.set(False)
            self.view.reset()
        finally:
            self.muted = False
        self._enable()

    def on_option(self, *_):
        if self.muted or self.pg.changing:
            return
        self.pg.last = None
        self._enable()
        self.invalidate(reference=True)
        self.pg.sync()

    def capture(self):
        job = self.pg.job()
        if not job.plate or not job.spots:
            raise ValidationError("先打开板背避让，载入板图并设置支点。")
        by_name = {v: k for k, v in AXIS.items()}
        moves = tuple(Travel(ref.get(), by_name[axis.get()], um(d.get(), "行程", positive=True)/1000)
                      for ref, axis, d in zip(self.refs, self.directions, self.lengths)
                      if ref.get() != "固定")
        other = self.other.get().strip() if self.can_swap.get() else None
        if other is not None:
            um(other, "换片前请补其他最高件")
            if not job.dims.get("stack", "").strip():
                raise ValidationError("允许换片时请先填原组件总高和库存。")
        return job, moves, other, self.sealed.get()

    def clear(self, reference=False):
        self.result = self.request = self.job = None
        self.grid.delete(*self.grid.get_children())
        self.detail.configure(text="选择一行，查看支点位置与上下余量。")
        self.air.configure(text="等待工况数据", foreground=MUTED)
        self.bounds.configure(text="仅选择确实允许移动的支点。位置按板正面判断。")
        if reference and self.view.job:
            self.view.original()
            self.detail.configure(text="当前仅显示原板，请检查输入。比较完成后才可导出。")
        else:
            self.view.clear()

    def suspend(self):
        self.revision += 1
        if self.timer is not None:
            self.pg.root.after_cancel(self.timer)
            self.timer = None
        self.pending = None
        self.view.suspend()

    def shutdown(self):
        self.suspend()
        if self.poll_id is not None:
            self.pg.root.after_cancel(self.poll_id)
            self.poll_id = None

    def invalidate(self, reference=False):
        active = self.pg.tab == 4 and self.pg.app.quick_page is self.pg
        if not active and not (self.timer or self.running or self.result or self.view.job):
            return
        self.suspend()
        self.clear(active and reference)
        if active:
            self.render()

    def render(self):
        options = ["固定"] + [s.ref for s in self.pg.spots if not s.mounted]
        self.muted = True
        for ref, (box, _, _) in zip(self.refs, self.controls):
            box.configure(values=options)
            if ref.get() not in options:
                ref.set("固定")
        self.muted = False
        self._enable()
        if self.pg.stale:
            self.notice.configure(text="读取失败，重新确认原数据", foreground=RED)
            self.advice.configure(text="恢复原记录或重新打开，再比较。")
            return
        if not self.pg.plate or not self.pg.spots:
            self.notice.configure(text="还没有可比较的支点", foreground=INK)
            self.advice.configure(text="从板背避让放置支点，或打开一份预检记录。")
            self.view.empty()
            return
        if self.result and self.request:
            self.show_choice()
            return
        self.notice.configure(text="正在核对输入…", foreground=BLUE)
        self.advice.configure(text="调整尺寸后自动比较。")
        if self.timer is not None:
            self.pg.root.after_cancel(self.timer)
        self.timer = self.pg.root.after(120, self.compare)

    def compare(self):
        if self.pg.tab != 4 or self.pg.busy or self.pg.stale:
            return
        self.suspend()
        self.pg.last = None
        self.clear(reference=True)
        self.pg.sync()
        try:
            request = self.capture()
        except (ValueError, ValidationError) as exc:
            self.notice.configure(text="请补齐比较条件", foreground=RED)
            self.advice.configure(text=str(exc))
            self.pg.say(str(exc), RED)
            return
        self.notice.configure(text="核对移动范围与库存…", foreground=BLUE)
        self.advice.configure(text="可继续修改输入，结果只取最近一次。")
        self.pending = (self.revision, request)
        if not self.running:
            self._begin()

    def _begin(self):
        revision, req = self.pending
        self.pending = None
        out = SimpleQueue()
        try:
            Thread(target=_calculate, args=(out, req), daemon=True, name="hesun-options").start()
        except RuntimeError:
            self.notice.configure(text="未启动计算，请重试", foreground=RED)
            self.advice.configure(text="请稍后点「重新比较」，已有输入会保留。")
            self.pg.say("后台计算未启动，未生成方案。", RED)
            return
        self.running = revision, req, out
        self.poll_id = self.pg.root.after(16, self._poll)

    def _poll(self):
        self.poll_id = None
        revision, req, out = self.running
        try:
            ok, data = out.get_nowait()
        except Empty:
            self.poll_id = self.pg.root.after(16, self._poll)
            return
        self.running = None
        if revision == self.revision and self.pg.tab == 4 and not self.pg.stale:
            if ok:
                self.display(req, data)
            else:
                self.notice.configure(text="请修改条件再比较", foreground=RED)
                self.advice.configure(text=data)
                self.pg.say(data, RED)
            self.pg.sync()
        if self.pending:
            self._begin()

    def display(self, req, data):
        self.request, self.job, self.result = req, req[0], data
        for c in data["choices"]:
            label = GOALS[c["goal"]]
            sink = "沿用" if c["sink_mm"] is None else f'{c["sink_mm"]:g}'
            row = (label, move_text(c), f'{c["height_mm"]:g}', sink,
                   f'{c["top_mm"]:g} / {c["bottom_mm"]:g}', f'{c["weakest_mm"]:+.4f}')
            self.grid.insert("", "end", iid=c["goal"], values=row)
        if data["choices"]:
            self.grid.selection_set(self.goal)
            self.grid.focus(self.goal)
        axial, points = data["axial"], data["positions"]
        text = f'平面可用 {points["usable"]} / {points["tested"]} 组'
        if axial:
            text += f'　高度可用 {axial["usable"]} / {axial["combinations"]} 组'
        self.bounds.configure(text=text)
        heat = data["heat"]
        v = heat["nominal"]
        if v:
            lines = [f'{v["power_w"]:g} W　需 {v["required_m3h"]:.3f} m³/h']
            if v["status"] == "unknown":
                lines.append("待量装机有效风量")
            else:
                lines[0] += f'　给定 {v["measured_m3h"]:g}'
                diff = v["margin_m3h"]
                lines.append(f'当前{"缺" if diff < 0 else "余"} {abs(diff):.3f}')
                double = heat["doubled"]
                if double:
                    gap = double["margin_m3h"]
                    lines[-1] += f'　功耗翻倍{"缺" if gap < 0 else "余"} {abs(gap):.3f} m³/h'
            self.air.configure(text="\n".join(lines), foreground=RED if v["status"] == "short" else INK)
        else:
            self.air.configure(text="密闭盒需实测热路径" if req[3] else "还未提供通风工况", foreground=AMBER)
        color = {"blocked": RED, "measure": AMBER, "trial_only": GREEN}[data["status"]]
        self.notice.configure(text=STATUS[data["status"]], foreground=color)
        notes = reasons(data)
        self.advice.configure(text="".join(notes[:3]) if notes else
                              "导出后用纸样和量块试装。散热片高度只表示空间，换片后需复测风量与温升。")
        title = "演示数据，工况为假设。" if self.pg.demo_mode else "仅预检已知投影与高度。"
        self.pg.say(title + ("".join(notes) if notes else
                    "选择方案后导出。原板与输入不变，改装件不沿用旧风量和测温记录。"), color)
        self.show_choice()

    def pick(self, _=None):
        selected = self.grid.selection()
        if not self.result or not selected or self.goal == selected[0]:
            return
        self.goal = selected[0]
        self.view.before = False
        self.pg.last = None
        self.show_choice()
        self.pg.sync()

    def show_choice(self):
        item = next((c for c in self.result["choices"] if c["goal"] == self.goal), None)
        if item:
            sink = "维持原组件" if item["sink_mm"] is None else f'裸片 {item["sink_mm"]:g} mm'
            self.detail.configure(text=f'{sink}　总高 {item["stack_mm"]:g} mm　'
                                  f'最紧处 {item["limited_by"]}　余量 {item["weakest_mm"]:+.4f} mm')
        else:
            current = self.result["current"]
            flagged = [r for r in current if not r["projection_clear"] or r["pending"]]
            self.detail.configure(text="　".join(f'{r["support"]} 靠近 {r["nearest"]}' for r in flagged[:2])
                                  or "支点平面可行，请核对右侧高度和散热条件。")
        self.view.update(self.job, item)

    def exporter(self, parent):
        if not self.result or self.request != self.capture():
            raise ValidationError("输入已变动，请重新比较。")
        request, goal = self.request, self.goal
        name = "合榫试装-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        return lambda: _run_export(Path(parent)/name, request, goal)

    def exported(self, pair):
        self.pg.last, result = pair
        if result["can_export_gauge"]:
            self.pg.say("本档试片、两种量块和空白复测表已导出。点「打开结果」核对尺寸。", GREEN)
        else:
            self.pg.say("已保留对比报告，未生成打印件。" + "".join(reasons(result)), AMBER)
