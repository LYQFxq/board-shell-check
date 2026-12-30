"""The two bench checks share the selected plan, never the operator's approval."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import os
from tkinter import filedialog, messagebox, ttk

from .core import ValidationError
from .field_check import case_bytes, demo_case, linked_case, read_case
from .field_cli import load_bounded, new_protocol
from .field_pack import export_path, export_temperatures
from .input_guard import check_destination
from .temperature_compare import read_sheet, sheet_bytes
from .ui_precheck import access, button, note
from .ui_theme import AMBER, BLUE, GREEN, MUTED, RED

TABS = {"path": "检查装入", "heat": "温升对照"}


def begin_field(plan, key):
    pg = plan.pg
    if pg.field or pg.busy:
        return
    if pg.stale or pg._draft:
        pg.say("请先确认板图和支点的修改。", AMBER)
        return
    if plan.pending or plan.timer or plan.running:
        pg.say("等本次比较完成后即可检查。", BLUE)
        return
    request, result, goal, demo = plan.request, plan.result, plan.goal, pg.demo_mode
    if result and any(c["goal"] == goal for c in result["choices"]):
        try:
            if request != plan.capture():
                raise ValidationError("输入已变动，请重新比较。")
        except (ValidationError, ValueError) as exc:
            pg.say(str(exc), RED)
            return

        def snapshot():
            case, protocol = linked_case(request, result, goal)
            if demo:
                sample, _ = demo_case(goal, sealed=request[3])
                if sample.identity == case.identity:
                    case = sample
            return case, protocol
        pg.work("读取本档的板框、架高与工况…", snapshot, lambda data: Station(pg, key, *data))
    else:
        Station(pg, key, None, new_protocol(plan.sealed.get()))


def _save(path, content):
    with path.open("xb") as stream:
        stream.write(content)
    return path


def _report(path, data, motion, adopt):
    if motion:
        export_path(data, path, adopt=adopt)
        return path/"装入复查.html"
    export_temperatures(*data, path)
    return path/"温升对照.html"


class Station:
    def __init__(self, pg, key, case, protocol):
        self.pg, self.p, self.root = pg, pg.p, pg.root
        self.case, self.protocol = case, protocol
        self.active, self.panels, self.tabs = None, {}, {}
        p = self.p
        self.page = ttk.Frame(self.root, style="Ground.TFrame")
        self.page.columnconfigure(0, weight=1)
        self.page.rowconfigure(2, weight=1)
        nav = ttk.Frame(self.page, padding=(p(12), p(8)), style="Nav.TFrame")
        nav.grid(row=0, column=0, sticky="ew")
        self.back = button(nav, "返回方案", self.leave, "Nav")
        self.back.pack(side="left")
        ttk.Label(nav, text="合榫", style="Title.TLabel").pack(side="left", padx=(p(12), p(6)))
        ttk.Label(nav, text="试装复查", style="Subtitle.TLabel").pack(side="left")
        self.export_btn = button(nav, "导出报告", self.export, "Action")
        self.open_btn = button(nav, "打开结果", self.open_last, "Nav")
        self.save_btn = button(nav, "另存记录", self.save, "Nav")
        self.load_btn = button(nav, "打开记录", self.load, "Nav")
        self.demo_btn = button(nav, "载入练习", lambda: self.panel.demo(), "Nav")
        self.lid_btn = button(nav, "合盖练习", lambda: self.panel.demo(lid=True), "Nav")
        for btn in (self.export_btn, self.open_btn, self.save_btn, self.load_btn, self.demo_btn):
            btn.pack(side="right", padx=(p(3), 0))
        bar = ttk.Frame(self.page, padding=(p(14), p(7)))
        bar.grid(row=1, column=0, sticky="ew")
        for k, label in TABS.items():
            b = self.tabs[k] = button(bar, label, lambda s=k: self.select(s), "Choice")
            b.pack(side="left", padx=(0, p(6)))
        self.new_btn = button(bar, "新建", lambda: self.panel.new(), "Tint")
        self.new_btn.pack(side="right")
        if case:
            button(bar, "恢复本档", self.restore_original).pack(side="right", padx=p(6))
        self.origin = ttk.Label(bar, style="Strong.TLabel", width=1, anchor="e")
        self.origin.pack(side="left", padx=p(14), fill="x", expand=True)
        self.body = ttk.Frame(self.page)
        self.body.grid(row=2, column=0, sticky="nsew", padx=p(12), pady=(p(10), 0))
        self.status = note(self.page, "", "Status.TLabel")
        self.status.grid(row=3, column=0, sticky="ew", padx=p(16), pady=p(7))
        pg.page.pack_forget()
        pg.field = self
        self.page.pack(fill="both", expand=True)
        self.select(key)

    def select(self, key):
        if self.pg.busy or self.active == key:
            return
        if self.active:
            self.panel.activate(False)
        self.active = key
        if key not in self.panels:
            if key == "path":
                from .ui_insertion import InsertionPanel
                self.panels[key] = InsertionPanel(self)
            else:
                from .ui_temperature import TemperaturePanel
                self.panels[key] = TemperaturePanel(self)
        self.panel = self.panels[key]
        self.panel.activate(True)
        for k, b in self.tabs.items():
            b.state(["selected" if k == key else "!selected"])
        if key == "path":
            self.lid_btn.pack(side="right", padx=(self.p(3), 0), before=self.demo_btn)
        else:
            self.lid_btn.pack_forget()
        self.demo_btn.configure(text="装板练习" if key == "path" else "载入练习")
        self.new_btn.configure(text="新建尺寸" if key == "path" else "新建空表")
        self.load_btn.configure(text="打开装入记录" if key == "path" else "导入 CSV")
        self.save_btn.configure(text="另存输入" if key == "path" else "另存 CSV")
        self.tabs[key].focus_set()
        self.sync()
        self.say(*self.panel.message)

    def restore_original(self):
        if self.permit("恢复进入时的方案"):
            if self.active == "path":
                self.panel.restore(self.case)
            else:
                from .temperature_compare import blank_rows
                self.panel.expected = self.protocol
                self.panel.restore((self.protocol, blank_rows()))

    def say(self, text, color=MUTED):
        self.status.configure(text=str(text).replace("\n", " ")[:180], foreground=color)

    def sync(self):
        panel = self.panels.get(self.active)
        if not panel:
            return
        label, sample = panel.label()
        self.origin.configure(text=("练习数据，非实测　" if sample else "") + label +
                              ("　未保存" if panel.dirty else ""), foreground=AMBER if sample else MUTED)
        access(self.open_btn, bool(panel.last))
        preview = self.active == "path" and panel.ready() and panel.view.after
        self.export_btn.configure(text="导出原状" if preview else "导出报告")
        access(self.export_btn, panel.ready())
        access(self.save_btn, panel.ready())

    def permit(self, action, *, all_tabs=False):
        if self.pg.busy:
            return False
        labels = [TABS[k] for k, panel in self.panels.items()
                  if (all_tabs or self.active == k) and panel.dirty]
        return not labels or messagebox.askokcancel(
            "保留修改", "、".join(labels) + "还有未保存的输入。确定放弃这些修改并" + action + "？",
            default="cancel", parent=self.root)

    def leave(self, *, exiting=False):
        if not self.permit("退出" if exiting else "返回方案", all_tabs=True):
            return False
        for panel in self.panels.values():
            panel.close()
        pg = self.pg
        pg.field = None
        self.page.destroy()
        pg.page.pack(fill="both", expand=True)
        pg.plan.follow[self.active].focus_set()
        pg.sync()
        self.panels.clear()
        self.panel = None
        return True

    def shortcut(self, event):
        if event.keysym == "Escape":
            self.leave()
        elif event.keysym == "s":
            self.save()
        return "break"

    def open_last(self):
        if self.panel.last and not self.pg.busy:
            try:
                os.startfile(self.panel.last)
            except OSError:
                self.say(f"请手动打开 {self.panel.last}", RED)

    def load(self, path=None):
        panel, motion = self.panel, self.active == "path"
        if not self.permit("打开另一份记录"):
            return
        ext = ".json" if motion else ".csv"
        path = path or filedialog.askopenfilename(parent=self.root,
                    title="打开装入或试改输入" if motion else "导入合榫待测表或温升记录",
                    filetypes=[("合榫记录", "*"+ext)])
        if not path:
            return
        if motion:
            reader = lambda: read_case(load_bounded(path, 256000))
        else:
            expected = panel.expected
            reader = lambda: read_sheet(load_bounded(path, 65536), expected=expected)
        self.pg.work("读取记录并核对输入…", reader, panel.restore)

    def save(self, path=None):
        panel, motion = self.panel, self.active == "path"
        if self.pg.busy or not panel.ready():
            return
        ext = ".json" if motion else ".csv"
        path = path or filedialog.asksaveasfilename(parent=self.root, title="另存为新文件，保留原记录",
                    initialfile=("装入输入-" if motion else "温升记录-")+datetime.now().strftime("%H%M%S")+ext,
                    filetypes=[("合榫记录", "*"+ext)], defaultextension=ext)
        if not path:
            return
        data = panel.snapshot()
        dest = Path(path)
        if dest.suffix.lower() != ext:
            self.say("请使用 "+ext+" 记录格式。", RED)
            return
        rev = panel.rev
        def done(saved):
            if rev == panel.rev:
                panel.dirty = False
            panel.tell("已另存 "+saved.name+("。试改只在采用时另出图。" if motion else "。重新导入须再次确认工况。"), GREEN)
            self.sync()
        source = self.pg.source
        def writer():
            check_destination(dest.parent, [source], [dest.name])
            return _save(dest, case_bytes(data) if motion else sheet_bytes(*data))
        self.pg.work("保存输入，保留原文件…", writer, done)

    def export(self, parent=None, *, adopt=False):
        panel, motion = self.panel, self.active == "path"
        if self.pg.busy or not panel.ready() or (adopt and (not motion or not panel.can_adopt())):
            return
        data, rev = panel.snapshot(), panel.rev
        amount = panel.result["selected_mm"] if adopt else None
        parent = parent or filedialog.askdirectory(parent=self.root, mustexist=True,
                    title="另建目录并保存试改及局部 DXF" if adopt else "选择位置，在新目录中保存复查报告")
        if not parent or rev != panel.rev:
            return
        prefix = "试改复查" if adopt else "装入复查" if motion else "温升对照"
        folder = Path(parent)/(prefix+"-"+datetime.now().strftime("%Y%m%d-%H%M%S-%f"))
        try:
            check_destination(folder, [self.pg.source])
        except (ValidationError, ValueError, OSError, TypeError) as exc:
            self.say(str(exc), RED)
            return
        def done(report):
            if rev == panel.rev:
                panel.last, panel.dirty = report, False
                msg = "另存了试改尺寸和局部复查图，原件不变。" if adopt else (
                    "仅导出原状报告和输入，未采用试改。" if motion else "已另存六行记录和对照报告。")
                panel.tell(msg+" 点「打开结果」查看。", GREEN)
                self.sync()
        self.pg.work("导出并独立回读复算…", lambda: _report(folder, data, motion, amount), done)


class Panel:
    """Common revision and report lifecycle. Each tab holds its own mutable draft."""
    def __init__(self, station):
        self.station, self.root, self.p = station, station.root, station.p
        self.frame = ttk.Frame(station.body, padding=self.p(14))
        self._stops = None
        self.frame.rowconfigure(0, weight=1)
        self.frame.columnconfigure(0, weight=1)
        self.last, self.dirty, self.rev = None, False, 0
        self.message = "", MUTED

    def activate(self, show):
        # Rewriting every entry's state on each switch would repaint both
        # sheets. Keep the original focus policy and gate it on the active tab.
        if self._stops is None:
            self.frame.place(relwidth=1, relheight=1)
            self._stops = {}
            token = self.frame.register(self._focus)
            todo = [self.frame]
            while todo:
                widget = todo.pop()
                todo.extend(widget.winfo_children())
                if widget.winfo_class() not in ("TFrame","TLabel","TSeparator") and "takefocus" in widget.keys():
                    self._stops[str(widget)] = str(widget.cget("takefocus"))
                    widget.configure(takefocus=token)
        if show:
            self.frame.tkraise()

    def _focus(self, name):
        if self.station.panel is not self:
            return False
        original = self._stops.get(name, "")
        if original in ("", "0", "1"):
            return original
        return self.root.tk.call(original, name)

    def tell(self, text, color=MUTED):
        self.message = text, color
        if self.station.panels.get(self.station.active) is self:
            self.station.say(text, color)

    def touch(self, dirty):
        self.rev += 1
        self.last, self.dirty = None, dirty
        self.station.sync()
