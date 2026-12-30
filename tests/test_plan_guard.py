"""A valid clearance never authorises a different edit to the original."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from board_shell.assembly_choices import changed_job, demo_job, plan_job
from board_shell.core import ValidationError
from board_shell.joint_plan import Travel
from board_shell.plan_pack import export_plan, replay_plan
from board_shell.rear_map import evaluate
from board_shell.reuse_sheet import job_bytes, load_job


class ChangeReview(unittest.TestCase):
    def setUp(self):
        self.job, self.moves, self.other = demo_job()
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)/"new"
        self.saved = job_bytes(self.job)

    def export(self, **kw):
        return export_plan(self.job, self.moves, self.path, other_height=self.other, **kw)

    def test_one_support_moves_and_the_rest_are_accounted_for(self):
        result = self.export()
        record = replay_plan(self.path)["changes_review"]
        self.assertEqual(record, result["changes_review"])
        self.assertEqual(record["fixed"], ["S1"])
        self.assertEqual(record["board"]["holes"], 4)
        self.assertEqual(record["board"]["marks"], 20)
        self.assertEqual(len(record["moved"]), 1)
        move = record["moved"][0]
        self.assertEqual(move["ref"], "S2")
        self.assertEqual(move["from_mm"], [49, 34])
        self.assertEqual(move["to_mm"], [49, 30])
        self.assertEqual(move["before_nearest"], "JP2.2")
        self.assertEqual(move["after_nearest"], "J2.1")
        self.assertEqual(record["reset"], ["flow"])
        self.assertTrue(record["other_limits_height"])
        self.assertFalse(result["production_ready"])
        html = (self.path/"方案对比.html").read_text("utf-8")
        for s in ("改动复核", "4 个安装孔", "20 处", "S1", "S2", "重新测量", "JP2.2", "J2.1"):
            self.assertIn(s, html)
        self.assertEqual(job_bytes(self.job), self.saved)

    def test_a_second_unapproved_move_with_sufficient_clearance_is_blocked(self):
        def sneak(job, c):
            trial = changed_job(job, c)
            first, second = trial.spots
            bad = replace(trial, spots=(replace(first, x=first.x+.1), second))
            self.assertTrue(all(q.usable for q in evaluate(
                bad.plate, bad.spots, bad.offset, bad.extra)))
            return bad
        with patch("board_shell.plan_pack.changed_job", side_effect=sneak):
            with self.assertRaisesRegex(ValidationError, "S1"):
                self.export()
        self.assertEqual(job_bytes(self.job), self.saved)
        self.assertFalse(self.path.exists())
        self.assertEqual(list(self.path.parent.iterdir()), [])

    def test_reread_catches_legal_but_wrong_snapshot(self):
        def wrong(doc):
            if doc.spots != self.job.spots:
                plate = replace(doc.plate, holes=doc.plate.holes[:-1])
                doc = replace(doc, plate=plate)
            return job_bytes(doc)
        with patch("board_shell.plan_pack.job_bytes", side_effect=wrong):
            with self.assertRaisesRegex(ValidationError, "安装孔"):
                self.export()
        self.assertFalse(self.path.exists())

    def test_cannot_weaken_tolerances_relabel_or_carry_forward_measurements(self):
        for field, make in [
                ("内高", lambda t: replace(t, dims=dict(t.dims, inner="30"))),
                ("外壳", lambda t: replace(t, shell="其他机壳")),
                ("偏差", lambda t: replace(t, offset=.1)),
                ("旧风量", lambda t: replace(t, thermal=dict(t.thermal, flow="9"))),
                ("热源", lambda t: replace(t, thermal=dict(t.thermal, watts="5"))),
                ("直径", lambda t: replace(t, spots=(t.spots[0],replace(t.spots[1],d=5.6)))),
                ("限制", lambda t: replace(t, dims=dict(t.dims, base="3.9", sinks="12")))]:
            with self.subTest(field=field), patch("board_shell.plan_pack.changed_job",
                    side_effect=lambda j, c: make(changed_job(j,c))):
                with self.assertRaisesRegex(ValidationError, "改动复核"):
                    self.export()
                self.assertFalse(self.path.exists())

    def test_permission_envelope_and_clearance_totals_are_checked_independently(self):
        base = plan_job(self.job, self.moves, other_height=self.other)
        row = base["choices"][1]
        for change in (dict(weakest_mm=15.), dict(top_mm=3.5), dict(washer_mm=1),
                       dict(sink_mm=11.), dict(height_changed=True), dict(stack_mm=16.59),
                       dict(moves=[dict(row["moves"][0],direction="up")]),
                       dict(moves=[dict(row["moves"][0],shift_mm=4.1,y_mm=29.9)]),
                       dict(moves=[dict(row["moves"][0],shift_mm=3.99,y_mm=30.01)]),
                       dict(moves=row["moves"]*2)):
            with self.subTest(change=change):
                choices = [dict(r,**change) if r["goal"]=="margin" else r for r in base["choices"]]
                with patch("board_shell.plan_pack.plan_job",return_value=dict(base,choices=choices)):
                    with self.assertRaises(ValidationError):
                        self.export()
                self.assertFalse(self.path.exists())

    def test_unusual_endpoint_and_two_moving_supports_and_one_washer(self):
        from board_shell.rear_map import Fixture
        self.job = replace(self.job, installed="", dims=dict(self.job.dims, stock="5", washers=".5"),
                           spots=(Fixture("S1",16.54,40,5.7), self.job.spots[1]))
        self.moves = (Travel("S2","all",4.013), Travel("S1","down",3.707))
        result = self.export()
        self.assertEqual(result, replay_plan(self.path))
        self.assertEqual(len(result["changes_review"]["moved"]), 2)
        self.assertEqual(result["changes_review"]["fixed"], [])
        self.assertEqual(load_job(self.path/"试装预检.json").thermal, {"watts":"18","rise":"10"})

    def test_no_file_is_claimed_to_pass_when_no_trial_can_be_built(self):
        result = self.export(sealed=True)
        self.assertIsNone(result.get("changes_review"))
        self.assertNotIn("改动复核通过", (self.path/"方案对比.html").read_text("utf-8"))

    def test_local_views_plot_original_and_trial_with_identical_projection_and_escaped_labels(self):
        import re
        import xml.etree.ElementTree as ET
        marker = replace(self.job.plate.marks[2], ref='<U4 & "支点">')
        self.job = replace(self.job, plate=replace(self.job.plate, marks=(
            *self.job.plate.marks[:2], marker, *self.job.plate.marks[3:])))
        self.export()
        raw = (self.path/"方案对比.html").read_text("utf-8")
        self.assertNotIn("<U4", raw)
        self.assertIn("&lt;U4", raw)
        views = [ET.fromstring(t) for t in re.findall(r"<svg\b.*?</svg>", raw, re.S)]
        self.assertEqual(len(views), 2)
        self.assertEqual(views[0].get("viewBox"), views[1].get("viewBox"))
        old, new = [next(t for t in v.iter() if t.get("class")=="fixture") for v in views]
        self.assertEqual(old.get("cx"), new.get("cx"))
        self.assertAlmostEqual(float(new.get("cy"))-float(old.get("cy")), 4.0)
        self.assertAlmostEqual(float(old.get("r")), 2.85)

    def test_example_provenance_and_narrow_table_hint_are_visible_before_the_data(self):
        self.export()
        doc = (self.path/"方案对比.html").read_text("utf-8")
        intro, _, rest = doc.partition("<table>")
        self.assertIn("演示数据，风量为假设", intro)
        self.assertIn("实物未验收", intro)
        self.assertIn("表格可左右滑动，首列固定", intro)
        self.assertTrue(rest)
        custom = replace(self.job, plate=replace(self.job.plate, source="导入板图", notes=()))
        dest = self.path.parent/"second"
        export_plan(custom, self.moves, dest, other_height=self.other)
        regular = (dest/"方案对比.html").read_text("utf-8")
        self.assertNotIn("演示数据，风量为假设", regular)
        self.assertIn("实物未验收", regular)
