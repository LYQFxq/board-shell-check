"""End-user static fit checks. Expected solids independently intersected before the tests."""
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))
from board_shell.core import ValidationError
from board_shell.parts import select_part

MODELS = ROOT/"samples"/"curved"


class FitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.palm = select_part(MODELS/"palm.stl", "mm")

    def test_side_button_corner_hits_even_though_center_is_clear(self):
        from board_shell.curve_fit import fit
        result = fit(self.palm, [
            dict(ref="SW", box=[20,4,5,29,17,14]),
            dict(ref="center", box=[24.47,10.47,5,24.53,10.53,14]),
            dict(ref="shift", box=[16,4,5,25,17,14]),
        ], .3)
        hit, center, shift = result["rows"]
        self.assertEqual([r["state"] for r in result["rows"]], ["hit","clear","clear"])
        self.assertGreater(hit["witness_mm"][0], 28.)
        self.assertGreater(hit["witness_mm"][1], 13.)
        self.assertLess(hit["roof_z_mm"], 14)
        self.assertGreater(shift["margin_mm"], .3)
        self.assertEqual(result["physical_test"], "pending")

    def test_buried_contact_outside_minimum_gap_and_threshold_use_distinct_states(self):
        from board_shell.curve_fit import fit
        plate = select_part(ROOT/"samples"/"stl-original"/"normal-binary.stl", "mm")
        z = plate["bounds_mm"]["max"][2]
        result = fit(plate, [dict(ref=name, box=[55,48,z+a,61,52,z+b]) for name,a,b in (
            ("buried", -2., -1.), ("touch", 0., 1.), ("through", -1, 1), ("floating", 3, 5))])
        self.assertEqual([r["state"] for r in result["rows"]], ["inside","touch","hit","outside"])
        self.assertIsNone(result["rows"][0]["margin_mm"])
        cases = [dict(ref="switch",box=[37.96,27.4,9.6,48.12,36.6,23.9])]
        fixed = select_part(MODELS/"dome-clear.stl","mm")
        row = fit(fixed, cases, 1.5)["rows"][0]
        self.assertAlmostEqual(row["margin_mm"],1.7,places=4)
        self.assertEqual(row["state"], "clear")
        self.assertEqual(fit(fixed, cases, 2.)["rows"][0]["state"], "tight")


class WorkflowTests(unittest.TestCase):
    def test_real_review_includes_all_components_but_excludes_the_old_shell_and_has_a_held_minimum(self):
        from board_shell.curve_study import analyse
        counts = []
        for name in ("dome", "dome-rib", "dome-clear"):
            study = analyse(MODELS/(name+".stl"), "mm", review=ROOT/"samples/layout/dual", gap=0.)
            doc = study.report
            self.assertEqual(doc["required_mm"], 1.)
            self.assertEqual(len(doc["rows"]), 28)
            self.assertEqual(sum(r["ref"]=="PCB" for r in doc["rows"]),2)
            self.assertTrue(doc["review_hashes"])
            self.assertEqual(set(r["ref"] for r in doc["rows"]) & {"RIB1","J1-ACCESS","H1-POST"},set())
            counts.append(doc["counts"])
            if name=="dome":
                self.assertEqual([(r["board"],r["ref"]) for r in doc["rows"] if r["state"]=="hit"],[("B","J1")])
                self.assertAlmostEqual(next(r["roof_delta_mm"] for r in doc["rows"] if r["state"]=="hit"),-1.9,places=4)
        self.assertEqual(counts,[{"hit":1,"tight":4,"clear":23}, {"tight":4,"clear":24}, {"clear":28}])


    def test_offline_export_recalculates_box_input_and_refuses_stale_or_tampered_evidence(self):
        import json
        import shutil
        from board_shell.curve_study import analyse, read_boxes, replay, save
        with TemporaryDirectory() as d:
            path = Path(d)/"借测.stl"
            shutil.copyfile(MODELS/"palm.stl",path)
            items = read_boxes(MODELS/"palm.json")
            study = analyse(path,"mm",items=items,gap=.3)
            folder = Path(d)/"重算"
            saved = save(study,folder)
            self.assertEqual(replay(path,saved["json"]).report,study.report)
            self.assertIn("侧键",saved["html"].read_text("utf-8"))
            self.assertNotIn(str(Path(d)),saved["html"].read_text("utf-8"))
            with self.assertRaisesRegex(ValidationError,"新"):
                save(study,folder)
            wrong=json.loads(saved["json"].read_text("utf-8"))
            wrong["rows"][0]["state"]="invented"
            saved["json"].write_text(json.dumps(wrong),"utf-8")
            with self.assertRaisesRegex(ValidationError,"不一致"):
                replay(path,saved["json"])
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValidationError,"变化"):
                save(study,Path(d)/"expired")
