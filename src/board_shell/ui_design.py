"""File ownership and project-local model edits in the existing arrangement page."""
from copy import deepcopy
from pathlib import Path
from tkinter import filedialog

from .core import ValidationError
from .design_project import open_project, save_project
from .layout import FACES, projection
from .layout_project import assert_current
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

    def read_design(self, path):
        if self.busy or self.editor:
            return
        path = Path(path)

        def done(doc):
            self.load(doc.scene, doc.plan, "工程 · 共壳" if doc.scene["kind"]=="dual" else "工程 · 自由内腔",
                      document=doc, path=path)
            self.select_member(doc.selected, follow=False)
            self.face.set(FACES[doc.face])
            self.paint()
            self.note("已按工程内的尺寸快照重新检查。原模型和元件库后续的修改不会自动覆盖工程。", BLUE)
        self.run(lambda: open_project(path), done, "正在重算工程、元件与孔窗…")

    def project_editor(self, edit=False):
        if self.busy or self.editor or not self.scene or not self.apply():
            return
        row = self.selected_row() if edit else None
        if edit and not row:
            return self.warn("请先在排布中选择一个元件。")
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
            text, color = "要复用原壳，先把原排布设为基准。", MUTED
        else:
            status = view["status"]
            text = "旧壳孔窗" + LABELS[status]
            if view["blocking"] or view["unverified"]:
                text += f'   ·   {view["blocking"]} 处需改   {view["unverified"]} 处待核'
            else:
                text += f'   ·   {len(view["rows"])} 处'
            color = {"change": RED, "ok": GREEN}.get(status, AMBER)
        self.reuse_text.set(text)
        self.reuse_label.configure(foreground=color)
