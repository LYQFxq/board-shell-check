"""Behaviour of hidden native Tk widgets, never live-window acceptance."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_ui_logic as hidden
from test_obstacles import geometry, ROOT
from board_shell.core import check_geometry, read_dxf
from board_shell.report import export_report


class ReviewWorkflow(unittest.TestCase):
    setUp = hidden.HiddenStateTests.setUp
    install = hidden.HiddenStateTests.install
    compute = hidden.HiddenStateTests.compute

    def test_variant_leaves_missing_provenance_missing_and_tracks_selected_obstacle(self):
        from board_shell.ui_variant import VariantForm
        from tkinter import ttk
        app = self.app
        app._set_assembly(ROOT/"samples/control-enclosure/assembly-rib-clear.json")
        first = app.assembly_data["obstacles"][0]
        first.pop("source")
        app.assembly_data["obstacles"].append(dict(first, id="RIB2", center_xy_mm=[0,1]))
        form = VariantForm(app, ttk.Frame(self.root), lambda:None)
        self.assertEqual(form.selector.current(), 0)
        form.values["lid_inner_z_mm"].set("35")
        self.assertEqual(form._spec(),(None,None))
        form.select_object(2)
        self.assertEqual(form._spec(),(None,None))
        self.assertFalse(form.values["basis"].get())
        form.values["z0"].set("29.1")
        with self.assertRaisesRegex(ValueError,"依据"):
            form._spec()
        form.select_object(3)
        self.assertEqual(form.selector.current(),2)
        self.assertEqual(form.values["z0"].get(),"29.1")
        form.reset_object()
        form.select_object(3)
        self.assertEqual(form.values["id"].get(),"RIB2")
        other = VariantForm(app, ttk.Frame(self.root), lambda:None, obstacle_id="RIB2")
        self.assertEqual(other.selector.current(),3)
        self.assertEqual(other.values["id"].get(),"RIB2")
        self.assertEqual(other._spec(),(None,None))

    def test_side_file_changed_during_save_invalidates_previous_comparison_and_export(self):
        from board_shell.ui_variant import VariantForm
        from board_shell.assembly import load_assembly_file
        from tkinter import ttk
        app = self.local_fixture()
        source = ROOT/"samples/control-enclosure/assembly-rib-clear.json"
        for name in load_assembly_file(source)["source_files"]:
            (self.project/name).write_bytes((source.parent/name).read_bytes())
        app._set_assembly(self.project/source.name)
        app._on_geometry(app.pcb,app._make_config())
        self.assertIsNotNone(app.result)
        editor = VariantForm(app,ttk.Frame(self.root),lambda:None)
        file = self.project/app.assembly_data["walls"][0]["openings_dxf"]
        file.write_bytes(file.read_bytes()+b"\n")
        with patch("board_shell.ui_variant.filedialog.askdirectory",return_value=str(self.project)):
            editor.save()
        self.assertTrue(app.dirty)
        self.assertIsNone(app.result)
        self.assertIn("装配",app.summary_var.get())
        self.assertTrue(app.export_button.instate(["disabled"]))

    def test_changed_package_for_same_hole_id_blocks_reread_but_coordinate_edit_is_measured(self):
        app = self.local_fixture()
        new = deepcopy(app.pcb)
        new["holes"][2]["x"] += 2
        app._on_geometry(new,deepcopy(app.config))
        self.assertFalse(app.dirty)
        self.assertAlmostEqual(app.result["rows"][2]["dx"],2)
        changed = deepcopy(new)
        changed["holes"][2]["footprint_id"]="new-footprint"
        app._on_geometry(changed,deepcopy(app.config))
        self.assertTrue(app.dirty)
        self.assertIsNone(app.result)
        self.assertIn("孔位候选",app.summary_var.get())

    def test_editor_creates_a_new_rib_revision_and_requires_rechecking(self):
        from board_shell.ui_variant import VariantForm
        from tkinter import ttk
        app = self.local_fixture()
        sample = ROOT/"samples/control-enclosure/assembly-rib.json"
        original = sample.read_bytes()
        app._set_assembly(sample)
        editor = VariantForm(app, ttk.Frame(self.root), lambda:None)
        editor.select_object(2)
        editor.values["z0"].set("29")
        before = deepcopy(app.assembly_data)
        with patch("board_shell.ui_variant.filedialog.askdirectory", return_value=""):
            editor.save()
        self.assertEqual(before, app.assembly_data)
        with patch("board_shell.ui_variant.filedialog.askdirectory", return_value=str(self.project)):
            editor.save()
        self.assertEqual(app.assembly_data["obstacles"][0]["z_range_mm"], [29,32])
        self.assertTrue(app.assembly_path.is_relative_to(self.project))
        self.assertEqual(sample.read_bytes(), original)
        self.assertTrue(app.dirty)
        self.assertIsNone(app.result)
        self.assertFalse(self.root.winfo_ismapped())
        self.native.assert_not_called()


    def test_view_filter_hides_ordinary_candidates_without_changing_check_scope(self):
        self.pcb["holes"].append({"id":"IC", "name":"U1.1", "x":1, "y":1, "diameter":.4, "metallized":True})
        self.compute()
        app = self.app
        initial = deepcopy(app.result)
        self.assertEqual(app.pair_combos["IC"].winfo_manager(),"grid")
        app.selected_only_button.invoke()
        self.assertEqual(app.pair_combos["IC"].winfo_manager(),"")
        self.assertEqual(app.pair_combos["H"].winfo_manager(),"grid")
        self.assertFalse(app.dirty)
        self.assertEqual(initial, app.result)
        app.selected_only_button.invoke()
        self.assertEqual(app.pair_combos["IC"].winfo_manager(),"grid")

    def test_corner_hole_labels_face_inward_and_are_clickable(self):
        app = self.local_fixture()
        with patch.object(app.canvas,"winfo_width",return_value=1200),patch.object(app.canvas,"winfo_height",return_value=450):
            app._draw()
        labels = app.canvas.find_withtag("hole-label")
        self.assertEqual(len(labels), 4)
        for index,row in enumerate(app.result["rows"]):
            item = app.canvas.find_withtag(f"hole-name-{index}")[0]
            text_anchor = app.canvas.itemcget(item,"anchor")
            self.assertIn("e" if row["pcb_x"]>60 else "w", text_anchor)
            self.assertIn("n" if row["pcb_y"]>50 else "s", text_anchor)
            self.assertTrue(app.canvas.tag_bind(f"hole-{index}","<Button-1>"))
        self.assertTrue(app.table.cget("xscrollcommand"))
        self.assertTrue(app.height_table.cget("xscrollcommand"))
        self.assertTrue(app.port_table.cget("xscrollcommand"))


    def local_fixture(self):
        app = self.app
        pcb, config, model = geometry()
        plate_path = ROOT/"samples/control-enclosure/mounting-normal.dxf"
        panel = read_dxf(plate_path)
        pcb.update(pcb_id="original", pcbs=[{"name":"Sample","id":"original"}],
                   holes=[{"id":h["layer"],"name":h["layer"],"x":h["x"]-20,"y":h["y"]-20,
                           "diameter":h["diameter"]} for h in panel["holes"]])
        app._on_project_list(pcb)
        app._install_panel(plate_path, panel)
        app.pcb = pcb
        app.assembly_data = model
        app.origin_x.set("20")
        app.origin_y.set("20")
        app._build_pairs()
        app._on_geometry(pcb, app._make_config())
        self.root.update_idletasks()
        self.assertFalse(self.root.winfo_ismapped())
        self.native.assert_not_called()
        self.assertEqual(app.result["status"], "fail")
        return app

    def test_navigate_known_interferences_and_discard_after_datum_edit(self):
        app = self.local_fixture()
        self.assertIn("局部", app.scope_var.get())
        self.assertIn("干涉", app.summary_var.get())
        self.assertEqual(len(app.problems), 2)
        app.next_issue_button.invoke()
        self.root.update_idletasks()
        self.assertEqual(app.tabs.select(), str(app.obstacle_view.tab))
        self.assertIn("PCB", app.obstacle_view.detail.get())
        self.assertIn("1.600", app.obstacle_view.detail.get())
        app.next_issue_button.invoke()
        self.root.update_idletasks()
        self.assertIn("C4", app.obstacle_view.detail.get())
        self.assertIn("2.400", app.obstacle_view.detail.get())
        self.assertTrue(app.obstacle_view.canvas.find_withtag("local-target"))
        self.assertTrue(app.obstacle_view.canvas.find_withtag("local-obstacle"))
        app.origin_x.set("22")
        self.assertEqual(len(app.problems), 0)
        self.assertTrue(app.next_issue_button.instate(["disabled"]))
        self.assertFalse(app.obstacle_view.table.get_children())
        self.assertFalse(app.obstacle_view.canvas.find_withtag("local-obstacle"))
        self.assertNotIn("2.400", app.obstacle_view.detail.get())

    def test_issue_navigation_takes_user_to_bad_hole_and_not_a_passing_hole(self):
        self.panel["holes"][0]["x"] = 1
        self.compute()
        self.app.next_issue_button.invoke()
        self.root.update_idletasks()
        self.assertEqual(self.app.selected_hole, 0)
        self.assertIn("H1", self.app.detail_var.get())

    def test_stack_navigation_shows_board_and_lid_not_the_previously_selected_part(self):
        app = self.local_fixture()
        app.assembly_data["stack"]["lid_inner_z_mm"]=7.5
        app._on_geometry(app.pcb,app._make_config())
        app.height_table.selection_set("0")
        app._height_selected()
        self.assertEqual(app.assembly_view[0], "height")
        app.next_issue_button.invoke()
        self.root.update_idletasks()
        self.assertEqual(app.tabs.select(),str(app.assembly_tab))
        self.assertIn("-2.100",app.assembly_detail.get())
        self.assertFalse(app.height_table.selection())
        self.assertEqual(app.assembly_view[0],"stack")
        self.assertTrue(app.assembly_canvas.find_withtag("stack-board"))
        self.assertTrue(app.assembly_canvas.find_withtag("stack-lid"))
        app.origin_x.set("8")
        self.assertFalse(app.assembly_canvas.find_withtag("stack-board"))

    def test_local_editor_button_passes_the_selected_obstacle_not_the_first_one(self):
        app = self.local_fixture()
        first = app.assembly_data["obstacles"][0]
        app.assembly_data["obstacles"].append(dict(first,id="P2"))
        app._on_geometry(app.pcb,app._make_config())
        app.obstacle_view.select(len(app.obstacle_view.check["targets"]))
        with patch("board_shell.ui_obstacles.edit_variant") as edit:
            app.obstacle_view.load.invoke()
        edit.assert_called_once_with(app, obstacle_id="P2")

    def test_scope_audit_checks_height_port_and_local_separately_and_rejects_false_pass(self):
        from board_shell.ui_acceptance import verify_scope_text, AcceptanceError
        app = self.local_fixture()
        text = app.scope_var.get()
        verify_scope_text(text,app.result)
        self.assertIn("局部 不通过",text)
        with self.assertRaises(AcceptanceError):
            verify_scope_text(text.replace("局部 不通过","局部 通过"), app.result)
        with self.assertRaises(AcceptanceError):
            verify_scope_text(text.replace("接口 通过","接口 待检查"), app.result)

    def test_known_stack_conflict_remains_visible_alongside_missing_heights(self):
        app = self.local_fixture()
        app.assembly_data.pop("obstacles")
        app.assembly_data["stack"]["lid_inner_z_mm"] = 5
        app.assembly_data["component_profiles"] = {}
        app._on_geometry(app.pcb,app._make_config())
        self.assertFalse(app.result["assembly"]["stack_passed"])
        self.assertEqual(app.result["status"], "incomplete")
        self.assertIn("不通过项", app.summary_var.get())
        self.assertIn("资料不足", app.summary_var.get())
        self.assertEqual(app.problems[0]["locate"],("stack",0))

    def test_damaged_reference_does_not_break_later_parameter_changes(self):
        app = self.local_fixture()
        files = export_report(self.project/"damaged",app.pcb,app.panel,app.config,app.result)
        filename = Path(files["json"])
        doc = json.loads(filename.read_text("utf-8"))
        doc["pcb"]["default_selected_hole_ids"]=[{}]
        filename.write_text(json.dumps(doc),"utf-8")
        self.assertFalse(app.review_tab.load(filename))
        self.assertIsNone(app.review_tab.reference)
        app.rotation.set("90")
        self.assertTrue(app.dirty)
        self.assertFalse(app.review_tab.table.get_children())

    def test_reference_is_data_only_and_reuse_invalidates_any_previous_check(self):
        app = self.local_fixture()
        files = export_report(self.project / "reference", app.pcb, app.panel, app.config, app.result)
        with patch.object(app, "_sources_current", return_value=True):
            app.review_tab.load(files["json"])
        self.assertEqual(len(app.review_tab.items), 0)
        app.tolerance.set("9")
        app.origin_x.set("13")
        app.hole_selected_vars["H3"].set(False)
        with patch.object(app, "_sources_current", return_value=True):
            app.review_tab.restore_button.invoke()
        self.assertEqual(float(app.origin_x.get()), 20)
        self.assertAlmostEqual(float(app.tolerance.get()), .30)
        self.assertTrue(app.hole_selected_vars["H3"].get())
        self.assertTrue(app.dirty)
        self.assertIsNone(app.result)
        self.assertTrue(app.export_button.instate(["disabled"]))
        self.native.assert_not_called()
        self.assertFalse(self.root.winfo_ismapped())

    def test_source_changed_in_baseline_picker_retains_reference_but_clears_stale_results(self):
        app = self.local_fixture()
        files = export_report(self.project / "ref", app.pcb, app.panel, app.config, app.result)
        with patch("board_shell.eda.project_matches_snapshot", return_value=False):
            app.review_tab.load(files["json"])
        self.assertIsNotNone(app.review_tab.reference)
        self.assertTrue(app.dirty)
        self.assertIsNone(app.result)
        self.assertFalse(app.review_tab.table.get_children())
        self.assertIn("源文件已改变", app.summary_var.get())

    def test_assembly_actions_keep_their_width_with_a_long_filename(self):
        app = self.app
        app.assembly_label.set("尺寸参数文件" * 20 + ".json")
        bar = next(child for child in app.assembly_tab.winfo_children() if child.grid_info().get("row")==0)
        children = bar.pack_slaves()
        self.assertEqual([w.pack_info()["side"] for w in children], ["right","right","left"])
        self.assertEqual(children[-1].pack_info()["fill"], "x")
        self.assertTrue(bar.bind("<Configure>"))
