"""Hidden widgets verify UI semantics, not live EDA or foreground acceptance."""
import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from tkinter import ttk
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from board_shell.ui import INK
import test_ui_logic as fixtures


class RefinementTests(unittest.TestCase):
    setUp=fixtures.HiddenStateTests.setUp
    install=fixtures.HiddenStateTests.install
    compute=fixtures.HiddenStateTests.compute

    def test_result_font_comes_from_style_not_global_body_override(self):
        self.assertEqual(str(self.app.result_label.cget("font")), "")
        self.assertIn("16", str(ttk.Style(self.root).lookup("Result.TLabel","font")))

    def test_long_detail_is_scrollable_without_growing_requested_height(self):
        self.root.update_idletasks()
        before=self.app.detail_label.winfo_reqheight()
        detail="坐标与计算依据，保留全精度。\n"*100
        self.app.detail_var.set(detail)
        self.root.update_idletasks()
        self.assertEqual(self.app.detail_label.winfo_reqheight(),before)
        self.assertEqual(self.app.detail_label.get("1.0","end-1c"),detail)
        self.assertEqual(str(self.app.detail_label.cget("state")),"disabled")

    def test_zoom_pan_selection_do_not_change_engineering_config_or_result(self):
        self.compute();self.app._select_index(0)
        config,result=copy.deepcopy(self.app.config),copy.deepcopy(self.app.result)
        with patch.object(self.app.canvas,"winfo_width",return_value=900),patch.object(self.app.canvas,"winfo_height",return_value=500):
            self.app._draw();self.app._zoom_view(2,250,200)
            self.app._begin_pan(SimpleNamespace(x=100,y=100))
            self.app._move_pan(SimpleNamespace(x=140,y=120));self.app._end_pan()
            view=vars(self.app.viewport).copy();self.app._select_index(0)
            self.assertEqual(vars(self.app.viewport),view)
            self.app._locate_selected()
            self.assertAlmostEqual(self.app.viewport.center_x,result["rows"][0]["pcb_x"])
            self.app._fit_view();self.assertTrue(self.app.viewport.auto_fit)
        self.assertEqual(self.app.config,config);self.assertEqual(self.app.result,result)
        self.assertFalse(self.app.dirty)

    def test_selected_passing_hole_is_not_marked_as_failed(self):
        self.compute();self.app._select_index(0)
        ring=self.app.canvas.find_withtag("selection-ring")
        self.assertEqual(len(ring),1)
        self.assertEqual(self.app.canvas.itemcget(ring[0],"outline"),INK)
        self.assertEqual(self.app.table.item("0","values")[-1],"通过")

    def test_grid_is_above_fill_and_below_boundary(self):
        self.compute()
        canvas=self.app.canvas
        layers=list(canvas.find_all())
        fill=canvas.find_withtag("allowed-fill");grid=canvas.find_withtag("grid");edge=canvas.find_withtag("allowed-edge")
        self.assertTrue(fill and grid and edge)
        self.assertLess(layers.index(fill[0]),layers.index(grid[0]))
        self.assertLess(layers.index(grid[-1]),layers.index(edge[0]))

    def test_two_dimensional_pass_explicitly_leaves_assembly_unjudged(self):
        self.compute()
        self.assertTrue(self.app.result["passed"])
        self.assertIn("孔位 1/1 通过",self.app.scope_var.get())
        self.assertIn("装配净空 未配置 / 未判断",self.app.scope_var.get())
        self.app.origin_x.set("10")
        self.assertIn("待检查",self.app.scope_var.get())

    def test_input_change_disables_opening_previous_report(self):
        self.compute()
        self.app._last_report_paths={"html":"previous.html"}
        self.app.open_report_button.state(["!disabled"])
        self.app.tolerance.set("0.20")
        self.assertIsNone(self.app._last_report_paths)
        self.assertTrue(self.app.open_report_button.instate(["disabled"]))

    def test_error_cannot_leave_scope_summary_showing_old_pass(self):
        self.compute()
        self.app._show_error("重新读取失败", "测试输入文件已删除")
        self.assertIn("待检查",self.app.scope_var.get())
        self.assertNotIn("1/1 通过",self.app.scope_var.get())
