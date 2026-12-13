"""Isolated regression cases for physical hole identity, DXF and boundary evidence."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from board_shell.core import ValidationError, check_geometry, read_dxf, validate_outline
from board_shell.stl import _area
from test_core import config, dxf, panel, pcb
from test_stl_geometry import example


class GeometryIntegrityTests(unittest.TestCase):
    def test_distinct_ids_do_not_turn_one_center_into_two_mounts(self):
        for side in ("pcb", "base"):
            board, plate = pcb(), panel()
            source = (board if side == "pcb" else plate)["holes"]
            source[1].update(x=source[0]["x"], y=source[0]["y"])
            # Even a loose tolerance cannot prove two physical locations.
            with self.subTest(side=side), self.assertRaisesRegex(ValidationError, "重合"):
                check_geometry(board, plate, {**config(), "tolerance_mm": 60})

    def test_overlaid_unselected_candidate_is_not_an_extra_mount(self):
        board, plate = pcb(), panel()
        board["holes"].append({**board["holes"][0], "id": "extra"})
        plate["holes"].append({**plate["holes"][0], "id": "extra"})
        selected = list(config()["pairs"])
        result = check_geometry(board, plate, {**config(), "selected_hole_ids": selected})
        self.assertTrue(result["passed"])
        self.assertEqual(result["excluded_hole_ids"], ["extra"])

    def test_coincident_pairs_after_quarter_turn_are_not_a_registration_error(self):
        for rotation in (0, 90, 180, 270):
            board, plate = pcb(), panel()
            for hole in plate["holes"]:
                x = complex(hole["x"], hole["y"]) * (1j ** (rotation // 90))
                hole.update(x=x.real+20, y=x.imag-12)
            plate["areas"][0]["points"] = [[-100,-100], [100,-100], [100,100], [-100,100]]
            config_ = {**config(), "rotation_deg": rotation, "origin_x": 20, "origin_y": -12,
                       "tolerance_mm": 0}
            with self.subTest(rotation=rotation):
                result = check_geometry(board, plate, config_)
                self.assertTrue(result["passed"])
                self.assertEqual(result["max_deviation_mm"], 0)

    def test_duplicate_area_or_unsupported_input_never_defaults_to_dxf(self):
        for change in ("area", "units", "format", "partial", "missing", "pair", "id", "coordinate"):
            board, plate, cfg = pcb(), panel(), config()
            if change == "area":
                plate["areas"].append(dict(plate["areas"][0]))
            elif change == "units":
                plate["units"] = "inch"
            elif change == "format":
                plate["format"] = "stl-section/2"
            elif change == "partial":
                board["coverage"] = {"status": "partial"}
            elif change == "missing":
                board["coverage"] = {"status": "complete", "missing": ["J1"]}
            elif change == "pair":
                cfg["pairs"]["p1"] = ["d1"]
            elif change == "id":
                plate["holes"][0]["id"] = ["d1"]
            else:
                board["holes"][0]["x"] = 10 ** 450
            with self.subTest(change=change), self.assertRaises(ValidationError):
                check_geometry(board, plate, cfg)

    def test_corner_uses_same_euclidean_edge_limit_for_dxf_and_stl(self):
        board, plate, cfg = example()
        plate["areas"][0]["points"] = [[0,0], [5,0], [5,5], [0,5]]
        board["outline"] = [[-.008,-.008], [4,-.008], [4,4], [-.008,4], [-.008,-.008]]
        mesh = check_geometry(board, plate, cfg)
        del plate["format"]
        planar = check_geometry(board, plate, cfg)
        self.assertFalse(planar["outline_passed"])
        self.assertEqual(planar["board_overrun"], mesh["board_overrun"])
        self.assertEqual(planar["outline_violations"][0], mesh["outline_violations"][0])
        cfg["edge_tolerance_mm"] = .012
        self.assertTrue(check_geometry(board, plate, cfg)["outline_passed"])

    def test_stl_topology_must_not_be_overridden_by_cached_quality(self):
        board, plate, cfg = example()
        plate["mesh_metadata"] = {"quality": {"status":"topology-clean",
                                               "connected_surface_shells":2}}
        with self.assertRaises(ValidationError):
            check_geometry(board, plate, cfg)

    def test_large_origin_never_collapses_finite_geometry(self):
        board, plate, cfg = pcb(), panel(), config()
        cfg.update(origin_x=1e20, origin_y=1e20, tolerance_mm=1e25, edge_tolerance_mm=1e25)
        with self.assertRaises(ValidationError):
            check_geometry(board, plate, cfg)

    def test_translated_small_polygon_keeps_area_and_winding(self):
        # This is inside the existing 10,000,000 mm STL range.
        x = 9_000_000.0
        square = [[x,x], [x+.04,x], [x+.04,x+.04], [x,x+.04]]
        self.assertAlmostEqual(_area(square), .0016, places=9)
        self.assertEqual(validate_outline(square + square[:1])[:-1], square)

    def test_asymmetric_notch_marker_is_an_actual_out_of_tolerance_point(self):
        board, plate, cfg = example()
        board["outline"] = [[1,1],[11,1],[11,8],[1,8],[1,1]]
        plate["areas"][0]["points"] = [
            [0,0],[12,0],[12,10],[10,10],[10,3],[7,3],[7,7.95],[2,7.95],[2,10],[0,10]]
        cfg["edge_tolerance_mm"] = .1
        result = check_geometry(board, plate, cfg)
        self.assertFalse(result["outline_passed"])
        # The center (6, 8) is only .05 mm from the shallow shelf.
        edge = next(item for item in result["outline_violations"] if item["kind"] == "outside_edge")
        x, y = edge["sample_point"]
        self.assertTrue(7.1 < x < 9.9, edge)
        self.assertEqual(y, 8.)

    def test_fine_flag_cannot_override_declared_approximation_threshold(self):
        board, plate, cfg = example(error=.08)
        plate["mesh_metadata"] = {"max_chord_error_mm": .02}
        result = check_geometry(board, plate, cfg)
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["rows"][0]["status"], "incomplete")

    def test_stl_report_rejects_incompatible_basis_scale_or_understated_margin(self):
        fixture = ROOT / "tests/fixtures/v031-normal/native-normal.json"
        for field in ("basis", "scale", "budget", "count"):
            data = json.loads(fixture.read_text("utf-8"))
            metadata = data["panel"]["mesh_metadata"]
            if field == "basis":
                metadata["basis"]["v"] = "X"
            elif field == "scale":
                metadata["scale_to_mm"] = 25.4
            elif field == "budget":
                data["panel"]["holes"][0]["approximation_mm"] = 0
            else:
                data["pcb"]["coverage"]["round_hole_candidate_count"] -= 1
            with self.subTest(field=field), self.assertRaises(ValidationError):
                check_geometry(data["pcb"], data["panel"], data["config"])

    def test_result_keeps_its_pairing_when_the_next_check_is_edited(self):
        cfg = config()
        result = check_geometry(pcb(), panel(), cfg)
        cfg["pairs"]["p1"] = "d2"
        self.assertEqual(result["config"]["pairs"]["p1"], "d1")

    def test_axis_aligned_return_on_same_side_is_not_a_rectangle(self):
        plate = panel()
        plate["areas"][0]["points"] = [[0,0], [0,1], [1,1], [.000000009,1]]
        with self.assertRaises(ValidationError):
            check_geometry(pcb(), plate, config())

    def test_stl_cached_settings_and_provenance_must_match_the_current_section(self):
        fixture = ROOT / "tests/fixtures/v031-normal/gui-normal.json"
        raw = json.loads(fixture.read_text("utf-8"))
        for key, value in (("mode","dxf"), ("units","inch"), ("axis","x"), ("level_mm",0),
                           ("max_chord_error_mm", .1), ("source_sha256", "0"*64)):
            cfg = copy.deepcopy(raw["config"])
            cfg["mechanical_input"][key] = value
            with self.subTest(key=key), self.assertRaises(ValidationError):
                check_geometry(raw["pcb"], raw["panel"], cfg)


class DxfIntegrityTests(unittest.TestCase):
    def test_declared_units_cannot_be_overridden_and_truncated_files_are_rejected(self):
        text = dxf()
        with tempfile.TemporaryDirectory(dir=ROOT / "work") as directory:
            path = Path(directory) / "bad.dxf"
            for label, data in (
                ("units", text.replace("9\n$INSUNITS", "9\n$INSUNITS\n70\n1\n9\n$INSUNITS")),
                ("truncated", text.rsplit("0\nENDSEC", 1)[0]),
                ("tail", text + "0\nCIRCLE\n"),
                ("paperspace", dxf(circle_extra=[(67, 1)])),
                ("duplicate", text.replace("5\nB1", "5\na1")),
                ("overflow", text.replace("40\n1.6", "40\n1e308")),
            ):
                path.write_text(data, "utf-8")
                with self.subTest(label=label), self.assertRaises(ValidationError):
                    read_dxf(path)
