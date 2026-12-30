"""Small local editors. Keep the values and the correction in the same modal form."""
from __future__ import annotations

import tkinter as tk
from tkinter import simpledialog, ttk

from .core import ValidationError
from .field_check import case_bytes, manual_case
from .insertion import Box, FACES, GROUPS, Limit, trial_trim
from .prescreen import um
from .ui_precheck import button
from .ui_theme import RED


class Form(simpledialog.Dialog):
    def __init__(self, pane, title, caption, fields, parse):
        self.p, self.caption, self.fields, self.parse = pane.p, caption, fields, parse
        self.inputs, self.edits = {}, {}
        super().__init__(pane.root, title=title)

    def body(self, master):
        p = self.p
        grid = ttk.Frame(master, padding=p(12))
        grid.pack(fill="both", expand=True)
        ttk.Label(grid, text=self.caption, style="Muted.TLabel", wraplength=p(402),
                  justify="left").grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, p(8)))
        for i, (key, label, value, *options) in enumerate(self.fields, 1):
            v = self.inputs[key] = tk.StringVar(self, value=value)
            ttk.Label(grid, text=label).grid(row=i, column=0, sticky="w", padx=(0, p(14)))
            if options:
                w = ttk.Combobox(grid, textvariable=v, state="readonly", width=24, values=options[0])
            else:
                w = ttk.Entry(grid, textvariable=v, width=24)
            w.grid(row=i, column=1, sticky="ew", pady=p(2))
            self.edits[key] = w
        grid.columnconfigure(1, weight=1)
        if "shape" in self.edits:
            def source(*_):
                for k in ("width", "depth"):
                    self.edits[k].state(["disabled" if self.inputs["shape"].get()=="沿用当前板框" else "!disabled"])
            self.edits["shape"].bind("<<ComboboxSelected>>", source)
            source()
        self.error = ttk.Label(grid, text="", foreground=RED, wraplength=p(396), width=1)
        self.error.grid(row=len(self.fields)+1, column=0, columnspan=2, sticky="ew", pady=(p(6), 0))
        return next(iter(self.edits.values()))

    def destroy(self):
        # Child widgets refer back to the dialog. Release their Tk variables
        # here, before a calculation thread can become the cyclic collector.
        super().destroy()
        self.inputs.clear()
        self.edits.clear()
        self.error = self.parse = None

    def buttonbox(self):
        bar = ttk.Frame(self, padding=(self.p(10), self.p(5)))
        bar.pack(fill="x")
        button(bar, "确定", self.ok, "Action").pack(side="right")
        button(bar, "取消", self.cancel).pack(side="right", padx=self.p(7))
        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

    def validate(self):
        try:
            self.result = self.parse({k: v.get().strip() for k, v in self.inputs.items()})
            return True
        except (ValueError, ValidationError) as exc:
            self.error.configure(text=str(exc))
            return False


def _mm(values, key, label, *, signed=False, zero=False):
    return um(values[key], label, signed=signed, positive=not (zero or signed))/1000


def new_case(pane):
    pg = pane.station.pg
    plate = pg.plate if not pg.demo_mode else None
    schema = [("title", "样机或外壳编号", "" if pg.demo_mode else pg.shell.get().strip())]
    if plate:
        schema.append(("shape", "板框来源", "沿用当前板框", ["沿用当前板框", "手量矩形板"]))
    schema += [("width", "板宽 X", ""), ("depth", "板深 Y", ""), ("height", "内底到板底", ""),
               ("thickness", "板厚", ""), ("inner", "内底到盖内平面", ""), ("clearance", "所需净距", "")]
    def parse(d):
        if not d["title"] or len(d["title"])>64 or not d["title"].isprintable():
            raise ValidationError("编号请填 1 至 64 个可显示字符。")
        selected = plate if d.get("shape")=="沿用当前板框" else None
        dims = {k: None if selected and k in ("width", "depth") else _mm(d, k, label, zero=k=="clearance")
                for k, label, *_ in schema if k not in ("title", "shape")}
        return dict(title=d["title"], plate=selected, **dims)
    dialog = Form(pane, "新建装入复查", "输入就位尺寸，单位 mm。矩形板左下角为原点。"
                  "沿用板框时保留板图原坐标。独立检查不会改动选中的方案。", schema, parse)
    if dialog.result:
        params = dialog.result
        pg.work("核对板框与就位尺寸…", lambda: manual_case(**params), lambda c: pane.restore(c, dirty=True))


def edit_box(pane, index):
    from .ui_insertion import revise_box
    try:
        case = pane.capture()
    except (ValidationError, ValueError) as err:
        pane.tell(str(err), RED)
        return
    old = case.scene.boxes[index] if index is not None else None
    fields = [("name", "名称", old.name if old else ""),
              ("group", "随谁运动", GROUPS[old.group if old else "fixed"], list(GROUPS.values()))]
    for key, label in (("x", "最小 X"), ("y", "最小 Y"), ("z", "最小 Z"),
                       ("dx", "沿 X 长"), ("dy", "沿 Y 宽"), ("dz", "沿 Z 高")):
        fields.append((key, label, f"{getattr(old,key):.3f}".rstrip("0").rstrip(".") if old else ""))
    fields.append(("source", "尺寸来源", old.source if old else ""))
    def parse(d):
        sizes = {k: _mm(d, k, label, signed=len(k)==1) for k, label, *_ in fields[2:8]}
        group = next(k for k in GROUPS if GROUPS[k]==d["group"])
        body = Box(d["name"], group, source=d["source"], **sizes)
        revised = revise_box(case, index, body)
        case_bytes(revised)
        return revised
    s = case.scene
    caption = (f"就位坐标，单位 mm。板正面向上，X 向右、Y 向上，内底 Z 为 0。板底 {s.height:g}，"
               f"板面 {s.height+s.thickness:g}，盖内 {s.inner:g}。只登记需避让的包络。"
               "修改后需重新核对所属组。")
    dialog = Form(pane, "编辑局部包络" if old else "添加局部包络", caption, fields, parse)
    if dialog.result:
        target = index if old else len(s.boxes)
        pane.restore(dialog.result, dirty=True, reset=False, select=target)


def choose_limit(pane):
    case = pane.case
    if not case:
        return
    permitted = [b.name for b in case.scene.boxes if b.group!="board"]
    if not permitted:
        return
    limit = case.limit
    idx = pane.selected()
    selected = case.scene.boxes[idx].name if idx is not None else None
    name = limit.name if limit else selected if selected in permitted else permitted[0]
    fields = [("name", "可改对象", name, permitted),
              ("face", "允许缩短的一端", FACES[limit.face if limit else "x+"], list(FACES.values())),
              ("maximum", "最多缩短 mm", str(limit.max_mm) if limit else ""),
              ("keep", "至少保留 mm", str(limit.keep_mm) if limit else "")]
    def parse(d):
        end = next(k for k in FACES if FACES[k] == d["face"])
        grant = Limit(d["name"], end, _mm(d, "maximum", "最多缩短"), _mm(d, "keep", "至少保留"))
        trial_trim(case.scene, grant, .001)
        return grant
    dialog = Form(pane, "设定试改范围", "只移动所选端面，另一端和其余物体不动。"
                  "请按实际工艺和受力要求设置保留长度。确认后仅供预览。", fields, parse)
    if dialog.result:
        pane.set_limit(dialog.result)
