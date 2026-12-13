"""Analytical geometry fixtures; these tests are not native-EDA or physical evidence."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.assembly import check_assembly, load_assembly_file, assembly_matches_snapshot
from board_shell.core import ValidationError, read_dxf, check_geometry


def fixture():
    source = {"kind": "assembly_spec", "title": "Analytical test fixture, not a manufactured part"}
    pcb = {"components": [{"id": "cJ1", "ref": "J1", "x": 17.5, "y": 12, "rotation": 0, "layer": 1},
                           {"id": "cC4", "ref": "C4", "x": 55, "y": 40, "rotation": 0, "layer": 1}]}
    config = {"origin_x": 20, "origin_y": 20, "rotation_deg": 0}
    model = {"schema": "board-shell-assembly/1", "units": "mm",
             "stack": {"base_z_mm": 0, "standoff_mm": 8, "pcb_thickness_mm": 1.6, "lid_inner_z_mm": 32,
                       "required_top_clearance_mm": 1, "required_bottom_clearance_mm": 1},
             "component_profiles": {"J1": {"max_height_mm": 14.3, "side": "top", "source": source},
                                    "C4": {"max_height_mm": 18.2, "side": "top", "source": source}},
             "walls": [{"id": "front", "anchor_xy_mm": [0,18], "outward_xy": [0,-1], "u_axis_xy": [1,0],
                        "openings": [{"id": "window", "layer": "PORT_J1", "points": [[32.96,7.6],[47.12,7.6],[47.12,25.4],[32.96,25.4]]}]}],
             "ports": [{"id": "J1", "component_ref": "J1", "wall_id": "front", "source": source,
                        "datum_local_xy_mm": [2.54,-4.6], "outward_local_xy": [0,-1], "u_axis_local_xy": [1,0],
                        "u_limits_mm": [-5.08,5.08], "z_limits_mm": [0,13.8], "opening_layer": "PORT_J1",
                        "required_clearance_mm": .5, "recess_limits_mm": [0,12]}]}
    return pcb, config, model


class AssemblyTests(unittest.TestCase):
    def test_port_projection_refuses_a_changed_package_and_duplicate_port_names(self):
        pcb, config, model = fixture()
        model["component_profiles"]["J1"]["footprint_id"] = "wrong-footprint"
        row = check_assembly(pcb, config, model)["port_rows"][0]
        self.assertEqual(row["status"], "incomplete")
        self.assertIn("footprint_profile_mismatch", row["missing"])
        model["ports"].append(copy.deepcopy(model["ports"][0]))
        with self.assertRaises(ValidationError):
            check_assembly(pcb, config, model)

    def test_duplicate_stack_fields_and_nonfinite_json_do_not_silently_change_a_check(self):
        *_, model = fixture()
        model["walls"][0]["openings_dxf"] = "panel.dxf"
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "assy.json"
            (source.parent / "panel.dxf").write_bytes((ROOT / "samples/panels/normal.dxf").read_bytes())
            for field in ('"lid_inner_z_mm":22,"lid_inner_z_mm":32', '"lid_inner_z_mm":NaN',
                          '"lid_inner_z_mm":1e999'):
                source.write_text(json.dumps(model).replace('"lid_inner_z_mm": 32', field), "utf-8")
                with self.subTest(field=field), self.assertRaises(ValidationError):
                    load_assembly_file(source)

    def test_assembly_snapshot_embeds_opening_and_detects_change(self):
        pcb, config, model = fixture()
        panel_path = ROOT / "samples" / "panels" / "normal.dxf"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "assembly.json"
            dxf = Path(folder) / "side.dxf"
            dxf.write_bytes(panel_path.read_bytes())
            model["walls"][0]["openings_dxf"] = "side.dxf"
            path.write_text(json.dumps(model), "utf-8")
            loaded = load_assembly_file(path)
            self.assertTrue(assembly_matches_snapshot(path, loaded))
            self.assertEqual(len(loaded["walls"][0]["openings"]), 1)
            dxf.write_bytes(dxf.read_bytes()+b"\n")
            self.assertFalse(assembly_matches_snapshot(path, loaded))
            model["walls"][0]["openings_dxf"] = "../escape.dxf"
            path.write_text(json.dumps(model), "utf-8")
            with self.assertRaises(ValidationError):
                load_assembly_file(path)

    def test_normal_hand_calculated_envelope_and_stack(self):
        pcb, config, model = fixture()
        result = check_assembly(pcb, config, model)
        self.assertEqual(result["status"], "pass")
        self.assertAlmostEqual(result["stack"]["pcb_top_z_mm"], 9.6)
        heights = {r["ref"]: r for r in result["height_rows"]}
        self.assertAlmostEqual(heights["C4"]["z_max_mm"], 27.8)
        self.assertAlmostEqual(heights["C4"]["clearance_mm"], 4.2)
        port = result["port_rows"][0]
        for actual, expected in zip(port["envelope_uz_mm"], [34.96,9.6,45.12,23.4]):
            self.assertAlmostEqual(actual, expected)
        self.assertAlmostEqual(port["recess_mm"], 9.4)
        self.assertTrue(all(abs(v-2) < 1e-7 for v in port["margins_mm"].values()))

    def test_low_lid_reports_collision_and_required_margin_separately(self):
        pcb, config, model = fixture()
        model["stack"]["lid_inner_z_mm"] = 22
        result = check_assembly(pcb, config, model)
        self.assertFalse(result["passed"])
        j1 = next(r for r in result["height_rows"] if r["ref"] == "J1")
        self.assertAlmostEqual(j1["actual_collision_mm"], 1.9)
        self.assertAlmostEqual(j1["shortfall_mm"], 2.9)
        self.assertTrue(result["port_rows"][0]["passed"])

    def test_tall_component_and_missing_height_are_different_states(self):
        pcb, config, model = fixture()
        model["component_profiles"]["C4"]["max_height_mm"] = 27.7
        result = check_assembly(pcb, config, model)
        self.assertEqual(result["status"], "fail")
        self.assertAlmostEqual(result["height_rows"][1]["actual_collision_mm"], 5.3)
        model["component_profiles"]["C4"]["max_height_mm"] = None
        result = check_assembly(pcb, config, model)
        self.assertEqual(result["status"], "incomplete")
        self.assertNotIn("z_max_mm", result["height_rows"][1])

    def test_missing_source_cannot_pass(self):
        pcb, config, model = fixture()
        model["component_profiles"]["C4"]["source"] = None
        self.assertEqual(check_assembly(pcb, config, model)["status"], "incomplete")

    def test_every_actual_component_needs_its_own_profile(self):
        pcb, config, model = fixture()
        pcb["components"].append({"id":"R1","ref":"R1","x":1,"y":2,"rotation":0,"layer":1})
        result = check_assembly(pcb, config, model)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["height_rows"][-1]["ref"], "R1")

    def test_changed_footprint_invalidates_profile(self):
        pcb, config, model = fixture()
        model["component_profiles"]["C4"]["footprint_id"] = "different-package"
        self.assertEqual(check_assembly(pcb, config, model)["status"], "incomplete")

    def test_shifted_opening_fails_while_heights_still_pass(self):
        pcb, config, model = fixture()
        model["walls"][0]["openings"][0]["points"] = [[x+3,y] for x,y in model["walls"][0]["openings"][0]["points"]]
        result = check_assembly(pcb, config, model)
        self.assertTrue(all(r["passed"] for r in result["height_rows"]))
        self.assertAlmostEqual(result["port_rows"][0]["margins_mm"]["left"], -1)
        self.assertFalse(result["port_rows"][0]["fit_passed"])

    def test_wrong_component_orientation_fails(self):
        pcb, config, model = fixture()
        pcb["components"][0]["rotation"] = 90
        result = check_assembly(pcb, config, model)
        self.assertFalse(result["port_rows"][0]["orientation_passed"])

    def test_board_rotation_and_translation_affect_interface(self):
        pcb, config, model = fixture()
        config["rotation_deg"] = 90
        model["walls"][0].update(anchor_xy_mm=[22,0], outward_xy=[1,0], u_axis_xy=[0,1])
        result = check_assembly(pcb, config, model)
        self.assertTrue(result["port_rows"][0]["passed"])
        self.assertAlmostEqual(result["port_rows"][0]["front_xy_mm"][0], 12.6)
        self.assertAlmostEqual(result["port_rows"][0]["recess_mm"], 9.4)

    def test_duplicate_component_reference_rejected(self):
        pcb, config, model = fixture()
        pcb["components"].append(copy.deepcopy(pcb["components"][0]))
        with self.assertRaises(ValidationError):
            check_assembly(pcb, config, model)

    def test_missing_stack_and_opening_cannot_pass(self):
        pcb, config, model = fixture()
        model["stack"]["pcb_thickness_mm"] = None
        self.assertEqual(check_assembly(pcb, config, model)["status"], "incomplete")
        model["stack"]["pcb_thickness_mm"] = 1.6
        model["walls"][0]["openings"] = []
        self.assertEqual(check_assembly(pcb, config, model)["status"], "incomplete")

    def test_negative_and_nonfinite_dimensions_rejected(self):
        for bad in (-1, float("nan"), float("inf")):
            pcb, config, model = fixture()
            model["component_profiles"]["C4"]["max_height_mm"] = bad
            with self.assertRaises(ValidationError):
                check_assembly(pcb, config, model)

    def test_only_explicit_selected_holes_are_paired(self):
        panel = read_dxf(ROOT/"samples"/"panels"/"normal.dxf")
        holes = [{"id":h["layer"],"name":h["layer"],"x":h["x"],"y":h["y"],"diameter":h["diameter"]} for h in panel["holes"]]
        pcb = {"holes": holes + [{"id":"J1.1","name":"J1.1","x":9,"y":9,"diameter":1.3}],
               "outline":[[0,0],[60,0],[60,40],[0,40],[0,0]],"component_count":1,"coverage":{"status":"complete"}}
        config = {"selected_hole_ids":[h["id"] for h in holes],"pairs":{h["layer"]:h["id"] for h in panel["holes"]},
                  "area_id":panel["areas"][0]["id"],"tolerance_mm":.3}
        result = check_geometry(pcb,panel,config)
        self.assertTrue(result["passed"])
        self.assertEqual(result["excluded_hole_ids"], ["J1.1"])
        config["selected_hole_ids"] = []
        with self.assertRaises(ValidationError):
            check_geometry(pcb,panel,config)


if __name__ == "__main__":
    unittest.main()
