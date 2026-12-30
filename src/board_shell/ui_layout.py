"""Workbench page for manual and automatic placement with revision-safe local exports."""
from copy import deepcopy
from pathlib import Path
import math
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

from .ui_lifetime import finish_exit, watch
from .core import ValidationError
from .layout import FACES, LABELS, manual_scene, plane, projection
from .layout_project import assess, make_plan, baseline, assert_current, open_plan
from .layout_solve import solve_plan
from .layout_reuse import DEFAULTS, output_allowed
from .module_library import catalog, val, vec
from .module_store import Shelf
from .ui_layout_actions import Actions
from .ui_layout_plot import paint, overlay
from .ui_layout_form import build_steps
from .ui_navigation import choice
from .ui_module_editor import numbers, fmt, choose
from .orbit import orbit_angles
from .thermal import FLAGS
from .ui_theme import RED, GREEN, MUTED, AMBER, BLUE, INK, WHITE


def start_design(app,path=None,*,as_copy=False):
    w=open_layout(app,sample="empty")
    if w and path and w.discard():
        w.read_design(path,as_copy=as_copy)
    return w


def open_layout(app,joint=None,*,sample="lid"):
    if app.busy or getattr(app,"print_page",None) or getattr(app,"service_page",None) or (joint and joint.busy):
        return None
    if getattr(app,"layout_page",None):
        return app.layout_page
    try:
        w=LayoutPage(app,joint)
    except (ValueError,OSError) as exc:
        (joint.status if joint else app.status_var).set(str(exc))
        return None
    app.layout_page=w
    w.enter(sample)
    return w


def enable(b,ok):
    b.state(["!disabled" if ok else "disabled"])


class LayoutPage(Actions):
    def __init__(self,app,joint):
        self.app,self.top,self.px,self.joint=app,app.root,app._px,joint
        self.samples=app.project_root/"samples"/"layout"
        self.shelf=Shelf(self.samples/"modules.json",allow_offline=True)
        self.page=ttk.Frame(self.top,style="Ground.TFrame")
        self.busy=self.active=self.iso=self.changed=self.dirty=False
        self.document=self.project_path=self.project_token=None
        self.refreshing=True
        self.last=self.scene=self.plan=self.report=self.editor=self.selection_drag=self.base=None
        self.selected=self.focused=self.origin_label=self.focus_board=""
        self.rows,self.parts,self.history,self.future,self.options=[],{},[],[],[]
        self.yaw,self.pitch=32,27
        self.iso_zoom=1.
        self._view_job=None
        def s(text=""):
            return tk.StringVar(self.top,text)
        self.status,self.scene_label,self.part_label,self.count,self.pick_part=s(),s(),s(),s(),s()
        self.selected_label,self.summary,self.details,self.air_text=s(),s(),s(),s()
        self.reuse_text,self.advice,self.axes_text=s(),s(),s()
        self.show_review=False
        self.focused_cut=self.study=self.proposal=self.study_plan=None
        self.choice_label,self.face,self.legend,self.print_mode=s(),s("顶盖"),s(),s("仅底图和报告")
        self.show_fixed=tk.BooleanVar(self.top,True)
        self.show_old=tk.BooleanVar(self.top,True)
        self.v={k:s() for k in "id face turn u v region gap web wall step x y z fan watts rise depth thickness hole edge".split()}
        self.v["require_reuse"]=tk.BooleanVar(self.top,False)
        self.v.update(locked=tk.BooleanVar(self.top),rotate=tk.BooleanVar(self.top))
        self.v["thickness"].set("2.4")
        self._trial_part=""

    def _bind_controls(self):
        watch(self.page, self.print_mode, self.update_trial)
        for k,v in self.v.items():
            if k!="thickness":
                watch(self.page, v, self.mark_dirty)
        self.refreshing=False

    def enter(self,sample="lid"):
        self.title=self.top.title()
        self.focus=self.top.focus_get()
        self.layout=[(w,w.pack_info()) for w in self.top.pack_slaves()]
        for w,_ in self.layout:
            w.pack_forget()
        self.top.title("设计工程　·　"+self.title)
        self.active=True
        steps=build_steps(self)
        if sample=="empty":
            # Editing an existing project calls read_design immediately.
            for _ in steps:
                pass
            self._ready(sample)
            return
        self.busy=True
        self.status.set("正在准备元件排布与散热视图…")
        loading=ttk.Frame(self.top,style="Ground.TFrame")
        loading.pack(fill="both",expand=True)
        ttk.Label(loading,textvariable=self.status,style="Section.TLabel").place(
            relx=.5,rely=.5,anchor="center")

        def advance():
            if not self.active:
                return
            try:
                next(steps)
            except StopIteration:
                loading.destroy()
                self.busy=False
                self._ready(sample)
                if not self.busy:
                    finish_exit(self, True)
                return
            self.top.after(3,advance)

        self.top.after(3,advance)

    def _ready(self,sample):
        self._bind_controls()
        self.page.pack(fill="both",expand=True)
        self.refresh_library("F40")
        if sample=="empty":
            self.load(manual_scene([160,100,60]),None,"未命名工程")
            self.notebook.select(self.settings)
            self.note("先核对右侧内腔尺寸，选择安装面，再导入模型或从元件库放入。单位 mm。",BLUE)
            if self.shelf.unavailable:
                self.note("自建元件库读取失败，已保护原文件。可打开现有工程、导入模型或使用内置件。",AMBER)
        else:
            self.sample(sample,self.joint.last if self.joint else None)

    def confirm(self,message):
        if self.top.state()=="withdrawn":
            return True
        return messagebox.askyesno("元件排布",message,parent=self.top,default="no")

    def discard(self):
        return (not self.changed and not self.dirty) or self.confirm("当前排布有尚未保存的修改。放弃这些修改吗？")

    def close(self):
        if self.busy or not self.active:
            return False
        if self.editor and not self.confirm("编辑尚未保存，确认退出吗？"):
            return False
        if not self.discard():
            return False
        if self.editor:
            self.cancel_editor()
        self._cancel_view_job()
        self.active=False
        self.release_project()
        self.app.destroy_page(self.page,bulk=True)
        # Do not let the next mesh worker collect Tk variables through a cycle.
        self.review.w=None
        self.app.layout_page=None
        for w,settings in self.layout:
            w.pack(**settings)
        self.top.title(self.title)
        if self.joint and self.joint.verify_current() and self.joint.last:
            self.joint.report_current()
        if self.focus and self.focus.winfo_exists():
            self.focus.focus_set()
        else:
            self.top.focus_set()
        return True

    def note(self,message,color=MUTED):
        self.status.set(message)
        self.status_label.configure(foreground=color)

    def warn(self,message):
        self.note(str(message),RED)

    def run(self,fn,done,title,error=None):
        if self.busy or not self.active:
            return
        self.busy=True
        self.note(title)
        q=queue.Queue()
        target=self.editor.frame if self.editor else self.page
        busy=ttk.Frame(target,padding=self.px(18),style="Wash.TFrame")
        busy.place(relx=0,rely=0,relwidth=1,relheight=1)
        card=ttk.Frame(busy,padding=self.px(25))
        card.place(relx=.5,rely=.5,anchor="center")
        ttk.Label(card,text=title,style="Section.TLabel").pack(anchor="w")
        meter=ttk.Progressbar(card,length=self.px(240),mode="indeterminate")
        meter.pack(fill="x",pady=self.px(10))
        meter.start(16)
        self.stop=threading.Event()
        if title.startswith(("正在排位","正在试排")):
            ttk.Button(card,text="停止搜索",command=self.stop.set).pack()
        busy.focus_set()
        def task():
            try:
                q.put((True,fn()))
            except Exception as exc:
                q.put((False,str(exc) or type(exc).__name__))
        def poll():
            if not self.active:
                return
            try:
                ok,data=q.get_nowait()
            except queue.Empty:
                self.top.after(32,poll)
                return
            self.busy=False
            meter.stop()
            busy.destroy()
            try:
                if ok:
                    done(data)
                else:
                    (error or self.warn)(data)
            except (ValueError,OSError) as exc:
                ok=False
                self.warn(exc)
            # Record any changes before the usual unsaved-edits prompt.
            finish_exit(self, ok)
        def launch():
            try:
                threading.Thread(target=task,daemon=True).start()
            except RuntimeError as exc:
                q.put((False,str(exc)))
            self.top.after(24,poll)
        # Finish the first paint before the geometry thread competes for the GIL.
        self.top.after_idle(lambda:self.top.after(1,launch))

    def load(self,scene,plan,label,document=None,path=None):
        shared=(self.document and scene.get("kind")=="dual" and self.document.scene.get("kind")=="dual"
                and self.document.scene.proof.path==scene.proof.path)
        if not shared:
            self.release_project()
            self.document=document
        self.review.reset()
        self.project_path=path
        self.project_token=document.token if document else None
        self.changed=False
        self.iso=False
        self.navigation.clear()
        self.face.set("顶盖")
        self.view_button.configure(text="轴测")
        enable(self.home_button,False)
        self.print_mode.set("仅底图和报告")
        self.selection_drag=None
        self.yaw,self.pitch,self.iso_zoom=32,27,1.
        self.scene,self.origin_label=scene,label
        self.show_review=bool(plan and plan.get("reuse"))
        self.history.clear()
        self.future.clear()
        self.options=[]
        self.last=None
        self.selected=""
        self.base=(plan.get("baseline") or baseline(plan)) if plan else None
        self.set_plan(plan)
        if self.selected_row() and self.selected_row()["part"] in self.shelf.all:
            self.refresh_library(self.selected_row()["part"])
        self.changed=False
        self.note("已载入随包离线结果。核对冲突后，可点「全局排位」。" if label=="离线共壳样件" else
                  "选择元件和安装面后放入。全局排位保留已锁定位置。")

    def sample(self,name,review=None):
        if self.busy or not self.discard():
            return
        if not review and name!="seven" and self.joint and self.joint.last:
            if not self.joint.verify_current() or not self.joint.report_current():
                return self.warn("共壳来源已变化。请返回共壳页重新读取。")
            review=self.joint.last
        root=review or (self.samples/"dual" if name!="seven" else None)
        source=self.samples/(name+".json")
        label=("当前两版复核" if review else "离线共壳样件") if name!="seven" else "七件示例 · 自由内腔"
        def read():
            return open_plan(source,self.shelf.builtin,root)
        def loaded(out):
            self.load(*out,label)
            if name=="thermal":
                self.notebook.select(self.air)
                self.note("先点「全局排位」比较三个风扇位置。点右侧「风阻与温升」调整两版负荷与外置滤棉。",BLUE)
        self.run(read,loaded,"正在核对元件和来源…")

    def open_thermal(self):
        from .ui_thermal import ThermalPage
        if self.editor or self.busy or not self.apply():
            return
        if not self.plan or not self.plan["cooling"]:
            return self.warn("请先放置带一个风口的风扇，在通风页选中其编号。")
        if not self.guard():
            return
        self.page.pack_forget()
        self.editor=ThermalPage(self)

    def set_plan(self,plan):
        self.reset_moves()
        self.focused_cut=None
        self.selection_drag=None
        self.plan=plan
        self.report=assess(self.scene,plan) if plan else None
        self.rows=deepcopy(plan["placements"]) if plan else []
        self.parts=catalog(plan["parts"]) if plan else {}
        self.focused=""
        if self.selected not in {r["id"] for r in self.rows}:
            self.selected=self.rows[0]["id"] if self.rows else ""
        self.refreshing=True
        self.dirty=False
        dims=[b-a for a,b in zip(self.scene["box"],self.scene["box"][3:])]
        self.show_identity()
        for k,n in zip("xyz",dims):
            self.v[k].set(fmt([n]))
        rules=plan["rules"] if plan else dict(gap=max(1,self.scene["gap_floor"]),wall=.25,web=1.)
        for k,n in rules.items():
            self.v[k].set(fmt([n]))
        self.v["step"].set(fmt([plan["step"] if plan else 2]))
        reuse=(plan or {}).get("reuse")
        self.v["require_reuse"].set(bool(reuse and reuse.get("required")))
        enable(self.require_reuse,bool(reuse))
        for k in DEFAULTS:
            n=(reuse or DEFAULTS)[k]
            self.v[k].set(fmt([n]))
            enable(self.inputs[k], bool(reuse))
        for k in "xyz":
            enable(self.inputs[k], self.scene["kind"]=="manual" and not reuse)
        for k in "gap web wall step id u v region locked rotate face turn watts rise depth".split():
            enable(self.inputs[k],bool(plan))
        fans=[m["id"] for m in self.rows if self.parts[m["part"]]["kind"]=="fan"]
        self.fan_box.configure(values=["关闭"]+fans)
        cooling=(plan and plan.get("cooling")) or dict(fan="关闭",watts=20,rise=10,depth=12)
        for k in ("fan","watts","rise","depth"):
            self.v[k].set(cooling[k])
        self.refreshing=False
        self.refresh_view()

    def set_air_inputs(self):
        for key in ("watts","rise","depth"):
            enable(self.inputs[key],bool(self.plan) and self.v["fan"].get()!="关闭")

    def mark_dirty(self,*_):
        if self.refreshing or not self.active:
            return
        self.set_air_inputs()
        self.reset_moves()
        self.focused_cut=None
        self.results.delete(*self.results.get_children())
        self.readout=[]
        self.toggle_review.state(["disabled"])
        self.details.set("尚未应用。请复核后查看此件变化。")
        self.dirty=True
        self.review.refresh()
        self.paint()
        self.show_identity()
        self.reuse_summary()
        self.last=None
        self.options=[]
        self.info.configure(foreground=AMBER)
        self.summary.set("待复核  ·  图上仍为应用前的位置")
        self.air_text.set("输入已变化。重新复核后显示风量与投影。")
        self.air_note.configure(foreground=AMBER)
        self.note("参数已修改。应用后重新检查，全局排位和保存也会先检查输入。",AMBER)
        self.update_buttons()

    def record(self):
        self.history.append((self.scene,self.plan,self.base,self.selected,self.origin_label))
        self.history=self.history[-30:]
        self.future=[]
        self.last=None
        self.changed=True
        self.options=[]

    def restore(self,src,dest):
        if self.busy:
            return
        if self.dirty:
            self.set_plan(self.plan)
            self.note("已恢复上次应用的输入。")
            return
        if not src:
            return
        dest.append((self.scene,self.plan,self.base,self.selected,self.origin_label))
        self.scene,plan,self.base,self.selected,self.origin_label=src.pop()
        self.options=[]
        self.last=None
        self.changed=True
        self.set_plan(plan)
        self.note("已恢复位置、热工况和当时的尺寸快照。元件库保留最近保存的版本。")

    def undo(self):
        self.restore(self.history,self.future)

    def redo(self):
        self.restore(self.future,self.history)

    def freeze(self):
        if self.apply() and self.plan and self.choose_trial_position("设置旧壳基准"):
            if self.plan.get("reuse") and not self.confirm(
                    "将用当前孔窗替换旧壳基准，现有偏差会归零。确认当前排布就是已确认的原壳吗？"):
                return
            self.record()
            self.show_review=True
            self.base=baseline(self.plan)
            self.set_plan(dict(self.plan,baseline=self.base,reuse=self.plan.get("reuse",dict(DEFAULTS))))
            self.note("已固定旧壳孔窗。中心限差与窗边预留可在规则页修改，示例值请按图纸核对。",GREEN)

    def view_face(self):
        return choose(FACES,self.face.get())

    def selected_row(self):
        return next((r for r in self.rows if r["id"]==self.selected),None)

    def apply(self):
        if not self.scene or self.busy:
            return False
        if not self.dirty:
            return True
        try:
            v={k:a.get() for k,a in self.v.items()}
            scene=self.scene
            dims=vec([v[k] for k in "xyz"],3,"内腔",1,5000)
            if (self.plan or {}).get("reuse") and any(abs(b-a-d)>1e-6 for a,b,d in zip(scene["box"],scene["box"][3:],dims)):
                raise ValidationError("已固定旧壳基准，不能更改内腔。请先解除对比或另建工程。")
            if scene["kind"]=="dual":
                if any(abs(b-a-d)>1e-5 for a,b,d in zip(scene["box"],scene["box"][3:],dims)):
                    raise ValidationError("共壳尺寸由复核来源锁定。修改请先回到共壳设计。")
            else:
                scene=manual_scene(dims)
            rows=deepcopy(self.rows)
            key=self.selected
            for m in rows:
                if m["id"]==self.selected:
                    key=v["id"].strip()
                    if m["locked"] and v["locked"] and (
                            m["face"]!=choose(FACES,v["face"]) or m["turn"]!=int(v["turn"]) or
                            any(abs(a-b)>1e-7 for a,b in zip(m["uv"],vec([v["u"],v["v"]],2,"元件中心")))):
                        raise ValidationError("位置已锁定。请先取消锁定，再修改中心、安装面或转角。")
                    m.update(id=key,face=choose(FACES,v["face"]),uv=[v["u"],v["v"]],turn=int(v["turn"]),
                             locked=v["locked"],rotate=v["rotate"])
                    if v["region"].strip():
                        m["region"]=numbers(v["region"])
                    else:
                        m.pop("region",None)
            cooling=None
            if v["fan"]!="关闭":
                fan=key if v["fan"]==self.selected else v["fan"]
                cooling=dict(fan=fan,**{k:val(v[k]) for k in ("watts","rise","depth")})
                old=self.plan and self.plan["cooling"]
                if old and old["fan"]==v["fan"] and "system" in old:
                    cooling["system"]=deepcopy(old["system"])
            if not rows:
                self.record()
                self.scene=scene
                self.set_plan(None)
                self.note("已应用内腔尺寸。请选择安装面，导入元件或从库中放置。",BLUE)
                return True
            reuse={k:v[k] for k in DEFAULTS} if self.plan.get("reuse") else None
            if reuse is not None and v["require_reuse"]:
                reuse["required"]=True
            plan=make_plan(scene,self.parts,rows,{k:v[k] for k in ("gap","wall","web")},v["step"],cooling,self.base,reuse)
            self.record()
            self.scene,self.selected=scene,key
            self.set_plan(plan)
            self.note("已按修改后的参数重新检查。")
            return True
        except (ValueError,OSError) as exc:
            self.warn(exc)
            return False

    def replace_rows(self,rows,lib=None,selected=None):
        prev=self.plan
        rules,step,cooling=None,2,None
        if prev:
            rules,step,cooling=prev["rules"],prev["step"],prev["cooling"]
        parts=self.parts if lib is None else lib
        if cooling and not any(m["id"]==cooling["fan"] and parts[m["part"]]["kind"]=="fan"
                               and len(parts[m["part"]]["cuts"])==1 for m in rows):
            cooling=None
        plan=make_plan(self.scene,parts,rows,rules,step,cooling,self.base,prev and prev.get("reuse")) if rows else None
        self.record()
        if not rows:
            self.base=None
        if selected is not None:
            self.selected=selected
        self.set_plan(plan)

    def search(self):
        if not self.apply() or not self.rows:
            return
        if not self.guard():
            return
        scene,plan=self.scene,self.plan
        def work():
            return solve_plan(scene,plan,self.stop.is_set)
        def solved(result):
            if not self.guard():
                return
            if not result["options"]:
                self.options=[]
                self.update_buttons()
                self.warn(result["reason"])
                return
            self.record()
            self.options=result["options"]
            self.pick(0)
            extra="已按规模调粗网格。" if result["coarsened"] else ""
            if result.get("vent_sampled"):
                extra+="风口按候选抽样。"
            self.note(f'检查 {result["tested"]} 个候选与组合。{extra}可点击方案对比，撤销可回到排位前。',BLUE)
        self.run(work,solved,"正在排位并检查空间约束…")

    def pick(self,index):
        if self.busy or self.dirty or index>=len(self.options):
            return
        option=self.options[index]
        p=self.plan
        new=make_plan(self.scene,self.parts,option["placements"],p["rules"],p["step"],p["cooling"],self.base,p.get("reuse"))
        self.last=None
        self.changed=True
        self.set_plan(new)
        self.show_option(index)

    def show_option(self,index):
        option=self.options[index]
        for j,b in enumerate(self.opt_buttons):
            choice(b, j==index)
        self.choice_label.set(f'方案 {index+1}   ·   移动合计 {option["travel_mm"]:.2f} mm   ·   转向 {option["turns"]} 件')
        if "goal" in option:
            self.choice_label.set(f'风扇余量 {option["fan_reserve"]:.2f} mm   ·   最大遮挡 {option["projection_pct"]:.1f}%   ·   总移动 {option["travel_mm"]:.1f} mm')

    def update_trial(self,*_):
        mode=self.print_mode.get()
        plain=mode=="仅底图和报告"
        self._trial_part="" if plain else self.selected
        if self.dirty:
            msg="参数已改，导出前会重新复核。"
        elif self.report and not output_allowed(self.report):
            msg="当前只出问题报告，不生成底图或试件。"
        elif self.proposal:
            msg="预览未应用，请先确定试打位置。"
        elif not plain:
            msg=f"试打对象  {self.selected}   ·   {mode}" if self.selected else "选中元件后再导出试件。"
        else:
            msg="当前不附加 STL。"
        self.trial_status.set(msg)

    def update_buttons(self):
        self.set_air_inputs()
        enable(self.compare_button,bool(self.rows))
        enable(self.clear_base_button,bool((self.plan or {}).get("reuse")))
        self.sync_part_buttons()
        enable(self.freeze_button,bool(self.rows))
        self.reuse_summary()
        enable(self.undo_button,bool(self.history or self.dirty))
        enable(self.redo_button,bool(self.future) and not self.dirty)
        enable(self.folder_button,self.last is not None)
        enable(self.solve_button,bool(self.rows))
        enable(self.export_button,bool(self.rows))
        blocked=self.report and not output_allowed(self.report)
        title="导出问题报告" if blocked and not self.dirty else "导出复核包"
        self.export_button.configure(text=title)
        self.trial_export.configure(text=title)
        enable(self.trial_export,bool(self.rows))
        if self._trial_part and self._trial_part!=self.selected:
            self.print_mode.set("仅底图和报告")
        self.update_trial()
        self.update_service_changes()
        for i,b in enumerate(self.opt_buttons):
            enable(b,i<len(self.options))
            b.configure(text=f'{i+1}  余量 {self.options[i]["reserve"]:.2f}' if i<len(self.options) else f"方案 {i+1}")
            if i<len(self.options) and "goal" in self.options[i]:
                b.configure(text=f'{i+1}  {self.options[i]["goal"]}')
        if not self.options:
            for b in self.opt_buttons:
                choice(b, False)
            self.choice_label.set("")
            self.altrow.pack_forget()
            self.travel.pack_forget()
        elif not self.altrow.winfo_manager():
            self.altrow.pack(fill="x",pady=self.px(4))
            self.travel.pack(fill="x")

    def refresh_view(self):
        self.review.refresh()
        self.count.set(f"{len(self.rows)} 件")
        self.table.delete(*self.table.get_children())
        self.results.delete(*self.results.get_children())
        report=self.report
        issues=report["issues"] if report else []
        bad={i["part"] for i in issues}|{i["against"].split("/")[0] for i in issues if not i["board"]}
        for r in self.rows:
            key=r["id"]
            self.table.insert("","end",iid=key,values=(key,FACES[r["face"]],"锁定" if r["locked"] else "可调"),
                              tags=("bad" if key in bad else "neutral",))
        self.fill_results()
        if not report:
            color,text=MUTED,"选择左侧元件放入空内腔"
        elif issues:
            worst=min(issues,key=lambda row:row["reserve"])
            color,text=RED,f'机械冲突 {len(issues)} 条   ·   最大欠量 {-worst["reserve"]:.3f} mm'
        else:
            reserve=report["reserve"]
            tight=reserve<.1
            color,text=(AMBER if tight else GREEN),("净距临界" if tight else "占位通过")+f"   ·   最小余量 {reserve:.3f} mm"
            if report.get("reuse",{}).get("status") in ("change","review"):
                color=INK
        self.summary.set(text)
        self.info.configure(foreground=color)
        air=report and report["cooling"]
        if air:
            verdict={"insufficient":"自由风量上限不足","unverified":"需核对装机工作点","unknown":"缺少风量资料"}[air["status"]]
            free=f'{air["free_air_m3h"]:g}' if air["free_air_m3h"] else "未知"
            obstacles=air["obstructions"]
            hits="、".join((x["board"]+" "+x["ref"]).strip() for x in obstacles[:5])
            self.air_text.set(f'{verdict}\n估算 {air["required_m3h"]:.2f} m³/h   ·   上限 {free}\n风口面积 {air["area_mm2"]:.1f} mm²\n'+
                (f"向内投影有 {len(obstacles)} 个障碍\n"+hits if hits else "当前预留深度未见占位。")+
                "\n\n近海平面估算，仅计通风带走的热量。实际风量、回风与温升待实测。")
            alert=obstacles or air["status"]!="unverified"
            th=air.get("thermal")
            if th:
                rows=[f'{r["board"]}   装机 {r["flow_m3h"]:.3f} m³/h   温升 {r["rise_k"]:.2f} K'
                      if r["flow_m3h"] is not None else r["board"]+"   需补测" for r in th["cases"]]
                blocked="   ".join(f"{k} {v:.1f}%" for k,v in air["projection_pct"].items())
                model=next(r["part"] for r in self.rows if r["id"]==air["fan"])
                capacity=f'进风窗 {air["opening_mm2"]:.0f} mm²' if air["intakes"] else "未绑定进风框"
                pct=th["settings"]["speed_pct"]
                risk=["、".join(th["slow_boards"])+" 在 85% 转速有超温风险"] if th.get("slow_risk") else []
                self.air_text.set("\n".join([f'{model}  {pct:g}%  ·  '+FLAGS[th["status"]],*rows,*risk,"风扇投影  "+blocked,capacity,
                    ("遇到 "+hits) if hits else "预留范围内未见占位",
                    "上方热负荷为 A 版，B 版在详情中设置。" if self.scene["kind"]=="dual" else "仅为空气温升估算。"]))
                alert=obstacles or risk or th["status"]!="estimate" or any(r["over_rated"] for r in th["cases"])
            self.air_note.configure(foreground=AMBER if alert else INK)
            if alert:
                note="85% 转速有超温风险" if th and th.get("slow_risk") else "通风待查"
                self.summary.set(text+"   ·   "+(FLAGS[th["status"]] if th and th["status"]!="estimate" else note))
        else:
            self.air_note.configure(foreground=MUTED)
            self.air_text.set("选用单风口风扇。热负荷填通风需带走的功率，预留深度从风扇内侧量起。")
        self.update_buttons()
        self.select_member(self.selected)

    def sync_part_buttons(self):
        active=bool(self.selected_row())
        enable(self.remove_button,active)
        enable(self.replace_button,active and self.pick_part.get() in self.labels)
        enable(self.edit_project_part,active and not self.clip_binding())
        enable(self.service_btn,active)
        enable(self.bench_btn,self.scene is not None and self.scene.get("kind")=="dual")
        enable(self.apply_button,active or not self.rows or self.dirty)

    def select_member(self,key,follow=True):
        if self.dirty:
            if self.selected!=key:
                self.warn("请应用位置修改或点撤销后再切换元件。")
                if self.selected:
                    self.table.selection_set(self.selected)
            return
        self.review.clear_link()
        if self.selected!=key:
            self.reset_moves()
        self.focused_cut=None
        self.focused=""
        if self._trial_part and self._trial_part!=key:
            self.print_mode.set("仅底图和报告")
        self.selected=key
        if not key:
            self.table.selection_remove(*self.table.selection())
        self.update_trial()
        self.enable_moves()
        m=self.selected_row()
        clip=self.clip_binding()
        enable(self.inputs["id"],bool(m))
        self.sync_part_buttons()
        for item in ("u","v","face","turn","locked","rotate","region"):
            enable(self.inputs[item],bool(m) and not clip)
        self.edit_project_part.configure(text="固定线夹 · 需重新走线" if clip else "修正选中件的孔窗与尺寸")
        self.refreshing=True
        if m:
            self.table.selection_set(key)
            self.table.see(key)
            if follow:
                self.face.set(FACES[m["face"]])
            data=dict(id=m["id"],u=fmt([m["uv"][0]]),v=fmt([m["uv"][1]]),face=FACES[m["face"]],turn=str(m["turn"]),
                      region=fmt(m.get("region",[])),locked=m["locked"],rotate=m["rotate"])
            for k,a in data.items():
                self.v[k].set(a)
            part=self.parts[m["part"]]
            self.selected_label.set(key+"  ·  "+part["name"])
            details=" × ".join(f"{n:g}" for n in part["size"])+" mm"
            U,V=plane(m["face"])
            self.details.set(f"包络  {details}\nU = +{U}   V = +{V}   ·   逆时针转角\n"+
                    f'{len(part["holes"])} 孔    {len(part["cuts"])} 窗    {len(part["service"])} 接线区\n'+
                    self.detail_changes(key)+
                    ("\n机壳线夹 XYZ　"+fmt(clip["xyz"])+" mm" if clip else
                     "\n仅使用工程内的尺寸快照。" if self.shelf.all.get(m["part"])!=part else ""))
        else:
            self.selected_label.set("尚未放置元件")
            self.details.set("请先从元件库选择。")
            for key in ("id","u","v","region","face","turn"):
                self.v[key].set("")
            self.v["locked"].set(False)
            self.v["rotate"].set(False)
        self.refreshing=False
        self.paint()

    def select_reference(self,key):
        if any(r["id"]==key for r in self.rows):
            self.select_member(key,follow=False)
            return
        self.select_member("")
        self.selected_label.set(key+"  ·  已移除")
        self.details.set("仅显示改前位置。核对闲置开口与封堵。\n选择当前元件后可编辑参数。")

    def select_row(self,event=None):
        selected=self.table.selection()
        if selected and selected[0]!=self.selected and not self.busy:
            self.focused=""
            self.select_member(selected[0])
            self.notebook.select(self.inspector)

    def view_changed(self,event=None):
        if self.dirty:
            if self.selected_row():
                self.face.set(FACES[self.selected_row()["face"]])
            return self.warn("先应用位置修改或撤销。")
        self.review.clear_link()
        self.iso=False
        self.navigation.clear()
        self.reset_moves()
        self.focused_cut=None
        enable(self.home_button,False)
        self.selection_drag=None
        self.view_button.configure(text="轴测")
        match=next((r["id"] for r in self.rows if r["face"]==self.view_face()),"")
        self.focused=""
        self.results.selection_remove(*self.results.selection())
        self.select_member(match)
        if not match:
            self.selected_label.set(self.face.get()+"  ·  未放置元件")
            self.details.set("从元件库加入，或在已放置列表中选择元件，再调整安装面。")
            self.note(self.face.get()+"上没有元件。请从元件库放入。")

    def focus_issue(self,event=None):
        sel=self.results.selection()
        if not sel or self.dirty:
            return
        if int(sel[0])>=len(self.readout):
            return
        i=self.readout[int(sel[0])]
        if event and self.review.follow_result(i):
            return
        if self.show_review:
            return self.locate_cut(i)
        self.select_member(i["part"])
        self.focus_board=i["board"]
        self.focused=i["against"]
        self.show_fixed.set(True)
        self.paint()
        msg=f'{i["feature"]}  /  {i["board"]} {i["against"]}　实距 {i["actual"]:.3f}　要求 {i["required"]:.3f} mm'
        if i["dz"] is not None:
            msg+=f'　Z 向 {i["dz"]:+.3f} mm'
        self.note(msg,RED if i["reserve"]<-1e-7 else INK)

    def _cancel_view_job(self):
        if self._view_job is not None:
            self.canvas.after_cancel(self._view_job)
            self._view_job=None

    def paint(self,evt=None):
        self._cancel_view_job()
        paint(self,evt)

    def _flush_view(self):
        self._view_job=None
        if self.active and self.iso:
            self.paint()

    def navigate(self):
        # Plan hit tests need the new inverse transform immediately. In 3D the
        # camera already contains every input delta, so draw the latest pose once.
        if not self.iso:
            self.paint()
        elif self.active and self._view_job is None:
            self._view_job=self.canvas.after_idle(self._flush_view)

    def switch_view(self):
        self.selection_drag=None
        self.iso=not self.iso
        self.navigation.clear()
        enable(self.home_button,self.iso)
        self.view_button.configure(text="平面" if self.iso else "轴测")
        self.paint()

    def home_iso(self,event=None):
        if self.iso:
            self.selection_drag=None
            self.yaw,self.pitch=32,27
            self.navigation.clear()
            self.paint()
        return "break"

    def press(self,e):
        self.selection_drag=None
        if self.busy:
            return
        if self.iso:
            self.selection_drag=(e.x,e.y,self.yaw,self.pitch)
            return
        if not self.to_uv or not self.report or self.dirty:
            return
        a,b=self.to_uv(e.x,e.y)
        for key,(l,t,r,B) in reversed(self.hitboxes):
            if l<=a<=r and t<=b<=B:
                self.select_member(key)
                if self.selected_row()["locked"]:
                    if self.clip_binding():
                        return self.note("线夹固定在机壳上。需改变走线时，请在走线页复算并重新导出。",AMBER)
                    return self.note("位置已锁定。取消勾选锁定并应用后才能拖动。",AMBER)
                self.reset_moves()
                self.selection_drag=(a,b,*self.selected_row()["uv"])
                return

    def drag(self,e):
        if not self.selection_drag:
            return
        x,y,u,v=self.selection_drag
        if self.iso:
            self.yaw,self.pitch=orbit_angles(u,v,e.x-x,e.y-y,slop=self.px(3))
            self.navigate()
            return
        if self.to_uv:
            a,b=self.to_uv(e.x,e.y)
            self.canvas.delete("target")
            from .design_moves import probe
            uv=[round(u+a-x,2),round(v+b-y,2)]
            try:
                result=probe(self.scene,self.plan,self.selected,uv)["report"]
            except ValidationError as exc:
                return self.warn(exc)
            item=next(m for m in result["members"] if m["id"]==self.selected)
            limiting=next(m for m in result["closest"] if m["part"]==self.selected)
            margin=limiting["reserve"]
            color=RED if margin<0 else AMBER if margin<.1 else BLUE
            overlay(self,item,"target",color)
            msg=f'预览 U {uv[0]:.2f}   V {uv[1]:.2f}   ·   {limiting["against"]} 余量 {margin:.3f} mm'
            if result.get("reuse"):
                msg+=f'   ·   旧壳孔窗需改 {result["reuse"]["blocking"]} 处，待核 {result["reuse"]["unverified"]} 处'
            if result["cooling"]:
                msg+="   ·   风口遮挡 "+"  ".join(f"{k} {m:.1f}%" for k,m in result["cooling"]["projection_pct"].items())
            self.note(msg,color)

    def release(self,e):
        if not self.selection_drag:
            return
        if self.iso:
            self.drag(e)
            self.selection_drag=None
            return
        a,b,u,v=self.selection_drag
        self.selection_drag=None
        if self.to_uv:
            x,y=self.to_uv(e.x,e.y)
            self.canvas.delete("target")
            if math.hypot(x-a,y-b)>.005:
                self.v["u"].set(f"{u+x-a:.2f}")
                self.v["v"].set(f"{v+y-b:.2f}")
                self.apply()
