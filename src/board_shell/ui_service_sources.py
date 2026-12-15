"""Switch an explicit same-datum shell or reproduce an exported decision offline."""
from pathlib import Path
from tkinter import filedialog

from .core import ValidationError
from .curve_study import analyse
from .service import assess
from .service_export import load_record, replay, verify_saved
from .service_project import digest,demo_zones
from .ui_service_form import button
from .ui_theme import GREEN,RED,AMBER


def sources(w):
    w.restore_btn=button(w,w.nav,"重开记录",w.select_record,"Nav","right")
    w.source_btn=button(w,w.nav,"更换壳体",w.select_shell,"Nav","right")
    w.saved_manifest=None


def _ask(w,title):
    value=filedialog.askopenfilename(parent=w.top,title=title,filetypes=[("STL","*.stl")])
    return Path(value) if value else None


class Sources:
    def select_shell(self):
        path=_ask(self,"更换为同装配原点和轴向的毫米单壳，沿用当前包络")
        if path:
            self.change_shell(path)

    def change_shell(self,path):
        if not self.study or self.busy or self.zdirty:
            return
        original=self.study
        r=original.report
        previous_demo=self.demo
        ref,opts=self.params()
        if self.tab!="check":
            self.switch("check")
        self.clear()

        def compute():
            if self.guard:
                self.guard()
            new=analyse(path,"mm",review=self.review,items=r["manual"],gap=r["requested_mm"],shift=r["shift_mm"])
            if new.report["review_hashes"]!=r["review_hashes"]:
                raise ValidationError("两版复核来源有变，请回上一级重新检查。")
            return new,assess(new,ref,**opts)

        def show(data):
            self.study,result=data
            self.demo=previous_demo and self.study.path.parent==self.group.resolve() and self.study.path.stem in (
                "dome","dome-clear","dome-rib")
            self.set_source(ref,result["settings"])
            self.baseline=None
            self.base_text.set("与开窗前的壳体对比")
            self.zkey=None
            if not self.custom_areas:
                self.areas=(demo_zones(self.group) if self.demo and ref=="J1"
                            and opts["direction"]=="-Y" else None)
            self.show_result(result)
            self.note("已换壳，沿用包络、方向和试移。请核对装配坐标及验证范围，另选上一版进行对比。",AMBER)
        self.run(compute,show,"读入新壳体，按当前包络重新检查…")

    def select_record(self):
        if self.busy or self.zdirty:
            return
        path=filedialog.askopenfilename(parent=self.top,title="选择已导出的 service.json",
                                         filetypes=[("联动记录","service.json")])
        if not path:
            return
        try:
            r=load_record(Path(path))["result"]
            # Test only explicit inputs or bundled examples; never open arbitrary recorded paths.
            candidates=[self.group/(s+".stl") for s in ("dome-clear","dome","dome-rib","palm")]
            from .ui_curve import CurvePage
            candidates.extend(self.group/"irregular"/(s+".stl") for s in CurvePage.examples)
            if self.study:
                candidates.insert(0,self.study.path)
            stl=next((x for x in candidates if x.is_file() and digest(x.read_bytes())==r["source_sha256"]),None)
            if not stl:
                stl=_ask(self,"选择计算时使用的原始 STL（开窗之前）")
                if not stl:
                    return
            review=baseline=None
            if r["review_hashes"]:
                if self.study and self.study.report["review_hashes"]==r["review_hashes"]:
                    review=self.review
                if not review:
                    value=filedialog.askopenfilename(parent=self.top,title="选择当时两版复核的 review.json",
                                                     filetypes=[("两版复核","review.json")])
                    if not value:
                        return
                    review=Path(value).parent
            if r["baseline_kind"]=="file":
                baseline=_ask(self,"选择当时用于对比的上一版壳体")
                if not baseline:
                    return
        except (OSError,ValueError,KeyError,TypeError) as exc:
            self.note(f"记录无法识别，请重新选择。{exc}",RED)
            return
        self.reopen_record(Path(path),stl,review,baseline)

    def reopen_record(self,path,stl,review=None,baseline=None):
        if self.busy or self.zdirty:
            return
        if self.tab!="check":
            self.switch("check")
        path=Path(path)
        self.clear()
        def compute():
            m=load_record(path)
            job=replay(stl,path,self.workspace,review=review,baseline=baseline)
            verify_saved(job,path,m)
            return job,m

        def show(pair):
            job,m=pair
            r=job.report
            a=r["after"]
            self.job=job
            self.saved_manifest=m
            self.study=job.study
            self.guard=None
            self.demo=False
            self.review=review
            self.baseline=job.baseline
            self.base_text.set(self.baseline.name if self.baseline else "与开窗前的壳体对比")
            self.paths=dict(record=path,html=path.parent/"联动复核.html",shell=path.parent/"shell.stl",
                            dxf=path.parent/("window-"+a["axes"]+".dxf"))
            self.areas=[dict(label=z["label"],box=z["box"]) for z in r["zones"]]
            self.zkey=None
            self.area_cache.clear()
            self.changed_only.set(m["changed_only"])
            if m.get("sweep"):
                self.syncing=True
                try:
                    for var,value in zip(self.sweep_parameters,m["sweep"]):
                        var.set(str(value))
                    self.trace_limits=m["sweep"]
                finally:
                    self.syncing=False
            self.identity_text="从已存记录复算。当前使用留存的模型、元件包络与复核快照。"
            self.set_source(a["ref"],a["settings"])
            self.custom_areas=False
            if not r["auto_zone"]:
                self.keep_regions()
            self.show_result(a)
            self.note("已按记录复算并核对所有导出文件。不会改写原复核包。",GREEN)

        self.run(compute,show,"从原壳和输入快照重算各验证区，并逐一比对文件…")
