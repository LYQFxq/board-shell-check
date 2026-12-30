"""Only nominate measured inventory. A blocked option never wins."""
import unittest
from pathlib import Path

from board_shell.fit_plans import strategies


SHELL = Path(__file__).resolve().parents[1]/"samples/curved/dome.stl"


def choice(h, edits, sink, bottom, blocked=()):
    return dict(spacer_mm=h, edits=edits, removed_mm3=10.*edits,
                sink_cap_mm=sink, bottom_mm=bottom, blocked=list(blocked))


class Strategies(unittest.TestCase):
    def test_tradeoffs_and_shared_optimum_are_explicit(self):
        rows = [choice(2, 2, 8, 6), choice(3, 0, 9, 5),
                choice(4, 0, 10, 4), choice(5, 1, 12, 3), choice(6, 0, 14, 2, ["sink"])]
        answers = strategies(rows, original_mm=3, hot="U2")
        self.assertEqual([s["key"] for s in answers], ["retain", "minimal", "cooling"])
        self.assertEqual([s["spacer_mm"] for s in answers], [3, 3, 5])
        self.assertEqual(answers[1]["same_as"], "retain")
        self.assertIn("U2", answers[2]["reason"])
        self.assertIn("12", answers[2]["reason"])
        self.assertIn("1", answers[2]["cost"])
        self.assertTrue(all(s["status"] == "trial" for s in answers))

    def test_no_hot_source_and_impossible_requirements_stay_open(self):
        rows = [choice(2, 1, None, 4), choice(3, 0, None, 3, ["floor"])]
        a, b, c = strategies(rows, original_mm=2, hot=None)
        self.assertEqual([a["status"], b["status"], c["status"]], ["blocked", "trial", "missing"])
        self.assertIsNone(a["spacer_mm"])
        self.assertIsNone(c["spacer_mm"])
        self.assertIn("底盖", a["reason"])
        self.assertIn("热源", c["reason"])


class LinkedGeometry(unittest.TestCase):
    def test_each_stock_keeps_its_board_and_cut_and_leaves_replay_untouched(self):
        from board_shell.retro_board import sample
        from board_shell.retrofit import study
        from board_shell.spacer_compare import compare
        from board_shell.fit_plans import review
        base = study(SHELL, sample("cool"), allow=False, hot="U2", sink_size=[18,12,16], drop=3.1)
        params = dict(spacers=[3.8,4.,4.1,4.5], floor_z=3.2, max_edits=0,
                      power=8, rise=12, flow=2.4)
        checked = review(SHELL, base, **params)
        self.assertEqual([v["spacer_mm"] for v in checked.plans],[4.,4.,4.5])
        self.assertEqual(checked.table.report, compare(SHELL, base, **params).report)
        self.assertEqual(len(checked.scenes),4)
        self.assertEqual(checked.original["spacer_mm"],4.)
        for row, model in zip(checked.table.report["rows"], checked.scenes):
            height = row["spacer_mm"]
            self.assertEqual(height, model["spacer_mm"])
            self.assertAlmostEqual(model["items"][0]["box"][5],10.5-height)
            self.assertEqual(row["blocked"], model["blocked"])
            self.assertTrue(model["cover"]["lines"])
            self.assertTrue(model["cover"]["cut"])
            self.assertEqual(model["cover"]["cut_y"],checked.original["cover"]["cut_y"])
        self.assertIs(checked.scenes[0]["cover"],checked.scenes[-1]["cover"])
        self.assertAlmostEqual(checked.scenes[1]["sink"]["box"][2]-
                               checked.scenes[3]["sink"]["box"][2],.5)
        self.assertTrue(checked.scenes[0]["blocked"])

    def test_only_new_shell_in_selected_scene_has_relief(self):
        from board_shell.retro_input import read_board
        from board_shell.retrofit import study
        from board_shell.fit_plans import review
        base = study(SHELL, read_board(SHELL.with_name("jlc-b-registered.json")), hot="C4")
        view = review(SHELL,base, spacers=[2.,4.],floor_z=0,max_edits=1,power=8,rise=12,flow=2.4)
        self.assertEqual(view.plans[0]["status"],"blocked")
        a,b = view.scenes
        self.assertIn("budget",a["blocked"])
        self.assertFalse(b["blocked"])
        self.assertEqual(len(b["changes"]),1)
        self.assertIn("J2",view.original["issues"])
        self.assertNotIn("J2",b["issues"])
        self.assertNotEqual(view.original["cover"]["lines"], b["cover"]["lines"])
        self.assertFalse(view.original["changes"])


class PresentationPaths(unittest.TestCase):
    def test_dense_display_lines_keep_corners_without_tessellation_cost(self):
        from board_shell.fit_scene import display_path
        a=tuple((i*.01,4.,2.) for i in range(501))
        b=tuple((5.,4.,2.+i*.01) for i in range(1,501))
        short=display_path(a+b)
        self.assertEqual((short[0], short[-1]), (a[0],b[-1]))
        self.assertIn(a[-1],short)
        self.assertLess(len(short),18)
        # A 50 micron feature and each separate span must survive, even if closed.
        rim=((0.,0.,0.),(1.,0.,0.),(1.,0.,.05),(0.,0.,.05),(0.,0.,0.))
        self.assertEqual(display_path(rim),rim)
        fold=tuple((x,0.,0.) for x in (0,1,2,3,2,1))
        self.assertIn(fold[3],display_path(fold))
