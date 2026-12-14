"""Withdrawn Windows controls. No screenshots or live desktop acceptance implied."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk
import unittest

from board_shell.module_store import Shelf
from board_shell.module_import import inspect_module
from board_shell.ui import App

ROOT=Path(__file__).resolve().parents[1]
SAMPLES=ROOT/"samples/layout"


class LayoutControls(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name)
        old=os.environ.get("BOARDSHELL_LIBRARY")
        os.environ["BOARDSHELL_LIBRARY"]=str(self.folder/"库")
        def restore():
            if old is None:
                os.environ.pop("BOARDSHELL_LIBRARY",None)
            else:
                os.environ["BOARDSHELL_LIBRARY"]=old
        self.addCleanup(restore)
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.app=App(self.root,ROOT)
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.update_idletasks)

    def wait(self,w):
        end=time.monotonic()+30
        while w.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.008)
        self.assertFalse(w.busy)
        self.root.update()

    def test_user_can_mark_lens_and_four_bolts_without_editing_a_file(self):
        from board_shell.ui_module_editor import Editor
        shelf=Shelf(SAMPLES/"modules.json")
        saved=[]
        e=Editor(self.root,self.app._px,shelf,saved.append,lambda:None)
        e.load_scan(inspect_module(SAMPLES/"camera-44.stl"))
        e.vars["id"].set("CAM44")
        e.vars["name"].set("偏心镜头")
        e.vars["kind"].set("摄像头")
        e.save_button.invoke()
        self.assertEqual(saved,[])
        self.assertIn("待确认",e.status.get())
        e.all_holes.invoke()
        e.table.selection_set("2")
        e.to_window.invoke()
        e.save_button.invoke()
        self.assertEqual(saved,["CAM44"],e.status.get())
        p=Shelf(SAMPLES/"modules.json").all["CAM44"]
        self.assertEqual(p["cuts"],[[3,0,12]])
        self.assertEqual(len(p["holes"]),4)
        e.frame.destroy()

    def test_corners_and_revision_update_the_saved_part(self):
        from board_shell.ui_module_editor import Editor
        shelf=Shelf(SAMPLES/"modules.json")
        saved=[]
        e=Editor(self.root,self.app._px,shelf,saved.append,lambda:None)
        e.vars["id"].set("MC01")
        e.vars["name"].set("自建模组")
        e.array_button.invoke()
        e.save_button.invoke()
        self.assertEqual(saved,["MC01"],e.status.get())
        part=shelf.all["MC01"]
        self.assertEqual(len(part["holes"]),4)
        e.frame.destroy()
        other=Editor(self.root,self.app._px,shelf,saved.append,lambda:None,part,True)
        other.vars["d"].set("18")
        other.save_button.invoke()
        self.assertEqual(Shelf(SAMPLES/"modules.json").all["MC01"]["size"],[40,40,18])
        other.frame.destroy()
