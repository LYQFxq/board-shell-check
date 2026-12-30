"""Public plan comparison against known board geometry and independent clearances."""
from dataclasses import replace
from pathlib import Path
import unittest

from board_shell.reuse_sheet import load_job

ROOT = Path(__file__).resolve().parents[1]


def example(letter):
    return load_job(ROOT / "samples" / "hesun-mcp" / f"{letter}.json")


class PlanTests(unittest.TestCase):
    def test_existing_board_contrasts_shortest_shift_and_reserve(self):
        from board_shell.joint_plan import compare_positions, Travel
        job = example("C")
        result = compare_positions(job, (Travel("S2", "down", 2.0),))
        self.assertEqual(result["tested"], 41)
        self.assertEqual(result["least"]["moves"][0]["shift_mm"], 1.75)
        self.assertAlmostEqual(result["least"]["margin_mm"], .009494941, places=7)
        self.assertEqual(result["widest"]["moves"][0]["shift_mm"], 2)
        self.assertAlmostEqual(result["widest"]["margin_mm"], .259457496, places=7)
        self.assertEqual(result["widest"]["nearest"], "J1.1")
        self.assertEqual(job, example("C"))

    def test_two_supports_can_clear_each_other_only_when_both_travel(self):
        from board_shell.joint_plan import compare_positions, Travel
        from board_shell.rear_map import Plate, Fixture
        from board_shell.reuse_sheet import Job
        plate = Plate("矩形", ((0, 0), (40, 0), (40, 25), (0, 25)), (), ())
        job = Job("原壳", plate, (Fixture("S1", 13., 10., 4.), Fixture("S2", 16., 10., 4.)),
                  0., .5, {})
        a, b = Travel("S1", "left", 1.), Travel("S2", "right", 1.)
        self.assertIsNone(compare_positions(job, (a,))["least"])
        result = compare_positions(job, (a, b))
        self.assertEqual(result["tested"], 441)
        self.assertEqual(result["usable"], 66)
        self.assertEqual(result["least"]["shifted"], 2)
        self.assertEqual(result["least"]["travel_mm"], 1.5)
        self.assertEqual(result["widest"]["margin_mm"], .5)
        self.assertEqual(result, compare_positions(job, (b, a)))

    def test_restricted_strokes_and_open_search_use_unrounded_margin(self):
        from board_shell.core import ValidationError
        from board_shell.joint_plan import compare_positions, Travel
        job = example("B")
        exact = Travel("S1", "right", 1.79)
        self.assertEqual(compare_positions(job, (exact,))["least"]["travel_mm"], 1.79)
        self.assertIsNone(compare_positions(job, (replace(exact, maximum=1.78),))["least"])
        automatic = compare_positions(job, (Travel("S1", "all", 1.791),))
        self.assertEqual(automatic["tested"], 145)
        self.assertEqual(automatic["least"]["moves"][0]["direction"], "right")
        self.assertAlmostEqual(automatic["least"]["travel_mm"], 1.791)
        fixed = replace(job, spots=(replace(job.spots[0], mounted=True), job.spots[1]))
        with self.assertRaises(ValidationError):
            compare_positions(fixed, (exact,))
        for bad in ((exact, exact), (Travel("S1", "left", 5.1),),
                    (Travel("S1", "left", True),), (Travel("S1", "wrong", 2),)):
            with self.assertRaises(ValidationError):
                compare_positions(job, bad)

    def test_grid_agrees_with_exhaustive_full_board_checks(self):
        from itertools import product
        from board_shell.rear_map import evaluate, Plate, Fixture, Opening
        from board_shell.joint_plan import compare_positions, Travel
        from board_shell.reuse_sheet import Job
        plate = Plate("含缺口", ((0, 0), (30, 0), (30, 18), (8, 18), (8, 9), (0, 9)),
                      ((20, 8, 2.5),), (Opening("背部", 10., 12., 1.2),))
        a, b, anchor = (Fixture("S1", 9.9, 7.0, 4.), Fixture("S2", 14.3, 7., 4.),
                        Fixture("S3", 20., 8., 4., True))
        for reserve in (0., .1, .23, .34, 1.):
            job = Job("锁定定位孔", plate, (a, b, anchor), .2, reserve, {})
            rows = []
            for x, y in product(range(8), range(9)):
                moved = (replace(a, x=a.x-x/20), replace(b, x=b.x+y/20), anchor)
                checks = evaluate(plate, moved, .2, reserve)
                if all(c.usable for c in checks):
                    rows.append(((x > 0)+(y > 0), (x+y)/20, min(c.gap for c in checks)-reserve))
            result = compare_positions(job, (Travel("S1", "left", .35), Travel("S2", "right", .4)))
            self.assertEqual(result["tested"], 72)
            self.assertEqual(result["usable"], len(rows))
            if rows:
                self.assertEqual(result["least"]["travel_mm"], min(rows)[1])
                self.assertAlmostEqual(result["widest"]["margin_mm"], max(r[2] for r in rows))
            else:
                self.assertIsNone(result["widest"])
        stationary = compare_positions(replace(job, spots=(anchor,)), ())
        self.assertEqual(stationary["usable"], 1)
        self.assertEqual(stationary["least"]["moves"], [])
