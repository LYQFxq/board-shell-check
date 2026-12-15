"""Exercise public read/check/export actions in a withdrawn App. No EDA is started."""
import copy
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import test_ui_logic as fixtures
from board_shell.core import read_dxf


ROOT = Path(__file__).resolve().parents[1]


class StartupTests(unittest.TestCase):
    def test_acceptance_cli_path_is_initial_configuration_not_an_engineering_edit(self):
        import importlib.util
        import tempfile
        import tkinter as tk
        import sys
        from board_shell.ui_acceptance import AcceptanceDriver
        spec=importlib.util.spec_from_file_location("desktop_entry",ROOT/"run.py")
        entry=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        root=tk.Tk()
        root.withdraw()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                entry.ROOT=Path(tmp)
                cli=str(entry.ROOT/"isolated"/"lceda-pro.exe")
                argv=["run.py","--ui-acceptance-output",str(entry.ROOT/"checks"),"--cli",cli]
                with patch.object(sys,"argv",argv), patch.object(tk,"Tk",return_value=root), \
                     patch.object(root,"mainloop"), patch.object(AcceptanceDriver,"start",autospec=True) as start:
                    entry.main()
                app=start.call_args.args[0].app
                self.assertEqual(app.exe_var.get(),cli)
                self.assertEqual(app.input_mode,"empty")
                self.assertIsNone(app.loaded_sample_id)
                self.assertTrue(app.export_button.instate(["disabled"]))
                self.assertIn("尚未载入",app.input_state_var.get())
                self.assertNotIn("已修改",app.status_var.get())
                self.assertFalse(app.outline_violation_table.get_children())
                root.after_cancel(app._poll_id)
        finally:
            root.update_idletasks()
            root.destroy()


class WorkflowTests(unittest.TestCase):
    setUp = fixtures.HiddenStateTests.setUp

    def tearDown(self):
        self.assertFalse(self.root.winfo_ismapped())

    def load_board(self):
        """Real DXF, source fingerprints and worker queue; synthetic adapter responses."""
        app = self.app
        source = self.project / "unit.eprj3"
        source.write_bytes(b"synthetic-test-project")
        self.associated = self.project / "pcb" / "unit.epcb"
        self.associated.parent.mkdir()
        self.associated.write_bytes(b"board-a")
        self.base = self.project / "base.dxf"
        self.base.write_bytes((ROOT / "samples/panels/normal.dxf").read_bytes())
        panel = read_dxf(self.base)
        self.board = dict(self.pcb, pcb_id="a", pcbs=[{"id": "a", "name": "First"}],
                          source_name=source.name, source_files={
                              source.name: hashlib.sha256(source.read_bytes()).hexdigest(),
                              "pcb/unit.epcb": hashlib.sha256(self.associated.read_bytes()).hexdigest()})
        self.board["holes"][0].update(x=panel["holes"][0]["x"], y=panel["holes"][0]["y"])
        self.board["outline"] = [[0, 0], [60, 0], [60, 40], [0, 40], [0, 0]]
        app._set_project(source)
        app._set_panel(self.base)
        self.native.side_effect = None
        self.native.return_value = copy.deepcopy(self.board)
        app.read_project_list()
        self.finish_read()
        app.run_check()
        self.finish_read()
        self.assertIsNone(app.result)
        self.assertEqual(app.summary_var.get(), "孔位已读取，请确认配对")
        return app

    def finish_read(self):
        # Wait for the worker without entering Tk's foreground event loop.
        self.assertTrue(self.app.busy)
        event = self.app.events.get(timeout=3)
        self.assertIn(event[0], ("done", "error"))
        self.app.events.put(event)
        with patch.object(self.root, "after"):
            self.app._poll_events()
        self.assertFalse(self.app.busy)

    def check_board(self):
        app = self.load_board()
        app.run_check()
        self.finish_read()
        self.assertTrue(app.result["passed"])
        self.assertEqual(app.table.item("0", "values")[-1], "通过")
        return app

    def assert_unchecked(self):
        app = self.app
        self.assertTrue(app.dirty)
        self.assertIsNone(app.result)
        self.assertIsNone(app.config)
        self.assertIsNone(app.selected_hole)
        self.assertEqual(app.table.get_children(), ())
        self.assertEqual(app.edge_var.get(), "板框越界：—")
        self.assertFalse(app.canvas.find_withtag("hole-0"))
        self.assertNotIn("通过", app.scope_var.get())
        self.assertNotIn("通过", app.summary_var.get())
        self.assertNotIn("本地检查完成", app.status_var.get())
        self.assertTrue(app.open_report_button.instate(["disabled"]))
        self.assertTrue(app.export_button.instate(["disabled"]))

    def test_export_revalidates_source_after_folder_picker_returns(self):
        app = self.check_board()
        def choose(**_kw):
            self.associated.write_bytes(b"board-b")
            return str(self.project / "reports")
        with patch("board_shell.ui.filedialog.askdirectory", side_effect=choose):
            self.assertIsNone(app.export_current_report())
        self.assertFalse((self.project / "reports").exists())
        self.assert_unchecked()

    def test_export_rechecks_parameters_after_folder_picker_returns(self):
        app = self.check_board()
        def choose(**_kw):
            app.tolerance.set("0.4")
            return str(self.project / "reports")
        with patch("board_shell.ui.filedialog.askdirectory", side_effect=choose):
            self.assertIsNone(app.export_current_report())
        self.assertFalse((self.project / "reports").exists())
        self.assert_unchecked()

    def test_existing_export_is_preserved_but_stale_open_button_is_invalidated(self):
        app = self.check_board()
        paths = app.export_current_report(self.project / "report")
        previous_files = {key: Path(path).read_bytes() for key, path in paths.items()}
        self.base.write_bytes(self.base.read_bytes() + b" ")
        with patch("board_shell.ui.os.startfile") as launch:
            self.assertFalse(app.open_last_report())
            launch.assert_not_called()
        self.assertEqual({key: Path(path).read_bytes() for key, path in paths.items()}, previous_files)
        self.assert_unchecked()

    def test_cancelling_export_retains_a_current_result(self):
        app = self.check_board()
        with patch("board_shell.ui.filedialog.askdirectory", return_value=""):
            self.assertIsNone(app.export_current_report())
        self.assertFalse(app.dirty)
        self.assertTrue(app.result["passed"])

    def test_failed_read_clears_pass_rows_board_overrun_and_location(self):
        app = self.check_board()
        app._select_index(0)
        self.native.side_effect = ValueError("synthetic interrupted read")
        app.run_check()
        self.finish_read()
        self.assertIn("interrupted", app.status_var.get())
        self.assert_unchecked()

    def test_invalid_datum_removes_previous_pass_and_displays_invalid_preview(self):
        app = self.check_board()
        app.origin_x.set("nan")
        self.assert_unchecked()
        self.assertFalse(any(app.canvas.type(item) == "polygon" for item in app.canvas.find_all()))

    def test_pending_check_disables_public_export_and_clears_previous_rows(self):
        app = self.check_board()
        app.run_check()
        try:
            self.assert_unchecked()
            self.assertIsNone(app.export_current_report(self.project / "busy"))
            self.assertFalse((self.project / "busy").exists())
        finally:
            self.finish_read()
        self.assertTrue(app.result["passed"])

    def test_edit_from_already_open_settings_during_worker_discards_older_result(self):
        app = self.check_board()
        app.run_check()
        app.edge_tolerance.set("0.2")
        self.finish_read()
        self.assert_unchecked()
        app.run_check()
        self.finish_read()
        self.assertEqual(app.config["edge_tolerance_mm"], .2)
        self.assertTrue(app.result["passed"])

    def test_changed_mechanical_file_during_native_read_is_not_reported_as_current(self):
        app = self.check_board()
        app.run_check()
        self.base.write_bytes((ROOT / "samples/panels/narrow.dxf").read_bytes())
        self.finish_read()
        self.assert_unchecked()

    def test_changed_linked_pcb_during_read_is_not_reported_as_current(self):
        app = self.check_board()
        app.run_check()
        self.associated.write_bytes(b"board-b")
        self.finish_read()
        self.assert_unchecked()

    def test_switching_project_after_check_clears_previous_completion_message(self):
        app = self.check_board()
        app._set_project(self.project / "new.eprj3")
        self.assert_unchecked()

    def test_repeated_list_refresh_cannot_auto_switch_a_deleted_board(self):
        app = self.check_board()
        self.native.return_value = {"pcbs": [{"id": "b", "name": "Replacement"}]}
        for _ in range(2):
            app.read_project_list()
            self.finish_read()
            self.assertEqual(app.pcb_var.get(), "")
            self.assertIsNone(app._selected_pcb_id())
        reads = self.native.call_count
        app.run_check()
        self.assertEqual(self.native.call_count, reads)
        app.pcb_combo.current(0)
        self.assertEqual(app._selected_pcb_id(), "b")

    def test_manual_selection_cannot_resolve_two_boards_with_one_shared_id(self):
        app = self.load_board()
        self.native.return_value = {"pcbs": [{"id": "a", "name": "First"}, {"id": "a", "name": "Other"}]}
        app.read_project_list()
        self.finish_read()
        app.pcb_combo.current(1)
        self.assertIsNone(app._selected_pcb_id())
        app.run_check()
        self.assertFalse(app.busy)
        self.assertIn("唯一", app.status_var.get())

    def test_changed_native_identity_is_rejected_even_if_hole_ids_coincide(self):
        app = self.check_board()
        self.native.return_value = dict(self.board, pcb_id="b", pcbs=[{"id": "b", "name": "Second"}])
        app.run_check()
        self.finish_read()
        self.assert_unchecked()

    def test_changing_combobox_target_discards_other_board_pairs_and_confirmation(self):
        app = self.check_board()
        app.pcbs.append({"id": "b", "name": "Second"})
        app.pcb_combo.configure(values=[app._pcb_title(pcb) for pcb in app.pcbs])
        app.independent_holes_confirmed.set(True)
        app.pcb_combo.current(1)
        self.assertEqual(app._selected_pcb_id(), "b")
        self.assertIsNone(app.pcb)
        self.assertFalse(app.pair_vars)
        self.assertFalse(app.independent_holes_confirmed.get())
        self.assert_unchecked()

    def test_swapping_dxf_reproposes_named_pairs_instead_of_inheriting_custom_mapping(self):
        app = self.check_board()
        app.pair_vars["H"].set(next(name for name in app.pair_choices if name.startswith("H2 ")))
        other = ROOT / "samples/panels/narrow.dxf"
        with patch("board_shell.ui.filedialog.askopenfilename", return_value=str(other)):
            app.choose_panel()
        self.assertTrue(app.pair_vars["H"].get().startswith("H1 "))
        self.assert_unchecked()

    def test_dxf_changed_on_disk_is_loaded_once_and_old_pair_is_not_carried_over(self):
        app = self.check_board()
        app.pair_vars["H"].set(next(name for name in app.pair_choices if name.startswith("H2 ")))
        self.base.write_bytes((ROOT / "samples/panels/narrow.dxf").read_bytes())
        with patch("board_shell.ui.read_dxf", wraps=read_dxf) as read:
            app.run_check()
            read.assert_called_once_with(self.base)
        self.assertTrue(app.pair_vars["H"].get().startswith("H1 "))
        self.assert_unchecked()

    def test_reclassified_electronic_pth_is_not_checked_by_default(self):
        app = self.check_board()
        self.native.return_value = copy.deepcopy(self.board)
        self.native.return_value["holes"][0]["metallized"] = True
        self.native.return_value["default_selected_hole_ids"] = []
        app.run_check()
        self.finish_read()
        self.assert_unchecked()
        self.assertFalse(app.hole_selected_vars["H"].get())

    def test_hole_rename_with_same_id_stops_for_pair_confirmation(self):
        app = self.check_board()
        self.native.return_value = copy.deepcopy(self.board)
        self.native.return_value["holes"][0]["name"] = "H2"
        app.run_check()
        self.finish_read()
        self.assert_unchecked()
        self.assertTrue(app.pair_vars["H"].get().startswith("H2 "))

    def test_incomplete_preset_must_not_combine_new_project_with_old_mechanical_panel(self):
        app = self.check_board()
        app.sample_cases = [{"id": "test", "name": "Incomplete", "dxf": self.base.name,
                             "project": app.project_path.name, "assembly": "missing.json"}]
        app.load_sample("test")
        self.assertIsNone(app.panel)
        self.assertIsNone(app.panel_path)
        self.assertFalse(app.area_options)
        self.assert_unchecked()

    def test_reject_associated_report_parent_before_creating_any_directories(self):
        app = self.check_board()
        parent = self.associated.parent / "new-reports"
        with patch("board_shell.ui.filedialog.askdirectory", return_value=str(parent)):
            self.assertIsNone(app.export_current_report())
        self.assertFalse(parent.exists())

    def test_worker_start_failure_does_not_leave_interface_disabled(self):
        app = self.check_board()
        with patch("board_shell.ui.threading.Thread.start", side_effect=RuntimeError("worker unavailable")):
            app.run_check()
        self.assertFalse(app.busy)
        self.assertFalse(app.check_button.instate(["disabled"]))
        self.assertIn("worker unavailable", app.status_var.get())
        self.assert_unchecked()
        app.run_check()
        self.finish_read()
        self.assertTrue(app.result["passed"])

    def test_native_source_change_marks_loaded_preset_custom_even_when_holes_match(self):
        app = self.check_board()
        app._set_input_preset({"id": "test", "name": "Preset"})
        self.associated.write_bytes(b"board-b")
        self.native.return_value = copy.deepcopy(self.board)
        self.native.return_value["source_files"]["pcb/unit.epcb"] = hashlib.sha256(b"board-b").hexdigest()
        app.run_check()
        self.finish_read()
        self.assertTrue(app.result["passed"])
        self.assertEqual(app.input_mode, "custom")
        self.assertIsNone(app.loaded_sample_id)

    def test_eda_path_change_invalidates_the_checked_reader(self):
        app = self.check_board()
        app.exe_var.set("D:/example/other-eda.exe")
        self.assert_unchecked()

    def test_modified_preset_manifest_rejects_invalid_stl_settings_without_breaking_startup(self):
        app = self.app
        samples = self.project / "samples"
        samples.mkdir()
        entry = '{"id":"demo","name":"demo","project":"samples/a.eprj3","stl":"samples/a.stl","stl_options":[1]}'
        (samples / "cases.json").write_text('{"schema":"board-shell-cases/1","cases":[' + entry + ']}', encoding="utf-8")
        cases, message = app._load_sample_cases()
        self.assertTrue(message)
        self.assertFalse(any(case["id"] == "demo" for case in cases))

    def test_preset_cannot_overwrite_explicitly_saved_user_tolerance_on_close(self):
        app = self.app
        app.edge_tolerance.set("0.025")
        self.assertTrue(app._save_preferences())
        app.project_root = ROOT
        app.sample_cases, _ = app._load_sample_cases()
        with patch.object(app, "read_project_list"):
            app.load_sample("control-normal")
        self.assertEqual(float(app.edge_tolerance.get()), .01)
        with patch.object(self.root, "destroy"):
            app.close()
        saved = json.loads((app.runtime_dir / "preferences.json").read_text("utf-8"))
        self.assertEqual(saved["edge_tolerance_mm"], .025)

    def test_unsaved_settings_and_invalid_edits_do_not_change_active_check(self):
        app = self.check_board()
        # No real Toplevel or native dialog is created; use its form bindings.
        with patch("board_shell.ui.tk.Toplevel") as window, patch("board_shell.ui.ttk.Frame"), \
                patch("board_shell.ui.ttk.Label"), patch("board_shell.ui.ttk.Entry") as entry, \
                patch("board_shell.ui.ttk.Button") as button:
            app._settings()
            exe, edge = [call.kwargs["textvariable"] for call in entry.call_args_list]
            buttons = {call.kwargs["text"]: call.kwargs["command"] for call in button.call_args_list}
            with patch("board_shell.ui.filedialog.askopenfilename", return_value="D:/unit/lceda-pro.exe"):
                buttons["浏览"]()
            edge.set("nan")
            self.assertFalse(app.dirty)
            self.assertNotEqual(app.exe_var.get(), exe.get())
            buttons["保存设置"]()
            window.return_value.destroy.assert_not_called()
            self.assertFalse(app.dirty)
            self.assertEqual(float(app.edge_tolerance.get()), .01)
            self.assertTrue(app.result["passed"])
            edge.set("0.125")
            buttons["保存设置"]()
            window.return_value.destroy.assert_called_once()
            self.assertEqual(float(app.edge_tolerance.get()), .125)
            self.assertEqual(app.exe_var.get(), "D:/unit/lceda-pro.exe")
            self.assert_unchecked()

    def test_duplicate_pair_is_rejected_without_launching_a_new_adapter_read(self):
        app = self.load_board()
        changed = copy.deepcopy(self.board)
        changed["holes"].append(dict(changed["holes"][0], id="other", name="H2", x=55.0))
        changed["default_selected_hole_ids"].append("other")
        self.native.return_value = changed
        app.run_check()
        self.finish_read()
        app.pair_vars["other"].set(app.pair_vars["H"].get())
        reads = self.native.call_count
        app.run_check()
        self.assertFalse(app.busy)
        self.assertEqual(self.native.call_count, reads)
        self.assertIn("底板孔", app.status_var.get())
        self.assert_unchecked()

    def test_reread_updates_changed_board_name_without_losing_the_target(self):
        app = self.check_board()
        self.native.return_value = dict(self.board, pcbs=[{"id": "b", "name": "New board"},
                                                          {"id": "a", "name": "Renamed"}])
        app.run_check()
        self.finish_read()
        self.assertEqual(app._selected_pcb_id(), "a")
        self.assertIn("Renamed", app.pcb_var.get())
        self.assertEqual(len(app.pcbs), 2)
        self.assertTrue(app.result["passed"])

    def test_side_dxf_change_during_worker_requires_new_assembly_confirmation(self):
        app = self.check_board()
        source = ROOT / "samples/control-enclosure"
        assembly = self.project / "assembly.json"
        assembly.write_bytes((source / "assembly-normal.json").read_bytes())
        side = self.project / "side-front.dxf"
        side.write_bytes((source / side.name).read_bytes())
        self.assertTrue(app._set_assembly(assembly))
        app.run_check()
        side.write_bytes((source / "side-front-bad-opening.dxf").read_bytes())
        self.finish_read()
        self.assert_unchecked()
        self.assertIn("侧板", app.status_var.get())
        app.run_check()
        self.assertFalse(app.busy)
        self.assertIn("装配输入已更新", app.summary_var.get())
        self.assert_unchecked()

    def test_bad_assembly_cannot_silently_run_two_dimensional_only(self):
        app = self.check_board()
        invalid = self.project / "broken.json"
        invalid.write_bytes(b"bad json")
        with patch("board_shell.ui.filedialog.askopenfilename", return_value=str(invalid)):
            app.choose_assembly()
        self.assert_unchecked()
        reads = self.native.call_count
        app.run_check()
        self.assertFalse(app.busy)
        self.assertIn("仅检查二维", app.status_var.get())
        self.assertIn(invalid.name, app.assembly_label.get())
        self.assertEqual(self.native.call_count, reads)
        app._clear_assembly()
        app.run_check()
        self.finish_read()
        self.assertTrue(app.result["passed"])
        self.assertNotIn("assembly", app.config)

    def test_broken_replacement_does_not_reuse_previous_assembly(self):
        app = self.check_board()
        valid = ROOT / "samples/control-enclosure/assembly-normal.json"
        invalid = self.project / "broken.json"
        invalid.write_bytes(b"{}")
        self.assertTrue(app._set_assembly(valid))
        self.assertFalse(app._set_assembly(invalid))
        self.assertIsNone(app.assembly_data)
        self.assertEqual(app.assembly_path, invalid)
        self.assert_unchecked()
        app.run_check()
        self.assertFalse(app.busy)
        self.assertTrue(app._set_assembly(valid))
        self.assertEqual(app.assembly_path, valid)
        self.assertTrue(app.assembly_data)

    def test_broken_dxf_replacement_discards_previous_panel_and_pairs(self):
        app = self.check_board()
        invalid = self.project / "broken.dxf"
        invalid.write_bytes(b"not a dxf")
        with patch("board_shell.ui.filedialog.askopenfilename", return_value=str(invalid)):
            app.choose_panel()
        self.assertIsNone(app.panel)
        self.assertFalse(app.pair_vars)
        self.assertFalse(app.area_options)
        self.assert_unchecked()
        app.run_check()
        self.assertFalse(app.busy)
        self.assertTrue(app._set_panel(self.base))
        app.run_check()
        self.finish_read()
        self.assertTrue(app.result["passed"])

    def test_broken_stl_replacement_does_not_fall_back_to_last_dxf(self):
        app = self.check_board()
        self.assertTrue(app.begin_stl_import(self.path, self.options))
        self.finish_read()
        self.assertIn("STL", app.summary_var.get())
        self.assertIsNone(app.panel)
        self.assertIsNone(app.panel_path)
        self.assertFalse(app.pair_vars)
        self.assert_unchecked()
        app.run_check()
        self.assertFalse(app.busy)

    def test_missing_preset_source_cannot_rerun_the_previous_pair(self):
        app = self.check_board()
        app.sample_cases = [{"id": "test", "name": "Missing", "dxf": "missing.dxf",
                             "project": app.project_path.name}]
        app.load_sample("test")
        self.assertIn("未完成", app.input_state_var.get())
        self.assert_unchecked()
        app.run_check()
        self.assertFalse(app.busy)


class MeshPairTests(unittest.TestCase):
    setUp = fixtures.HiddenStateTests.setUp
    install = fixtures.HiddenStateTests.install
    compute = fixtures.HiddenStateTests.compute

    def test_real_mesh_coordinate_sorted_label_is_not_an_authored_name(self):
        app = self.app
        mesh = ROOT / "samples/stl-original/normal-binary.stl"
        settings = dict(self.options, level_mm=-1.5)
        app._on_stl(app._read_stl_input(mesh, settings))
        self.pcb["holes"][0]["name"] = "S1"
        app.pcb = self.pcb
        app._build_pairs()
        self.assertNotIn(app.pair_vars["H"].get(), app.pair_choices)
        app.pair_vars["H"].set(next(key for key in app.pair_choices if key.startswith("S1 ")))
        self.assertEqual(app._make_config()["pairs"]["H"], "STL:HOLE:S1")
        self.native.assert_not_called()
        self.assertFalse(self.root.winfo_ismapped())

    def test_lost_section_setting_is_not_treated_as_unchanged(self):
        self.compute()
        del self.app.stl_options["max_chord_error_mm"]
        with patch("board_shell.eda.project_matches_snapshot", return_value=True), \
                patch("board_shell.ui.export_report") as export:
            self.assertIsNone(self.app.export_current_report(self.project / "report"))
            export.assert_not_called()
        self.assertTrue(self.app.dirty)
        self.assertIsNone(self.app.result)
        self.assertFalse(self.root.winfo_ismapped())

    def test_replaced_stl_does_not_inherit_coordinate_sorted_identifiers(self):
        self.compute()
        app = self.app
        changed = copy.deepcopy(app.panel)
        changed["source_sha256"] = "new-stl"
        changed["holes"][0]["x"] = 1
        payload = dict(path=self.path, panel=changed, model=self.model, options=self.options)
        app._on_stl_refresh(payload, {"pcb_id": "unit"})
        self.assertFalse(app.sample_pair_hints)
        self.assertNotIn(app.pair_vars["H"].get(), app.pair_choices)
        self.assertTrue(app.dirty)
        self.native.assert_not_called()
        self.assertFalse(self.root.winfo_ismapped())
