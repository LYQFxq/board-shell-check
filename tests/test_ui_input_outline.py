"""Regression coverage for current-input identity and inspectable outline evidence.

These hidden native-widget tests do not claim native EDA or visible-window acceptance.
"""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from board_shell.ui_outline import outline_detail, outline_items
import test_ui_logic as ui_test_fixtures

PROJECT = Path(__file__).resolve().parents[1]


class OutlineEvidenceTests(unittest.TestCase):
    def test_edge_evidence_preserves_segment_and_does_not_invent_depth(self):
        violation = {"kind": "outside_edge", "segment_index": 2,
                     "segment": [[100., 80.], [100., 20.]], "outside_t": [.35, .65], "sample_point": [100., 50.]}
        result = {"outline_passed": False, "outline_violations": [violation], "board_overrun": {"right": 0}}
        self.assertEqual(outline_items(result), [violation])
        text = outline_detail(0, violation, "actual.stl · Z=2 mm · 允许轮廓 A1")
        for evidence in ("outside_edge", "segment_index=2", "100.0000, 80.0000", "100.0000, 50.0000", "0.3500, 0.6500", "越界深度未计算"):
            self.assertIn(evidence, text)
        self.assertIn("越界深度未计算",text.splitlines()[0])
        self.assertNotIn("6.00 mm", text)
        self.assertNotIn("深度 0", text)

    def test_rectangle_list_uses_computed_overrun_and_real_extreme_location(self):
        items = outline_items({"outline_passed": False, "edge_tolerance_mm": .01,
                               "board_overrun": {"left": 0, "right": 1., "top": 0, "bottom": 0},
                               "outline": [[0, 0], [60, 0], [60, 40], [0, 40], [0, 0]]})
        self.assertEqual(items, [{"kind": "bbox_overrun", "side": "right", "overrun_mm": 1., "point": [60., 20.]}])
        self.assertIn("已计算右侧越界 1.0000 mm", outline_detail(0, items[0], "normal.dxf"))
        self.assertEqual(outline_items({"outline_passed": True, "board_overrun": {"right": .001}}), [])


class InputOutlineWidgetTests(unittest.TestCase):
    setUp = ui_test_fixtures.HiddenStateTests.setUp
    install = ui_test_fixtures.HiddenStateTests.install
    compute = ui_test_fixtures.HiddenStateTests.compute

    def test_refresh_does_not_leave_plot_work_for_a_hidden_or_destroyed_window(self):
        self.install()
        self.app.pcb = self.pcb
        self.app._build_pairs()
        config = self.app._make_config()
        self.root.update_idletasks()
        before = set(self.root.tk.call("after", "info"))
        # A rerun can be followed by a window close before Tk is idle.
        self.app._on_geometry(self.pcb, config)
        self.app._on_geometry(self.pcb, config)
        self.assertTrue(self.app.result)
        self.assertFalse(self.root.winfo_ismapped())
        added = set(self.root.tk.call("after", "info")) - before
        orphaned = [self.root.tk.call("after", "info", timer) for timer in added]
        self.assertFalse([job for job in orphaned if job[1] == "idle"])

    def test_fresh_notch_auto_focus_detail_can_expand_and_expires_on_edit(self):
        from board_shell import ui_acceptance
        self.panel["areas"][0]["points"]=[[-1,-1],[3,-1],[3,3],[1.5,3],[1.5,.5],[.5,.5],[.5,3],[-1,3],[-1,-1]]
        self.compute()
        app=self.app
        app._reveal_check()
        self.root.update_idletasks()
        self.assertEqual(app.selected_outline_violation,0)
        ui_acceptance.verify_outline_focus(app)
        app.detail_expand.invoke()
        self.assertEqual(app.detail_overlay.winfo_manager(),"place")
        self.assertEqual(app.detail_full.get("1.0","end-1c"),app.detail_var.get())
        app.detail_return.invoke()
        self.assertFalse(app.detail_overlay.winfo_manager())
        self.assertEqual(app.selected_outline_violation,0)
        app.detail_expand.invoke()
        app.origin_x.set("1.0")
        self.assertFalse(app.detail_overlay.winfo_manager())
        self.assertFalse(app.detail_full.get("1.0","end-1c"))
        self.assertRaises(ui_acceptance.AcceptanceError,ui_acceptance.verify_outline_focus,app)

    def test_preset_load_and_native_reads_keep_identity_then_manual_inputs_mark_custom(self):
        self.app.project_root = PROJECT
        self.app.sample_cases, _ = self.app._load_sample_cases()
        with patch.object(self.app, "read_project_list") as listing:
            self.app.load_sample("control-normal")
            listing.assert_called_once()
        self.assertEqual(self.app.input_mode, "preset")
        self.assertEqual(self.app.loaded_sample_id, "control-normal")
        self.assertIn("当前输入：预设", self.app.input_state_var.get())
        self.app._on_project_list({"pcbs": [{"id": "unit-pcb", "name": "unit"}]})
        self.assertEqual(self.app.input_mode, "preset")
        self.assertEqual(self.app.loaded_sample_id, "control-normal")
        for variable, value in ((self.app.origin_x, "1"), (self.app.origin_y, "2"),
                                (self.app.rotation, "90"), (self.app.tolerance, ".2"),
                                (self.app.edge_tolerance, ".02"), (self.app.area_var, "changed"),
                                (self.app.pcb_var, "other PCB"), (self.app.independent_holes_confirmed, True)):
            with self.subTest(variable=str(variable)):
                self.app._set_input_preset({"id": "control-normal", "name": "正常"})
                variable.set(value)
                self.assertEqual(self.app.input_mode, "custom")
                self.assertIsNone(self.app.loaded_sample_id)
                self.assertIn("自定义 / 已修改", self.app.input_state_var.get())
        self.native.assert_not_called()

    def test_import_entry_and_dialog_require_explicit_units_and_share_worker(self):
        self.app.stl_input_button.invoke()
        self.assertTrue(self.app.stl_dialog.winfo_exists())
        variables = self.app.stl_dialog_vars
        variables["path"].set(str(self.path))
        variables["units"].set("")
        with patch.object(self.app, "_start_worker") as worker:
            self.app.stl_apply_button.invoke()
            worker.assert_not_called()
            self.assertTrue(self.app.stl_dialog.winfo_exists())
            variables["units"].set("mm")
            variables["axis"].set("z")
            variables["level_mm"].set("2")
            variables["max_chord_error_mm"].set(".02")
            self.app.stl_apply_button.invoke()
            worker.assert_called_once()
            self.assertEqual(worker.call_args.args[0], "stl")
            self.assertEqual(self.app.input_mode, "custom")
            self.assertTrue(self.app.dirty)
            self.assertIsNone(self.app.result)

    def test_concave_list_and_marker_share_selection_then_input_change_clears_it(self):
        self.panel["areas"][0]["points"] = [[-1,-1],[3,-1],[3,3],[1.5,3],[1.5,.5],[.5,.5],[.5,3],[-1,3],[-1,-1]]
        self.compute()
        self.assertTrue(self.app.outline_violation_table.get_children())
        self.assertTrue(self.app.canvas.find_withtag("outline-violation-0"))
        self.app.outline_violation_table.selection_set("0")
        self.app._outline_table_selected()
        self.root.update_idletasks()
        self.assertEqual(self.app.selected_outline_violation, 0)
        self.assertEqual(self.app.outline_violation_table.focus(), "0")
        self.assertIn("B1", self.app.detail_var.get())
        self.assertEqual(self.app.detail_var.get(), self.app.outline_detail_var.get())
        self.assertIn("test.stl", self.app.outline_detail_var.get())
        self.assertIn("允许轮廓 section / A", self.app.outline_detail_var.get())
        self.assertTrue(self.app.canvas.tag_bind("outline-violation-0", "<Button-1>"))
        self.assertTrue(self.app.outline_violation_table.bind("<Return>"))
        self.assertTrue(self.app.outline_violation_table.bind("<space>"))
        self.app._select_index(0)
        self.assertIsNone(self.app.selected_outline_violation)
        self.assertEqual(self.app.outline_violation_table.selection(), ())
        self.assertTrue(self.app.select_outline_violation(0))
        self.assertIsNone(self.app.selected_hole)
        self.assertEqual(self.app.table.selection(), ())
        self.app.origin_x.set("1.0")
        self.assertEqual(self.app.input_mode, "custom")
        self.assertTrue(self.app.dirty)
        self.assertEqual(self.app.outline_violation_table.get_children(), ())
        self.assertIsNone(self.app.selected_outline_violation)
        self.assertIn("待重新检查", self.app.outline_detail_var.get())
        self.assertIn("旧定位详情已清除", self.app.detail_var.get())
        self.assertFalse(self.app.canvas.find_withtag("outline-violation-0"))
        self.assertIn("disabled", self.app.export_button.state())
        self.assertFalse(self.app.select_outline_violation(0))

    def test_selected_holes_pairs_and_project_or_assembly_changes_update_identity(self):
        self.compute()
        changes = [lambda: self.app.hole_selected_vars["H"].set(False),
                   lambda: self.app.pair_vars["H"].set("未配对"),
                   lambda: self.app._clear_assembly(),
                   lambda: self.app._set_project(self.path.with_suffix(".eprj3"))]
        for change in changes:
            self.app._set_input_preset({"id": "unit-preset", "name": "单元样例"})
            change()
            self.assertEqual(self.app.input_mode, "custom")
            self.assertIsNone(self.app.loaded_sample_id)
        self.native.assert_not_called()

    def test_normal_empty_state_and_native_geometry_do_not_mark_preset_custom(self):
        self.install()
        self.app.pcb = self.pcb
        self.app._build_pairs()
        self.app._set_input_preset({"id": "unit-preset", "name": "单元样例"})
        config = self.app._make_config()
        self.app._on_geometry(copy.deepcopy(self.pcb), config)
        self.assertEqual(self.app.input_mode, "preset")
        self.assertEqual(self.app.loaded_sample_id, "unit-preset")
        self.assertFalse(self.app.dirty)
        self.assertEqual(self.app.outline_violation_table.get_children(), ())
        self.assertIn("板框越界：0 项", self.app.edge_var.get())
        self.assertIn("没有可定位的越界条目", self.app.outline_detail_var.get())


if __name__ == "__main__":
    unittest.main()
