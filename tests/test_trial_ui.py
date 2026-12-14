"""Offscreen Tk behavior. Live desktop capture is separate from these tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import tkinter as tk
import unittest

from board_shell.ui import App
from board_shell.ui_print import open_print
from board_shell.ui_cohousing import open_study
from board_shell.cohousing import bind_pair,load_study
from test_cohousing_flow import ROOT, STUDY, boards


class PrintPageTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.app = App(self.root, ROOT)
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.update_idletasks)

    def wait(self, w):
        end = time.monotonic()+30
        while w.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(w.busy)
        self.root.update()

    def test_select_two_front_holes_make_one_upright_then_change_to_cut_and_save(self):
        p = open_print(self.app)
        self.wait(p)
        self.assertIsNotNone(p.trial,p.status.get())
        self.assertEqual(p.trial.report["mode"],"upright")
        self.assertEqual(len(p.trial.report["holes"]),4)
        p.select_none()
        self.assertTrue(p.export_button.instate(["disabled"]))
        p.toggle("P1")
        p.toggle("P2")
        p.generate_button.invoke()
        self.wait(p)
        self.assertEqual(p.trial.report["shape"],"strip",p.status.get())
        self.assertEqual(p.trial.report["upright"]["hole_tabs"],["P1","P2"])
        p.dims["thickness"].set("1.6")
        self.assertIsNone(p.trial)
        self.assertTrue(p.export_button.instate(["disabled"]))
        p.change_mode("crop")
        p.use_box([20,16.5,-1.5,100,31,32])
        p.generate_button.invoke()
        self.wait(p)
        self.assertEqual(len(p.trial.report["holes"]),2)
        with TemporaryDirectory() as d:
            p.output_parent = Path(d)
            p.export_button.invoke()
            self.wait(p)
            self.assertEqual(p.paths["stl"].name,"source-crop.stl")
            self.assertTrue(p.paths["html"].is_file())
        p.close()
        self.assertIsNone(self.app.print_page)

    def test_joint_transfer_saves_verified_model_links_both_and_blocks_failed_case(self):
        a,b,_=boards()
        w=open_study(self.app,visible=False)
        with TemporaryDirectory() as d:
            w.output_parent=Path(d)
            self.assertTrue(w.print_button.instate(["disabled"]))
            w.accept_pair(bind_pair(load_study(STUDY),a,b))
            self.wait(w)
            w.print_button.invoke()
            self.wait(w)
            p=self.app.print_page
            self.assertIsNotNone(p,w.status.get())
            self.wait(p)
            self.assertEqual(set(p.trial.report["boards"]),{"A","B"})
            self.assertEqual(p.trial.report["selected"],["H1","H2","H4","H3"])
            p.close()
            self.assertTrue(w.active)
            w.lock.set("fixed")
            self.root.update()
            self.wait(w)
            self.assertTrue(w.print_button.instate(["disabled"]))
            self.assertIsNone(self.app.print_page)

    def test_vertical_selection_view_has_its_own_hit_list_and_does_not_reset_floor_holes(self):
        p = open_print(self.app)
        self.wait(p)
        p.wall_sample()
        self.wait(p)
        p.toggle("P3")
        p.toggle("P4")
        p.face_button.invoke()
        self.assertEqual(set(p.table.get_children()),{"V1","V2"})
        p.toggle("V1")
        p.generate_button.invoke()
        self.wait(p)
        r=p.trial.report
        self.assertEqual(r["selected"],["P1","P2"])
        self.assertEqual(r["upright"]["omitted"],["V1"])
        self.assertEqual(len(r["upright"]["cross_pairs"]),2)
        self.assertEqual((p.yaw,p.pitch),(0,0))
        p.face_button.invoke()
        self.assertEqual(len(p.table.get_children()),4)
        self.assertEqual(p.selected,{"P1","P2"})
        p.wall_name.set("不带立板")
        self.assertTrue(p.face_button.instate(["disabled"]))

    def test_home_uses_current_dxf_and_deactivates_3d_only_actions(self):
        from board_shell.core import read_dxf
        self.app.panel_path = ROOT/"samples/panels/normal.dxf"
        self.app.panel = read_dxf(self.app.panel_path)
        p = open_print(self.app)
        self.wait(p)
        self.assertEqual(p.part.path,self.app.panel_path)
        self.assertEqual(p.trial.report["mode"],"frame")
        self.assertTrue(p.wall_box.instate(["disabled"]))
        self.assertTrue(p.modes["crop"].instate(["disabled"]))
        self.assertEqual([v for v in p.table.get_children()],["H1","H2","H3","H4"])

    def test_both_modes_fit_current_minimum_window_without_clipping_the_post_row(self):
        p = open_print(self.app)
        self.wait(p)
        target = self.app.display["min_height"]
        for mode in ("frame","crop"):
            p.change_mode(mode)
            p.fit_height(target)
            self.root.update_idletasks()
            self.assertLessEqual(p.page.winfo_reqheight(),target)
            self.assertLessEqual(p.page.winfo_reqwidth(),self.app.display["min_width"])

    def test_bad_plane_clears_previous_trial_and_can_retry_without_file_picker(self):
        p = open_print(self.app)
        self.wait(p)
        original = p.part.path
        p.level.set("9000")
        p.scan_button.invoke()
        self.wait(p)
        self.assertIsNone(p.trial)
        self.assertTrue(p.export_button.instate(["disabled"]))
        self.assertFalse(p.scan_button.instate(["disabled"]))
        self.assertNotEqual(p.count.get(), "正在识别")
        p.level.set("")
        p.scan_button.invoke()
        self.wait(p)
        self.assertEqual(p.part.path,original)
        self.assertEqual(len(p.trial.report["holes"]),4)

    def test_front_preset_with_no_detected_holes_gives_actionable_message(self):
        from dataclasses import replace
        p = open_print(self.app)
        self.wait(p)
        p.part = replace(p.part, holes=())
        p.change_mode("crop")
        p.front_box()
        self.assertIn("手工框选",p.status.get())
        self.assertIsNone(p.trial)
