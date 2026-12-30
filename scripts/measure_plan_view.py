"""Reproduce the dense board test in a fresh, visible Tk window on Windows."""
from dataclasses import replace
import json
import math
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from board_shell.display import enable_system_dpi_awareness


def measure(app):
    from board_shell.assembly_choices import demo_job
    from board_shell.rear_map import Fixture, Opening
    from board_shell.ui_landing import show_home

    root = app.root
    errors = []
    root.report_callback_exception = lambda kind, error, trace: errors.append(error)

    def wait(done, limit=30):
        end = time.perf_counter()+limit
        while True:
            root.update()
            if errors:
                raise errors[0]
            if done():
                return
            if time.perf_counter() >= end:
                raise TimeoutError("视图或试算未按时完成")
            time.sleep(.001)

    show_home(app)
    root.geometry(f"{min(1800, root.winfo_screenwidth()-80)}x{min(1070, root.winfo_screenheight()-100)}+30+30")
    root.update()
    app.quick_tools[4].invoke()
    page = app.quick_page
    pane = page.plan
    view = pane.view
    canvas = view.canvas
    job = demo_job()[0]
    plate = replace(job.plate, outline=((0.,0.),(640.,0.),(640.,530.),(0.,530.)),
                    holes=tuple((i%50*11+2, i//50*11+340, 2.6) for i in range(500)),
                    marks=tuple(Opening(f"R{i}", 2+(i%200)*3, 3+(i//200)*2, .42)
                                for i in range(32000)))
    page.put(replace(job, plate=plate, spots=(Fixture("S1",110,480,6), Fixture("S2",330,480,8))))
    wait(lambda: pane.result is not None and view.timer is None and canvas.winfo_ismapped())

    def settle():
        wait(lambda: view.timer is None)
        root.update_idletasks()

    def check_home():
        if abs(view.zoom-1.) > 1e-8 or max(map(abs, view.navigation.offset)) > 1e-5:
            raise ValueError("画面比例或偏移未归位")

    result = {"canvas_px":[canvas.winfo_width(), canvas.winfo_height()]}
    for mode in ("plane", "orbit", "section"):
        view.tabs[mode].invoke()
        view.full.invoke()
        settle()
        check_home()
        tag = "top" if mode == "section" else "profile"
        baseline = canvas.coords(tag)
        if not baseline or view.mode != mode:
            raise RuntimeError("目标图层没有出现")
        delta = -120 if mode == "orbit" else 120
        x, y = canvas.winfo_width()//3, canvas.winfo_height()//3

        def wheel(value):
            canvas.event_generate("<MouseWheel>", x=x, y=y, delta=value)

        elapsed = []
        for i in range(42):
            t = time.perf_counter()
            wheel(delta if i%2 == 0 else -delta)
            settle()
            elapsed.append(1000*(time.perf_counter()-t))
            if i == 0 and view.zoom <= 1:
                raise RuntimeError("未接收到预期的滚轮事件")
        check_home()
        t = time.perf_counter()
        for i in range(120):
            wheel(delta if i%2 == 0 else -delta)
        settle()
        burst_ms = 1000*(time.perf_counter()-t)
        check_home()
        if mode != "section":
            for direction in (delta,-delta):
                for _ in range(50):
                    wheel(direction)
                    settle()
                expected = 32. if direction == delta else .15
                if not math.isclose(view.zoom,expected):
                    raise ValueError("未到达预期的缩放边界")
            view.full.invoke()
            settle()
        check_home()
        if canvas.coords(tag) != baseline:
            raise ValueError("复位后的轮廓坐标有偏差")
        result[mode] = dict(events=len(elapsed), median_ms=round(median(elapsed),2),
                            p95_ms=round(sorted(elapsed)[math.ceil(.95*len(elapsed))-1],2),
                            max_ms=round(max(elapsed),2), burst_120_ms=round(burst_ms,2),
                            restored=True)
    return result


def main():
    enable_system_dpi_awareness()
    import tkinter as tk
    from board_shell import DESKTOP_BUILD
    from board_shell.ui import App
    with TemporaryDirectory(prefix="hesun-view-") as folder:
        root = tk.Tk()
        app = App(root, Path(folder))
        try:
            result = measure(app)
        finally:
            app.close()
    print(json.dumps({"version":DESKTOP_BUILD, **result}, indent=2))


if __name__ == "__main__":
    main()
