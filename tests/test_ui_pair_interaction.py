"""Hidden Tk regressions for PCB refresh and wheel-safe hole pairing."""
import unittest
from unittest.mock import patch

import test_ui_logic as ui_test_fixtures


class PairInteractionWidgetTests(unittest.TestCase):
    setUp = ui_test_fixtures.HiddenStateTests.setUp
    install = ui_test_fixtures.HiddenStateTests.install
    compute = ui_test_fixtures.HiddenStateTests.compute

    def select_pcb(self, pcbs, selected):
        self.app.pcbs = pcbs
        with self.app._programmatic_inputs():
            self.app.pcb_var.set(self.app._pcb_title(selected))

    def test_refresh_retains_unique_selected_id_when_order_and_name_change(self):
        old = [{"id": "pcb-a", "name": "First"}, {"id": "pcb-b", "name": "Second"}]
        self.select_pcb(old, old[1])
        fresh = [{"id": "pcb-b", "name": "Renamed second"}, {"id": "pcb-a", "name": "First"}]
        self.app._on_project_list({"pcbs": fresh})
        self.assertEqual(self.app._selected_pcb_id(), "pcb-b")
        self.assertEqual(self.app.pcb_var.get(), self.app._pcb_title(fresh[0]))
        self.assertIsNone(self.app.pcb)
        self.assertTrue(self.app.dirty)
        self.assertIn("disabled", self.app.export_button.state())
        self.native.assert_not_called()

    def test_removed_target_requires_reselection_even_with_one_other_pcb(self):
        old = [{"id": "pcb-a", "name": "First"}, {"id": "pcb-b", "name": "Second"}]
        self.select_pcb(old, old[1])
        self.app._on_project_list({"pcbs": [old[0]]})
        self.assertEqual(self.app.pcb_var.get(), "")
        self.assertIsNone(self.app._selected_pcb_id())
        self.assertIn("重新选择", self.app.status_var.get())

    def test_ambiguous_fresh_id_is_not_silently_selected(self):
        old = [{"id": "pcb-a", "name": "First"}]
        self.select_pcb(old, old[0])
        self.app._on_project_list({"pcbs": [old[0], {"id": "pcb-a", "name": "Duplicated"}]})
        self.assertEqual(self.app.pcb_var.get(), "")
        self.assertIn("无法唯一匹配", self.app.status_var.get())

    def test_first_list_keeps_single_pcb_auto_selection_and_multi_pcb_choice(self):
        first = {"id": "pcb-a", "name": "First"}
        self.app._on_project_list({"pcbs": [first]})
        self.assertEqual(self.app._selected_pcb_id(), "pcb-a")
        with self.app._programmatic_inputs():
            self.app.pcb_var.set("")
        self.app._on_project_list({"pcbs": [first, {"id": "pcb-b", "name": "Second"}]})
        self.assertEqual(self.app.pcb_var.get(), "")

    def test_wheel_on_readonly_pair_combo_scrolls_panel_without_changing_pair(self):
        self.compute()
        combo = self.app.pair_combos["H"]
        value = self.app.pair_vars["H"].get()
        self.assertEqual(str(combo.cget("state")), "readonly")
        self.assertGreater(combo.current(), 0)
        for target in (combo, self.app.pair_frame, self.app.pair_canvas):
            with self.subTest(target=str(target)), patch.object(self.app.pair_canvas, "yview_scroll") as scroll:
                target.event_generate("<MouseWheel>", delta=120)
                self.root.update_idletasks()
                scroll.assert_called_once_with(-1, "units")
                self.assertEqual(self.app.pair_vars["H"].get(), value)
                self.assertFalse(self.app.dirty)
        self.assertFalse(self.root.winfo_ismapped())
        self.native.assert_not_called()

    def test_pair_panel_tag_covers_children_but_does_not_capture_other_treeview(self):
        self.compute()
        tag = self.app._pair_wheel_tag
        for widget in (self.app.pair_canvas, self.app.pair_frame, *self.app.pair_frame.winfo_children()):
            self.assertEqual(widget.bindtags()[0], tag)
            self.assertEqual(widget.bindtags().count(tag), 1)
        for table in (self.app.table, self.app.height_table, self.app.port_table):
            self.assertNotIn(tag, table.bindtags())
        observed = []
        self.app.table.bind("<MouseWheel>", lambda event: observed.append(event.delta))
        with patch.object(self.app.pair_canvas, "yview_scroll") as scroll:
            self.app.table.event_generate("<MouseWheel>", delta=-120)
            self.root.update_idletasks()
            scroll.assert_not_called()
        self.assertEqual(observed, [-120])
        self.assertFalse(self.root.winfo_ismapped())


if __name__ == "__main__":
    unittest.main()
