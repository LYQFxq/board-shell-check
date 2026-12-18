"""Local file, catalogue and placement actions. UI approval is separate from geometry decisions."""
from copy import deepcopy
from datetime import datetime
import os
from pathlib import Path
from tkinter import filedialog, simpledialog

from .core import ValidationError
from .input_guard import read_object
from .layout import manual_scene, review_scene, projection
from .layout_project import assert_current, decode, write_plan
from .layout_export import write_bundle
from .layout_reuse import output_allowed
from .module_library import KINDS
from .ui_module_editor import Editor, numbers
from .ui_design import DesignActions, PROJECT_TYPES
from .ui_theme import GREEN, AMBER, BLUE
from .thermal import FLAGS


class Actions(DesignActions):
    def guard(self):
        try:
            assert_current(self.scene)
            if self.scene["kind"]=="dual" and self.joint and self.origin_label=="当前两版复核":
                if not self.joint.verify_current() or not self.joint.report_current():
                    raise ValidationError("当前共壳工程已变化，请返回重新读取后再排位。")
            return True
        except (OSError,ValueError) as exc:
            self.warn(exc)
            return False

    def bench_study(self):
        if self.busy or self.editor or self.scene is None:
            return
        if self.proposal:
            return self.warn("请先采用或取消排布预览，再复核操作路径。")
        if (self.dirty and not self.apply()) or not self.guard():
            return
        from .ui_bench import open_bench
        pair=self.joint.pair if self.joint and self.origin_label=="当前两版复核" else None
        open_bench(self.app,scene=self.scene,plan=self.plan,guard=pair.verify if pair else None)

    def service_study(self,path=None):
        if self.busy or self.editor or not self.selected_row() or not self.apply() or not self.guard():
            return
        if not self.choose_trial_position("检查通道"):
            return
        from .service_layout import transfer
        from .ui_service import open_service
        if self.plan.get("reuse",{}).get("required") and not output_allowed(self.report):
            return self.warn("已要求沿用旧壳。请先解决机械问题并核对所有原孔窗，再检查通道。")
        if not path:
            path=filedialog.askopenfilename(parent=self.top,title="按当前装配坐标检查，选择同基准的毫米单壳 STL",
                                            filetypes=[("STL","*.stl")])
            if not path:
                return
        try:
            source=transfer(self.scene,self.plan,self.selected)
        except (OSError,ValueError) as exc:
            self.warn(exc)
            return
        scene=self.scene
        pair=self.joint.pair if self.joint and self.origin_label=="当前两版复核" else None
        def guard():
            assert_current(scene)
            if pair:
                pair.verify()
        open_service(self.app,path=Path(path),handoff=source,guard=guard)

    def refresh_library(self,prefer=None):
        query=self.query.get().strip().casefold()
        if prefer:
            query=""
            if self.query.get():
                self.query.set("")
        pairs=sorted(self.shelf.all.items(),key=lambda kv:(kv[0] not in self.shelf.users,kv[0]))
        self.labels={}
        for key,part in pairs:
            if query not in f'{key} {part["name"]} {KINDS[part["kind"]]}'.casefold():
                continue
            label=f'{key}  ·  {part["name"]}'
            if key in part["name"] and key in self.shelf.builtin and part["name"] not in self.labels:
                label=part["name"]
            self.labels[label]=key
        self.library.configure(values=list(self.labels))
        self.pick_part.set(next((text for text,key in self.labels.items() if key==prefer),next(iter(self.labels),"")))
        self.describe()

    def describe(self):
        key=self.labels.get(self.pick_part.get())
        self.edit_button.state(["!disabled" if key in self.shelf.users else "disabled"])
        self.add_button.state(["!disabled" if key else "disabled"])
        self.replace_button.state(["!disabled" if key and self.selected_row() else "disabled"])
        if not key:
            self.part_label.set("没有匹配项，试试名称、编号或类别。")
            return
        part=self.shelf.all[key]
        tag="自建" if key in self.shelf.users else "内置"
        self.part_label.set(tag+"  ·  "+" × ".join(f"{a:g}" for a in part["size"])+f' mm\n{len(part["holes"])} 个孔   /   {len(part["cuts"])} 个开窗')
        if self.scene:
            self.note(part["source"][:95])

    def new_part(self,mode="new"):
        if self.busy or self.editor or (self.dirty and not self.apply()):
            return
        key=self.labels.get(self.pick_part.get())
        part=self.shelf.all.get(key) if mode!="new" else None
        if mode=="edit" and key not in self.shelf.users:
            return self.warn("请选择自建件。内置件可以复制后修改。")
        if mode=="copy" and not part:
            return self.warn("请选择要复制的元件。")
        self.page.pack_forget()
        self.editor=Editor(self.top,self.px,self.shelf,self.saved_part,self.cancel_editor,part,mode=="edit",self.run)
        count=sum(m["part"]==key for m in self.rows)
        if mode=="edit" and count:
            self.editor.save_button.configure(text=f"保存并复核 {count} 处")
            self.editor.note(f"当前方案中有 {count} 处使用此编号。保存后同步这些位置并重新检查。原库会自动备份。")
        elif mode=="copy":
            self.editor.note("复制保留原参数。请填写新编号，并把尺寸依据改为本次使用的来源。")

    def cancel_editor(self):
        if self.busy or not self.editor:
            return
        self.editor.frame.destroy()
        self.editor=None
        self.page.pack(fill="both",expand=True)

    def saved_part(self,key):
        editing=self.editor.original is not None
        self.cancel_editor()
        self.refresh_library(key)
        affected=sum(m["part"]==key for m in self.rows)
        if affected and editing:
            try:
                self.replace_rows(self.rows,{**self.parts,key:self.shelf.all[key]})
                self.note(f"{key} 已保存。已按新尺寸复核 {affected} 处，失效的排位已清除。",BLUE)
            except (ValueError,OSError) as exc:
                self.warn(f"已入库，当前方案仍用修改前的尺寸。{exc}")
        else:
            self.note(f"{key} 已保存到 {self.shelf.folder}。点放入当前安装面可使用。",GREEN)

    def reload_library(self):
        try:
            self.shelf.reload()
            self.refresh_library()
            if self.plan and not self.dirty:
                self.refresh_view()
            self.note("自建库已刷新。方案保留原有尺寸，用库中件替换后更新。")
        except (ValueError,OSError) as exc:
            self.warn(exc)

    def import_library(self):
        path=filedialog.askopenfilename(parent=self.top,title="追加元件库，不覆盖同名元件",filetypes=[("元件库","*.json")])
        if not path:
            return
        try:
            n=self.shelf.merge(path)
            self.refresh_library()
            self.note(f"已追加 {n} 项，完全相同的元件已略过。",GREEN)
        except (ValueError,OSError) as exc:
            self.warn(exc)

    def export_library(self):
        path=filedialog.asksaveasfilename(parent=self.top,title="导出自建元件到新文件",defaultextension=".json")
        if not path:
            return
        try:
            self.shelf.export(path)
            self.note("已导出自建元件库。",GREEN)
        except (ValueError,OSError) as exc:
            self.warn(exc)

    def archive_part(self):
        key=self.labels.get(self.pick_part.get())
        if key not in self.shelf.users:
            return self.warn("只能归档自建元件。")
        if any(m["part"]==key for m in self.rows):
            return self.warn("当前排布正在用这个元件，请先替换或移除。")
        if self.confirm(f"从当前自建库移出 {key}？历史目录保留旧库。"):
            try:
                self.shelf.archive(key)
                self.refresh_library()
                self.note(f"{key} 已归档，旧版本保存在元件库的历史目录。")
            except (ValueError,OSError) as exc:
                self.warn(exc)

    def open_library(self):
        try:
            self.shelf.folder.mkdir(exist_ok=True,parents=True)
            os.startfile(self.shelf.folder)
        except OSError as exc:
            self.warn(exc)

    def add_part(self):
        if self.busy or self.editor or not self.scene or not self.apply():
            return
        key=self.labels.get(self.pick_part.get())
        if not key:
            return self.warn("请先选择一种元件。")
        if key in self.parts and self.parts[key]!=self.shelf.all[key]:
            return self.warn("方案已使用同编号的旧版尺寸。先替换为库中件，或复制元件并改编号。")
        used={m["id"].upper() for m in self.rows}
        stem=key[:20]
        name=next(stem+str(i) for i in range(1,100) if (stem+str(i)).upper() not in used)
        face=self.view_face()
        l,b,r,t=projection(self.scene["box"],face)
        try:
            if key not in self.shelf.builtin:
                self.shelf.verify()
            self.replace_rows(self.rows+[dict(id=name,part=key,face=face,uv=[(l+r)/2,(b+t)/2])],
                              {**self.parts,key:self.shelf.all[key]},name)
            self.notebook.select(self.inspector)
            self.note(f"已添加 {name}。可拖动调整、指定坐标或点击全局排位。")
        except (ValueError,OSError) as exc:
            self.warn(exc)

    def remove(self):
        if not self.selected or not self.apply():
            return
        if self.clip_binding() and not self.confirm("移除此件会同时移除走线占位和固定线夹约束。确认移除吗？可撤销。"):
            return
        if len(self.rows)==1 and self.plan.get("reuse") and not self.confirm(
                "移除最后一个元件将同时解除旧壳基准。确认移除吗？此操作可撤销。"):
            return
        self.replace_rows([r for r in self.rows if r["id"]!=self.selected])
        self.note("已从排布移除，元件库保留。可撤销。")

    def replace_part(self):
        key=self.labels.get(self.pick_part.get())
        if not self.selected or not key or not self.apply():
            return
        old=self.selected_row()["part"]
        if self.clip_binding() or self.parts.get(key,{}).get("fixed_clip"):
            if not self.confirm(f"换用 {key} 会移除原走线与固定线夹约束。同编号位置同步替换，之后要重新核对线路。继续吗？"):
                return
        elif self.selected_row()["locked"] or key in self.parts and self.parts[key]!=self.shelf.all[key]:
            if not self.confirm(f"要在锁定位置或已有同编号的情况下换用 {key} 吗？同编号位置会同步新尺寸。"):
                return
        rows=deepcopy(self.rows)
        for r in rows:
            if r["id"]==self.selected:
                r["part"]=key
        try:
            if key not in self.shelf.builtin:
                self.shelf.verify()
            self.replace_rows(rows,{**self.parts,key:self.shelf.all[key]})
            self.note(f"已把 {old} 换成 {key} 并重新复核。",BLUE)
        except (ValueError,OSError) as exc:
            self.warn(exc)

    def new_dialog(self):
        if self.busy:
            return
        text=simpledialog.askstring("自由内腔","输入 X、Y、Z 内尺寸，单位 mm，空格分隔",initialvalue="160 100 60",parent=self.top)
        if text and self.discard():
            try:
                self.load(manual_scene(numbers(text)),None,"自由内腔")
            except ValueError as exc:
                self.warn(exc)

    def choose_review(self):
        path=filedialog.askopenfilename(parent=self.top,title="选择已通过的两版共壳 review.json",filetypes=[("两版共壳复核","review.json")])
        return Path(path).parent if path else None

    def review_dialog(self):
        if not self.discard():
            return
        folder=self.choose_review()
        if folder:
            self.run(lambda:review_scene(folder),lambda out:self.load(out,None,"外部复核"),"正在重新核对 A、B 两版…")

    def load_dialog(self):
        if self.busy or not self.discard():
            return
        path=filedialog.askopenfilename(parent=self.top,title="打开设计工程或旧版排布",filetypes=PROJECT_TYPES)
        if not path:
            return
        if Path(path).suffix.lower()==".bscproj":
            return self.read_design(path)
        try:
            p=Path(path)
            if p.stat().st_size>8*1024**2:
                raise ValidationError("排布文件过大。")
            raw=read_object(p.read_bytes(),"方案")
        except (OSError,ValueError) as exc:
            return self.warn(exc)
        review=None
        label="方案 · 自由内腔"
        if raw.get("space")=="dual":
            if self.scene and self.scene["kind"]=="dual" and self.scene["sources"]==raw.get("sources"):
                review=self.scene.proof.path.parent
                label=self.origin_label
            else:
                review=self.choose_review()
                label="方案 · 共壳复核"
            if not review:
                return
        self.run(lambda:decode(raw,self.shelf.all,review),lambda out:self.load(*out,label),"正在读取排布快照…")

    def save_legacy(self,path):
        if not self.plan:
            return self.warn("请先放置元件。")
        try:
            write_plan(self.scene,self.plan,path)
            self.note("已另存 JSON 方案。共壳方案需保留复核目录，原工程尚未更新。",GREEN)
        except (OSError,ValueError) as exc:
            self.warn(exc)

    def export_dialog(self):
        if not self.apply() or not self.plan or not self.guard():
            return
        if not self.choose_trial_position("导出"):
            return
        modes={"仅底图和报告":[],"带孔窗面板小样":["panel"],"仅孔位骨架":["frame"],"两种都要":["frame","panel"]}[self.print_mode.get()]
        if not output_allowed(self.report):
            modes=[]
        if modes and not self.selected:
            return self.warn("请选中一个要验证孔窗的元件。")
        target=f"附加试件  {self.selected} · {self.print_mode.get()}" if modes else ("仅问题报告" if not output_allowed(self.report) else "底图和报告")
        folder=filedialog.askdirectory(parent=self.top,title=target+"  |  选择父目录，自动新建文件夹")
        if folder:
            self.export_to(Path(folder)/datetime.now().strftime("元件排布-%Y%m%d-%H%M%S-%f"),modes)

    def export_to(self,folder,modes=()):
        if not self.apply() or not self.plan or not self.guard():
            return
        scene,plan,key=self.scene,self.plan,self.selected
        t=self.v["thickness"].get() if modes else 2.4
        def task():
            return write_bundle(scene,plan,folder,key,modes,t)
        def done(result):
            self.last=result["path"]
            self.update_buttons()
            th=(self.report["cooling"] or {}).get("thermal")
            info=("机械复核已导出  " if result["output_allowed"] else "已导出问题报告，无底图或试件  ")
            if modes and result["output_allowed"]:
                info+=f"试件 {key}  "
            if th:
                info+=f'转速 {th["settings"]["speed_pct"]:g}% · '+FLAGS[th["status"]]+"  "
                if th.get("slow_risk"):
                    info+="85% 转速有超温风险  "
            review=self.report.get("reuse",{}).get("status")
            if result["output_allowed"] and review in ("change","review","empty"):
                info="已导出当前改壳方案，旧壳孔窗尚未确认。  "+info
            self.note(info+str(self.last),GREEN if result["output_allowed"] and not th and review in (None,"ok") else AMBER)
        self.run(task,done,"正在回读底图、试件与方案…")

    def show_folder(self):
        if self.last and self.last.is_dir():
            try:
                os.startfile(self.last)
            except OSError as exc:
                self.warn(exc)
