"""Independent examples of vertical assembly. Distances measured from the approach start."""
from dataclasses import replace
import unittest

from board_shell.core import ValidationError
from board_shell.insertion import Box, Setup, inspect_path


def sample(**changes):
    scene = Setup(outline=((0, 0), (66, 0), (66, 56), (0, 56)),
                  height=6., thickness=1.6, inner=27.3, stroke=32., clearance=.7,
                  boxes=(Box("左筋", "fixed", -4, 10, 15, 5.2, 6, 2, "图纸"),),
                  checked=("board", "fixed", "lid"))
    return replace(scene, **changes)


class Insertion(unittest.TestCase):
    def test_lid_plane_also_covers_fixed_obstacles_outside_the_board(self):
        from board_shell.insertion import Limit, find_trim
        rib = Box("高柱", "fixed", -6, 0, 0, 4, 4, 27.3, "图纸")
        job = sample(boxes=(rib,))
        stage = inspect_path(job)["stages"]["lid"]
        self.assertEqual(stage["first_contact"]["fixed"], "高柱")
        self.assertAlmostEqual(stage["first_contact"]["remaining_mm"], 0)
        self.assertEqual(find_trim(job, Limit("高柱", "z+", 1, 20)), .7)
        partly = inspect_path(sample(boxes=(replace(rib, dz=27.2),)))
        self.assertFalse(partly["final_clear"])
        self.assertIsNone(partly["stages"]["lid"]["first_contact"])
        self.assertEqual(inspect_path(sample(boxes=(replace(rib, dz=26.6),)))["status"], "clear")

    def test_plan_heights_require_matching_local_envelopes_and_do_not_linger(self):
        # A checkbox cannot stand in for the known highest body or rear protrusion.
        bare = sample(boxes=(), top_mm=16.6, rear_mm=2.6)
        self.assertEqual(set(inspect_path(bare)["missing"]), {"top", "rear"})
        body = Box("限高件", "board", 25, 26, 7.6, 17, 11, 16.6, "卡尺")
        tail = Box("引脚", "board", 19, 26, 3.4, 2, 4, 2.6, "卡尺")
        scene = replace(bare, boxes=(body, tail))
        self.assertEqual(inspect_path(scene)["status"], "clear")
        mismatch = inspect_path(replace(scene, top_mm=16.5))
        self.assertEqual(mismatch["missing"], ["top"])
        lid = Box("上盖筋", "lid", 36, 27, 17, 6, 4, 10.3, "图纸")
        contact = inspect_path(replace(scene, boxes=scene.boxes + (lid,)))
        self.assertAlmostEqual(contact["stages"]["lid"]["first_contact"]["remaining_mm"], 7.2)
        self.assertFalse(contact["final_clear"])
        again = inspect_path(replace(scene, boxes=scene.boxes + (replace(lid, x=44),)))
        self.assertEqual(again["status"], "clear")
        self.assertTrue(again["final_clear"])

    def test_a_notch_is_free_but_a_tangent_and_an_initial_overlap_are_flagged(self):
        outline = ((0, 0), (40, 0), (40, 18), (30, 18), (30, 30),
                   (40, 30), (40, 40), (0, 40))
        rib = Box("R1", "fixed", 30.7, 20, 16, 5, 5, 2, "图纸")
        notch = sample(boxes=(rib,), outline=outline)
        self.assertEqual(inspect_path(notch)["status"], "clear")
        tangent = replace(notch, boxes=(replace(rib, x=30),), clearance=0)
        self.assertEqual(inspect_path(tangent)["status"], "blocked")
        start = inspect_path(replace(tangent, stroke=10))
        self.assertEqual(start["stages"]["board"]["first_contact"]["contact_mm"], 0)
        self.assertIn("stroke", start["missing"])
        with self.assertRaises(ValidationError):
            inspect_path(replace(notch, boxes=(replace(rib, z=49),)))

    def test_end_only_clearance_is_different_from_an_actual_hit(self):
        sink = Box("散热片", "board", 4, 6, 7.6, 20, 20, 19.2, "手填")
        r = inspect_path(sample(boxes=(sink,)))
        self.assertFalse(r["final_clear"])
        self.assertEqual(r["status"], "blocked")
        lid = r["stages"]["lid"]
        self.assertIsNone(lid["first_contact"])
        self.assertAlmostEqual(lid["issues"][0]["end_gap_mm"], .5)
        self.assertAlmostEqual(lid["issues"][0]["reserve_at_mm"], 31.8)

    def test_earliest_contact_is_not_the_first_row_or_reserve_warning(self):
        boxes = (sample().boxes[0],
                 Box("有缝", "fixed", 66.1, 10, 20, 10, 10, 2, "尺量"),
                 Box("高筋", "fixed", 65, 15, 18, 3, 4, 1, "尺量"))
        result = inspect_path(sample(boxes=boxes))
        step = result["stages"]["board"]
        self.assertEqual(step["first_contact"]["fixed"], "高筋")
        self.assertEqual(step["issues"][0]["fixed"], "有缝")
        self.assertEqual(result, inspect_path(sample(boxes=tuple(reversed(boxes)))))

    def test_minimum_permitted_end_cut_fixes_the_sweep_without_moving_board(self):
        from board_shell.insertion import Limit, find_trim, trial_trim
        a = sample()
        grant = Limit("左筋", "x+", 2.5, 3.0)
        self.assertEqual(find_trim(a, grant), 1.9)
        better = trial_trim(a, grant, 1.9)
        self.assertEqual(better.boxes[0].x, -4)
        self.assertEqual(better.boxes[0].dx, 3.3)
        self.assertEqual(a.boxes[0].dx, 5.2)
        self.assertEqual(inspect_path(better)["status"], "clear")
        just_short = inspect_path(trial_trim(a, grant, 1.899))
        self.assertEqual(just_short["status"], "blocked")
        self.assertIsNone(just_short["stages"]["board"]["first_contact"])
        self.assertAlmostEqual(just_short["stages"]["board"]["issues"][0]["min_gap_mm"], .699)
        for patch in (dict(face="x-"), dict(max_mm=1.899), dict(keep_mm=3.301)):
            self.assertIsNone(find_trim(a, replace(grant, **patch)))
        self.assertIsNone(find_trim(a, None))
        for amount in (0, True, float("inf"), 2.201, -1, 1.99999):
            with self.subTest(amount=amount), self.assertRaises(ValidationError):
                trial_trim(a, grant, amount)
        # A second, different fixed obstruction prevents accepting the first edit alone.
        two = replace(a, boxes=a.boxes + (replace(a.boxes[0], name="另一道筋", y=34),))
        self.assertIsNone(find_trim(two, grant))

    def test_blank_coverage_or_truncated_approach_is_never_treated_as_clear(self):
        job = sample(boxes=(), checked=())
        result = inspect_path(job)
        self.assertEqual(result["status"], "pending")
        self.assertEqual(set(result["missing"]), {"board", "fixed", "lid"})
        cropped = inspect_path(sample(stroke=2))
        self.assertEqual(cropped["status"], "pending")
        self.assertIn("stroke", cropped["missing"])
        self.assertAlmostEqual(cropped["required_stroke_mm"], 22.)
        measured = sample(boxes=())
        self.assertEqual(inspect_path(measured)["status"], "clear")
        unverified = replace(sample().boxes[0], source="")
        result = inspect_path(sample(boxes=(unverified,), checked=()))
        self.assertEqual(result["status"], "blocked")
        self.assertIn("左筋", str(result["missing"]))
        for changes in [dict(stroke=float("nan")), dict(thickness=0), dict(checked=(False,)),
                        dict(boxes=(unverified, unverified)), dict(height=True),
                        dict(boxes=(replace(unverified, dx=-1),)),
                        dict(boxes=(replace(unverified, group="other"),)),
                        dict(outline=((0, 0), (1, 1), (1, 0), (0, 1)))]:
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                inspect_path(sample(**changes))

    def test_lid_tongue_crosses_the_connector_while_board_has_a_clear_path(self):
        # Connector bottom at 9.177. Window flange under it at 5.0–5.2 when seated,
        # to the right of the PCB. The short overlap would escape 1 mm sampling.
        connector = Box("J1", "board", 65, 12, 9.177, 5, 6, .125, "卡尺")
        flange = Box("折边", "lid", 68, 12, 5, 2, 6, .2, "图纸")
        result = inspect_path(sample(boxes=(flange, connector), stroke=30))
        self.assertFalse(result["stages"]["board"]["issues"])
        first = result["stages"]["lid"]["first_contact"]
        self.assertEqual((first["moving"], first["fixed"]), ("折边", "J1"))
        self.assertAlmostEqual(first["contact_mm"], 25.698)
        self.assertAlmostEqual(first["exit_mm"], 26.023)
        self.assertTrue(result["final_clear"])
        self.assertEqual(result["status"], "blocked")

    def test_four_holes_fit_but_the_board_hits_a_rib_before_its_seat(self):
        result = inspect_path(sample())
        self.assertEqual(result["status"], "blocked")
        row = result["stages"]["board"]["first_contact"]
        self.assertEqual((row["moving"], row["fixed"]), ("PCB", "左筋"))
        # PCB descends from Z 38 to 6. Rib top is 17, underside is 15.
        self.assertAlmostEqual(row["contact_mm"], 21.)
        self.assertAlmostEqual(row["exit_mm"], 24.6)
        self.assertAlmostEqual(row["reserve_at_mm"], 20.3)
        self.assertAlmostEqual(row["remaining_mm"], 11.)
        self.assertAlmostEqual(row["end_gap_mm"], 7.4)
        self.assertTrue(result["final_clear"])
        self.assertFalse(result["production_ready"])
