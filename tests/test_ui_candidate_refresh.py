"""Hidden-widget regression for changed native hole-selection scope.

Synthetic payloads exercise UI guards only; no EDA or visible GUI is opened.
"""
import copy
import unittest
from unittest.mock import patch

import test_ui_logic as ui_test_fixtures


class CandidateRefreshWidgetTests(unittest.TestCase):
    setUp = ui_test_fixtures.HiddenStateTests.setUp
    install = ui_test_fixtures.HiddenStateTests.install

    def checked_four_holes(self):
        self.panel["areas"][0]["points"] = [[-1, -1], [3, -1], [3, 3], [-1, 3], [-1, -1]]
        self.panel["holes"] = []
        self.pcb["holes"] = []
        for index, (x, y) in enumerate(((0, 0), (2, 0), (2, 2), (0, 2)), 1):
            self.panel["holes"].append({"id": f"S{index}", "layer": f"H{index}", "x": x, "y": y,
                                        "diameter": 1, "quality": "fine", "approximation_mm": .005})
            self.pcb["holes"].append({"id": f"H{index}", "name": f"H{index}", "x": x, "y": y,
                                      "diameter": 1, "origin": "standalone", "source_kind": "pad", "metallized": False})
        self.pcb["default_selected_hole_ids"] = [hole["id"] for hole in self.pcb["holes"]]
        self.install()
        self.app.sample_pair_hints = {}
        self.app.pcb = copy.deepcopy(self.pcb)
        self.app._build_pairs()
        self.config = self.app._make_config()
        self.app._on_geometry(copy.deepcopy(self.pcb), self.config)
        self.assertEqual(len(self.app.result["rows"]), 4)
        self.assertTrue(self.app.result["passed"])
        self.assertFalse(self.app.dirty)

    def assert_waiting_for_confirmation(self):
        self.assertTrue(self.app.dirty)
        self.assertIsNone(self.app.result)
        self.assertIsNone(self.app.config)
        self.assertIn("disabled", self.app.export_button.state())
        self.assertEqual(self.app.table.get_children(), ())
        self.assertIn("确认后重检", self.app.summary_var.get())
        self.assertIn("旧结论已清除", self.app.status_var.get())
        self.assertFalse(self.root.winfo_ismapped())
        self.native.assert_not_called()

    def test_new_default_npth_cannot_be_shown_as_checked_with_previous_four_hole_result(self):
        self.checked_four_holes()
        fresh = copy.deepcopy(self.pcb)
        fresh["holes"].append({"id": "H5", "name": "H5", "x": 1, "y": 1, "diameter": 1,
                               "origin": "standalone", "source_kind": "pad", "metallized": False})
        fresh["default_selected_hole_ids"].append("H5")
        with patch("board_shell.ui.check_geometry") as checker:
            self.app._on_geometry(fresh, self.config)
            checker.assert_not_called()
        self.assert_waiting_for_confirmation()
        self.assertTrue(self.app.hole_selected_vars["H5"].get())
        self.assertIn("选检 5", self.app.hole_count_var.get())
        with patch("board_shell.ui.export_report") as exporter:
            self.assertIsNone(self.app.export_current_report(self.project / "report"))
            exporter.assert_not_called()
        # An explicit new selection can intentionally exclude the unpaired H5.
        self.app.hole_selected_vars["H5"].set(False)
        confirmed = self.app._make_config()
        self.app._on_geometry(copy.deepcopy(fresh), confirmed)
        self.assertEqual(confirmed["selected_hole_ids"], ["H1", "H2", "H3", "H4"])
        self.assertEqual(len(self.app.result["rows"]), 4)
        self.assertFalse(self.app.dirty)

    def test_removed_candidate_clears_old_result_and_rebuilds_current_selection(self):
        self.checked_four_holes()
        fresh = copy.deepcopy(self.pcb)
        fresh["holes"].pop()
        fresh["default_selected_hole_ids"].pop()
        self.app._on_geometry(fresh, self.config)
        self.assert_waiting_for_confirmation()
        self.assertNotIn("H4", self.app.hole_selected_vars)

    def test_changed_default_selection_or_candidate_type_requires_new_confirmation(self):
        for change in ("default_selection", "candidate_type", "coverage"):
            with self.subTest(change=change):
                self.checked_four_holes()
                fresh = copy.deepcopy(self.pcb)
                if change == "default_selection":
                    fresh["default_selected_hole_ids"].remove("H4")
                elif change == "candidate_type":
                    fresh["holes"][3]["metallized"] = True
                else:
                    fresh["coverage"]["status"] = "incomplete"
                self.app._on_geometry(fresh, self.config)
                self.assert_waiting_for_confirmation()

    def test_moved_hole_still_rechecks_geometry_without_an_extra_confirmation(self):
        self.checked_four_holes()
        fresh = copy.deepcopy(self.pcb)
        fresh["holes"][2]["x"] += .5
        self.app._on_geometry(fresh, self.config)
        self.assertFalse(self.app.dirty)
        self.assertEqual(len(self.app.result["rows"]), 4)
        self.assertFalse(self.app.result["passed"])
        self.assertEqual(self.app.result["rows"][2]["distance"], .5)
        self.assertNotIn("确认后重检", self.app.summary_var.get())

    def test_first_geometry_read_still_proposes_pairs_then_runs_on_confirmation(self):
        self.checked_four_holes()
        self.app.pcb = None
        self.app._clear_result()
        self.app._build_pairs()
        self.app._on_geometry(copy.deepcopy(self.pcb), {**self.config, "pairs": {}})
        self.assertIsNone(self.app.result)
        self.assertEqual(self.app.summary_var.get(), "孔位已读取，请确认配对")
        confirmed = self.app._make_config()
        self.app._on_geometry(copy.deepcopy(self.pcb), confirmed)
        self.assertTrue(self.app.result["passed"])
        self.assertFalse(self.app.dirty)


if __name__ == "__main__":
    unittest.main()
