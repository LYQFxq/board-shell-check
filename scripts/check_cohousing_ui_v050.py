"""Run the joint desktop controls while withdrawn, with real native reads. No recordings or visible desktop acceptance."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import tkinter as tk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))

from board_shell import __version__
from board_shell.display import enable_system_dpi_awareness
from board_shell.ui import App
from board_shell.ui_cohousing import open_study


def hashes(folder):
    return {p.relative_to(folder).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def run(args):
    if not __debug__:
        raise RuntimeError("请启用断言后运行。")
    out = args.evidence.resolve()
    work = args.workspace.resolve()
    appdir = args.app.resolve()
    samples = appdir/"samples"
    if out.is_relative_to(samples) or work.is_relative_to(samples) or work.is_relative_to(out):
        raise ValueError("请使用样件之外的独立目录。")
    out.mkdir(parents=True,exist_ok=False)
    before = hashes(samples)
    enable_system_dpi_awareness()
    root = tk.Tk()
    root.withdraw()
    app = App(root,appdir)
    app.joint_runtime = work/"sessions"
    app.exe_var.set(str(args.cli))
    w = open_study(app,visible=False)
    w.output_parent = work/"results"
    start = time.monotonic()
    record = {"version":__version__,"type":"withdrawn-tk-controls-with-native-eda",
              "visual_acceptance":False,"reads":[],"cases":[]}
    errors = []
    root.report_callback_exception = lambda kind,error,tb:errors.append(str(error))
    def wait():
        timeout = time.monotonic()+200
        root.update()
        while w.busy and time.monotonic()<timeout:
            root.update()
            time.sleep(.025)
        assert not errors,errors
        assert not w.busy,w.status.get()
        root.update()
        assert root.state()==w.top.state()=="withdrawn"
    try:
        for key,rows in [
            ("offset",[("free",.2,None,14.56),("left",.2,None,15.86),("center",.2,17.56,17.56),
                       ("center",.2,17.55,None),("fixed",.2,None,None),("translate",.2,None,None),
                       ("translate",0,None,14.16)]),
            ("rotate",[("free",.2,None,None)])]:
            w.variant.set(key)
            assert not w.result and not w.last and not w.pair
            w.read_button.invoke()
            assert w.busy
            assert w.save_button.instate(["disabled"])
            wait()
            assert w.pair and w.result,w.status.get()
            record["reads"].append({"variant":key,"projects":[
                {field:pcb[field] for field in ("eda_version","pcb_id","source_sha256")} for pcb in w.pair.boards.values()]})
            for lock,gap,cap,width in rows:
                w.extra.set(str(gap))
                w.cap.set(str(cap) if cap else "")
                w.lock.set(lock)
                wait()
                assert not w.last and w.open_button.instate(["disabled"])
                assert len(w.plot.find_all())>10
                assert (w.result["status"]=="pass")==bool(width),w.detail.get()
                w.save_button.invoke()
                assert w.busy
                wait()
                assert w.last and w.last.is_dir(),w.status.get()
                r = json.loads((w.last/"review.json").read_text("utf-8"))
                assert r["variant"]==key and r["lock"]==lock
                assert r["limits"]["reserve_mm"]==gap and r["limits"]["max_width_mm"]==cap
                assert (r["status"]=="pass")==bool(width),r["reasons"]
                if width:
                    assert r["selected"]["width_mm"]==width
                    assert (w.last/"front-coupon.stl").is_file() and (w.last/"revised-tray.stl").is_file()
                    assert all(b["status"]=="pass" for b in r["review"]["after"].values())
                else:
                    assert not list(w.last.rglob("*.stl")) and "after" not in r["review"]
                if key=="rotate":
                    assert all(s in " ".join(r["reasons"]) for s in ("朝向","凹入"))
                row = {"variant":key,"lock":lock,"extra":gap,"cap":cap,"status":r["status"],"width":width,
                       "reasons":r["reasons"],"stls":{f:v for f,v in r["files"].items() if f.endswith(".stl")}}
                record["cases"].append(row)
                print(key,lock,gap,cap,r["status"],width,flush=True)
            w.cap.set("-1")
            wait()
            assert not w.result and not w.last and w.save_button.instate(["disabled"])
        record["errors"] = errors
        record["elapsed_seconds"] = round(time.monotonic()-start,3)
        record["inputs_unchanged"] = hashes(samples)==before
        assert record["inputs_unchanged"]
        (out/"withdrawn-controls.json").write_text(json.dumps(record,ensure_ascii=False,indent=2),"utf-8")
    finally:
        if not w.busy:
            app.close()


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app",type=Path,default=ROOT,help="App resources (starts source Tk code even if a runtime tree is selected)")
    parser.add_argument("--cli",type=Path,required=True)
    parser.add_argument("--evidence",type=Path,required=True)
    parser.add_argument("--workspace",type=Path,required=True)
    run(parser.parse_args())
