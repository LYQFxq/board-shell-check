"""Control-level regressions, independent of screenshots or an EDA installation."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_layout_ui as layout_tests
from board_shell.bench_record import DOCUMENT
from board_shell.ui_bench import open_bench
from board_shell.ui_layout import open_layout


class BenchControls(unittest.TestCase):
    setUp = layout_tests.LayoutControls.setUp
    wait = layout_tests.LayoutControls.wait

    def test_only_a_blocked_step_can_apply_a_remedy(self):
        w = open_bench(self.app)
        self.addCleanup(setattr, w, "changed", False)
        w.table.selection_set("wire2")
        self.root.update()
        self.assertEqual(w.key, "wire2")
        w.try_btn.invoke()
        self.assertEqual((w.key, w.board), ("drive2", "B"))
        self.assertEqual(w.report["settings"]["rib_x"], 47)
        w.try_btn.invoke()
        self.assertEqual(w.report["settings"]["rib_x"], 48.08)
        self.assertEqual(w.report["status"], "pending")

    def test_replacing_the_sample_resets_both_boards_but_preserves_tool(self):
        w = open_bench(self.app)
        w.fields["batch"].set("样件一")
        w.fields[1, 2].set(".73")
        self.assertTrue(w.identity["batch"].instate(["readonly"]))
        w.board_buttons["A"].invoke()
        w.fields["return"].set("受阻")
        w.confirm = lambda msg:False
        w.reset_fit.invoke()
        self.assertEqual(w.fields["return"].get(), "受阻")
        w.confirm = lambda msg:True
        w.reset_fit.invoke()
        self.assertEqual(w.fields["return"].get(), "未试")
        self.assertTrue(w.identity["batch"].instate(["!readonly"]))
        w.board_buttons["B"].invoke()
        self.assertEqual(w.fields[1, 2].get(), "")
        self.assertEqual(w.vars["rib_x"].get(), "47")
        self.assertTrue(w.changed)
        w.close()

    def test_keyboard_and_unsaved_observations_do_not_leak_to_layout(self):
        layout = open_layout(self.app, sample="thermal")
        self.wait(layout)
        layout.bench_btn.invoke()
        w = self.app.bench_page
        self.assertTrue(w.report["has_plan"])
        self.assertFalse(w.report["rib"])
        w.select("drive1", "B")
        w.fields[1, 2].set(".58")
        w.fields["return"].set("受阻")
        w.board_buttons["A"].invoke()
        self.assertEqual(w.fields[1, 2].get(), "")
        w.board_buttons["B"].invoke()
        self.assertEqual(w.fields[1, 2].get(), ".58")
        with patch("board_shell.ui_bench.filedialog.askdirectory", return_value="") as intercepted, patch.object(layout, "save_dialog") as edit:
            w.vars["length"].set("19")
            self.app._page_shortcut(SimpleNamespace(keysym="s"))
            intercepted.assert_not_called()
            edit.assert_not_called()
        w.confirm = lambda text: False
        self.assertFalse(w.close())
        self.assertFalse(w.calculate())
        self.assertEqual(w.fields["return"].get(), "受阻")
        w.confirm = lambda text: True
        self.assertTrue(w.calculate())
        self.assertEqual(w.form["boards"]["B"]["actions"]["return"], "")
        job = self.folder/"独立复核"
        self.assertTrue(w.save(job))
        self.assertTrue(w.read(job/DOCUMENT))
        self.assertEqual(w.form["boards"]["B"]["readings"][1][2], ".58")
        self.assertTrue(w.report["issues"])
        w.follow_issue()
        self.root.update()
        self.assertTrue(layout.review.visible)
        self.assertEqual(layout.review.current.title, w.report["issues"][0]["title"])
        self.assertIs(self.app.layout_page, layout)
        self.assertIsNone(self.app.bench_page)
