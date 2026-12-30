"""Assembly alternatives keep geometry, airflow and physical evidence separate."""
from dataclasses import replace
import unittest

from board_shell.joint_plan import Travel
from board_shell.reuse_sheet import practice


def rig():
    old = practice()[1]
    dims = dict(old.dims, inner="27.3", stock="4 4.6 5 5.5 6 6.5", washers="",
                sinks="12 14 14.3 15 16")
    return replace(old, dims=dims, installed="6",
                   thermal=dict(watts="18", rise="10", flow="6"))


class Alternatives(unittest.TestCase):
    def test_compare_three_objectives_against_the_same_constraints(self):
        from board_shell.assembly_choices import plan_job
        job = rig()
        plan = plan_job(job, (Travel("S2", "down", 4),), other_height="16.6")
        self.assertEqual(plan["status"], "trial_only")
        self.assertFalse(plan["production_ready"])
        self.assertEqual(plan["positions"]["tested"], 81)
        self.assertEqual(plan["axial"]["combinations"], 30)
        first, safe, tall = plan["choices"]
        self.assertEqual([c["goal"] for c in plan["choices"]], ["minimal", "margin", "cooling"])
        self.assertEqual(first["travel_mm"], 2.25)
        self.assertEqual((first["height_mm"], first["sink_mm"]), (6., 14.3))
        self.assertAlmostEqual(first["weakest_mm"], .001154654)
        self.assertEqual(first["limited_by"], "S2")
        self.assertEqual((safe["height_mm"], safe["sink_mm"], safe["stack_mm"]), (6., 12., 16.6))
        self.assertAlmostEqual(safe["weakest_mm"], 1.413452302)
        self.assertEqual(tall["sink_mm"], 16.)
        self.assertEqual(tall["height_mm"], 5.)
        self.assertEqual(tall["extra_lid_mm"], .1)
        self.assertEqual(tall["extra_floor_mm"], .5)
        self.assertEqual([x["changes"] for x in (first, safe, tall)], [1, 2, 3])
        self.assertEqual(job, rig())

    def test_current_and_double_power_are_independent_of_sink_height(self):
        from board_shell.assembly_choices import plan_job
        allowed = (Travel("S2", "down", 4.),)
        result = plan_job(rig(), allowed, other_height="16.6")
        heat = result["heat"]
        self.assertAlmostEqual(heat["capacity_w"], 20.14)
        self.assertAlmostEqual(heat["nominal"]["required_m3h"], 5.36246, places=4)
        self.assertEqual(heat["nominal"]["status"], "estimate")
        self.assertEqual(heat["doubled"]["status"], "short")
        self.assertAlmostEqual(heat["doubled"]["margin_m3h"], 6-2*5.36246, places=4)
        self.assertEqual(result["blockers"], [])
        self.assertFalse(result["thermal_verified"])
        job = replace(rig(), thermal=dict(watts="18", rise="10", flow="4.2"))
        short = plan_job(job, allowed, other_height="16.6")
        self.assertEqual(short["status"], "blocked")
        self.assertIn("airflow", short["blockers"])
        self.assertEqual(short["choices"], result["choices"])
        self.assertFalse(short["can_export_gauge"])
        sealed = plan_job(job, allowed, sealed=True)
        self.assertIsNone(sealed["heat"]["nominal"])
        self.assertIn("sealed_test", sealed["missing"])
        self.assertEqual(sealed["status"], "measure")
        self.assertIsNone(sealed["heat"]["capacity_w"])
        self.assertNotIn("airflow", sealed["blockers"])
        self.assertEqual(len(set(c["sink_mm"] for c in sealed["choices"])), 1)

    def test_no_fit_distinguishes_geometric_shortage_and_stock_gap(self):
        from board_shell.assembly_choices import plan_job
        from board_shell.core import ValidationError
        job = practice()[1]
        move = (Travel("S2", "down", 3.),)
        data = dict(job.dims, inner="25", stock="4 4.6 5 6", washers="")
        one = replace(job, dims=data, installed="")
        plan = plan_job(one, move)
        self.assertEqual(plan["choices"], [])
        self.assertEqual(plan["blockers"], ["stack"])
        self.assertEqual(plan["axial"]["minimum_inner_add_mm"], 0.)
        self.assertEqual(plan["axial"]["stock_inner_add_mm"], .1)
        self.assertEqual(plan["axial"]["rescue_height_mm"], 4.6)
        tight = plan_job(replace(one, dims=dict(data, inner="24.9")), move)
        self.assertEqual(tight["axial"]["minimum_inner_add_mm"], .1)
        self.assertEqual(tight["axial"]["stock_inner_add_mm"], .2)
        low = plan_job(replace(one, dims=dict(data, stock="4")), move)
        self.assertIsNone(low["axial"]["stock_inner_add_mm"])
        self.assertIsNone(low["axial"]["rescue_height_mm"])
        for invalid in ("", "18.201", "-1", False):
            with self.assertRaises(ValidationError):
                plan_job(one, move, other_height=invalid)
        # Neither the available heights nor an unconfirmed alternative sink are a measurement.
        partial = plan_job(replace(one, dims=dict(data, stack="")), move)
        self.assertEqual(partial["status"], "measure")
        self.assertIn("dimensions", partial["missing"])
        self.assertFalse(partial["choices"])

    def test_partial_coverage_pending_hole_and_unknown_flow_are_not_clearances(self):
        from board_shell.assembly_choices import plan_job
        from board_shell.rear_map import Opening
        job = rig()
        move = (Travel("S2", "down", 3.),)
        item = replace(job, plate=replace(job.plate, complete=False),
                       thermal=dict(watts="18", rise="10"))
        report = plan_job(item, move)
        self.assertEqual(report["status"], "measure")
        self.assertIn("effective_flow", report["missing"])
        self.assertIn("plane_coverage", report["missing"])
        self.assertFalse(report["can_export_gauge"])
        self.assertTrue(report["choices"])
        hole = Opening("待核孔1", 17., 34., 1., kind="待核孔")
        item = replace(job, plate=replace(job.plate, marks=job.plate.marks+(hole,)))
        unsolved = plan_job(item, move)
        self.assertEqual(unsolved["status"], "measure")
        self.assertIn("pending_hole", unsolved["missing"])
        self.assertFalse(unsolved["choices"])
        self.assertNotIn("travel", unsolved["blockers"])
        blocked = plan_job(job)
        self.assertIn("travel", blocked["blockers"])
        self.assertLess(blocked["current"][1]["gap_mm"], -2)
        self.assertFalse(blocked["can_export_gauge"])

    def test_recheck_a_selected_plan_and_do_not_copy_measurements(self):
        from board_shell.assembly_choices import plan_job, demo_job, changed_job
        from board_shell.rear_map import evaluate
        from board_shell.reuse_sheet import job_bytes
        job, allowed, other = demo_job()
        self.assertEqual(job.dims, rig().dims)
        hot = replace(job, thermal=dict(job.thermal, point="箱盖中央", ambient="20", surface="40"))
        report = plan_job(hot, allowed, other_height=other)
        for item in report["choices"]:
            new = changed_job(hot, item)
            self.assertEqual(new.thermal, dict(watts="18", rise="10"))
            self.assertTrue(all(c.usable for c in evaluate(new.plate, new.spots, new.offset, new.extra)))
            self.assertEqual(float(new.installed), item["height_mm"])
            self.assertEqual(float(new.dims["stack"]), item["stack_mm"])
            self.assertTrue(job_bytes(new))
            if item["goal"] == "margin":
                # Another part now governs. Do not call its height minus the base a new sink.
                self.assertNotIn("sinks", new.dims)
                self.assertNotIn("base", new.dims)
        self.assertIn("surface", hot.thermal)
        unchanged = plan_job(hot, allowed)
        self.assertIsNone(unchanged["choices"][0]["sink_mm"])
        self.assertFalse(unchanged["choices"][0]["sink_changed"])
        self.assertTrue(all(row["stack_mm"] == 18.2 for row in unchanged["choices"]))
