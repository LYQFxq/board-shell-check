"""File ownership and project-local model edits in the existing arrangement page."""
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog

from .core import ValidationError
from .design_project import open_project, save_project, old_panel
from .layout import FACES, projection
from .layout_project import assert_current, baseline
from .layout_reuse import LABELS
from .ui_module_editor import Editor
from .ui_design_moves import MoveActions
from .ui_theme import GREEN, RED, MUTED, AMBER, BLUE

PROJECT_TYPES = [("板壳设计工程", "*.bscproj"), ("旧版排布方案", "*.json")]


def fresh_id(stem, used):
    taken = {k.upper() for k in used}
    return next(f"{stem[:20]}{n}" for n in range(1, 1000) if f"{stem[:20]}{n}".upper() not in taken)


class DesignActions(MoveActions):
    def release_project(self):
        if self.document:
            self.document.close()
            self.document = None
        self.project_path = self.project_token = None

    def save_dialog(self, save_as=False):
        if self.editor or self.busy or not self.apply() or not self.guard():
            return
        if not self.choose_trial_position("保存工程"):
            return
        path = self.project_path
        expected = self.project_token
        if save_as or not path:
            value = filedialog.asksaveasfilename(parent=self.top, title="保存到新的工程文件",
                      defaultextension=".bscproj", filetypes=PROJECT_TYPES if self.plan else PROJECT_TYPES[:1],
                      confirmoverwrite=False)
            if not value:
                return
            path, expected = Path(value), None
            if path.suffix.lower() == ".json":
                return self.save_legacy(path)
        self.save_to(path,expected)

    def save_to(self, path, expected=None):
        if self.editor or self.busy or not self.apply() or not self.guard():
            return
        path = Path(path)
        scene, plan, key, face = self.scene, self.plan, self.selected, self.view_face()

        def done(token):
            self.project_path, self.project_token = path, token
            self.changed = False
            self.show_identity()
            self.note(f"已回读并保存 {path.name}。工程内含元件尺寸与复核依据，原始模型保持不变。", GREEN)
        self.run(lambda: save_project(path, scene, plan, selected=key, face=face, expected=expected),
                 done, "正在回读工程与复核依据…")

    def show_identity(self):
        title = self.project_path.name if self.project_path else self.origin_label
        dims = [b-a for a, b in zip(self.scene["box"], self.scene["box"][3:])]
        self.scene_label.set(("* " if self.dirty or self.changed else "") + title +
                             "   /   " + " × ".join(f"{d:g}" for d in dims) + " mm")

    def read_design(self, path, *, as_copy=False):
        if self.busy or self.editor:
            return
        path = Path(path)

        def done(doc):
            self.load(doc.scene, doc.plan, "工程 · 共壳" if doc.scene["kind"]=="dual" else "工程 · 自由内腔",
                      document=doc, path=path)
            if as_copy:
                self.origin_label, self.project_path, self.project_token = "副本 · "+path.stem, None, None
                self.changed = True
                self.show_identity()
            self.select_member(doc.selected, follow=False)
            self.face.set(FACES[doc.face])
            if doc.plan:
                self.notebook.select(self.inspector)
            self.paint()
            self.note("正在试用副本，保存会另建文件。已按工程内尺寸重新检查。" if as_copy else
                      "已按工程内的尺寸快照重新检查。原模型和元件库后续的修改不会自动覆盖工程。", BLUE)
        self.run(lambda: open_project(path,scratch=self.app.runtime_dir), done, "正在重算工程、元件与孔窗…")

    def compare_dialog(self):
        if self.busy or self.editor or not self.plan:
            return
        path = filedialog.askopenfilename(parent=self.top, filetypes=PROJECT_TYPES,
                   title="选择同一装配原点和轴向的旧工程，按实际排布比较")
        if path:
            self.compare_with(path)

    def compare_with(self, path):
        if self.editor or not self.apply() or not self.plan or not self.guard():
            return
        if not self.confirm("请确认两版装配原点、轴向与安装编号一致。\n将取所选文件的实际排布为旧壳基准，保留当前元件和位置。继续吗？"):
            return
        scene, plan = self.scene, self.plan

        def done(candidate):
            self.record()
            self.base = candidate["baseline"]
            self.show_review = True
            self.set_plan(candidate)
            self.note(f'已对比 {Path(path).name}。孔窗和接线预留分别检查，未自动对位。可撤销。', BLUE)
        self.run(lambda: old_panel(scene, plan, path), done, "正在对比旧版孔窗、占位与接线预留…")

    def clear_baseline(self):
        if self.editor or not self.apply() or not (self.plan or {}).get("reuse"):
            return
        if not self.confirm("解除对比将同时取消沿用原孔窗要求。当前排布不变，可以撤销。"):
            return
        self.record()
        self.base = baseline(self.plan)
        self.set_plan({k:v for k,v in self.plan.items() if k not in ("reuse","baseline")})
        self.note("已解除旧壳对比。可以修改自由内腔尺寸，或重新指定基准。", AMBER)

    def project_editor(self, edit=False):
        if self.busy or self.editor or not self.scene or not self.apply():
            return
        row = self.selected_row() if edit else None
        if edit and not row:
            return self.warn("请先在排布中选择一个元件。")
        if row and self.clip_binding():
            return self.warn("选中件连接着固定线夹，修改安装片后需重新计算走线。")
        part = self.parts[row["part"]] if row else None
        self.page.pack_forget()
        self.editor = e = Editor(self.top, self.px, self.shelf, None, self.cancel_editor, part,
                                 edit, self.run, commit=self.commit_part)
        if edit:
            e.save_button.configure(text="应用到选中件")
            e.note(f'正在修正 {row["id"]}。只更新选中件，其余元件、原始模型和元件库保持不变。')
        else:
            e.vars["id"].set(fresh_id("PART", set(self.shelf.all) | set(self.parts)))
            e.vars["name"].set("自建安装件")
            e.save_button.configure(text="放入"+self.face.get())
            e.note("选识别轴，再点右上角识别模型。确认孔窗并核对尺寸后放入工程。DXF 请先填写深度。")

    def commit_part(self, part):
        selected = self.selected_row()
        rows = deepcopy(self.rows)
        key = part["id"]
        if self.editor.original:
            if sum(r["part"]==key for r in rows) > 1:
                alias = fresh_id(key[:18]+"_V", set(self.shelf.all)|set(self.parts))
                part = dict(part, id=alias)
            for item in rows:
                if item["id"] == selected["id"]:
                    item["part"] = part["id"]
            name = selected["id"]
        else:
            if key.upper() in {k.upper() for k in self.parts}:
                raise ValidationError("工程已使用此元件编号。请修改编号，或返回选中该件再修正。")
            name = fresh_id(key, (m["id"] for m in rows))
            face = self.view_face()
            u, v, U, V = projection(self.scene["box"], face)
            rows.append(dict(id=name, part=key, face=face, uv=[(u+U)/2, (v+V)/2]))
        assert_current(self.scene)
        self.replace_rows(rows, {**self.parts, part["id"]: part}, name)
        self.cancel_editor()
        self.notebook.select(self.inspector)
        self.note(f"{name} 已在本工程复核。可撤销，保存工程后保留本次尺寸。", BLUE)

    def reuse_summary(self):
        view = (self.report or {}).get("reuse")
        if self.dirty:
            text, color = "孔窗待复核，请先应用修改", AMBER
        elif not view:
            text, color = "未设旧壳基准 · 仅校核当前排布", MUTED
        else:
            status = view["status"]
            text = ("必须沿用 · " if view["rules"].get("required") else "") + "旧壳孔窗" + LABELS[status]
            if view["blocking"] or view["unverified"]:
                text += f'   ·   {view["blocking"]} 处需改   {view["unverified"]} 处待核'
            else:
                text += f'   ·   {len(view["rows"])} 处'
            color = {"change": RED, "ok": GREEN}.get(status, AMBER)
        if self.proposal and not self.dirty:
            text = "当前表格 · " + text
        self.reuse_text.set(text)
        self.reuse_label.configure(foreground=color)
