"""Locked lid. Only the input dimensions named by the operator may vary."""
import unittest
import json
import tempfile
from pathlib import Path

from board_shell.retro_board import sample, pose, board
from board_shell.retro_input import read_board
from board_shell.retrofit import study
from board_shell.core import ValidationError
from board_shell.spacer_compare import compare, export_comparison, verify_comparison


SHELL = Path(__file__).resolve().parents[1]/"samples/curved/dome.stl"


def variation(height=.05, x=0., y=0., sink=0.):
    return dict(height=height, x=x, y=y, sink=sink)


class ToleranceTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = study(SHELL, sample("cool"), allow=False, hot="U2",
                         sink_size=[18, 12, 16], drop=3)
        cls.params = dict(spacers=[4., 4.1, 4.2], floor_z=3.7, max_edits=0,
                          power=8, rise=12, flow=2.4)

    def test_height_can_rule_out_both_extremes_of_stock(self):
        nominal = compare(SHELL, self.base, **self.params)
        self.assertEqual(nominal.report["selected_mm"], 4.)
        checked = compare(SHELL, self.base, **self.params, tolerance=variation())
        self.assertEqual(checked.report["selected_mm"], 4.1)
        first, middle, last = checked.report["rows"]
        self.assertIn("sink_tolerance", first["blocked"])
        self.assertAlmostEqual(first["worst"]["sink_mm"], .972011, places=5)
        self.assertEqual(middle["blocked"], [])
        self.assertAlmostEqual(last["bottom_mm"], .95)
        self.assertIn("floor", last["blocked"])
        self.assertEqual(checked.best.report["sink"]["rotation"], 90)
        self.assertEqual(checked.best.report["changes"], [])

    def test_two_tolerable_moves_combine_to_disqualify_the_middle_size(self):
        result = compare(SHELL, self.base, **dict(self.params, spacers=[4.1]),
                         tolerance=variation(x=.05, y=.05, sink=.05))
        row, = result.report["rows"]
        self.assertTrue(result.best is None)
        self.assertAlmostEqual(row["worst"]["sink_mm"], .988347, places=5)
        self.assertIn("sink_tolerance", row["blocked"])

    def test_empty_inventory_still_gives_a_continuous_height_window_by_orientation(self):
        result = compare(SHELL, self.base, **dict(self.params, spacers=[4.1]),
                         tolerance=variation(x=.05, y=.05, sink=.05))
        self.assertIsNone(result.report["selected_mm"])
        window, = result.report["ranges"]
        self.assertEqual(window["rotation"], 90)
        self.assertAlmostEqual(window["min_mm"], 4.117567, places=5)
        self.assertAlmostEqual(window["max_mm"], 4.15, places=6)
        self.assertEqual(window["low_ref"], "sink")
        self.assertEqual(window["high_ref"], "floor")

    def test_stock_reselects_rotation_after_tolerance_even_on_rounded_height_tie(self):
        from board_shell.retro_export import replay
        from board_shell.parts import read_single
        base = study(SHELL, sample("cool"), allow=False, hot="U2",
                     sink_size=[12.5, 12, 16.56], drop=3)
        args = dict(self.params, spacers=[4.1])
        nominal = compare(SHELL, base, **args)
        self.assertEqual(nominal.report["rows"][0]["sink_rotation"], 0)
        result = compare(SHELL, base, **args, tolerance=variation(x=.05, y=.05, sink=.05))
        self.assertEqual([w["rotation"] for w in result.report["ranges"]
                          if w["min_mm"] <= 4.1 <= w["max_mm"]], [90])
        self.assertEqual(result.report["selected_mm"], 4.1)
        self.assertIsNone(result.report["alternative"])
        row, = result.report["rows"]
        self.assertEqual(row["sink_rotation"], 90)
        self.assertGreaterEqual(row["worst"]["sink_mm"], 1.)
        self.assertEqual(row["profile"]["box"], result.best.report["sink"]["box"])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"checked"
            export_comparison(result, SHELL, folder)
            trial = replay(SHELL, folder/"trial")
            self.assertEqual(trial.report["sink"]["rotation"], 90)
            self.assertEqual(trial.report["sink"]["span_mm"], [12, 12.5])
            size = read_single(folder/"trial"/"sink-gauge.stl")["bounds_mm"]["max"]
            for x, y in zip(size, [12., 12.5, 16.56]):
                self.assertAlmostEqual(x, y, places=4)
            self.assertEqual(verify_comparison(SHELL, None, folder).report, result.report)

    def test_locked_report_can_be_checked_again_and_rejects_altered_stock(self):
        result = compare(SHELL, self.base, **dict(self.params, spacers=[4.1]), tolerance=variation())
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"checked"
            page = export_comparison(result, SHELL, folder)
            self.assertTrue(page.is_file())
            replay = verify_comparison(SHELL, None, folder)
            self.assertEqual(replay.report, result.report)
            data = json.loads((folder/"compare.json").read_text("utf8"))
            data["parameters"]["tolerance"]["height"] = .4
            (folder/"compare.json").write_text(json.dumps(data), "utf8")
            with self.assertRaises(ValidationError):
                verify_comparison(SHELL, None, folder)

    def test_a_diagonal_hole_offset_blocks_even_when_the_cover_is_clear(self):
        result = compare(SHELL, self.base, **dict(self.params, spacers=[4.1]),
                         tolerance=variation(height=0, x=.22, y=.22))
        row, = result.report["rows"]
        self.assertIn("registration", row["blocked"])
        self.assertAlmostEqual(row["worst"]["offset_mm"], .22*(2**.5), places=5)
        self.assertTrue(result.best is None)

    def test_no_stock_report_shows_inward_rounded_window_and_the_limiting_part(self):
        result = compare(SHELL, self.base, **self.params, tolerance=variation(x=.05, y=.05, sink=.05))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)/"locked"
            page = export_comparison(result, SHELL, folder).read_text("utf8")
            self.assertTrue("4.118" in page and "4.150" in page)
            self.assertTrue("0.988" in page and "散热片" in page)
            self.assertTrue("锁定原壳" in page)
            self.assertEqual(page.count('aria-label="热源剖面'),3)
            self.assertIn('id="locate"', page)
            self.assertIn('定位壳面', page)
            self.assertEqual(page.count('data-pin="'), 3)
            self.assertEqual(page.count('class="sink-footprint"'), 3)
            self.assertNotIn("1.30 → 1.30", page)
            self.assertIn('85.538', page)
            self.assertIn('footer details{overflow-wrap:anywhere}', page)
            self.assertTrue("组合偏差下" in page and "15.9 mm" in page)
            self.assertEqual(len(result.report["rows"][0]["profile"]["box"]),6)
            self.assertFalse((folder/"trial").exists())

    def test_blocked_stock_can_keep_the_spacer_and_try_a_lower_heat_sink(self):
        opts=variation(x=.05,y=.05,sink=.05)
        result=compare(SHELL,self.base,**self.params,tolerance=opts)
        self.assertTrue(result.best is None)
        alt=result.report["alternative"]
        self.assertEqual((alt["spacer_mm"],alt["height_mm"],alt["rotation"]),(4.1,15.9,90))
        self.assertGreaterEqual(alt["clearance_mm"],1.)
        self.assertEqual(self.base.report["options"]["sink_size"],[18.,12.,16.])
        shorter=study(SHELL,sample("cool"),allow=False,hot="U2",sink_size=[18,12,15.9],drop=3)
        again=compare(SHELL,shorter,**self.params,tolerance=opts)
        self.assertEqual(again.report["selected_mm"],4.1)
        self.assertIsNone(again.report["alternative"])
        measured=again.report["rows"][1]["worst"]["sink_mm"]
        self.assertAlmostEqual(measured,alt["clearance_mm"],places=6)

    def test_irregular_pcb_preserves_the_notch_and_three_holes_under_xy_sweep(self):
        contour = sample("notch")
        hot = sample("cool")
        part = board("缺角散热样板", [contour.pcb, *hot.items[1:]], contour.holes)
        original = study(SHELL, part, allow=False, hot="U2",
                         sink_size=[18, 12, 16], drop=3.1)
        result = compare(SHELL, original, **dict(self.params, spacers=[4.1, 4.134]),
                         tolerance=variation(x=.05, y=.05, sink=.05))
        self.assertEqual(result.report["selected_mm"], 4.134)
        self.assertEqual(result.report["rows"][0]["blocked"], ["sink_tolerance"])
        self.assertEqual(result.best.board.rim, contour.rim)
        self.assertEqual(len(result.best.board.holes), 3)
        self.assertEqual(result.report["rows"][1]["seat_count"], 3)
        self.assertEqual(result.best.report["changes"], [])

    def test_nominal_floor_tangent_has_the_same_classification_as_the_window(self):
        params = dict(self.params, reserve=.05, spacers=[4.15, 4.151])
        result = compare(SHELL, self.base, **params, tolerance=variation(height=0.))
        edge, over = result.report["rows"]
        self.assertAlmostEqual(edge["bottom_mm"], 1.05)
        self.assertAlmostEqual(result.report["ranges"][-1]["max_mm"], 4.15)
        self.assertEqual(edge["blocked"], [])
        self.assertIn("floor", over["blocked"])
        self.assertEqual(result.report["selected_mm"], 4.15)

    def test_boundary_and_thermal_constraints_stay_separate(self):
        opts=variation(x=.05,y=.05,sink=.05)
        q=dict(self.params, spacers=[4.117,4.118,4.15,4.151])
        checked=compare(SHELL,self.base,**q,tolerance=opts)
        self.assertEqual([v["blocked"] for v in checked.report["rows"]],
                         [["sink_tolerance"],[],[],["floor"]])
        self.assertEqual(checked.report["selected_mm"],4.118)
        for flow,reason in ((None,"air_unknown"),(2.4,"air_short"),(4.,None)):
            q.update(spacers=[4.134],power=16,flow=flow)
            result=compare(SHELL,self.base,**q,tolerance=opts)
            self.assertEqual(result.report["ranges"],checked.report["ranges"])
            self.assertEqual(result.report["rows"][0]["blocked"],[reason] if reason else [])
            self.assertEqual(result.best is None,reason is not None)
            self.assertIsNone(result.report["alternative"])

    def test_bad_tolerances_cannot_quietly_change_the_lid_or_reuse_old_data(self):
        for error in ({"height":1},variation(x=float("nan")),variation(y=-1),variation(height=True)):
            with self.assertRaises(ValidationError):
                compare(SHELL,self.base,**self.params,tolerance=error)
        with self.assertRaises(ValidationError):
            compare(SHELL,self.base,**dict(self.params,max_edits=1),tolerance=variation())
        with tempfile.TemporaryDirectory() as tmp:
            changed=Path(tmp)/"shell.stl"
            changed.write_bytes(SHELL.read_bytes())
            def replace_after_read(message):
                if "1/1" in message:
                    changed.write_bytes(b"edited")
            with self.assertRaisesRegex(ValidationError,"原壳"):
                compare(changed,self.base,**dict(self.params,spacers=[4.1]),
                        progress=replace_after_read,tolerance=variation())


class BoardRevisionTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.source=Path(tmp.name)/"once-relieved.stl"
        board=read_board(SHELL.with_name("jlc-b-registered.json"))
        fixed=pose(board,z=10.5-board.pcb["box"][5]-3.55)
        original=study(SHELL,fixed,gap=1.10,hot="C4",power=8,rise=12,flow=2.4)
        cls.source.write_bytes(original.files["cover.stl"])
        cls.base=study(cls.source,fixed,gap=1.1,allow=False)
        cls.params=dict(spacers=[3.6],floor_z=.7,max_edits=0,power=8,rise=12,flow=2.4)

    def test_combined_xy_hits_j2_margin_despite_the_two_single_axis_passes(self):
        for x,y,expected in ((.05,0.,1.117262),(0.,.05,1.115458),(.05,.05,1.090858)):
            result=compare(self.source,self.base,**self.params,tolerance=variation(height=0.,x=x,y=y))
            row,=result.report["rows"]
            part=row["worst"]["closest"]
            self.assertEqual(part["ref"],"J2")
            self.assertAlmostEqual(part["margin_mm"],expected,places=5)
            self.assertEqual(row["blocked"],["board_tolerance"] if x and y else [])
            self.assertEqual(result.best is None,bool(x and y))

    def test_through_board_assembly_does_not_assert_a_top_contact(self):
        study0=study(self.source,self.base.board,hot="C4",sink_size=[12,12,2],gap=1.1,allow=False)
        q=compare(self.source,study0,**self.params,tolerance=variation())
        self.assertTrue(q.best is None)
        self.assertIsNone(q.report["alternative"])
        self.assertFalse(q.report["ranges"])
        self.assertIn("板顶","".join(q.report["notes"]))
        self.assertIn("sink",q.report["rows"][0]["blocked"])
