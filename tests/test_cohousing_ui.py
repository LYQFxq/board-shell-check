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
