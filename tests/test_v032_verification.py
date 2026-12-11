"""Offline geometry and metadata mutation checks; no EDA or Tk application."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts")]
from board_shell.core import check_geometry
from board_shell.stl import read_stl, slice_stl
from board_shell.ui_acceptance import AcceptanceError, verify_notch_result
from create_notch_sample_v032 import create
from regression_stl_v032 import config_for
from verify_gui_v032 import VerificationError, normalized_config


class NotchGeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = ROOT / "samples/stl-original/right-v-notch-binary.stl"
        cls.mesh = read_stl(cls.path, "mm")
        cls.panel = slice_stl(cls.mesh, "z", -1.5, max_chord_error_mm=.02)
        cls.pcb = {"outline": [[0,0],[0,60],[80,60],[80,0],[0,0]],
                   "holes": [{"id":name,"name":name,"origin":"standalone","metallized":False,
                              "x":x,"y":y,"diameter":3.2}
                             for name,x,y in (("H1",5,5),("H2",75,5),("H3",75,55),("H4",5,55))]}
        cls.config = config_for(cls.pcb, cls.panel)
        cls.result = check_geometry(cls.pcb, cls.panel, cls.config)

    def test_original_mesh_reproduces_concave_counterexample_without_native_replay(self):
        result = self.result
        self.assertEqual(len(result["rows"]), 4)
        self.assertTrue(all(row["status"] == "pass" and row["quality"] == "fine" for row in result["rows"]))
        self.assertTrue(all(value == 0 for value in result["board_overrun"].values()))
        self.assertFalse(result["outline_passed"])
        self.assertEqual(result["status"], "fail")
        self.assertEqual(len(result["outline_violations"]), 1)
        violation = result["outline_violations"][0]
        self.assertEqual(violation["segment_index"], 2)
        for actual, expected in zip(violation["sample_point"], (100,50)):
            self.assertAlmostEqual(actual, expected, places=5)

    def test_generator_reproduces_mesh_bytes_and_refuses_overwrite(self):
        temporary_root = ROOT / "work/qa032"
        temporary_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temporary_root) as folder:
            spec = create(folder)
            generated = Path(folder) / self.path.name
            self.assertEqual(generated.read_bytes(), self.path.read_bytes())
            self.assertEqual(spec["geometry_sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
            self.assertTrue(spec["generated_input_not_acceptance"])
            with self.assertRaisesRegex(ValueError, "overwrite"):
                create(folder)

    def test_notch_design_checker_rejects_hiding_real_polygon_failure(self):
        # The supplied assembly status is an analytical value for this isolated
        # checker test; it is never passed to an App or saved as native evidence.
        sample = deepcopy(self.result)
        sample["assembly"] = {"status": "pass"}
        verify_notch_result(sample, self.panel)
        for key, value in (("outline_passed", True), ("status", "pass")):
            changed = deepcopy(sample); changed[key] = value
            with self.assertRaises(AcceptanceError):
                verify_notch_result(changed, self.panel)
        changed = deepcopy(sample)
        changed["outline_violations"][0]["sample_point"] = [99,50]
        with self.assertRaisesRegex(AcceptanceError, "坐标"):
            verify_notch_result(changed, self.panel)


class MetadataNormalizationTests(unittest.TestCase):
    def setUp(self):
        self.report = {"config": {"mechanical_input": {"mode":"stl","units":"mm","axis":"z",
                      "level_mm":-1.5,"max_chord_error_mm":.02}},
                      "pcb": {"coverage": {"status": "complete"}}, "panel": {"source_sha256":"a"*64}}

    def test_only_false_or_absent_legacy_coverage_flag_is_normalized(self):
        expected = normalized_config(self.report)
        report = deepcopy(self.report)
        report["config"]["independent_holes_confirmed"] = False
        self.assertEqual(normalized_config(report), expected)
        for value in (True, None, "false", 0, [], {}):
            with self.subTest(value=value):
                report["config"]["independent_holes_confirmed"] = value
                with self.assertRaises(VerificationError):
                    normalized_config(report)

    def test_unknown_mechanical_flag_and_wrong_provenance_are_rejected(self):
        for fields in ({"auto_fit": True}, {"source_sha256":"b"*64}, {"scope":"full-3d"}):
            report = deepcopy(self.report)
            report["config"]["mechanical_input"].update(fields)
            with self.subTest(fields=fields), self.assertRaises(VerificationError):
                normalized_config(report)


if __name__ == "__main__":
    unittest.main()
