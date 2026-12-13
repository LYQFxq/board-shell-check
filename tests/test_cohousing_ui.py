"""Native Tk integration, kept withdrawn. Baselines here are unit fixtures only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
import tkinter as tk
import time
import unittest

from test_cohousing_flow import ROOT, STUDY, boards
from board_shell.cohousing import bind_pair,load_study
from board_shell.ui import App
from board_shell.ui_cohousing import open_study


class JointWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.app=App(self.root,ROOT)
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.update_idletasks)
        self.window=open_study(self.app,visible=False)
        self.assertEqual(self.window.top.state(),"withdrawn")
        self.assertIs(open_study(self.app,visible=False), self.window)
        self.a,self.b,self.rot=boards()

    def wait(self):
        end=time.monotonic()+10.
        while self.window.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(self.window.busy)
        self.root.update()

    def test_restrictions_persist_and_changing_inputs_drops_both_results_and_export(self):
        w=self.window
        self.assertTrue(w.save_button.instate(["disabled"]))
        w.accept_pair(bind_pair(load_study(STUDY),self.a,self.b))
        self.wait()
        self.assertEqual(w.result["status"],"pass")
        self.assertIn("14.56",w.summary.get())
        self.assertIn("1.7",w.reverse.get())
        for item in ("8e37378d72ac93fc","(20, 20)","左前","STL:HOLE:S1","c5d77f9e35d4fc6e"):
            self.assertIn(item,w.binding_text())
        self.assertGreater(len(w.plot.find_all()),5)
        w.lock.set("center")
        self.wait()
        self.assertIn("17.56",w.summary.get())
        w.cap.set("17.55")
        self.wait()
        self.assertEqual(w.result["status"],"blocked")
        self.assertIn("17.55",w.detail.get())
        self.assertIn("诊断",w.save_button["text"])
        w.cap.set("bad")
        self.wait()
        self.assertIsNone(w.result)
        self.assertTrue(w.save_button.instate(["disabled"]))
        w.cap.set("")
        w.lock.set("translate")
        w.extra.set("0")
        self.wait()
        self.assertIn("14.16",w.summary.get())
        with TemporaryDirectory() as d:
            w.output_parent=Path(d)
            w.save_button.invoke()
            self.assertTrue(w.busy)
            self.wait()
            self.assertTrue((w.last/"front-coupon.stl").is_file(),w.status.get())
            self.assertFalse(w.open_button.instate(["disabled"]))
            w.extra.set(".20")
            self.wait()
            self.assertIsNone(w.last)
            self.assertTrue(w.open_button.instate(["disabled"]))
            self.assertEqual(w.result["status"],"blocked")
            w.cap.set("-1")
            w.variant.set("rotate")
            self.assertEqual(w.cap.get(),"")
            self.assertEqual(w.lock.get(),"free")
            self.assertIsNone(w.result)
            self.assertIsNone(w.pair)
            self.assertIn("rot90",str(w.study.projects[1]))
            self.assertTrue(w.save_button.instate(["disabled"]))

    def test_edited_source_prevents_export_and_invalidates_the_preview(self):
        w=self.window
        with TemporaryDirectory() as d:
            source=Path(d)/"test.stl"
            source.write_bytes(w.study.shell.read_bytes())
            w.study=replace(w.study,shell=source)
            w.accept_pair(bind_pair(w.study,self.a,self.b))
            self.wait()
            source.write_bytes(b"changed")
            w.output_parent=Path(d)
            w.save_button.invoke()
            self.wait()
            self.assertIsNone(w.pair)
            self.assertIsNone(w.result)
            self.assertIsNone(w.last)
            self.assertIn("重新读取",w.status.get())
            self.assertEqual(list(Path(d).iterdir()),[source])


    def test_changed_reports_or_inputs_cannot_be_opened_as_current_results(self):
        from unittest.mock import patch
        w=self.window
        with TemporaryDirectory() as d,patch("board_shell.ui_cohousing.os.startfile",create=True) as opened:
            source=Path(d)/"copy.stl"
            source.write_bytes(w.study.shell.read_bytes())
            w.study=replace(w.study,shell=source)
            w.output_parent=Path(d)
            w.accept_pair(bind_pair(w.study,self.a,self.b))
            w.save_button.invoke()
            self.wait()
            w.show()
            opened.assert_called_once()
            opened.reset_mock()
            (w.last/"front-coupon.stl").write_bytes(b"tampered")
            w.show()
            opened.assert_not_called()
            self.assertIsNone(w.last)
            self.assertTrue(w.open_button.instate(["disabled"]))
            self.assertFalse(w.save_button.instate(["disabled"]))
            w.save_button.invoke()
            self.wait()
            source.write_bytes(b"modified")
            w.show()
            opened.assert_not_called()
            self.assertIsNone(w.pair)
            self.assertIsNone(w.last)

    def test_picker_cancellation_and_worker_start_failure_both_release_ui(self):
        from unittest.mock import patch
        w=self.window
        with TemporaryDirectory() as d:
            source=Path(d)/"copy.stl"
            source.write_bytes(w.study.shell.read_bytes())
            w.study=replace(w.study,shell=source)
            w.accept_pair(bind_pair(w.study,self.a,self.b))
            def cancel(**kw):
                source.write_bytes(b"invalid")
                return ""
            with patch("board_shell.ui_cohousing.filedialog.askdirectory",side_effect=cancel):
                w.choose("folder")
            self.assertIsNone(w.result)
            with patch("board_shell.ui_cohousing.threading.Thread.start",side_effect=RuntimeError("test-start-error")):
                w.cli="test-not-started"
                w.run()
            self.assertFalse(w.busy)
            self.assertIn("test-start-error",w.status.get())
            self.assertFalse(w.read_button.instate(["disabled"]))
