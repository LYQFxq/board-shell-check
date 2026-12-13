"""Analytical cases for explicitly declared static solids, not a 3D mesh test."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from test_assembly import fixture, ROOT
from board_shell.assembly import check_assembly, load_assembly_file
from board_shell.core import ValidationError, check_geometry, read_dxf
from board_shell.report import export_report


def geometry():
    pcb, config, model = fixture()
    pcb["outline"] = [[0, 0], [80, 0], [80, 60], [0, 60], [0, 0]]
    source = {"kind": "assembly_spec", "title": "名义包络，仅供解析几何测试"}
    for ref, shape in [("J1", {"shape":"rect", "size_xy_mm":[10, 6]}),
                       ("C4", {"shape":"circle", "radius_mm":5})]:
        model["component_profiles"][ref]["xy_envelope"] = {
            **shape, "center_xy_mm":[0, 0], "source":source}
    model["obstacles"] = [{"id": "P1", "kind":"solid", "shape":"circle",
                           "center_xy_mm":[75, 60], "radius_mm":3, "z_range_mm":[0, 12],
                           "required_clearance_mm":1, "source":source}]
    return pcb, config, model


def rows(checked):
    return {row["ref"]:row for row in checked["obstacle_check"]["rows"]}


class LocalEnvelopeTests(unittest.TestCase):
    def test_html_explains_real_conflicts_and_json_recomputes_even_when_one_envelope_is_unknown(self):
        pcb, config, model = geometry()
        panel = read_dxf(ROOT / "samples/control-enclosure/mounting-normal.dxf")
        pcb["holes"] = [{"id":h["layer"], "x":h["x"]-20, "y":h["y"]-20, "diameter":h["diameter"]}
                        for h in panel["holes"]]
        del model["component_profiles"]["J1"]["xy_envelope"]
        config.update(area_id=panel["areas"][0]["id"], tolerance_mm=.3,
                      pairs={h["layer"]:h["id"] for h in panel["holes"]}, assembly=model)
        checked = check_geometry(pcb, panel, config)
        self.assertEqual(checked["status"], "incomplete")
        self.assertTrue(all(r["passed"] for r in checked["rows"]))
        with tempfile.TemporaryDirectory() as tmp:
            paths = export_report(tmp, pcb, panel, config, checked)
            html = Path(paths["html"]).read_text("utf-8")
            saved = json.loads(Path(paths["json"]).read_text("utf-8"))
        self.assertEqual(check_geometry(saved["pcb"], saved["panel"], saved["config"]), checked)
        for term in ("局部障碍与包络", "已知不通过 2 项", "资料不足 1 项", "高度方向重叠",
                     "不扣孔槽", "包络干涉", "1.600", "2.400", "P1"):
            self.assertIn(term, html)

    def test_zero_margin_allows_contact_but_not_positive_overlap(self):
        pcb, config, model = geometry()
        ob = model["obstacles"][0]
        ob.update(center_xy_mm=[103, 30], required_clearance_mm=0)
        tangent = rows(check_assembly(pcb, config, model))["PCB"]
        self.assertEqual(tangent["kind"], "touch")
        self.assertTrue(tangent["passed"])
        ob.update(center_xy_mm=[102.9, 30])
        self.assertEqual(rows(check_assembly(pcb, config, model))["PCB"]["kind"], "interference")
        ob["kind"] = "keepout"
        self.assertEqual(rows(check_assembly(pcb, config, model))["PCB"]["kind"], "keepout")

    def test_clearance_uses_euclidean_gaps_and_threshold_is_inclusive(self):
        pcb, config, model = geometry()
        ob = model["obstacles"][0]
        ob.update(center_xy_mm=[103.3, 30], z_range_mm=[10, 12], required_clearance_mm=.5)
        row = rows(check_assembly(pcb, config, model))["PCB"]
        self.assertEqual(row["kind"], "clear")
        self.assertAlmostEqual(row["clearance_mm"], .5)
        ob["required_clearance_mm"] = .6
        row = rows(check_assembly(pcb, config, model))["PCB"]
        self.assertEqual(row["kind"], "clearance")
        self.assertAlmostEqual(row["shortfall_mm"], .1)
        self.assertEqual(row["z_overlap_mm"], 0)

    def test_unavailable_xy_is_incomplete_alongside_a_known_collision(self):
        pcb, config, model = geometry()
        del model["component_profiles"]["J1"]["xy_envelope"]
        result = check_assembly(pcb, config, model)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["obstacle_check"]["failed_count"], 2)
        self.assertNotIn("clearance_mm", rows(result)["J1"])
        self.assertEqual(rows(result)["J1"]["kind"], "unknown")
        del model["obstacles"][0]["source"]
        self.assertEqual(check_assembly(pcb, config, model)["obstacle_check"]["incomplete_count"], 3)

    def test_void_and_bad_dimensions_are_rejected_instead_of_ignored(self):
        for values in ({"kind":"void"}, {"z_range_mm":[9, 8]}, {"z_range_mm":[0, float("inf")]},
                       {"radius_mm":0}, {"radius_mm":True}, {"rotation_deg":30},
                       {"required_clearance_mm":-1}, {"shape":"capsule"}, {"shape":"circle","size_xy_mm":[3,4]}):
            pcb, config, model = geometry()
            model["obstacles"][0].update(values)
            with self.subTest(values=values), self.assertRaises(ValidationError):
                check_assembly(pcb, config, model)

    def test_no_bounding_box_false_positive_inside_a_concave_notch(self):
        pcb, config, model = geometry()
        pcb["outline"] = [[0,0],[80,0],[80,60],[50,60],[50,35],[30,35],[30,60],[0,60],[0,0]]
        ob = model["obstacles"][0]
        ob.update(shape="rect", size_xy_mm=[6,12], center_xy_mm=[60,70])
        del ob["radius_mm"]
        row = rows(check_assembly(pcb, config, model))["PCB"]
        self.assertEqual(row["kind"], "clear")
        self.assertAlmostEqual(row["xy_gap_mm"], 7)

    def test_native_component_and_placement_rotations_transform_local_offset_exactly_once(self):
        pcb, config, model = geometry()
        pcb["components"][1]["rotation"] = 90
        config.update(rotation_deg=90, origin_x=100, origin_y=20)
        model["component_profiles"]["C4"]["xy_envelope"]["center_xy_mm"] = [3,0]
        model["obstacles"][0].update(center_xy_mm=[57,75], z_range_mm=[24,26])
        check = check_assembly(pcb, config, model)["obstacle_check"]
        self.assertEqual(check["targets"][2]["xy"]["center_xy_mm"], [57,75])
        self.assertEqual(check["rows"][2]["kind"], "interference")

    def test_height_only_file_still_does_not_claim_local_clearances(self):
        pcb, config, model = geometry()
        del model["obstacles"]
        self.assertNotIn("obstacle_check", check_assembly(pcb, config, model))

    def test_rib_crosses_thin_board_without_containing_any_corner(self):
        pcb, config, model = geometry()
        obstacle = model["obstacles"][0]
        obstacle.update(shape="rect", size_xy_mm=[2, 100], center_xy_mm=[40, 50])
        obstacle.pop("radius_mm")
        checked = rows(check_assembly(pcb, config, model))
        self.assertEqual(checked["PCB"]["kind"], "interference")
        self.assertEqual(checked["J1"]["kind"], "interference")
        self.assertEqual(checked["C4"]["kind"], "clear")
        self.assertAlmostEqual(checked["C4"]["xy_gap_mm"], 29)

    def test_solid_at_c4_overlaps_board_and_package_while_lid_and_opening_pass(self):
        pcb, config, model = geometry()
        before = copy.deepcopy((pcb, config, model))
        result = check_assembly(pcb, config, model)
        self.assertEqual(result["status"], "fail")
        self.assertTrue(all(r["passed"] for r in result["height_rows"] + result["port_rows"]))
        by_ref = rows(result)
        self.assertEqual(by_ref["PCB"]["kind"], "interference")
        self.assertAlmostEqual(by_ref["PCB"]["z_overlap_mm"], 1.6)
        self.assertAlmostEqual(by_ref["C4"]["z_overlap_mm"], 2.4)
        self.assertEqual(by_ref["J1"]["status"], "pass")
        self.assertEqual(before, (pcb, config, model))
