"""A/B link uses the public study export; snapshots here are test inputs only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_cohousing import boards, ROOT
from board_shell.cohousing import analyse, bind_pair, load_study
from board_shell.core import ValidationError
from board_shell.shared_export import publish
from board_shell.trial_link import from_review, design


class LinkedStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.review = Path(cls.directory.name)/"source"
        a, b, _ = boards()
        study = load_study(ROOT/"samples/cohousing/study.json")
        pair = bind_pair(study, a, b)
        publish(pair, analyse(pair), cls.review)

    def test_two_selected_holes_are_compared_to_both_boards_without_a_whole_board_pass(self):
        part = from_review(self.review)
        self.assertEqual([h.label for h in part.holes], ["H1", "H2", "H4", "H3"])
        trial = design(part, "frame", ["H1","H3"], compensation=.15)
        r = trial.report
        self.assertEqual(r["shape"], "strip")
        self.assertEqual(r["scope"], "selected-features-only")
        self.assertEqual(r["omitted"], ["H2","H4"])
        self.assertAlmostEqual(r["pairs"][0]["measured_mm"], 86.02325, 4)
        for board in "AB":
            review = r["boards"][board]
            self.assertEqual(review["status"], "within")
            self.assertEqual([s["label"] for s in review["rows"]], ["H1","H3"])
            self.assertAlmostEqual(review["rows"][0]["delta_uv_mm"][0], .00126, 5)
            self.assertAlmostEqual(review["rows"][0]["measured_diameter_mm"], 3.35, 4)
            self.assertNotIn("passed", review)

    def test_linked_crop_checks_actual_exported_window_for_each_board(self):
        trial = design(from_review(self.review), "crop", box=[20,16.5,-1.5,100,31,32])
        window = trial.report["front"]
        self.assertEqual([round(n, 3) for n in window["measured_mm"]], [34.26,7.6,48.82,25.4])
        self.assertEqual(window["boards"]["A"]["critical"], "left")
        self.assertEqual(window["boards"]["B"]["critical"], "right")
        for board in window["boards"].values():
            self.assertAlmostEqual(board["gap_mm"], .70, 4)
        self.assertAlmostEqual(trial.report["volume_mm3"], 5167.159, 2)

    def test_export_is_portable_replayable_and_rejects_a_stale_source(self):
        from board_shell.trial_export import save, replay
        part = from_review(self.review)
        trial = design(part, "frame")
        with TemporaryDirectory() as d:
            dest = Path(d)/"X"
            paths = save(part, trial, dest)
            self.assertEqual(paths["stl"].read_bytes(), trial.data)
            self.assertEqual(replay(part, paths["json"]).data, trial.data)
            page = paths["html"].read_text("utf-8")
            self.assertIn("86.023", page)
            self.assertIn("A 版", page)
            self.assertIn("B 版", page)
            self.assertNotIn(str(Path(d)), page)
            self.assertNotIn("https://", page)
            with self.assertRaises(ValidationError):
                save(part, trial, dest)
            from dataclasses import replace
            with self.assertRaises(ValidationError):
                save(part, replace(trial, data=trial.data[:-1]), Path(d)/"damaged")
            fake = Path(d)/"stale.stl"
            fake.write_bytes(b"changed")
            with self.assertRaises(ValidationError):
                save(replace(part, path=fake), trial, Path(d)/"old")
            self.assertFalse((Path(d)/"old").exists())

    def test_single_connected_x_includes_original_upright_window_and_keeps_floor_datum(self):
        part = from_review(self.review)
        t = design(part, "upright", side="front", thickness=2.4)
        r = t.report
        self.assertEqual(r["topology"]["connected_surface_shells"], 1)
        self.assertEqual(len(r["pairs"]), 6)
        self.assertEqual(r["selected"], ["H1","H2","H4","H3"])
        self.assertEqual([round(x,3) for x in r["front"]["measured_mm"]], [34.26,7.6,48.82,25.4])
        self.assertGreater(r["upright"]["relief_count"], 0)
        self.assertEqual(r["upright"]["hole_tabs"], ["H1","H2"])
        self.assertAlmostEqual(r["size_mm"][2],34.4,4)
        self.assertAlmostEqual(r["origin_mm"][2],-2.4,5)
        from board_shell.stl import read_stl, slice_stl
        with TemporaryDirectory() as d:
            path = Path(d)/"both.stl"
            path.write_bytes(t.data)
            mesh = read_stl(path,"mm")
            self.assertEqual(mesh["quality"]["status"], "topology-clean")
            self.assertEqual(len(slice_stl(mesh, "z", 1.12)["holes"]), 4)
            wall = slice_stl(mesh, "y", .75)
            windows = [[(round(z,3),round(x+r["origin_mm"][0],3)) for z,x in i["points"]]
                       for i in wall["unsupported_features"]]
            self.assertIn(sorted([(10.,34.26),(10.,48.82),(27.8,48.82),(27.8,34.26)]), list(map(sorted,windows)))
        self.assertEqual(r["front"]["boards"]["B"]["critical"], "right")

    def test_upright_one_hole_export_only_contains_the_selected_mount_and_one_window(self):
        from board_shell.trial_export import replay, save
        part = from_review(self.review)
        t = design(part, "upright", ["H2"], side="front", lighten=False, thickness=1.5)
        r = t.report
        self.assertEqual(r["upright"]["hole_tabs"], ["H2"])
        self.assertEqual(r["upright"]["relief_count"], 0)
        self.assertEqual(len(r["holes"]), 1)
        self.assertEqual(r["pairs"], [])
        self.assertEqual(r["omitted"], ["H1","H4","H3"])
        self.assertEqual(r["size_mm"][2],33.5)
        with TemporaryDirectory() as d:
            out = save(part,t,Path(d)/"one")
            self.assertIn("upright",out["stl"].name)
            self.assertIn("立板",out["html"].read_text("utf-8"))
            self.assertEqual(replay(part,out["json"]).data,t.data)
