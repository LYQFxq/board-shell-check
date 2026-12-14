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
        e.vars["id"].set("MYCAM44")
        e.vars["name"].set("偏心镜头")
        e.vars["kind"].set("摄像头")
        e.save_button.invoke()
        self.assertEqual(saved,[])
        self.assertIn("待确认",e.status.get())
        e.all_holes.invoke()
        e.table.selection_set("2")
        e.to_window.invoke()
        e.save_button.invoke()
        self.assertEqual(saved,["MYCAM44"],e.status.get())
        p=Shelf(SAMPLES/"modules.json").all["MYCAM44"]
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

    def test_workbench_to_two_boards_to_auto_and_export_and_undo(self):
        from board_shell.ui_layout import open_layout
        from board_shell.layout_export import replay_bundle
        w=open_layout(self.app)
        self.wait(w)
        self.assertEqual(w.scene["kind"],"dual",w.status.get())
        self.assertFalse(w.report["passed"])
        self.assertEqual(w.rows[0]["id"],"FAN1")
        w.solve_button.invoke()
        self.wait(w)
        self.assertEqual(len(w.options),3,w.status.get())
        self.assertTrue(w.report["passed"])
        self.assertEqual(len(w.report["changes"]),5)
        w.pick(1)
        self.assertEqual(w.rows,w.options[1]["placements"])
        w.export_to(self.folder/"能复验",["panel","frame"])
        self.wait(w)
        self.assertTrue(replay_bundle(self.folder/"能复验",SAMPLES/"dual")["passed"])
        w.undo()
        self.assertFalse(w.report["passed"])
        self.assertFalse(w.options)
        w.close()
        self.assertIsNone(self.app.layout_page)

    def test_from_real_menu_allows_new_part_and_immediate_recheck_on_edit(self):
        self.app.layout_button.invoke()
        w=self.app.layout_page
        self.wait(w)
        from board_shell.layout import manual_scene
        w.load(manual_scene([96,86,36]),None,"空内腔")
        w.new_button.invoke()
        e=w.editor
        e.vars["id"].set("SLOT")
        e.vars["name"].set("试装件")
        e.array_button.invoke()
        e.save_button.invoke()
        self.assertIsNone(w.editor)
        w.add_button.invoke()
        self.assertTrue(w.report["passed"],w.status.get())
        w.freeze()
        w.edit_button.invoke()
        e=w.editor
        e.vars["d"].set("47")
        e.save_button.invoke()
        self.assertFalse(w.report["passed"])
        self.assertEqual(len(w.report["revisions"]),1)
        self.assertEqual(w.parts["SLOT"]["size"][2],47)
        w.undo()
        self.assertTrue(w.report["passed"])
        self.assertEqual(w.parts["SLOT"]["size"][2],10)
        self.assertEqual(w.shelf.all["SLOT"]["size"][2],47)
        self.assertIn("快照",w.details.get())
        w.close()

    def test_live_workflow_link_freezes_both_sources_and_returns_to_joint_page(self):
        from board_shell.ui_cohousing import open_study
        from board_shell.cohousing import load_study,bind_pair
        from test_cohousing_flow import STUDY,boards
        joint=open_study(self.app,visible=False)
        self.assertTrue(joint.layout_button.instate(["disabled"]))
        joint.output_parent=self.folder/"双版"
        a,b,_=boards()
        joint.accept_pair(bind_pair(load_study(STUDY),a,b))
        self.wait(joint)
        self.assertTrue(joint.layout_button.instate(["!disabled"]))
        joint.layout_button.invoke()
        self.wait(joint)
        w=self.app.layout_page
        self.assertIsNotNone(w,joint.status.get())
        self.wait(w)
        self.assertEqual(w.scene["kind"],"dual",w.status.get())
        self.assertEqual(w.scene.proof.path.parent,joint.last)
        self.assertEqual(self.root.state(),"withdrawn")
        self.assertFalse(w.report["passed"])
        w.close()
        self.assertTrue(joint.active)
        joint.close()

    def test_unapplied_feature_is_not_lost_during_save(self):
        from board_shell.ui_module_editor import Editor
        saved=[]
        shelf=Shelf(SAMPLES/"modules.json")
        e=Editor(self.root,self.app._px,shelf,saved.append,lambda:None)
        e.vars["id"].set("BELL")
        e.vars["name"].set("圆孔模组")
        e.value.set("0,0,6")
        e.save_button.invoke()
        self.assertFalse(saved)
        self.assertIn("新增",e.status.get())
        e.add_button.invoke()
        e.save_button.invoke()
        self.assertEqual(saved,["BELL"])
        self.assertEqual(shelf.users["BELL"]["holes"],[[0,0,6]])
        e.frame.destroy()
