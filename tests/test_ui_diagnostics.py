"""Interaction scheduling and privacy of optional local incident markers."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import os
import tkinter as tk

from board_shell.ui import App
from board_shell.ui_u_shell import open_shell


class LocalTraceTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.logs = self.project / ".runtime" / "交互记录"
        self.root = tk.Tk()
        self.root.withdraw()

    def app(self, enabled):
        with patch.dict(os.environ, {"BOARD_SHELL_UI_TRACE": str(int(enabled))}):
            app = App(self.root, self.project)
        self.addCleanup(app.close)
        self.root.update_idletasks()
        return app

    def test_diagnostic_header_uses_the_new_display_name(self):
        self.app(True)
        log, = self.logs.glob("*.txt")
        header = log.read_text(encoding="utf-8-sig").splitlines()[0]
        self.assertRegex(header, r"^合榫 \d+\.\d+\.\d+\s+本机交互记录\s+20/100 ms$")

    def test_normal_launch_does_not_write_a_diagnostic_log(self):
        app = self.app(False)
        self.root.update()
        self.assertFalse(app.root.bind("<F12>"))
        self.assertFalse(self.logs.exists())

    def test_gui_yields_to_input_during_cpu_jobs_and_restores_original_interval(self):
        import sys
        app = self.app(False)
        original = sys.getswitchinterval()
        observed = []
        self.root.after_idle(lambda: (observed.append(sys.getswitchinterval()), self.root.quit()))
        app.mainloop()
        self.assertEqual(len(observed), 1)
        self.assertLessEqual(observed[0], min(.001, original))
        self.assertAlmostEqual(sys.getswitchinterval(), original, places=6)
        with patch.object(self.root, "mainloop", side_effect=RuntimeError("test exit")):
            with self.assertRaises(RuntimeError):
                app.mainloop()
        self.assertAlmostEqual(sys.getswitchinterval(), original, places=6)

    def test_slow_read_keeps_stage_visible_and_discards_a_superseded_request(self):
        from threading import Event
        from time import monotonic, sleep
        app = self.app(False)
        gate = Event()
        self.addCleanup(gate.set)
        def read(progress):
            progress("正在读取 PCB 清单")
            gate.wait(5)
            return {"pcbs": [{"id":"old", "name":"old"}]}
        def wait(fn):
            stop = monotonic() + 3
            while not fn() and monotonic() < stop:
                self.root.update()
                sleep(.005)
            self.assertTrue(fn())
        app._start_worker("list", read)
        try:
            wait(lambda: "秒" in app.evidence_var.get())
            self.assertIn("PCB 清单", app.evidence_var.get())
            self.assertTrue(app.export_button.instate(["disabled"]))
            app.origin_x.set("1.35")
        finally:
            gate.set()
            wait(lambda: not app.busy)
        self.assertFalse(app.pcbs)
        self.assertIsNone(app.result)
        self.assertEqual(app.origin_x.get(), "1.35")
        self.assertIn("输入已改变",app.summary_var.get())

    def test_marker_stall_and_busy_are_local_and_omit_inputs(self):
        app = self.app(True)
        self.assertTrue(app.root.bind("<F12>"))
        app.origin_x.set("987654.123")
        app.project_root = Path(__file__).resolve().parents[1]
        page = open_shell(app)
        page.source.configure(text="秘密文件名.eprj3")
        trace = app.ui_trace
        trace.mark()
        with patch("board_shell.ui_trace.monotonic", return_value=trace.last + .75):
            trace.tick()
        page.close()
        app.busy = True
        trace.tick()
        app.busy = False
        trace.tick()
        files = list(self.logs.glob("*.txt"))
        self.assertEqual(len(files), 1)
        text = files[0].read_text("utf-8")
        for token in ("手动标记", "生成底壳", "界面延迟", "后台开始", "后台结束"):
            self.assertIn(token, text)
        for token in ("秘密文件名", "987654", str(self.project), ".eprj3"):
            self.assertNotIn(token, text)

    def test_a_short_stall_before_f12_is_recorded_once_without_the_sampling_period(self):
        app = self.app(True)
        trace = app.ui_trace
        with patch("board_shell.ui_trace.monotonic", return_value=trace.last + .168):
            trace.mark()
            trace.tick()
        events = trace.path.read_text("utf-8-sig").splitlines()
        gaps = [line.split("\t")[-1] for line in events if "\t界面延迟\t" in line]
        self.assertEqual(gaps, ["148"])
        self.assertIn("20/100 ms", events[0])
        self.assertIn("手动标记", events[-1])

    def test_short_polls_do_not_mask_one_long_interval(self):
        trace = self.app(True).ui_trace
        start = trace.last = 0.
        with patch("board_shell.ui_trace.monotonic", side_effect=[
                start + .079, start + .099, start + .100, start + .101, start + .201]):
            for _ in range(5):
                trace.tick()
        events = trace.path.read_text("utf-8-sig").splitlines()
        self.assertEqual([row.split("\t")[-1] for row in events if "\t界面延迟\t" in row], ["80", "81"])

    def test_timer_tick_and_f12_do_not_log_the_same_stall_twice(self):
        trace = self.app(True).ui_trace
        trace.last = 10.
        self.root.after_cancel(trace.probe_id)
        with patch("board_shell.ui_trace.monotonic", return_value=10.232):
            trace._probe()
            trace.mark()
        self.assertTrue(trace.probe_id)
        elapsed = [row.split("\t")[-1] for row in trace.path.read_text("utf-8-sig").splitlines()
                   if "\t界面延迟\t" in row]
        self.assertEqual(elapsed, ["212"])

    def test_opt_in_probe_releases_timers_when_closing(self):
        trace = self.app(True).ui_trace
        trace.mark()
        ids = {trace.probe_id, trace.tip_id}
        self.assertTrue(ids.issubset(set(self.root.tk.call("after", "info"))))
        trace.close()
        self.assertFalse(ids.intersection(self.root.tk.call("after", "info")))
