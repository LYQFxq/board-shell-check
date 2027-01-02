"""UI state/guard tests with hidden Tk widgets; never native EDA acceptance."""
import copy
import hashlib
import json
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from board_shell.core import ValidationError
from board_shell.ui import App, row_status, stl_settings


class SettingsTests(unittest.TestCase):
    def test_stl_units_are_required_and_values_are_finite(self):
        for units in (None, "", "auto", "MM"):
            with self.subTest(units=units), self.assertRaises(ValidationError):
                stl_settings(units, "z", 2, .02)
        for units in ("mm", "cm", "m", "inch"):
            self.assertEqual(stl_settings(units,"x","-2.5",".02")["units"], units)
        for axis, level, error in (("q",2,.02),("z","nan",.02),("z",2,"inf"),("z",2,0)):
            with self.subTest(axis=axis,level=level,error=error), self.assertRaises(ValidationError):
                stl_settings("mm",axis,level,error)

    def test_new_incomplete_status_and_legacy_dxf_status(self):
        self.assertEqual(row_status({"passed":True}),"pass")
        self.assertEqual(row_status({"passed":False}),"fail")
        self.assertEqual(row_status({"status":"incomplete","passed":False}),"incomplete")

    def test_sample_manifest_accepts_explicit_hints_and_rejects_missing_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            project=Path(tmp);(project/"samples").mkdir()
            app=object.__new__(App);app.project_root=project
            entry={"id":"stl-test","name":"Unit test sample","project":"samples/a.eprj3","stl":"samples/a.stl",
                   "stl_options":{"units":"mm","axis":"z","level_mm":2,"max_chord_error_mm":.02},"pair_hints":{"H1":"S1"}}
            path=project/"samples/cases.json"
            path.write_text(json.dumps({"schema":"board-shell-cases/1","cases":[entry]}),encoding="utf-8")
            cases,error=app._load_sample_cases()
            self.assertIsNone(error)
            self.assertEqual(cases[-1]["pair_hints"],{"H1":"S1"})
            del entry["stl_options"]["units"]
            path.write_text(json.dumps({"schema":"board-shell-cases/1","cases":[entry]}),encoding="utf-8")
            self.assertIsNotNone(app._load_sample_cases()[1])


class HomeToolbarTests(unittest.TestCase):
    def test_mechanical_actions_fit_at_small_work_areas_with_fractional_scaling(self):
        for width, height, dpi in ((1280, 720, 144), (1440, 810, 120)):
            with self.subTest(work_area=(width, height), dpi=dpi):
                try:
                    root = tk.Tk()
                except tk.TclError as exc:
                    self.skipTest("Tk display unavailable: "+str(exc))
                root.withdraw()
                root.attributes("-alpha", 0.)
                metrics = dict(left=0, top=0, width=width, height=height, dpi=dpi)
                with patch("board_shell.display.display_metrics", return_value=metrics):
                    app = App(root, Path(__file__).resolve().parents[1])
                try:
                    root.geometry("%dx%d+0+0" % root.minsize())
                    root.deiconify()
                    root.update()
                    for button in (app.shell_button, app.dxf_input_button, app.stl_input_button):
                        self.assertTrue(button.winfo_ismapped(), button.cget("text"))
                        self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth(),
                                                button.cget("text"))
                finally:
                    app.close()

    def test_brand_and_all_actions_fit_when_toggling_minimum_width(self):
        metric = dict(left=0, top=0, width=1366, height=728, dpi=96.)
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest("Tk display unavailable: "+str(exc))
        root.withdraw()
        root.attributes("-alpha", 0.)
        with patch("board_shell.display.display_metrics", return_value=metric):
            app = App(root, Path(__file__).resolve().parents[1])
        self.addCleanup(app.close)
        root.deiconify()
        bar = app.update_btn.master
        minimum, height = root.minsize()
        for width in (minimum, 1300, minimum, 1300):
            root.geometry(f"{width}x{height}+0+0")
            root.update()
            for w in bar.winfo_children():
                if w.winfo_class() in ("TButton", "TLabel"):
                    self.assertTrue(w.winfo_ismapped(), w.cget("text"))
                    self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth(), w.cget("text"))
            self.assertEqual(len(app.module_buttons), 8)
            if width == 1300:
                self.assertEqual(str(app.service_button.cget("compound")), "left")
                self.assertTrue(app.service_button.cget("image"))


class HiddenStateTests(unittest.TestCase):
    def test_only_product_name_and_version_are_shown_in_the_window_and_home(self):
        from board_shell import DESKTOP_BUILD
        self.assertEqual(self.root.title(), "合榫 " + DESKTOP_BUILD)
        bar = self.app.update_btn.master
        labels = {w.cget("style"): w.cget("text") for w in bar.winfo_children()
                  if w.winfo_class() == "TLabel"}
        self.assertEqual(labels["Title.TLabel"], "合榫")
        self.assertNotIn("Subtitle.TLabel", labels)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project=Path(self.tmp.name)
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest("Tk display unavailable: "+str(exc))
        self.root.withdraw()
        def destroy_root():
            try:
                if self.root.winfo_exists():
                    self.root.destroy()
            except tk.TclError:
                pass
        self.addCleanup(destroy_root)
        self.native_patch=patch("board_shell.ui.read_project",side_effect=AssertionError("No EDA calls in UI unit tests"))
        self.native=self.native_patch.start();self.addCleanup(self.native_patch.stop)
        self.app=App(self.root,self.project)
        def close_app():
            try:
                if self.root.winfo_exists():
                    self.app.close()
            except tk.TclError:
                pass
        self.addCleanup(close_app)
        self.root.update_idletasks()
        self.path=self.project/"test.stl"
        self.path.write_bytes(b"unit-test-file-for-sha-guard")
        self.options=stl_settings("mm","z",2,.02)
        self.panel={"format":"stl-section/1","source_sha256":hashlib.sha256(self.path.read_bytes()).hexdigest(),
                    "areas":[{"id":"A","layer":"section","points":[[-1,-1],[3,-1],[3,3],[-1,3],[-1,-1]]}],
                    "holes":[{"id":"S","layer":"S1","x":0,"y":0,"diameter":1,"quality":"fine","approximation_mm":.005}],
                    "unsupported_features":[]}
        self.model={"triangles_mm":[[[0,0,0],[3,0,0],[0,3,3]]],"bounds_mm":{"min":[0,0,0],"max":[3,3,3]}}
        self.pcb={"holes":[{"id":"H","name":"H1","x":0,"y":0,"diameter":1}],"default_selected_hole_ids":["H"],
                  "outline":[[-.5,-.5],[2,-.5],[2,2],[-.5,2],[-.5,-.5]],"components":[],"component_count":0,
                  "coverage":{"status":"complete"},"warnings":[],"eda_version":"UNIT-TEST-NOT-NATIVE"}

    def install(self):
        self.app.sample_pair_hints={"H1":"S1"}
        self.app._install_panel(self.path,copy.deepcopy(self.panel),"stl",self.model,dict(self.options))

    def compute(self):
        self.install()
        self.app.pcb=self.pcb
        self.app._build_pairs()
        config=self.app._make_config()
        self.app._on_geometry(self.pcb,config)
        self.root.update_idletasks()
        self.assertFalse(self.root.winfo_ismapped())
        self.native.assert_not_called()

    def test_import_does_not_become_pass_and_hints_still_require_confirmed_check(self):
        self.install()
        self.assertIsNone(self.app.result)
        self.assertTrue(self.app.dirty)
        self.app.pcb=self.pcb;self.app._build_pairs()
        self.assertEqual(self.app._make_config()["pairs"],{"H":"S"})
        self.assertIsNone(self.app.result)
        self.native.assert_not_called()

    def test_coarse_hole_is_amber_incomplete_with_distance_interval_detail(self):
        self.panel["holes"][0]["quality"]="coarse"
        self.compute()
        self.assertEqual(self.app.result["status"],"incomplete")
        self.assertIn("不能判定通过",self.app.summary_var.get())
        self.assertEqual(self.app.table.item("0","values")[-1],"无法判定")
        self.assertIn("incomplete",self.app.table.item("0","tags"))
        self.app._select_index(0)
        self.assertIn("距离区间",self.app.detail_var.get())

    def test_concave_outline_violation_is_shown_even_when_bbox_overrun_is_zero(self):
        self.panel["areas"][0]["points"]=[[-1,-1],[3,-1],[3,3],[1.5,3],[1.5,.5],[.5,.5],[.5,3],[-1,3],[-1,-1]]
        self.compute()
        self.assertFalse(self.app.result["outline_passed"])
        self.assertEqual(max(self.app.result["board_overrun"].values()),0)
        self.assertEqual(self.app.summary_var.get(),"发现板框越界")
        self.assertIn("实际允许轮廓",str([self.app.canvas.itemcget(i,"text") for i in self.app.canvas.find_all() if self.app.canvas.type(i)=="text"]))

    def test_changed_stl_or_section_parameters_cannot_export_previous_result(self):
        for change in ("file","unit"):
            with self.subTest(change=change):
                self.path.write_bytes(b"unit-test-file-for-sha-guard")
                self.compute()
                self.assertEqual(self.app.summary_var.get(),"STL截面预检通过")
                if change=="file":self.path.write_bytes(b"changed")
                else:self.app.stl_options["units"]="cm"
                with patch("board_shell.eda.project_matches_snapshot",return_value=True), patch("board_shell.ui.export_report") as writer:
                    self.assertIsNone(self.app.export_current_report(self.project/"no-report"))
                    writer.assert_not_called()
                self.assertTrue(self.app.dirty)

    def test_changed_stl_refresh_requires_confirmation_before_native_read(self):
        self.compute()
        fresh=copy.deepcopy(self.app.panel);fresh["source_sha256"]="new-sha"
        payload={"path":self.path,"panel":fresh,"model":self.model,"options":dict(self.options)}
        with patch.object(self.app,"_continue_check") as native_step:
            self.app._on_stl_refresh(payload,{"pcb_id":"not-a-native-pcb"})
            native_step.assert_not_called()
        self.assertIsNone(self.app.result)
        self.assertIn("STL 已更新",self.app.summary_var.get())


if __name__=="__main__":
    unittest.main()
