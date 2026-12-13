"""Compare two fresh calculations; never use saved results as a native read."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from test_report_delivery import fixture
from test_obstacles import geometry
from board_shell.core import check_geometry, ValidationError
from board_shell.report import export_report
from board_shell.review import load_reference, registration, compare_results


def baseline(directory):
    pcb, panel, config, result = fixture()
    paths = export_report(directory, pcb, panel, config, result)
    return load_reference(paths["json"]), pcb, panel, config, Path(paths["json"])


class ReviewTests(unittest.TestCase):
    def test_a_rib_adjustment_places_the_problem_before_harmless_gap_changes(self):
        pcb, config, model = geometry()
        _, plate, _, _ = fixture()
        pcb["pcb_id"] = "board"
        pcb["holes"] = [{"id":h["layer"], "x":h["x"]-20, "y":h["y"]-20, "diameter":h["diameter"]}
                        for h in plate["holes"]]
        config.update(area_id=plate["areas"][0]["id"],tolerance_mm=.3,
                      pairs={h["layer"]:h["id"] for h in plate["holes"]},assembly=model)
        model["obstacles"][0]["z_range_mm"] = [26,32]
        first = check_geometry(pcb,plate,config)
        with tempfile.TemporaryDirectory() as tmp:
            old = load_reference(export_report(tmp,pcb,plate,config,first)["json"])
        model["obstacles"][0]["z_range_mm"] = [28.3,32]
        view = compare_results(old,pcb,plate,check_geometry(pcb,plate,config))
        self.assertIn("C4",view["rows"][0]["label"])
        self.assertEqual(view["rows"][0]["change"],"仍缺净距")
        self.assertEqual(view["counts"]["resolved"],0)
        model["obstacles"][0]["z_range_mm"] = [29,32]
        view = compare_results(old,pcb,plate,check_geometry(pcb,plate,config))
        self.assertEqual(view["rows"][0]["change"],"已消除")
        self.assertEqual(view["counts"]["resolved"],1)

    def test_missing_or_mutated_plate_digest_cannot_restore_even_when_holes_are_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, pcb, plate, _, _ = baseline(tmp)
            for changes in ({"source_sha256":None}, {"source_sha256":"other"}):
                with self.assertRaises(ValidationError):
                    registration(old,pcb,dict(plate,**changes))

    def test_hole_change_is_measured_and_restore_never_imports_previous_result_or_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, pcb, plate, config, _ = baseline(tmp)
            pcb["holes"][2]["x"] += 2
            setup = registration(old, pcb, plate)
            self.assertEqual(setup["pairs"], config["pairs"])
            self.assertNotIn("assembly", setup)
            self.assertNotIn("result", setup)
            self.assertNotIn("source_files", setup)
            result = check_geometry(pcb, plate, setup)
            view = compare_results(old, pcb, plate, result)
            changed = [r for r in view["rows"] if r["changed"]]
            self.assertEqual(len(changed), 1)
            self.assertEqual(changed[0]["after"]["status"], "fail")
            self.assertAlmostEqual(changed[0]["delta_mm"], 2)
            self.assertEqual(view["counts"]["new_failures"], 1)
            self.assertEqual(changed[0]["locate"], ("hole", 2))

    def test_incompatible_identity_source_or_tolerances_do_not_create_an_improvement(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, pcb, plate, config, _ = baseline(tmp)
            for current, panel in ((dict(pcb,pcb_id="other"),plate),
                                   (pcb,dict(plate,source_sha256="f"*64)),
                                   (dict(pcb,holes=pcb["holes"][1:]),plate)):
                with self.assertRaises(ValidationError):
                    registration(old, current, panel)
            for key in ("origin_x", "tolerance_mm", "edge_tolerance_mm"):
                result = check_geometry(pcb, plate, dict(config, **{key:3}))
                with self.subTest(key=key), self.assertRaises(ValidationError):
                    compare_results(old, pcb, plate, result)

    def test_edited_pass_mark_does_not_become_a_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            old, pcb, panel, config, fp = baseline(tmp)
            data = json.loads(fp.read_text("utf-8"))
            data["result"]["rows"][0]["passed"] = False
            fp.write_text(json.dumps(data), "utf-8")
            with self.assertRaisesRegex(ValidationError, "复算"):
                load_reference(fp)
