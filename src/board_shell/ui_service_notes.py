"""Notes belong to a specific coupon, metric, mating part and process."""
import tkinter as tk
from tkinter import ttk,filedialog

from .ui_lifetime import watch
from .core import ValidationError
from .service_feedback import (METRICS,FITS,RESULTS,measurements,capture,load_note,
                               save_note,review_note,correction)
from .ui_service_form import button,tag,line,label,entry,combo,grid
from .ui_theme import RED,MUTED,GREEN,AMBER
from .ui_navigation import choice
from .service_report import MODES

FIELDS={"machine":"设备","material":"材料","orientation":"打印方向","layer_mm":"层高 mm",
        "mate":"配合件","purpose":"验证目的"}


def note_controls(w):
    p=w.px
    w.notes_btn=button(w,w.head,"实测回填",lambda:w.switch("notes"),"Compact","right")
    w.nleft=left=ttk.Frame(w.left)
    w.nright=right=ttk.Frame(w.right)
    var=lambda v="":tk.StringVar(w.top,v)
    w.nv={k:var() for k in (*FIELDS,"metric","actual","limit","fit","comment")}
    w.nv["fit"].set(FITS["untested"])
    w.nkey,w.expected,w.note_status,w.note_delta=var(),var(),var(),var()
    w.note_desc,w.current_title,w.history_title=var(),var(),var()
    w.confirmed=tk.BooleanVar(w.top,False)
    w.history=[]
    w.history_index=None
    w.drafts={}
    w.draft_key=None
    label(left,"当前试件",style="Section",anchor="w",pady=p(5))
    f=line(left,p(4))
    w.nselect=combo(w,f,w.nkey,(),7)
    w.metric=combo(w,f,w.nv["metric"],(),13)
    tag(left,w.current_title,"Strong",pady=p(5))
    tag(left,w.expected,"Blue",pady=p(7))
    ttk.Separator(left).pack(fill="x",pady=p(8))
    for k,caption in (("actual","实测 mm"),("limit","允许 ± mm"),("fit","配合情况"),("comment","备注")):
        f=line(left,p(5))
        ttk.Label(f,text=caption,style="Muted.TLabel",width=10).pack(side="left")
        if k=="fit":
            combo(w,f,w.nv[k],list(FITS.values()),11)
        else:
            val=entry(w,f,w.nv[k],10)
            if k=="comment":
                val.configure(justify="left")
    tag(left,w.note_delta,"Strong",pady=p(8))
    tick=ttk.Checkbutton(left,text="数值来自本人实物测量",variable=w.confirmed,command=w.origin_change)
    tick.pack(anchor="w",pady=p(6))
    w.controls.append(tick)
    label(left,"未勾选时只保存为练习记录",anchor="w",pady=p(2))
    w.note_save=button(w,line(left,p(9)),"保存练习记录",w.write_note,"Action",grow=True)
    label(right,"打印与配合条件",style="Section",anchor="w",pady=p(4))
    for pair in (("machine","material"),("orientation","layer_mm"),("mate","purpose")):
        f=line(right,p(4))
        for k in pair:
            ttk.Label(f,text=FIELDS[k],style="Muted.TLabel",width=9).pack(side="left",padx=(p(7),0))
            e=entry(w,f,w.nv[k],9)
            e.configure(justify="left")
    f=line(right,p(7))
    button(w,f,"加载工艺",w.use_process,"Tint","right")
    button(w,f,"记录目录",w.choose_notes,"Compact","right")
    button(w,f,"刷新",w.reload_notes,"Compact","right")
    ttk.Label(f,textvariable=w.history_title,width=2,style="Section.TLabel").pack(side="left",expand=True,fill="x")
    frame=ttk.Frame(right)
    frame.pack(fill="both",expand=True,pady=(0,p(3)))
    w.note_table=grid(w,frame,(("time","日期",83,"center"),("kind","来源",55,"center"),
                        ("name","验证区",100,"w"),("dim","测量项",104,"center"),
                        ("num","实测 mm",85,"e"),("delta","偏差 mm",75,"e"),
                        ("fit","配合",65,"center")),4)
    w.note_table.bind("<<TreeviewSelect>>",w.choose_note)
    h=ttk.Label(right,textvariable=w.note_desc,style="Muted.TLabel",anchor="w",width=1,justify="left")
    h.pack(fill="x",pady=p(5))
    h.bind("<Configure>",lambda e:h.configure(wraplength=max(200,e.width-p(4))))
    f=line(right,p(4))
    w.note_apply=button(w,f,"带入补偿试算",w.apply_measurement,"Tint","right")
    w.history_result=ttk.Label(f,textvariable=w.note_status,width=1,style="Strong.TLabel")
    w.history_result.pack(fill="x",expand=True,side="left")
    watch(w.page, w.nkey, w.target_note)
    watch(w.page, w.nv["metric"], w.metric_change)
    for k,v in w.nv.items():
        if k!="metric":
            watch(w.page, v, w.update_measurement)


class Workshop:
    def origin_change(self):
        self.note_save.configure(text="保存实测记录" if self.confirmed.get() else "保存练习记录")
        self.update_measurement()

    def show_notes(self):
        self.nleft.pack(fill="both",expand=True)
        self.nright.pack(fill="both",expand=True)
        keys=list(self.job.trials)
        self.nselect.configure(values=keys)
        first=next((z["key"] for z in self.job.report["zones"]
                    if z["key"] in keys and z["action"] in ("reprint","new")),keys[0])
        self.nkey.set(self.zkey if self.zkey in keys else first)
        self.reload_notes()
        self.note("练习与实测分开保存。观察结果只适用于这个试件与当前工艺。")

    def target_note(self,*_):
        if self.tab!="notes" or not self.job or self.nkey.get() not in self.job.trials:
            return
        key=self.zkey=self.nkey.get()
        z=next(v for v in self.job.report["zones"] if v["key"]==key)
        self.current_title.set(z["label"])
        dims=measurements(self.job,key)
        options=[METRICS[k] for k in dims]
        self.metric.configure(values=options)
        self.nv["metric"].set(options[0])

    def metric_id(self):
        return next(k for k,v in METRICS.items() if v==self.nv["metric"].get())

    def metric_change(self,*_):
        if self.tab!="notes" or not self.job:
            return
        key=self.nkey.get()
        if self.draft_key:
            self.drafts[self.draft_key]={k:self.nv[k].get() for k in ("actual","limit","comment","fit")}
        self.draft_key=(self.job.stamp,key,self.metric_id())
        draft=self.drafts.get(self.draft_key,{})
        dims=measurements(self.job,key)
        self.design_size=size=dims[self.metric_id()]
        self.expected.set(f"设计值   {size:.3f} mm")
        for k in ("actual","limit","comment"):
            self.nv[k].set(draft.get(k,""))
        self.nv["fit"].set(draft.get("fit",FITS["untested"]))
        self.confirmed.set(False)
        self.origin_change()

    def setup_entry(self):
        return {k:self.nv[k].get() for k in FIELDS}

    def update_measurement(self,*_):
        if self.tab!="notes" or not self.active or not self.job:
            return
        self.note_delta.set("请填写实际尺寸和允许偏差")
        try:
            n=self.design_size
            d=float(self.nv["actual"].get())-n
            t=float(self.nv["limit"].get())
            if 0<=t<=1000 and 0<d+n<=20000:
                state="尺寸超差" if abs(d)>t+1.e-8 else "在限内"
                self.note_delta.set(f'偏差 {d:+.3f} mm　{state}')
        except (StopIteration,ValueError,KeyError):
            pass
        self.evaluate_note()

    def write_note(self):
        if self.busy or not self.job or self.tab!="notes":
            return
        if not self.valid_job():
            return
        try:
            values={k:v.get() for k,v in self.nv.items()}
            fit=next(k for k,v in FITS.items() if v==values["fit"])
            data=capture(self.job,self.nkey.get(),self.metric_id(),values["actual"],values["limit"],
                         self.setup_entry(),fit,origin="manual" if self.confirmed.get() else "exercise",
                         comment=values["comment"])
            path=save_note(self.job,data,self.note_folder)
            self.reload_notes(prefer=path)
            self.note("已保存"+("实测" if self.confirmed.get() else "练习")+"记录。原始图纸及复核包未修改。",GREEN)
            self.confirmed.set(False)
            self.origin_change()
        except (OSError,ValueError) as exc:
            self.note(exc,RED)

    def choose_notes(self):
        d=filedialog.askdirectory(parent=self.top,title="选择本地试装记录目录")
        if d:
            from pathlib import Path
            self.note_folder=Path(d)
            self.reload_notes()
            self.note("记录目录已更换，之前的记录留在原目录。")

    def reload_notes(self,prefer=None):
        t=self.note_table
        self.history=[]
        self.history_index=None
        t.delete(*t.get_children())
        bad=0
        try:
            paths=sorted(self.note_folder.glob("fit-*.json"),key=lambda p:p.stat().st_mtime_ns,reverse=True)
        except OSError as exc:
            paths=[]
            self.note(exc,RED)
        selected="0"
        for path in paths[:200]:
            try:
                n=load_note(path)
                source={"manual":"实测","exercise":"练习"}[n["origin"]]
                values=(path.name[4:14],source,n["label"],METRICS[n["metric"]],
                        f'{n["actual_mm"]:.3f}',f'{n["deviation_mm"]:+.3f}',FITS[n["fit"]])
                tag="plain" if n["origin"]=="exercise" else "warn" if n["status"]!="recorded" else "ok"
            except (KeyError,TypeError,ValueError,OSError):
                bad+=1
                continue
            key=str(len(self.history))
            self.history.append((path,n))
            t.insert("","end",iid=key,values=values,tags=(tag,))
            if path==prefer:
                selected=key
        title=f"记录 {len(self.history)}"
        if len(paths)>200:
            title+="（近 200 份）"
        self.history_title.set(title+(f"　跳过 {bad} 份异常" if bad else ""))
        if self.history:
            t.selection_set(selected)
            t.see(selected)
        self.choose_note()

    def choose_note(self,event=None):
        sel=self.note_table.selection()
        self.history_index=int(sel[0]) if self.history and sel else None
        self.evaluate_note()

    def use_process(self):
        if self.history_index is None:
            self.note("先选择一条历史记录。",AMBER)
            return
        n=self.history[self.history_index][1]
        from .service_feedback import process
        try:
            setup=process(n["process"])
        except (KeyError,ValueError,TypeError) as exc:
            self.note(exc,RED)
            return
        for key,val in setup.items():
            self.nv[key].set(str(val))
        self.confirmed.set(False)
        self.origin_change()
        self.note("已加载所选记录的工艺和配合条件，请核对后重新测量。")

    def note_sync(self,ready):
        if not (ready and self.job and self.job.trials and not self.zdirty):
            self.notes_btn.state(["disabled"])
        if self.tab=="notes" and ready:
            self.evaluate_note()
        else:
            self.note_apply.state(["disabled"])

    def evaluate_note(self):
        self.note_apply.state(["disabled"])
        if self.tab!="notes" or not self.job or self.busy:
            return
        self.history_result.configure(foreground=MUTED)
        if self.history_index is None:
            self.note_status.set("未选中记录")
            self.note_desc.set("记录保存在独立的本地目录，复核包不包含个人实测数据。")
            return
        n=self.history[self.history_index][1]
        try:
            p=n["process"]
            desc=(f'{n["ref"]}  /  {n["label"]}　{METRICS[n["metric"]]}　设计 {n["target_mm"]:.3f} ± {n["limit_mm"]:.3f} mm'
                  f'　{p["machine"]} · {p["material"]} · {p["orientation"]} · {p["layer_mm"]:g} mm'
                  f'　{p["mate"]} · {p["purpose"]}')
            self.note_desc.set(desc+("　"+n["comment"] if n["comment"] else ""))
            if n["origin"]=="exercise":
                self.note_status.set("练习数据，仅供演练。")
                return
            if n["metric"]!=self.metric_id():
                self.note_status.set("测量项不同，请选用同一基准。")
                return
            if not all(s.strip() for s in self.setup_entry().values()):
                self.note_status.set("请填写或加载工艺，再比对记录。")
                return
            result=review_note(self.job,self.nkey.get(),n,self.setup_entry())
            msg=result["reason"]
            if result["can_apply"]:
                self.note_apply.state(["!disabled"])
                msg+=f'　可试加 {n["suggested_mm"]:.3f} mm'
            self.note_status.set(msg)
            self.history_result.configure(foreground=GREEN if result["action"]=="recorded"
                                          and n["status"]=="recorded" else AMBER)
        except (KeyError,TypeError,ValueError,StopIteration) as exc:
            self.note_status.set("记录无法用于当前试件。"+(str(exc) if isinstance(exc,ValueError) else ""))

    def apply_measurement(self):
        if self.busy or not self.job or self.tab!="notes" or self.history_index is None:
            return
        path,old=self.history[self.history_index]
        if not self.valid_job():
            return
        try:
            n=load_note(path)
            if n!=old or self.metric_id()!=n["metric"]:
                raise ValidationError("记录已变化，请刷新后核对。")
            opts=correction(self.job,self.nkey.get(),n,self.setup_entry())
        except (ValueError,OSError,KeyError) as exc:
            self.note_apply.state(["disabled"])
            self.note(exc,RED)
            return
        self.switch("check")
        for key,num in zip(("extra_u","extra_v"),opts["extra"]):
            self.v[key].set(str(round(num,8)))
        self.followup_text="已带入补偿试算。请核对候选开口并试开副本，原模型未修改。"
        self.check()
