"""Opt-in check of the actual offline desktop workflow, using only bundled inputs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import time
import tkinter as tk

from . import APP_NAME, DESKTOP_BUILD, __version__


def exercise(app, output, *, hold=0.):
    """Run a dedicated App instance. Keep outcomes separate from physical observations."""
    folder=Path(output).resolve()
    folder.mkdir(parents=True,exist_ok=False)
    if app.service_page or app.busy or app.print_page:
        raise RuntimeError("自检需使用单独启动的初始窗口。")
    root=app.root
    errors=[]
    previous=root.report_callback_exception
    root.report_callback_exception=lambda kind,value,tb:errors.append(kind.__name__)
    result=dict(version=__version__,passed=False,live_eda=False,physical_test=False,
                input="samples/layout/dual",stages=[],records=[])
    status=folder/"self-test.json"

    def publish():
        status.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n","utf8")

    def ensure(ok,reason):
        if not ok:
            raise RuntimeError(reason)

    def settle(page, *, frame=False):
        end=time.monotonic()+180
        while True:
            root.update()
            ensure(not errors,"自检窗口回调失败。")
            if not page.busy and not (frame and (page.painting or page.frame_timer)):
                break
            ensure(time.monotonic()<end,"自检等待超时。")
            time.sleep(.015)
        if frame:
            ensure(page.rendered_image is not None,"当前装配图未生成。")

    def step(label):
        result["stages"].append(label)
        publish()
        root.title(f"联动自检 · {label} · {APP_NAME} {DESKTOP_BUILD}")
        end=time.monotonic()+hold
        while time.monotonic()<end:
            root.update()
            time.sleep(.025)

    def click(widget):
        ensure(widget.instate(["!disabled"]),"操作入口处于禁用状态。")
        widget.invoke()
        settle(s)

    def export():
        click(s.export_btn)
        ensure(s.paths and s.saved_manifest["exported"]==["Z05"],"应只导出 Z05 前窗。")
        path=s.paths["record"]
        result["records"].append(path.relative_to(folder).as_posix())
        return path

    try:
        publish()
        app.service_button.invoke()
        s=app.service_page
        ensure(s and s.demo,"未进入内置共壳案例。")
        s.output_parent=folder/"reports"
        s.note_folder=folder/"notes"
        settle(s)
        ensure(s.result and s.result["static_counts"]=={"clear":28}
               and [r["shell"] for r in s.result["rows"]]==["blocked","blocked"],
               "原壳应为静态通过、两版通道受阻。")
        step("原壳受阻")
        click(s.model_btn)
        ensure(s.job and s.job.report["counts"]=={"same":4,"reprint":1}
               and all(r["shell"]=="clear" and r["state"]=="touch" for r in s.result["rows"]),
               "开窗后应保留贴面提示并只重打一个区域。")
        original=s.job.stamp
        step("试开副本")
        if root.winfo_ismapped():
            click(s.display_btn)
            settle(s,frame=True)
            ensure(s.volume and s.view_mode=="xray","未切换半透明装配图。")
            step("装配预览")
            click(s.display_btn)
        click(s.sweep_btn)
        ensure(s.trace and len(s.trace["samples"])==51 and "D2" in s.trace["samples"][-1]["conflicts"],
               "固定开窗副本反查未检出末档干涉。")
        result["samples"]=len(s.trace["samples"])
        s.select_sample(50)
        step("试移范围")
        click(s.trials_btn)
        ensure(s.zkey=="Z05","未选中变化试件。")
        step("试件变更")
        click(s.notes_btn)
        ensure(s.tab=="notes" and s.note_apply.instate(["disabled"]),"未实测时不得带入补偿。")
        step("空白实测页")
        click(s.trials_btn)
        first=export()
        ensure(first.with_name("sweep.json").is_file(),"导出遗漏试移数据。")
        click(s.print_btn)
        ensure(app.print_page,"未进入局部试打。")
        local=app.print_page
        settle(local)
        ensure(local.part and local.mode=="crop" and local.generate_button.instate(["!disabled"]),
               "局部试打未接到可裁切的方案。")
        local.generate_button.invoke()
        settle(local)
        ensure(local.trial,"局部裁切失败。")
        result["cropped_sha256"]=hashlib.sha256(local.trial.data).hexdigest()
        ensure(result["cropped_sha256"]==s.saved_manifest["files"]["trials/Z05/source-crop.stl"],
               "局部试打重新裁切的前窗与联动导出不同。")
        step("局部试打")
        app.print_page.back_button.invoke()
        settle(s)
        ensure(s.zkey=="Z05" and not app.print_page,"返回后未保留选区。")
        click(s.sweep_btn)
        s.select_sample(50)
        click(s.apply_sample)
        ensure(not s.job and not s.paths and "D2" in s.explanation.get(),"带回位置未清除旧结果或未显示干涉。")
        step("带回原壳")
        click(s.model_btn)
        b=s.result["rows"][1]
        ensure(s.job and b["shell"]=="clear" and b["state"]=="blocked" and s.result["settings"]["move_b"]==2
               and any(c["ref"]=="D2" and c["state"]=="blocked" for c in b["body_conflicts"]),
               "再次开窗不应消除 J1 与 D2 的本体干涉。")
        step("二次开窗仍干涉")
        second=export()
        model=app.project_root/"samples/curved/dome-clear.stl"
        pair=app.project_root/"samples/layout/dual"
        for path,name in ((second,"重开试移方案"),(first,"重开原方案")):
            s.reopen_record(path,model,pair)
            settle(s)
            ensure(s.job and s.paths and s.paths["record"]==path,"重开后导出物无法复核。")
            if path==first:
                ensure(s.job.stamp==original and s.trace_limits==[-3,2,.1],"原方案复核依据发生变化。")
            step(name)
        ensure(not errors,"自检存在窗口回调异常。")
        result["passed"]=True
        return result
    except Exception as exc:
        result["error"]=type(exc).__name__
        result["reason"]=str(exc) if type(exc) is RuntimeError else "请检查样件完整性、输出位置与窗口状态。"
        raise
    finally:
        root.report_callback_exception=previous
        publish()


def launch(output,project_root):
    from .display import enable_system_dpi_awareness
    from .ui import App
    enable_system_dpi_awareness()
    root=tk.Tk()
    app=App(root,project_root)
    root.title(f"联动自检 · {APP_NAME} {DESKTOP_BUILD}")
    try:
        exercise(app,output,hold=1.2)
    except tk.TclError as exc:
        raise RuntimeError("请保留自检窗口直至流程结束。") from exc
    finally:
        try:
            if root.winfo_exists():
                app.close()
        except tk.TclError:
            pass
