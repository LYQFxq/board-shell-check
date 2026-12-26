"""One native route for face selection, a linked shell copy, print regions and notes."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk

from .ui_lifetime import finish_exit, watch
from .core import ValidationError
from .curve_fit import STATES
from .curve_study import analyse
from .service import assess,LABEL
from .service_project import plan,demo_zones
from .service_report import MODES,peer_text,body_text,verdict
from .service_export import save, load_record
from .ui_service_sources import Sources, sources
from .ui_service_sweep import Range,controls as range_controls
from .ui_service_view import Inspector,view_controls
from .ui_service_form import build
from .ui_service_notes import Workshop,note_controls
from .ui_service_trial import Trials,trial_controls
from .ui_service_plot import draw
from .ui_theme import INK,AMBER,GREEN,RED,MUTED


def open_service(app,*,study=None,ref=None,path=None,review=None,handoff=None,guard=None,initial=None,board="B"):
    if app.busy or app.print_page or getattr(app,"service_page",None):
        return getattr(app,"service_page",None)
    page=app.service_page=ServicePage(app)
    page.board=board
    page.enter(study,ref,path,review,handoff,guard,initial or {})
    return page


def _fmt(x):
    return "—" if x is None else f"{x:.2f}"


class ServicePage(Trials,Workshop,Sources,Range,Inspector):
    draw=draw

    def __init__(self,app):
        self.app,self.top,self.px=app,app.root,app._px
        self.page=ttk.Frame(self.top,style="Ground.TFrame")
        self.rootdir=app.project_root
        self.workspace=app.runtime_dir/"service"
        self.output_parent=self.rootdir/"联动验证导出"
        self.note_folder=self.rootdir/"试装记录"
        self.group=self.rootdir/"samples"/"curved"
        self.controls,self.readonly=[],[]
        self.active=self.busy=self.syncing=False
        self.study=self.result=self.job=self.paths=self.baseline=None
        self.guard=None
        self.index=0
        self.areas=None
        self.custom_areas=False
        self.area_cache={}
        self.tab="check"
        self.slide_guard=False
        s=lambda v="":tk.StringVar(self.top,v)
        self.v={k:s("0") for k in ("ref","direction","mode","width","height","du","dv",
                                    "move","reserve","extra_u","extra_v")}
        for k,v in dict(mode=MODES["face"],direction="-Y",width="5",height="5").items():
            self.v[k].set(v)
        self.identity_text=self.followup_text=""
        self.status,self.source_label,self.headline,self.detail=s(),s(),s(),s()
        self.hint,self.explanation,self.tool_hint=s(),s(),s()
        self.move_title,self.range_text,self.reserve_hint=s(),s(),s()
        build(self)
        trial_controls(self)
        note_controls(self)
        sources(self)
        range_controls(self)
        view_controls(self)
        self.notes_btn.pack_configure(before=self.trials_btn)
        self.sweep_btn.pack_configure(after=self.trials_btn)
        self.check_tab.pack_configure(after=self.sweep_btn)
        from .ui_navigation import choice
        choice(self.check_tab,True)
        for k,var in self.v.items():
            watch(self.page, var, lambda *_,name=k:self.edited(name))

    def enter(self,study,ref,path,review,handoff,guard,initial):
        self.title=self.top.title()
        self.old_focus=self.top.focus_get()
        self.saved=[(w,w.pack_info()) for w in self.top.pack_slaves()]
        for w,_ in self.saved:
            w.pack_forget()
        self.page.pack(fill="both",expand=True)
        self.top.title("联动验证   ·   "+self.title)
        self.active=True
        self.guard=guard
        self.review=review
        self.demo=study is None and path is None
        if self.demo:
            self.review=self.rootdir/"samples/layout/dual"
            path=self.group/"dome-clear.stl"
            ref="J1"
        if handoff:
            self.review=handoff.review
            ref=handoff.ref
        self.clear()
        def load():
            self.verify_source()
            data=study or analyse(path,"mm",review=self.review,items=handoff.items if handoff else ())
            data.verify()
            return data
        def loaded(data):
            self.study=data
            self.set_source(ref,handoff.options if handoff else initial)
            if self.demo:
                self.areas=demo_zones(self.group)
            self.identity_text=handoff.note if handoff else ""
            self.check()
        self.run(load,loaded,"载入装配坐标、分件和已复核的包络…")

    def set_source(self,ref,values):
        self.syncing=True
        try:
            refs=list(dict.fromkeys(r["ref"] for r in self.study.report["rows"]))
            self.ref_box.configure(values=refs)
            var=self.v
            var["ref"].set(ref if ref in refs else ("J1" if "J1" in refs else refs[0]))
            var["direction"].set(values.get("direction","-Y"))
            var["mode"].set(MODES[values.get("kind","face")])
            for keys,raw in ((("width","height"),values.get("size") or [5.,5.]),
                             (("du","dv"),values.get("offset",[0.,0.])),
                             (("extra_u","extra_v"),values.get("extra",[0.,0.]))):
                for k,n in zip(keys,raw):
                    var[k].set(str(n))
            var["move"].set(str(values.get("move_b",0.)))
            var["reserve"].set(str(values.get("reserve",self.min_gap())))
            source="共壳样件" if self.demo else "两版复核" if self.study.proof else "输入包络"
            self.source_label.set(f'{source}    /    {self.study.path.name}    ·    {len(self.study.report["rows"])} 项')
        finally:
            self.syncing=False
        self.sync()

    def min_gap(self):
        if self.study and self.study.proof and self.v["direction"].get()=="-Y":
            return max([b["port"]["required_clearance_mm"] for b in self.study.proof.reference.boards.values()
                        if b["port"]["ref"]==self.v["ref"].get()]+[0.])
        return 0.

    def close(self):
        if self.busy or self.app.print_page:
            self.note("请等当前操作完成后返回。",AMBER)
            return False
        self.active=False
        self.revoke_frame()
        if self.paint_id:
            self.top.after_cancel(self.paint_id)
            self.paint_id=None
        self.app.destroy_page(self.page)
        self.app.service_page=None
        for w,opts in self.saved:
            w.pack(**opts)
        self.top.title(self.title)
        if self.old_focus and self.old_focus.winfo_exists():
            self.old_focus.focus_set()
        else:
            self.top.focus_set()
        return True

    def verify_source(self):
        if self.guard:
            self.guard()
        if self.study:
            self.study.verify()

    def valid_job(self):
        try:
            self.verify_source()
            if self.job:
                self.job.verify()
            return True
        except (OSError,ValueError) as exc:
            if self.tab!="check":
                self.switch("check")
            self.clear()
            self.note(str(exc)+" 请更新来源后再试。",RED)
            return False

    def note(self,msg,color=MUTED):
        self.status.set(str(msg))
        self.status_label.configure(foreground=color)

    def run(self,operation,done,title):
        if self.busy or not self.active:
            return
        self.busy=True
        self.note(title)
        self.sync()
        self.progress.pack(fill="x",before=self.body)
        self.progress.start(15)
        q=queue.Queue()
        def task():
            try:
                q.put((True,operation()))
            except Exception as exc:
                q.put((False,str(exc) or type(exc).__name__))
        def poll():
            if not self.active:
                return
            try:
                ok,data=q.get_nowait()
            except queue.Empty:
                self.top.after(45,poll)
                return
            self.progress.stop()
            self.progress.pack_forget()
            self.busy=False
            self.scan_active=False
            if finish_exit(self, ok):
                return
            if ok:
                try:
                    done(data)
                except (ValueError,OSError,tk.TclError) as exc:
                    self.note(str(exc),RED)
            else:
                try:
                    self.verify_source()
                    if self.job:
                        self.job.verify()
                except (OSError,ValueError):
                    self.clear()
                self.note(data,RED)
            self.sync()
        try:
            threading.Thread(target=task,daemon=False).start()
        except (RuntimeError,OSError) as exc:
            q.put((False,str(exc)))
        self.top.after(35,poll)

    def clear(self):
        if self.tab in ("notes","sweep"):
            self.switch("check")
        self.clear_trace()
        self.revoke_frame()
        self.result=self.job=self.paths=None
        self.headline.set("等待检查" if self.study else "读取装配依据")
        self.detail.set("")
        self.hint.set("")
        self.explanation.set("")
        self.range_text.set("试移相对当前工程，不写回 PCB")
        if self.v["mode"].get()!=MODES["tool"]:
            self.auto_size(None)
        self.table.delete(*self.table.get_children())
        self.draw()
        if self.tab=="zones":
            self.show_zones()
        self.sync()

    def sync(self):
        ready=self.study is not None and not self.busy
        for b in self.controls:
            b.state(["!disabled" if ready else "disabled"])
        for b in self.readonly:
            b.configure(state="readonly" if ready else "disabled")
        if not self.busy:
            self.back_button.state(["!disabled"])
        if self.zdirty:
            self.restore_btn.state(["disabled"])
            self.source_btn.state(["disabled"])
        elif not self.busy:
            self.restore_btn.state(["!disabled"])
        var=self.v
        has_b=bool(self.study and var["ref"].get()!="PCB" and any(r["board"]=="B" and r["ref"]==var["ref"].get()
                   for r in self.study.report["rows"]))
        if not has_b:
            for b in (self.move_entry,self.slider,self.minus,self.plus,self.reset_move):
                b.state(["disabled"])
        axes="XYZ".replace(var["direction"].get()[-1],"")
        self.move_title.set(f'B 版沿 {axes[0]} 试移　mm' if has_b else "共用或固定位置")
        self.slide_guard=True
        try:
            n=float(var["move"].get())
            size=max(5.,min(1000.,abs(n)))
            self.slider.configure(from_=-size,to=size)
            self.slider.set(n)
        except (ValueError,tk.TclError):
            pass
        finally:
            self.slide_guard=False
        if var["mode"].get()!=MODES["tool"]:
            for e in self.tool_entries:
                e.state(["disabled"])
        self.tool_hint.set(f'投影 {axes}　·　U 沿 {axes[0]}，V 沿 {axes[1]}')
        floor=self.min_gap()
        self.reserve_hint.set(f'复核要求每边至少 {floor:.2f} mm' if floor else "总增量两侧平分，向外取整")
        self.zone_sync(ready)
        self.note_sync(ready)
        self.range_sync(ready,has_b)
        self.view_sync(ready)

    def edited(self,key):
        if self.syncing or not self.active or self.busy:
            return
        if key in ("ref","mode","direction"):
            self.syncing=True
            self.v["move"].set("0")
            self.v["extra_u"].set("0")
            self.v["extra_v"].set("0")
            if key=="mode" and self.v["mode"].get()==MODES["tool"]:
                for n,value in (("du","0"),("dv","0"),("width","5"),("height","5")):
                    self.v[n].set(value)
            if key=="ref":
                self.v["mode"].set(MODES["face"])
                for name,value in (("du","0"),("dv","0"),("width","5"),("height","5")):
                    self.v[name].set(value)
            self.v["reserve"].set(str(self.min_gap()))
            self.syncing=False
        # Keep explicit regions only for their original component and working face.
        ref=self.v["ref"].get()
        direction=self.v["direction"].get()
        if key in ("ref","direction","mode") or not self.custom_areas:
            named=self.area_cache.get((ref,direction))
            self.custom_areas=named is not None
            self.areas=named or (demo_zones(self.group) if self.demo and ref=="J1" and direction=="-Y" else None)
            self.zkey=None
        self.clear()
        self.note("输入已变。按 Ctrl + Enter 检查，或直接试开副本。")

    def slide(self,value):
        if self.slide_guard or self.busy or not self.active:
            return
        self.v["move"].set(str(round(float(value),2)))

    def nudge(self,step):
        if self.busy:
            return
        try:
            n=round(float(self.v["move"].get())+step,6)
        except ValueError:
            self.note("请先填写有效的 B 版试移量。",RED)
            return
        self.v["move"].set(str(n))
        self.check()

    def zero_move(self):
        self.v["move"].set("0")
        self.check()

    def params(self):
        v={k:q.get() for k,q in self.v.items()}
        mode=next(k for k,s in MODES.items() if s==v["mode"])
        settings=dict(kind=mode,direction=v["direction"],reserve=v["reserve"],move_b=v["move"],
                      extra=[v["extra_u"],v["extra_v"]])
        if mode=="tool":
            settings.update(size=[v["width"],v["height"]],offset=[v["du"],v["dv"]])
        return v["ref"],settings

    def check(self):
        if self.busy or not self.study:
            return
        ref,options=self.params()
        self.clear()
        def task():
            self.verify_source()
            return assess(self.study,ref,**options)
        self.run(task,self.show_result,"沿工作面检查真实壳面与同版邻件…")

    def cut(self,opening=True):
        if self.busy or not self.study:
            return
        ref,options=self.params()
        self.clear()
        areas=self.areas if self.custom_areas or (self.demo and ref=="J1" and options["direction"]=="-Y") else None
        def task():
            self.verify_source()
            return plan(self.study,ref,self.workspace,open_copy=opening,baseline=self.baseline,zones=areas,**options)
        def done(job):
            self.job=job
            self.areas=[dict(label=v["label"],box=v["box"]) for v in job.report["zones"]]
            self.show_result(job.report["after"])
            if self.tab=="zones":
                self.show_zones()
            self.note("已生成副本与试件，原文件未改动。" if opening else "已按原件裁切并核对试件。")
        self.run(task,done,"验证副本网格，按验证区裁切并比对试件…" if opening else "复算原件与对照区…")

    def export(self,then=None):
        if self.busy or not self.job:
            return
        job=self.job
        only=self.changed_only.get()
        sweep=self.trace_limits
        target=self.output_parent/("联动验证_"+datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
        def task():
            self.verify_source()
            files=save(job,target,changed_only=only,sweep=sweep)
            return files,load_record(files["record"])
        def exported(out):
            self.paths,self.saved_manifest=out
            files=self.paths
            self.note("导出完成　"+files["html"].parent.name,GREEN)
            if then:
                then()
        self.run(task,exported,"正在复算每块输出试件并写入新目录…")

    def show_result(self,d):
        self.result=d
        rows=d["rows"]
        s=d["settings"]
        self.headline.set(f'{d["ref"]}　{verdict(d)}')
        counts=d["static_counts"]
        pose=f'B 版试移 {s["move_b"]:+g} mm' if d["hypothesis"] else "输入位置"
        tag="开窗副本" if self.job and self.job.proposal else "原壳"
        self.detail.set(f'{tag}　/　{pose}　/　静态包络对壳满足 {counts.get("clear",0)} / {sum(counts.values())} 项')
        self.table.delete(*self.table.get_children())
        for i,r in enumerate(rows):
            key="bad" if r["state"]=="blocked" else "warn" if r["state"]!="clear" else "plain"
            self.table.insert("","end",iid=str(i),values=(r["board"] or "共用",STATES[r["static"]],
                LABEL[r["shell"]],_fmt(r["travel_mm"]),peer_text(r),_fmt(r["fixed_margin_mm"])),tags=(key,))
        self.index=next((i for i,r in enumerate(rows) if r["board"]==self.board),0)
        b=next((r for r in rows if r["board"]=="B"),rows[self.index])
        limits=b["fixed_range_mm"]
        if limits:
            from math import ceil,floor
            lo,hi=ceil(limits[0]*1000-1e-5)/1000,floor(limits[1]*1000+1e-5)/1000
            self.range_text.set(f'共壳窗　{lo:g} 至 {hi:+g} mm' if lo<=hi else "共壳窗范围不足 0.001 mm")
        else:
            self.range_text.set("参考窗余量不足" if b["reference_window_mm"] else "没有关联的参考窗")
        self.table.selection_set(str(self.index))
        self.focus_row()
        self.note(self.followup_text or self.identity_text or "图中蓝色为量规。选下方版次查看对应剖面，原壳与参考窗分开判断。")
        self.followup_text=""
        self.sync()

    def auto_size(self,row):
        self.syncing=True
        try:
            for i,k in enumerate(("width","height","du","dv")):
                v="—"
                if row:
                    face=row["face_mm"]
                    if i<2:
                        v=f"{face[i+2]-face[i]:.3f}".rstrip("0").rstrip(".")
                    else:
                        a="XYZ".index(self.result["axes"][i-2])
                        value=row["datum_mm"][a]-(row["body_mm"][a]+row["body_mm"][a+3])/2
                        v=f"{value:.3f}".rstrip("0").rstrip(".")
                        if v=="-0":
                            v="0"
                self.v[k].set(v)
        finally:
            self.syncing=False

    def focus_row(self,event=None):
        selected=self.table.selection()
        if not self.result or not selected:
            return
        self.index=int(selected[0])
        r=self.result["rows"][self.index]
        p=self.result["window_mm"]
        if self.v["mode"].get()!=MODES["tool"]:
            self.auto_size(r)
        self.board=r["board"]
        issues=body_text(r)
        basis={"board-z":"异形板沿 Z 轴按实际外缘抽出。仅移动板体，未将其余器件随板带出。",
               "rectangle":"工作面或侧向抽出按板框外接矩形估算。沿 Z 轴整件抽出可保留凹口。"}
        self.explanation.set("本体与邻件　/　"+issues if issues else
                             basis.get(r.get("sweep_shape"),"按同版与共用件包络检查。仅沿工作面法向直线进出，不含转弯、变形和旋转。"))
        self.explain.configure(foreground=RED if issues else MUTED)
        key=r["board"]+" 版" if r["board"] else "共用"
        loc="   ".join(f"{a} {v:.2f}" for a,v in zip("XYZ",r["datum_mm"]))
        self.hint.set(f'{key}   /   面中心   {loc} mm　　候选窗口 {p[2]-p[0]:.2f} × {p[3]-p[1]:.2f} mm')
        self.draw()
