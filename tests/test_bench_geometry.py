"""Actual paired evidence and engineered edge cases for the service strokes."""
from pathlib import Path
import shutil
import tempfile
import unittest

from board_shell.bench import prepare, evaluate, alternative
from board_shell.bench_geometry import example, capsule_gap
from board_shell.core import ValidationError
from board_shell.layout_scene import review_scene, manual_scene
from board_shell.layout_project import open_plan
from board_shell.module_library import read_catalog

SAMPLES = Path(__file__).resolve().parents[1]/"samples/layout"


class OperationChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = prepare(review_scene(SAMPLES/"dual"))

    def calc(self, **options):
        return evaluate(self.base, dict(example(), **options))

    def test_fixed_holes_and_clear_window_do_not_prove_driver_access(self):
        r = self.calc()
        self.assertEqual(r["changes"]["mounts_kept"], 4)
        a, b = r["boards"].values()
        self.assertAlmostEqual(b["original"]["right"], -1., places=5)
        self.assertAlmostEqual(b["revised"]["right"], .7, places=5)
        self.assertFalse(a["blocked"])
        self.assertEqual(set(b["blocked"]), {"drive2", "return2"})
        self.assertAlmostEqual(a["steps"]["drive2"]["clearance"], 2.42, places=5)
        self.assertAlmostEqual(b["steps"]["drive2"]["clearance"], -.58, places=5)
        self.assertEqual(b["steps"]["wire2"]["object"], "相邻导线")

    def test_under_limit_by_a_hundredth_and_unconfirmed_dimensions(self):
        fix = alternative(self.base, example())
        self.assertEqual((fix["key"], fix["value"]), ("rib_x", 48.08))
        self.assertEqual(self.calc(rib_x=48.07, confirmed=True)["status"], "blocked")
        self.assertEqual(self.calc(rib_x=48.08)["status"], "pending")
        self.assertEqual(self.calc(rib_x=48.08, confirmed=True)["status"], "clear")

    def test_both_endpoints_clear_but_sweep_meets_bar(self):
        cfg = dict(rib_x=49, slide=10, lift=1)
        boards = self.calc(**cfg)["boards"]
        for board in boards.values():
            self.assertEqual(set(board["blocked"]), {"return1", "return2"})
        b = boards["B"]["steps"]
        self.assertEqual(b["drive2"]["status"], "clear")
        self.assertEqual(b["return2"]["part"], "横移 · 刀杆")
        self.assertTrue(all(h["part"].startswith("横移") for h in b["return2"]["hits"]))
        fix = alternative(self.base, dict(example(), **cfg))
        self.assertEqual((fix["key"], fix["value"]), ("lift", 8.6))
        self.assertEqual(self.calc(**dict(cfg, lift=8.59))["status"], "blocked")
        self.assertEqual(self.calc(**dict(cfg, lift=8.6))["status"], "pending")

    def test_handle_and_lid_and_cable_are_independent_limits(self):
        self.assertEqual(self.calc(lid_open=False, rib=False)["status"], "blocked")
        self.assertEqual(self.calc(rib=False, handle_d=34, length=2)["status"], "blocked")
        self.assertEqual(self.calc(rib=False, wire_d=5)["status"], "blocked")
        self.assertIsNone(alternative(self.base, dict(example(), wire_d=5)))
        self.assertEqual(self.calc(rib=False, slide=-8, lift=.1)["status"], "blocked")

    def test_side_sweep_round_post_and_corner_not_bounding_square(self):
        o = dict(box=[4, 1, 0, 6, 3, 4], disk=[5, 2, 2])
        self.assertAlmostEqual(capsule_gap(0, 10, 0, 0, 3, .5, o), .5)
        self.assertAlmostEqual(capsule_gap(0, 10, 2, 0, 3, .5, o), -1.5)
        self.assertAlmostEqual(capsule_gap(0, 3, 0, 0, 3, .5, dict(box=o["box"])), 2**.5-.5)

    def test_bad_axes_dimensions_and_non_dual_project(self):
        for bad in (dict(pitch=14), dict(wire_z=15), dict(depth=20), dict(gap=False),
                    dict(confirmed=1), dict(rib_z=32), dict(wire_d=float("nan"))):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                self.calc(**bad)
        with self.assertRaises(ValidationError):
            prepare(manual_scene([40, 50, 30]))

    def test_saved_layout_members_follow_lid_and_source_changes(self):
        with tempfile.TemporaryDirectory() as td:
            dual = Path(td)/"dual"
            shutil.copytree(SAMPLES/"dual", dual)
            base = prepare(*open_plan(SAMPLES/"thermal.json", read_catalog(SAMPLES/"modules.json"), dual))
            self.assertTrue(base.members)
            self.assertEqual(evaluate(base, example())["removed"],
                             [m["id"] for m in base.members if m["face"] == "top"])
            self.assertFalse(evaluate(base, dict(example(), lid_open=False))["removed"])
            with (dual/"after-B"/"检查结果.json").open("ab") as fp:
                fp.write(b" ")
            with self.assertRaises(ValidationError):
                evaluate(base, example())
