"""Superseded trial jobs must yield to the next request before opening input files."""
from queue import SimpleQueue
from threading import Event
import unittest
from unittest.mock import patch

from board_shell.retro_worker import isolated
from board_shell.ui_retrofit import _job


class CancelBeforeRead(unittest.TestCase):
    def test_pending_compute_never_starts_a_process_after_an_edit(self):
        events=SimpleQueue()
        stop=Event()
        stop.set()
        with patch("board_shell.retro_worker.multiprocessing.get_context") as spawn:
            isolated(None,"compute",{},events,stop)
        spawn.assert_not_called()
        self.assertEqual(events.get_nowait()[0],"error")
        self.assertTrue(events.empty())

    def test_cancel_before_review_and_compare_never_opens_the_worker(self):
        for action in ("review","compare"):
            with self.subTest(action=action):
                stop=Event()
                stop.set()
                events=SimpleQueue()
                with patch("board_shell.retro_worker.multiprocessing.get_context") as spawn:
                    isolated(None,action,{},events,stop)
                spawn.assert_not_called()
                self.assertEqual(events.get_nowait(),("error","已取消旧条件的计算。"))
                self.assertTrue(events.empty())

    def test_cancel_during_process_start_skips_eda_read(self):
        events=SimpleQueue()
        stop=Event()
        stop.set()
        with patch("board_shell.ui_retrofit._compute") as read:
            _job("compute",{},events,stop)
        read.assert_not_called()
        self.assertEqual(events.get_nowait()[0],"error")
        self.assertTrue(events.empty())


class CloseWhileBusy(unittest.TestCase):
    """A title-bar close survives a read, never hides a failed export or discards an edit."""

    def setUp(self):
        import tkinter as tk
        from pathlib import Path
        from board_shell.ui import App

        self.root = tk.Tk()
        self.root.withdraw()
        self.errors = []
        self.root.report_callback_exception = lambda kind, exc, tb: self.errors.append(exc)
        self.app = App(self.root, Path(__file__).resolve().parents[1])
        self.addCleanup(self.cleanup)

    def cleanup(self):
        if not self.app._closing:
            self.app.close()
        self.assertFalse(self.errors)

    def wait(self, owner):
        import time
        end = time.monotonic() + 35
        while owner.busy and not self.app._closing and time.monotonic() < end:
            self.root.update()
            time.sleep(.008)
        self.assertFalse(owner.busy)

    def close_pending(self, page):
        self.assertTrue(page.busy)
        self.app.close()
        self.app.close()
        self.assertFalse(self.app._closing)
        self.wait(page)
        self.assertTrue(self.app._closing)

    def test_main_close_during_stl_read(self):
        from board_shell.ui import stl_settings
        sample = self.app.project_root / "samples" / "curved" / "dome.stl"
        self.assertTrue(self.app.begin_stl_import(sample, stl_settings("mm", "z", 20.57, .02)))
        self.close_pending(self.app)

    def test_close_joint_does_not_reopen_the_read_pair(self):
        from board_shell.ui_cohousing import open_study
        page = open_study(self.app)
        self.wait(page)
        with patch.object(page, "accept_pair") as load:
            page.start("read", lambda: None)
            self.close_pending(page)
            load.assert_not_called()

    def test_ushaped_save_is_readable_after_title_bar_close(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from board_shell.ui_u_shell import open_shell
        page = open_shell(self.app)
        self.wait(page)
        with TemporaryDirectory() as folder:
            page.save_to(Path(folder))
            with patch.object(page.progress, "stop", wraps=page.progress.stop) as stop:
                self.close_pending(page)
                stop.assert_called_once()
            self.assertEqual(len(list(Path(folder).rglob("tray.stl"))), 1)
            self.assertEqual(len(list(Path(folder).rglob("尺寸复核.html"))), 1)

    def test_comparison_write_failure_remains_visible_when_exit_is_pending(self):
        from board_shell.ui_retrofit import open_retro
        from queue import SimpleQueue
        page = open_retro(self.app, "jlc-b")
        self.wait(page)
        self.assertIsNotNone(page.result)
        # Run the real comparison so a failure before the write cannot masquerade as a save error.
        params = dict(spacers=[4.], floor_z=0., max_edits=1, power=8., rise=12., flow=2.4)
        q = dict(guard=page.guard, report=page.result.report, cover=page.cover, params=params, dest=None)
        queue = SimpleQueue()
        with patch("board_shell.spacer_compare.export_comparison", side_effect=OSError("另存失败")) as write:
            _job("compare", q, queue, Event())
        write.assert_called_once()
        self.assertEqual(write.call_args.args[0].report["rows"][0]["spacer_mm"], 4.)
        page.busy = True
        page.action = "compare"
        page.events = queue
        self.app.close()
        page.poll()
        self.assertFalse(self.app._closing)
        self.assertIs(self.app.retro_page, page)
        self.assertIn("另存失败", page.status.cget("text"))
        self.assertFalse(page.pending_close or page.pending_exit)

    def test_failed_compare_after_edit_keeps_error_without_restoring_stale_result(self):
        from board_shell.ui_retrofit import open_retro
        page = open_retro(self.app, "tolerance")
        self.wait(page)
        self.assertIsNotNone(page.result)
        with patch("board_shell.ui_retrofit.Thread") as worker:
            page.start("compare", dest=None, guard=page.guard, report=page.result.report, params={})
        worker.return_value.start.assert_called_once()
        self.root.after_cancel(page.poll_id)
        page.vars["flow"].set("2.1")
        self.app.close()
        self.assertTrue(page.pending_exit)
        page.events.put(("write_error", "另存失败，空间不足"))
        page.poll()
        self.assertFalse(self.app._closing)
        self.assertFalse(page.pending_exit or page.pending_close or page.busy)
        self.assertIn("空间不足", page.status.cget("text"))
        self.assertIsNone(page.result)
        self.assertNotIn("满足", page.head.cget("text"))
        self.assertTrue(page.save_btn.instate(["disabled"]))
        self.assertTrue(page.run_btn.instate(["!disabled"]))

    def test_close_curve_during_import_skips_the_second_automatic_analysis(self):
        from board_shell.ui_curve import open_curve
        with patch("board_shell.ui_curve.analyse", side_effect=AssertionError("unexpected second pass")) as analyse:
            self.close_pending(open_curve(self.app))
            analyse.assert_not_called()

    def test_close_print_during_sample_read(self):
        from board_shell.ui_print import open_print
        self.close_pending(open_print(self.app))

    def test_close_service_during_demo_read(self):
        from board_shell.ui_service import open_service
        self.close_pending(open_service(self.app))

    def test_failed_export_consumes_exit_and_later_success_does_not_close(self):
        from board_shell.ui_curve import open_curve
        page = open_curve(self.app)
        self.wait(page)

        def fail():
            raise OSError("写入失败")

        page.work(fail, self.fail, "试验")
        self.app.close()
        self.wait(page)
        self.assertFalse(self.app._closing)
        self.assertIn("写入失败", page.status.get())
        saved = []
        page.work(lambda: 1, saved.append, "重试")
        self.wait(page)
        self.assertEqual(saved, [1])
        self.assertFalse(self.app._closing)

    def test_pending_exit_still_checks_layout_changes(self):
        from board_shell.ui_layout import open_layout
        page = open_layout(self.app, sample="empty")
        self.wait(page)
        with patch.object(page, "confirm", return_value=False) as ask:
            page.run(lambda: True, lambda value: setattr(page, "changed", value), "试验")
            self.app.close()
            self.wait(page)
            self.assertFalse(self.app._closing)
            self.assertTrue(page.changed)
            page.changed = False
            ask.assert_called_once()
