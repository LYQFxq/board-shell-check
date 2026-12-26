"""Operator actions on a withdrawn root. No EDA, desktop or live acceptance."""
import copy
from pathlib import Path
import unittest
from unittest.mock import patch

import test_ui_logic as hidden
from test_ui_review import ReviewWorkflow as _Existing
from board_shell.ui import INK
local_fixture = _Existing.local_fixture
del _Existing


class SurfaceTests(unittest.TestCase):
    setUp = hidden.HiddenStateTests.setUp
    install = hidden.HiddenStateTests.install
    compute = hidden.HiddenStateTests.compute
    local_fixture = local_fixture

    def test_start_panel_is_actionable_and_does_not_supply_geometry(self):
        a = self.app
        self.assertEqual(a.start_panel.winfo_manager(), "grid")
        with patch.object(a, "load_sample") as load:
            a.sample_shortcuts["h3-offset"].invoke()
            load.assert_called_once_with("h3-offset")
        self.assertIsNone(a.result)
        self.assertFalse(a.table.get_children())
        self.install()
        self.assertFalse(a.start_panel.winfo_manager())
        self.assertEqual(a.plot_panes.winfo_manager(), "grid")
        self.assertFalse(self.root.winfo_ismapped())

    def test_primary_action_stops_for_ambiguous_board_and_never_guesses(self):
        a = self.app
        with patch.object(a, "choose_project") as choose:
            a.check_button.invoke()
            choose.assert_called_once()
        a._set_project(self.project/"test.eprj3")
        with patch.object(a, "read_project_list") as read:
            a.check_button.invoke()
            read.assert_called_once()
        a._on_project_list({"pcbs":[{"name":"PCB", "id":"A"}, {"name":"PCB", "id":"B"}]})
        a.check_button.invoke()
        self.assertFalse(a._selected_pcb_id())
        self.assertIn("选择", a.status_var.get())
        self.assertIsNone(a.result)
        self.native.assert_not_called()

    def test_clicking_local_scope_locates_failure_and_respects_stale_result(self):
        a = self.local_fixture()
        a.scope_buttons["obstacle"].invoke()
        self.assertEqual(a.tabs.select(), str(a.obstacle_view.tab))
        self.assertEqual(a.obstacle_view.active[2]["ref"], "PCB")
        self.assertIn("不通过", str(a.scope_buttons["obstacle"]["text"]))
        a.origin_y.set("15")
        self.assertIsNone(a.result)
        self.assertFalse(a.obstacle_view.active)
        self.assertNotIn("不通过", str(a.scope_buttons["obstacle"]["text"]))
        self.assertNotIn("通过", str(a.scope_buttons["hole"]["text"]))
        self.assertTrue(a.export_button.instate(["disabled"]))

    def test_clicking_passed_scope_does_not_promote_an_unchecked_assembly(self):
        self.compute()
        a = self.app
        a.scope_buttons["hole"].invoke()
        self.assertEqual(a.selected_hole, 0)
        a.scope_buttons["height"].invoke()
        self.assertEqual(a.tabs.select(), str(a.assembly_tab))
        self.assertNotIn("通过", str(a.scope_buttons["height"]["text"]))
        self.assertNotIn("assembly", a.result)
        self.assertFalse(a.dirty)

    def test_section_view_is_data_driven_and_not_a_geometry_edit(self):
        self.compute()
        a = self.app
        snapshot = copy.deepcopy((a.config, a.result))
        a.section_button.invoke()
        self.assertEqual(a.model_mode.get(), "section")
        self.assertEqual(len(a.model_canvas.find_withtag("section-area")),1)
        self.assertEqual(len(a.model_canvas.find_withtag("section-hole")),1)
        a.mesh_button.invoke()
        self.assertFalse(a.model_canvas.find_withtag("section-hole"))
        self.assertEqual((a.config,a.result), snapshot)
        self.assertFalse(a.dirty)

    def test_magnifier_shows_measured_coordinates_and_clears_when_dirty(self):
        self.pcb["holes"][0]["x"]=.7
        self.compute()
        a = self.app
        with patch.object(a.canvas,"winfo_width",return_value=1200),patch.object(a.canvas,"winfo_height",return_value=400):
            a._select_index(0)
            txt = [a.canvas.itemcget(i,"text") for i in a.canvas.find_withtag("magnifier-text")]
            self.assertIn("+0.7000", " ".join(txt))
            self.assertTrue(a.canvas.find_withtag("magnifier-pcb"))
            self.assertTrue(a.canvas.find_withtag("magnifier-panel"))
            a.origin_y.set("1")
            self.assertFalse(a.canvas.find_withtag("magnifier-text"))

    def test_global_obstacle_context_preserves_selection_and_engineering_inputs(self):
        a = self.local_fixture()
        view = a.obstacle_view
        a.next_issue()
        a.next_issue()
        before = copy.deepcopy((a.result,a.config,view.active))
        with patch.object(view.canvas,"winfo_width",return_value=560),patch.object(view.canvas,"winfo_height",return_value=400):
            view.toggle_button.invoke()
            self.assertTrue(view.canvas.find_withtag("local-context"))
            self.assertTrue(view.canvas.find_withtag("local-target"))
            self.assertTrue(view.canvas.find_withtag("local-overlap"))
            points=view.canvas.coords("local-target")
            height=view.canvas.coords("local-overlap")
            view.navigation.zoom_at(170,95,2.)
            for i,(x,y) in enumerate(zip(points,view.canvas.coords("local-target"))):
                self.assertAlmostEqual(y,2*x-(170 if not i%2 else 95))
            self.assertEqual(view.canvas.coords("local-overlap"),height)
            view.navigation.fit()
            self.assertEqual((a.result,a.config,view.active),before)
            view.toggle_button.invoke()
            self.assertFalse(view.canvas.find_withtag("local-context"))
            self.assertEqual((a.result,a.config,view.active),before)
        self.assertFalse(a.dirty)

    def test_status_message_length_cannot_change_input_column_height(self):
        a = self.app
        self.root.update_idletasks()
        height=a.source_caption.winfo_reqheight()
        a.source_label.set("某某产品"+"控制板"*90+".eprj3")
        self.root.update_idletasks()
        self.assertEqual(a.source_caption.winfo_reqheight(),height)
        self.assertIn("…", str(a.source_caption["text"]))
        self.assertTrue(str(a.source_caption["text"]).endswith(".eprj3"))
        self.assertGreater(len(a.source_label.get()),200)

    def test_header_uses_real_icon_frame_not_bitmap_stretch(self):
        from board_shell.ui_theme import brand_image
        ico=Path(__file__).resolve().parents[1]/"assets/workbench.ico"
        for physical in (24,32,40,48,64):
            image=brand_image(self.root,ico,physical)
            self.assertEqual((image.width(),image.height()), (physical,physical))
        self.assertIsNone(brand_image(self.root,self.project/"missing.ico",32))

    def test_visual_rounding_marks_approximations_preserving_small_signed_gaps(self):
        self.assertEqual(self.app._compact_mm(1.99999944),"≈2.00")
        self.assertEqual(self.app._compact_mm(-.99999944),"≈-1.00")
        self.assertEqual(self.app._compact_mm(.004),"0.004")
        self.assertNotEqual(self.app._compact_mm(-.00000035),"-0.00")
        self.assertEqual(self.app._compact_mm(None),"—")

    def test_concave_highlight_only_draws_the_parameter_interval(self):
        from board_shell.ui_diagrams import segment_part
        partial={"segment":[[100,80],[100,20]],"outside_t":[.35,.65]}
        self.assertEqual(segment_part(partial),[[100,59],[100,41]])

    def test_changing_risk_filter_keeps_a_still_visible_selection(self):
        app=self.local_fixture()
        view=app.obstacle_view
        app.next_issue()
        app.next_issue()
        self.assertEqual(view.active[2]["ref"], "C4")
        for mode in (True,False):
            view.only_risks.set(mode)
            view.fill()
            self.assertEqual(view.active[2]["ref"],"C4")
            self.assertFalse(app.dirty)

    def test_status_names_count_failures_instead_of_labeling_pass_count_as_failed(self):
        self.pcb["holes"][0]["x"]=.7
        self.compute()
        self.assertIn("1 项超差",str(self.app.scope_buttons["hole"]["text"]))

    def test_model_switch_resets_section_labels_when_removing_stl(self):
        self.compute()
        self.app.section_button.invoke()
        self.app._discard_panel()
        self.assertFalse(self.app.model_canvas.find_withtag("section-hole"))
        self.assertTrue(self.app.section_button.instate(["disabled"]))
        self.assertIn("底板",self.app.table.heading("pair","text"))
        self.assertIn("X",self.app.table.heading("dx","text"))

    def test_section_hole_follows_confirmed_pair_both_directions(self):
        self.compute()
        a=self.app
        a.tabs.select(a.model_tab)
        a.section_button.invoke()
        self.assertTrue(a.model_canvas.tag_bind("section-source-0","<Button-1>"))
        before=copy.deepcopy((a.config,a.result))
        a._section_picked("S")
        self.assertEqual(a.tabs.select(),str(a.hole_tab))
        self.assertEqual(a.selected_hole,0)
        self.assertEqual(a.active_pair,"H")
        self.assertTrue(a.model_canvas.find_withtag("section-focus"))
        self.assertEqual(before,(a.config,a.result))
        a.origin_x.set("2")
        self.assertFalse(a.model_canvas.find_withtag("section-focus"))
        self.assertIsNone(a.active_pair)

    def test_ambiguous_or_unchecked_model_click_cannot_assign_a_hole(self):
        self.compute()
        a=self.app
        a.pair_vars["H"].set("未配对")
        a._section_picked("S")
        self.assertIsNone(a.result)
        self.assertIn("未配对",a.status_var.get())
        self.assertEqual(a.pair_vars["H"].get(),"未配对")
        self.assertTrue(a.pair_combos["H"].instate(["invalid"]))
        self.assertIn("待配对",a.hole_count_var.get())
        self.native.assert_not_called()

    def test_conflicting_pairs_mark_every_affected_row_and_make_fix_visible(self):
        self.install()
        a=self.app
        self.pcb["holes"].append(dict(self.pcb["holes"][0],id="J",name="H2"))
        self.pcb["default_selected_hole_ids"].append("J")
        a.pcb=self.pcb
        a._build_pairs()
        a.pair_vars["J"].set(a.pair_vars["H"].get())
        self.assertIn("重复",a.hole_count_var.get())
        with self.assertRaisesRegex(ValueError,"H1.*H2"):
            a._make_config()
        for key in ("H","J"):
            self.assertTrue(a.pair_combos[key].instate(["invalid"]))
        a.hole_selected_vars["J"].set(False)
        self.assertNotIn("重复",a.hole_count_var.get())
        self.assertFalse(a.pair_combos["H"].instate(["invalid"]))
        self.assertEqual(a._make_config()["pairs"],{"H":"S"})

    def test_unchecking_last_filtered_pair_cannot_strand_an_empty_sidebar(self):
        self.compute()
        a=self.app
        a.selected_only_button.invoke()
        a.hole_selected_vars["H"].set(False)
        self.assertFalse(a.only_selected.get())
        self.assertTrue(a.pair_checks["H"].winfo_manager())
        self.assertFalse(a.hole_selected_vars["H"].get())
        self.assertIsNone(a.result)

    def test_model_issue_navigation_opens_measured_section(self):
        self.compute()
        a=self.app
        a.locate_result("model",0)
        self.assertEqual(a.tabs.select(),str(a.model_tab))
        self.assertEqual(a.model_mode.get(),"section")
        self.assertTrue(a.model_canvas.find_withtag("section-area"))

    def test_excessive_origin_never_starts_a_worker_or_strands_busy_state(self):
        self.compute()
        app=self.app
        app.project_path=self.project/"test.eprj3"
        errors=[]
        self.root.report_callback_exception=lambda t,e,b:errors.append(str(e))
        with patch.object(app,"_selected_pcb_id",return_value="id"),patch("board_shell.ui.threading.Thread") as thread:
            app.origin_x.set("1e20")
            app.run_check()
            self.root.update_idletasks()
            self.assertFalse(errors)
            self.assertFalse(app.busy)
            self.assertIn("坐标过大",app.status_var.get())
            self.assertIsNone(app.result)
            thread.assert_not_called()
            app.origin_x.set("0")
            app._on_geometry(self.pcb,app._make_config())
            self.assertTrue(app.result["passed"])

    def test_worker_setup_rollback_on_control_failure(self):
        self.compute()
        app=self.app
        with patch.object(app.progress,"start",side_effect=RuntimeError("模拟进度控件异常")),\
                patch("board_shell.ui.threading.Thread") as thread:
            app._start_worker("list",lambda _progress:None)
        self.assertFalse(app.busy)
        self.assertTrue(app.check_button.instate(["!disabled"]))
        self.assertFalse(app.progress.winfo_manager())
        self.assertIsNone(app.result)
        self.assertIn("模拟进度控件异常",app.status_var.get())
        thread.assert_not_called()

    def test_switching_allowed_area_redraws_open_model_section(self):
        self.panel["areas"].append({"id":"B","layer":"other","points":[[8,8],[8,11],[11,11],[11,8],[8,8]]})
        self.install()
        a=self.app
        a.section_button.invoke()
        a.tabs.select(a.model_tab)
        def highlight():
            c=a.model_canvas
            filled=[c.coords(i) for i in c.find_withtag("section-area") if c.itemcget(i,"fill")]
            self.assertEqual(len(filled),1)
            return filled[0]
        first=highlight()
        a.area_var.set(next(k for k,v in a.area_options.items() if v=="B"))
        self.assertNotEqual(first,highlight())

    def test_automatic_focus_advances_next_f8_to_second_problem(self):
        a=self.local_fixture()
        a._reveal_check()
        self.assertEqual(a.obstacle_view.active[2]["ref"],"PCB")
        self.assertEqual(a.problem_cursor,0)
        a.next_issue_button.invoke()
        self.assertEqual(a.obstacle_view.active[2]["ref"],"C4")
        self.assertEqual(a.problem_cursor,1)

    def test_special_section_issue_has_explicit_link_even_if_all_selected_holes_pass(self):
        self.panel["unsupported_features"]=[{"id":"slot","reason":"非圆内环"}]
        self.compute()
        a=self.app
        self.assertTrue(a.scope_buttons["model"].winfo_manager())
        a.scope_buttons["model"].invoke()
        self.assertEqual(a.tabs.select(),str(a.model_tab))
        self.assertEqual(a.model_mode.get(),"section")
        a.origin_x.set("12")
        self.assertFalse(a.scope_buttons["model"].winfo_manager())

if __name__=="__main__":
    unittest.main()
