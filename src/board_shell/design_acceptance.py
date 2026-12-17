"""Self-contained offline desktop checks. No EDA startup, desktop input or screen capture."""
import json
import os
from pathlib import Path
import time
import tkinter as tk

from . import __version__
from .layout_export import replay_bundle
from .layout_reuse import output_allowed


def exercise(app, folder):
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    root = app.root
    if app.layout_page or app.busy or root.state() != "withdrawn":
        raise RuntimeError("请单独启动隐藏的设计自检。")
    errors = []
    prev = root.report_callback_exception
    root.report_callback_exception = lambda kind,value,tb: errors.append(f"{kind.__name__} {value}")
    record = dict(version=__version__, passed=False, live_eda=False, physical_test=False,
                  ui="Tk hidden", sample="samples/layout", stages=[])
    status = folder/"self-test.json"

    def save():
        status.write_text(json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False)+"\n","utf8")

    def step(label, **facts):
        record["stages"].append(dict(action=label, **facts))
        save()

    def ensure(ok, reason):
        if not ok:
            raise RuntimeError(reason)

    def wait():
        end = time.monotonic()+120
        while True:
            root.update()
            ensure(not errors, "界面回调异常 "+" / ".join(errors))
            if not w.busy:
                return
            ensure(time.monotonic()<end, "自检操作超时")
            time.sleep(.01)

    def click(widget):
        ensure(widget.instate(["!disabled"]), "不可用的操作 "+widget.cget("text"))
        widget.invoke()
        wait()

    def store(name):
        path = folder/(name+".bscproj")
        w.save_to(path)
        wait()
        ensure(path.is_file() and not w.changed, w.status.get())
        return path

    def restore(path):
        w.read_design(path)
        wait()
        ensure(w.project_path==path and w.document is not None, w.status.get())

    def export(name, modes=()):
        dest = folder/name
        w.export_to(dest, modes)
        wait()
        ensure(w.last==dest, w.status.get())
        review = w.scene.proof.path.parent if w.scene["kind"]=="dual" else None
        ensure(replay_bundle(dest, review, expected_plan=w.plan)==w.report, "复核结果与当前界面不符")
        return dest

    save()
    try:
        app.layout_button.invoke()
        w=app.layout_page
        ensure(w is not None, "未能打开设计工程")
        wait()
        w.face.set("前板")
        w.view_changed()
        click(w.import_button)
        e=w.editor
        e.scan_path(app.project_root/"samples/layout/camera-44.stl")
        wait()
        ensure(len(e.features)==5, "镜头圆形识别结果不符")
        e.vars["id"].set("LENS")
        e.vars["name"].set("试装镜头")
        e.vars["kind"].set("摄像头")
        click(e.all_holes)
        e.table.selection_set("2")
        click(e.to_window)
        click(e.save_button)
        ensure(w.selected=="LENS1" and len(w.report["members"][0]["holes"])==4,"未放入四孔镜头")
        step("识别并指定镜头孔窗", holes=4, windows=1)

        click(w.freeze_button)
        click(w.require_reuse)
        w.v["turn"].set("180")
        w.v["rotate"].set(True)
        click(w.apply_button)
        path=store("镜头错窗")
        restore(path)
        w.results.selection_set("0")
        wait()
        ensure(w.report["passed"] and not output_allowed(w.report) and
               w.report["reuse"]["blocking"]==1 and w.focused_cut["delta"]==[-6.,0.],
               "未定位偏心窗口")
        step("保存重开并定位错窗", delta_mm=w.focused_cut["delta"], mechanical_passed=True)
        click(w.review.button)
        w.review.filter.set("需改")
        ensure(len(w.review.rows)==1,"错窗复核项数量不符")
        click(w.review.act)
        ensure(w.review.current and w.review.current.kind=="cut" and w.focused_cut["delta"]==[-6.,0.],
               "改版复核未同步孔窗与位置")
        step("从复核列表定位前板窗口", item=w.review.current.title, count=w.review.bad)
        dest=export("错窗")
        ensure((dest/"改版复核.csv").is_file(),"缺少改版复核依据")
        ensure(not any(f.suffix in (".dxf",".stl") for f in dest.iterdir()),"旧壳未确认时误出图")
        step("拦截错窗底图并回读问题报告", output_allowed=False)
        click(w.explore_button)
        ensure(w.proposal and not output_allowed(w.report) and output_allowed(w.proposal["report"]),
               "未在固定孔窗条件下得到复位预览")
        ensure(not w.review.rows and w.review.bad==1,"预览替换了当前复核结论")
        click(w.accept_move)
        ensure(w.review.bad==0,"应用后仍残留错窗")
        ensure(w.selected_row()["turn"]==0 and output_allowed(w.report),"镜头复位失败")
        click(w.undo_button)
        ensure(not output_allowed(w.report),"撤销复位失败")
        click(w.redo_button)
        ensure(output_allowed(w.report),"重做复位失败")
        w.review.filter.set("全部")
        w.review.table.selection_set(next(k for k,v in w.review.rows.items() if v.kind=="trial"))
        wait()
        ensure(w.notebook.select()==str(w.trial_tab),"未定位局部试装")
        step("单件试排、复位、撤销与重做", turn=0, reuse=w.report["reuse"]["status"])
        dest=export("复位",("panel","frame"))
        ensure(len(list(dest.glob("*.stl")))==2 and (dest/"front.dxf").exists(),"缺少面板、骨架或底图")
        step("生成并逐字节重验前板及两类试件", files=sorted(p.name for p in dest.iterdir()))
        store("镜头复位")
        w.sample("lid")
        wait()
        ensure(w.scene["kind"]=="dual" and w.report["issues"],"未读到两版 PCB 障碍")
        initial=len(w.report["issues"])
        click(w.explore_button)
        click(w.accept_move)
        ensure(w.report["passed"],"双板风扇未排除机械冲突")
        step("双板共壳试移风扇", initial_issues=initial, position=w.selected_row()["uv"],
             reserve_mm=w.report["reserve"], projection_pct=w.report["cooling"]["projection_pct"])
        old_report=w.report
        restore(store("共壳风扇"))
        ensure(old_report==w.report,"工程内共壳证据还原不一致")
        export("风扇")
        proof=w.scene.proof.path
        ensure(w.close() and not proof.exists(),"临时共壳副本尚未释放")
        step("从内嵌依据重算 A/B 占位与投影，重验导出包")
        record["passed"]=True
        return record
    except Exception as exc:
        record["failure"]=str(exc)
        raise RuntimeError("设计工程自检失败，"+str(exc)) from exc
    finally:
        root.report_callback_exception=prev
        save()


def launch(output, project_root):
    from .display import enable_system_dpi_awareness
    from .ui import App
    enable_system_dpi_awareness()
    os.environ["BOARDSHELL_LIBRARY"]=str(Path(output).resolve()/"隔离元件库")
    root=tk.Tk()
    root.withdraw()
    app=App(root,project_root)
    try:
        exercise(app,output)
    finally:
        app.close()
