"""Hidden Tk regressions. Synthetic values exercise display only, never native EDA."""
import unittest

import test_ui_logic as fixtures
from board_shell.core import ValidationError


class PlacementAndAssemblyTests(unittest.TestCase):
    setUp = fixtures.HiddenStateTests.setUp
    install = fixtures.HiddenStateTests.install
    compute = fixtures.HiddenStateTests.compute

    def test_pending_pair_preview_uses_current_placement(self):
        self.install()
        app = self.app
        app.pcb = self.pcb
        app._build_pairs()
        app.pair_vars["H"].set("未配对")
        app.origin_x.set("30")
        app.origin_y.set("40")
        app.rotation.set("90")
        with self.assertRaises(ValidationError):
            app._make_config()
        canvas = app.canvas
        def center(item):
            return app.viewport.world(*canvas.coords(item)[:2],
                max(200, canvas.winfo_width()), max(160, canvas.winfo_height()))
        def check(expected_x):
            board = [i for i in canvas.find_all() if canvas.type(i) == "polygon"][-1]
            x, y = center(board)
            self.assertAlmostEqual(x, expected_x + .5)
            self.assertAlmostEqual(y, 39.5)
            hole = [i for i in canvas.find_all() if canvas.type(i) == "oval"][-1]
            x0, y0, x1, y1 = canvas.coords(hole)
            x, y = app.viewport.world((x0+x1)/2, (y0+y1)/2,
                max(200, canvas.winfo_width()), max(160, canvas.winfo_height()))
            self.assertAlmostEqual(x, expected_x)
            self.assertAlmostEqual(y, 40)
        check(30)
        app.origin_x.set("35")
        check(35)
        for variable, bad, valid in [(app.origin_x, "nan", "35"), (app.rotation, "45", "90")]:
            variable.set(bad)
            self.assertFalse(any(canvas.type(i) == "polygon" for i in canvas.find_all()))
            variable.set(valid)
            check(35)
        self.assertIsNone(app.result)
        self.native.assert_not_called()

    def prepare_assembly(self):
        self.compute()
        app = self.app
        app.assembly_data = {"synthetic": True}
        app.result["assembly"] = {
            "status": "pass",
            "height_rows": [{"ref": "C4", "status": "pass", "max_height_mm": 2,
                "clearance_mm": .004, "required_clearance_mm": .003,
                "shortfall_mm": 0, "actual_collision_mm": 0}],
            "port_rows": [{"id": "J1", "status": "pass", "margins_mm": {"left": .004},
                "required_clearance_mm": .003, "orientation_passed": True}]}
        app._populate_assembly()
        app.height_table.selection_set("0")
        app._height_selected()
        self.assertIsNotNone(app.assembly_view)
        return app

    def assert_invalidated(self, app):
        self.assertTrue(app.dirty)
        self.assertIn("待重检", app.assembly_summary.get())
        self.assertNotIn("C4", app.assembly_canvas_title.get())
        self.assertNotIn("通过", app.assembly_detail.get())
        for table in (app.height_table, app.port_table):
            self.assertEqual(table.get_children(), ())
            self.assertEqual(table.selection(), ())
        app._height_selected()
        app._port_selected()
        self.assertIsNone(app.assembly_view)
        self.assertFalse(self.root.winfo_ismapped())
        self.native.assert_not_called()

    def test_failed_reload_discards_prior_assembly(self):
        app = self.prepare_assembly()
        app._show_error("装配参数重新读取失败", "模拟装配 JSON 错误")
        self.assert_invalidated(app)

    def test_dirty_parameters_discard_prior_assembly(self):
        app = self.prepare_assembly()
        app.origin_x.set("1")
        self.assert_invalidated(app)

    def test_fine_tolerance_and_clearance_are_not_rounded_to_zero(self):
        self.app.tolerance.set("0.004")
        app = self.prepare_assembly()
        self.assertEqual(app.table.item("0", "values")[-2], "0.004")
        app._select_index(0)
        self.assertIn("容差 0.004 mm", app.detail_var.get())
        self.assertIn("0.004", app.height_table.item("0", "values"))
        self.assertIn("0.004", app.assembly_detail.get())
        app.port_table.selection_set("0")
        app._port_selected()
        self.assertIn("0.004", app.port_table.item("0", "values"))
        self.assertIn("左 0.004", app.assembly_detail.get())
        self.assertEqual(app._number_text(.3), "0.30")
        self.assertEqual(app._number_text(-.0002), "-0.0002")

    def test_board_change_resets_previous_confirmation(self):
        self.compute()
        self.app.independent_holes_confirmed.set(True)
        self.app.scope_check.grid()
        self.app._pcb_changed()
        self.assertFalse(self.app.independent_holes_confirmed.get())
        self.assertFalse(self.app.scope_check.grid_info())
        self.assertIsNone(self.app.result)

