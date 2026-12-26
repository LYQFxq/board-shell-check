"""Editable regions, zero-copy geometry comparison and the print handoff."""
from pathlib import Path
import os
import tkinter as tk
from tkinter import ttk,filedialog

from .ui_lifetime import watch
from .core import ValidationError
from .ui_service_form import button,tag,line,label,entry,grid
from .ui_navigation import choice
from .ui_theme import FACE,INK,AMBER,RED,GREEN,MUTED,WASH
from .service_export import verify_saved
from .service_layout import suggested_zone
from .service_project import regions,read_zones
from .service_report import ACTIONS
from .ui_trial_preview import TrialPreview
from .orbit import orbit_angles


def trial_controls(w):
    p=w.px
    w.check_tab=button(w,w.head,"通道剖面",lambda:w.switch("check"),"Compact","right")
    w.trials_btn=button(w,w.head,"试件变更",lambda:w.switch("zones"),"Compact","right")
    w.open_btn=button(w,w.footer,"查看复核",w.show_export,"Tint","right")
    w.folder_btn=button(w,w.nav,"输出位置",w.set_folder,"Nav","right")
    w.zleft=left=ttk.Frame(w.left)
    w.zright=right=ttk.Frame(w.right)
    w.changed_only=tk.BooleanVar(w.top,True)
    w.zone_name=tk.StringVar(w.top)
    w.zcoord=[tk.StringVar(w.top) for _ in range(6)]
    w.base_text=tk.StringVar(w.top,"与开窗前的壳体对比")
    w.info3d=tk.StringVar(w.top)
    w.zone_summary=tk.StringVar(w.top)
    w.zoom3=1.14
    w.yaw,w.pitch=26.,24.
    w.zkey=w.drag=w.paint_id=None
    w.zdirty=w.zupdate=False
    label(left,"基准壳体",style="Section",anchor="w",pady=(p(5),p(4)))
    tag(left,w.base_text,pady=p(3))
    f=line(left,p(4))
    button(w,f,"选择上一版 STL",w.choose_baseline,"Compact",grow=True)
    button(w,f,"清除",lambda:w.set_baseline(None))
    label(left,"限毫米、同基准、单个闭壳",anchor="w",pady=p(2))
    ttk.Separator(left).pack(fill="x",pady=p(9))
    f=line(left,p(3))
    label(f,"局部验证范围",style="Section",side="left")
    button(w,f,"读入清单",w.import_zones,"Compact","right")
    f=line(left,p(4))
    label(f,"名称",side="left")
    name=entry(w,f,w.zone_name)
    name.configure(justify="left")
    f=line(left,p(2))
    for title in ("轴","起点 mm","终点 mm"):
        ttk.Label(f,text=title,style="Muted.TLabel",anchor="center",width=3 if title=="轴" else 8).pack(
            side="left",expand=title!="轴",fill="x")
    for i,a in enumerate("XYZ"):
        f=line(left,p(3))
        ttk.Label(f,text=a,style="Muted.TLabel",width=3,anchor="center").pack(side="left")
        entry(w,f,w.zcoord[i],6)
        entry(w,f,w.zcoord[i+3],6)
    f=line(left,p(4))
    w.update_zone=button(w,f,"应用修改",w.apply_zone,"Tint",grow=True)
    button(w,f,"新增",lambda:w.apply_zone(True),"Compact",grow=True)
    button(w,f,"移除",w.remove_zone,"Compact",grow=True)
    f=line(left,p(3))
    button(w,f,"按窗口建议选区",w.suggest,"Compact",grow=True)
    button(w,f,"还原",w.refresh_zone)
    ttk.Separator(left).pack(fill="x",pady=p(8))
    f=line(left,p(3))
    w.original_btn=button(w,f,"按原壳生成",lambda:w.cut(False),"Tint",grow=True)
    w.opening_btn=button(w,f,"试开副本",w.cut,"Action",grow=True)
    w.only_new=ttk.Checkbutton(left,text="仅导出首次和建议重打的试件",variable=w.changed_only,command=w.export_scope)
    w.only_new.pack(anchor="w",pady=p(8))
    w.controls.append(w.only_new)
    w.print_btn=button(w,line(left,p(3)),"将所选范围转入局部试打",w.to_print,"Compact",grow=True)
    for var in [w.zone_name,*w.zcoord]:
        watch(w.page, var, w.zone_dirty)
    f=line(right,p(3))
    button(w,f,"复位",w.reset_orbit,"Compact","right")
    w.orbit_help=ttk.Label(f,textvariable=w.info3d,style="Strong.TLabel",width=1)
    w.orbit_help.pack(side="left",fill="x",expand=True)
    w.c3=cv=tk.Canvas(right,bg=WASH,highlightthickness=0,width=1,height=1)
    w.trial_preview = TrialPreview(cv)
    cv.pack(fill="both",expand=True,pady=p(4))
    w.c3.bind("<Configure>",lambda e:w.schedule_3d())
    cv.bind("<ButtonPress-1>",w.begin_orbit)
    cv.bind("<B1-Motion>",w.move_orbit)
    cv.bind("<ButtonRelease-1>",w.end_orbit)
    from .view_controls import Navigation
    w.trial_nav=Navigation(cv,w,"zoom3",w.schedule_3d,normal=1.14,spatial=True,
                           enabled=lambda:bool(w.job and w.zkey in w.job.trials and not w.zdirty),
                           rotate=(w.begin_orbit,w.move_orbit,w.end_orbit))
    cv.bind("<Double-Button-3>",lambda e:w.reset_orbit())
    f=line(right,p(4))
    label(f,"拖动旋转　滚轮缩放",side="right")
    ttk.Label(f,textvariable=w.zone_summary,style="Strong.TLabel",width=1).pack(side="left",fill="x",expand=True)
    f=line(right,p(3))
    w.zone_table=grid(w,f,(("key","编号",52,"center"),("label","区域",122,"w"),
                           ("state","建议",108,"center"),("size","试件外廓 mm",203,"e"),
                           ("delta","体积变化 mm³",116,"e")),5)
    w.zone_table.bind("<<TreeviewSelect>>",w.select_zone)
    w.znote=tk.StringVar(w.top)
    tag(right,w.znote,pady=p(4))


class Trials:
    def switch(self,tab):
        if self.busy or not self.study:
            return
        if self.zdirty and tab!="zones":
            self.note("请应用或还原区域修改，再切换。",AMBER)
            return
        if tab=="notes" and (not self.job or not self.job.trials):
            self.note("先生成试件，再记录试装。",AMBER)
            return
        if tab==self.tab:
            return
        if tab!="check" and not self.valid_job():
            return
        if tab=="zones" and self.areas is None:
            if not self.result:
                self.note("请先检查工作面，再确定需要验证的区域。",AMBER)
                return
            self.areas=[suggested_zone(self.study,self.result)]
        if self.tab=="sweep":
            self.headline.set(self.base_headline)
            self.detail.set(self.base_detail)
        if tab=="sweep":
            self.base_headline=self.headline.get()
            self.base_detail=self.detail.get()
        if self.tab == "zones":
            self.drag = None
            self.trial_preview.clear()
        self.tab=tab
        self.settings.pack_forget()
        self.panel.pack_forget()
        self.zleft.pack_forget()
        self.zright.pack_forget()
        self.nleft.pack_forget()
        self.nright.pack_forget()
        self.sleft.pack_forget()
        self.sright.pack_forget()
        choice(self.sweep_btn,tab=="sweep")
        choice(self.notes_btn,tab=="notes")
        choice(self.check_tab,tab=="check")
        choice(self.trials_btn,tab=="zones")
        if tab=="zones":
            self.zleft.pack(fill="both",expand=True)
            self.zright.pack(fill="both",expand=True)
            self.show_zones()
        elif tab=="notes":
            self.show_notes()
        elif tab=="sweep":
            self.show_range()
        elif tab=="check":
            self.settings.pack(fill="both",expand=True)
            self.panel.pack(fill="both",expand=True)
            self.draw()
        self.sync()

    def zone_sync(self,ready):
        ok=ready and self.job and not self.zdirty
        for btn,valid in ((self.open_btn,ok and self.paths),(self.export_btn,ok),
                          (self.print_btn,ok and self.zkey in self.job.trials),
                          (self.original_btn,not self.zdirty),(self.opening_btn,not self.zdirty)):
            if not valid:
                btn.state(["disabled"])

    def choose_baseline(self):
        path=filedialog.askopenfilename(parent=self.top,title="选择同一装配坐标的上一版毫米壳体",
                                        filetypes=[("STL","*.stl")])
        if path:
            self.set_baseline(Path(path))

    def set_baseline(self,path):
        self.baseline=path
        self.base_text.set(path.name if path else "与开窗前的壳体对比")
        self.reset_trials()
        self.note("基准已更新，请重新生成试件。")

    def set_folder(self):
        d=filedialog.askdirectory(parent=self.top,title="选择联动输出父目录")
        if d:
            self.output_parent=Path(d)
            self.note("后续文件将保存到 "+d)

    def export_scope(self):
        self.paths=None
        self.sync()
        self.note("导出范围已更改。原有文件已保留。")

    def reset_trials(self):
        self.clear_trace()
        if self.job and self.job.proposal:
            self.show_result_of_source()
        self.job=self.paths=None
        if self.tab=="zones":
            self.show_zones()
        self.sync()

    def show_result_of_source(self):
        d=self.job.report["before"]
        self.job=None
        self.show_result(d)

    def show_zones(self):
        if self.tab!="zones" or not self.areas:
            return
        table=self.zone_table
        table.delete(*table.get_children())
        rows=self.job.report["zones"] if self.job else []
        for i,area in enumerate(self.areas):
            key=f"Z{i+1:02}"
            action,size,diff,tag="待生成","—","—","plain"
            if rows:
                zone=rows[i]
                a,b=zone["previous"],zone["current"]
                action=ACTIONS[zone["action"]]
                if b:
                    size=" × ".join(f"{x:.2f}" for x in b["size_mm"])
                    if a:
                        delta=b["volume_mm3"]-a["volume_mm3"]
                        diff=f"{delta:+.2f}" if abs(delta)>.005 else "0.00"
                tag={"review":"warn","reprint":"bad","new":"plain","same":"plain"}[zone["action"]]
            table.insert("","end",iid=key,values=(key,area["label"],action,size,diff),tags=(tag,))
        if not self.zkey or not table.exists(self.zkey):
            self.zkey=next((r["key"] for r in rows if r["action"] in ("reprint","new")),table.get_children()[-1])
        self.zone_summary.set("　".join(f"{ACTIONS[k]} {v}" for k,v in self.job.report["counts"].items())
                              if self.job else f"已设 {len(self.areas)} 个区域，等待生成")
        table.selection_set(self.zkey)
        table.see(self.zkey)
        self.refresh_zone()

    def select_zone(self,event=None):
        sel=self.zone_table.selection()
        if not sel or sel[0]==self.zkey or self.tab!="zones":
            return
        if self.zdirty or self.busy:
            self.zone_table.selection_set(self.zkey)
            self.note("请先应用或还原当前编辑。",AMBER)
            return
        self.zkey=sel[0]
        self.refresh_zone()

    def refresh_zone(self):
        self.drag = None
        self.trial_preview.clear()
        if not self.areas or not self.zkey:
            return
        index=int(self.zkey[1:])-1
        area=self.areas[index]
        self.zupdate=True
        try:
            self.zone_name.set(area["label"])
            for var,value in zip(self.zcoord,area["box"]):
                var.set(str(value))
        finally:
            self.zupdate=False
        self.zdirty=False
        self.znote.set(self.job.report["zones"][index]["reason"] if self.job else "请按原壳生成，或试开副本。")
        self.info3d.set(f'{self.zkey}　{area["label"]}　·　装配坐标裁取')
        self.reset_orbit()
        self.sync()

    def zone_dirty(self,*_):
        if self.zupdate or self.busy or not self.active:
            return
        self.zdirty=True
        self.drag = None
        self.trial_preview.clear()
        self.znote.set("编辑中。应用后将清除旧试件，或点还原再查看原结果。")
        self.sync()
        self.schedule_3d()

    def keep_regions(self):
        self.custom_areas=True
        self.area_cache[self.v["ref"].get(),self.v["direction"].get()]=self.areas

    def apply_zone(self,append=False):
        try:
            zone=dict(label=self.zone_name.get(),box=[v.get() for v in self.zcoord])
            updated=list(self.areas)
            if append:
                updated.append(zone)
            else:
                updated[int(self.zkey[1:])-1]=zone
            self.areas=regions(updated)
        except ValueError as exc:
            self.note(exc,RED)
            return
        if append:
            self.zkey=f"Z{len(self.areas):02}"
        self.zdirty=False
        self.keep_regions()
        self.reset_trials()
        self.note("区域已应用，请重新生成。")

    def remove_zone(self):
        if len(self.areas)<=1:
            self.note("请保留一个区域。可直接修改其坐标。",AMBER)
            return
        self.areas.pop(int(self.zkey[1:])-1)
        self.zkey=None
        self.zdirty=False
        self.keep_regions()
        self.reset_trials()
        self.note("仅移除当前选区，已导出文件未改动。")

    def import_zones(self):
        d=filedialog.askopenfilename(parent=self.top,title="读取毫米局部选区",filetypes=[("选区文件","*.json")])
        if d:
            try:
                self.areas=read_zones(d)
            except (ValueError,OSError) as exc:
                self.note(exc,RED)
                return
            self.zkey=None
            self.zdirty=False
            self.keep_regions()
            self.reset_trials()
            self.note("已读入选区。请确认模型基准一致。")

    def suggest(self):
        if not self.result:
            self.note("请回通道剖面完成检查。",AMBER)
            return
        zone=suggested_zone(self.study,self.result)
        self.zone_name.set(zone["label"])
        for v,x in zip(self.zcoord,zone["box"]):
            v.set(str(x))
        self.note("已填入开口周边 6 mm 的建议范围，点应用修改或新增。")

    def reset_orbit(self):
        self.drag = None
        self.trial_nav.clear()
        self.yaw,self.pitch=26.,24.
        self.schedule_3d()

    def begin_orbit(self,event):
        self.drag=event.x,event.y,self.yaw,self.pitch

    def move_orbit(self,event):
        if self.drag:
            x,y,a,b=self.drag
            self.yaw,self.pitch=orbit_angles(a,b,event.x-x,event.y-y,sense=-1)
            self.schedule_3d()

    def end_orbit(self, event):
        self.move_orbit(event)
        self.drag = None

    def schedule_3d(self):
        if not self.active or self.tab!="zones" or self.paint_id:
            return
        self.paint_id=self.top.after(8,self.render_trial)

    def render_trial(self):
        self.paint_id=None
        if self.tab!="zones" or not self.active:
            return
        cv=self.c3
        width,height=cv.winfo_width(),cv.winfo_height()
        if width<40 or height<40:
            self.trial_preview.clear()
            return
        cv.delete("trial-message")
        if not self.job or self.zkey not in self.job.trials or self.zdirty:
            self.trial_preview.clear()
            cv.create_text(width/2,height/2,text="选区尚未应用" if self.zdirty else "等待有效试件",
                           font=(FACE,11),fill=MUTED,tags="trial-message")
            return
        triangles=self.job.trials[self.zkey].triangles
        self.trial_preview.show(triangles, (min(1600, width), min(960, height)),
                                (width/2, height/2), self.px(10), self.yaw, self.pitch, self.zoom3, self.trial_nav.offset)

    def show_export(self):
        if self.job and self.paths and self.valid_job():
            try:
                self.verify_source()
                verify_saved(self.job,self.paths["record"],self.saved_manifest)
                os.startfile(self.paths["html"])
            except (OSError,ValueError) as exc:
                self.paths=None
                self.note(str(exc),RED)
                self.sync()

    def to_print(self):
        if self.busy or not self.job or self.zdirty or self.zkey not in self.job.trials:
            return
        if not self.paths:
            self.export(then=self.to_print)
            return
        job,paths,key=self.job,self.paths,self.zkey
        def guarded():
            self.verify_source()
            verify_saved(job,paths["record"],self.saved_manifest)
            return (paths["shell"],"mm",job.report["zones"][int(key[1:])-1]["box"],job.report["shell_sha256"])
        def show(source):
            from .ui_print import open_print
            page=open_print(self.app,source=source)
            if page:
                page.output_parent=self.output_parent/"局部试打"
        self.run(guarded,show,"正在核对本次导出和选区坐标…")
