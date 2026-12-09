"""Regression tests exercise observable geometry and reject unsafe inputs."""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from board_shell.core import ValidationError, check_geometry, read_dxf, transform_point
from board_shell.eda import (_parse_outline, _snapshot_project, _file_hashes,
                             project_fingerprint, project_matches_snapshot)


def pcb():
    return {"pcb_id": "test", "holes": [
        {"id": "p" + str(i), "name": "H" + str(i), "x": x, "y": y, "diameter": 3.2}
        for i, (x, y) in enumerate([(5, 5), (55, 5), (55, 35), (5, 35)], 1)],
        "outline": [[0, 0], [60, 0], [60, 40], [0, 40], [0, 0]]}


def panel(right=61):
    return {"areas": [{"id": "a", "layer": "PCB_AREA", "points": [[-1, -1], [right, -1], [right, 41], [-1, 41]]}],
            "holes": [{"id": "d" + str(i), "layer": "H" + str(i), "x": x, "y": y, "diameter": 3.2}
                      for i, (x, y) in enumerate([(5, 5), (55, 5), (55, 35), (5, 35)], 1)]}


def config():
    return {"area_id": "a", "pairs": {"p" + str(i): "d" + str(i) for i in range(1, 5)},
            "origin_x": 0, "origin_y": 0, "rotation_deg": 0, "tolerance_mm": 0.3, "edge_tolerance_mm": 0.01}


def dxf(entity_extra=None, units="4", circle_extra=None):
    pairs = [(0, "SECTION"), (2, "HEADER"), (9, "$INSUNITS"), (70, units), (0, "ENDSEC"),
             (0, "SECTION"), (2, "ENTITIES"), (0, "LWPOLYLINE"), (5, "A1"), (8, "允许安装区"), (90, 4), (70, 1)]
    for x, y in [(-1, -1), (61, -1), (61, 41), (-1, 41)]:
        pairs.extend([(10, x), (20, y)])
    pairs.extend(entity_extra or [])
    pairs.extend([(0, "CIRCLE"), (5, "B1"), (8, "H1"), (10, 5), (20, 5), (40, 1.6)])
    pairs.extend(circle_extra or [])
    pairs.extend([(0, "ENDSEC"), (0, "EOF")])
    return "\n".join(str(v) for pair in pairs for v in pair) + "\n"


class GeometryTests(unittest.TestCase):
    def test_baseline(self):
        result = check_geometry(pcb(), panel(), config())
        self.assertTrue(result["passed"])
        self.assertEqual(len(result["rows"]), 4)
        self.assertEqual(max(result["board_overrun"].values()), 0)

    def test_h3_shift_is_not_fitted_away(self):
        board = pcb()
        board["holes"][2]["x"] += 2
        result = check_geometry(board, panel(), config())
        self.assertFalse(result["passed"])
        self.assertEqual([r["name"] for r in result["rows"] if not r["passed"]], ["H3"])
        self.assertEqual(result["rows"][2]["dx"], 2)

    def test_board_overrun_independent_of_holes(self):
        result = check_geometry(pcb(), panel(59), config())
        self.assertTrue(all(r["passed"] for r in result["rows"]))
        self.assertFalse(result["passed"])
        self.assertEqual(result["board_overrun"]["right"], 1)

    def test_hole_criterion_is_radial(self):
        board = pcb()
        board["holes"][0]["x"] += 0.25
        board["holes"][0]["y"] += 0.25
        result = check_geometry(board, panel(), config())
        self.assertFalse(result["rows"][0]["passed"])
        self.assertAlmostEqual(result["rows"][0]["distance"], math.sqrt(.125))

    def test_boundary_tolerance_inclusive(self):
        board = pcb()
        board["holes"][0]["x"] += .3
        self.assertTrue(check_geometry(board, panel(), config())["passed"])
        board["holes"][0]["x"] += .00001
        self.assertFalse(check_geometry(board, panel(), config())["passed"])

    def test_explicit_rotation_and_translation(self):
        cfg = config()
        cfg.update(rotation_deg=90, origin_x=100, origin_y=20)
        self.assertEqual(transform_point([5, 10], cfg), [90, 25])
        target = panel()
        for h in target["holes"]:
            h["x"], h["y"] = transform_point([h["x"], h["y"]], cfg)
        target["areas"][0]["points"] = [[59, 19], [101, 19], [101, 81], [59, 81]]
        self.assertTrue(check_geometry(pcb(), target, cfg)["passed"])

    def test_missing_or_duplicate_pairs_rejected(self):
        for variant in ("missing", "duplicate", "unknown", "extra"):
            cfg = config()
            if variant == "missing": del cfg["pairs"]["p4"]
            if variant == "duplicate": cfg["pairs"]["p4"] = "d3"
            if variant == "unknown": cfg["pairs"]["p4"] = "not-there"
            if variant == "extra": cfg["pairs"]["not-there"] = "d4"
            with self.subTest(variant=variant), self.assertRaises(ValidationError):
                check_geometry(pcb(), panel(), cfg)

    def test_invalid_config_rejected(self):
        for key, value in [("area_id", "unknown"), ("tolerance_mm", -1), ("tolerance_mm", float("nan")),
                           ("origin_x", float("inf")), ("rotation_deg", 45), ("edge_tolerance_mm", -1)]:
            cfg = config(); cfg[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValidationError):
                check_geometry(pcb(), panel(), cfg)

    def test_open_self_intersecting_or_degenerate_outline_rejected(self):
        for outline in ([[[0, 0], [60, 0], [60, 40], [0, 40]]],
                        [[[0, 0], [60, 40], [60, 0], [0, 40], [0, 0]]],
                        [[[0, 0], [1, 1], [2, 2], [0, 0]]]):
            board = pcb(); board["outline"] = outline[0]
            with self.subTest(outline=outline), self.assertRaises(ValidationError):
                check_geometry(board, panel(), config())

    def test_no_input_mutation(self):
        board, target, cfg = pcb(), panel(), config()
        before = copy.deepcopy((board, target, cfg))
        check_geometry(board, target, cfg)
        self.assertEqual((board, target, cfg), before)

    def test_component_scope_must_be_explicitly_confirmed(self):
        board = pcb(); board["component_count"] = 1
        with self.assertRaisesRegex(ValidationError, "封装"):
            check_geometry(board, panel(), config())
        cfg = config(); cfg["independent_holes_confirmed"] = True
        result = check_geometry(board, panel(), cfg)
        self.assertTrue(result["passed"])
        self.assertEqual(result["hole_scope"], "standalone-npth")


class DxfTests(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "panel.dxf"
            file.write_text(text, encoding="utf-8")
            return read_dxf(file)

    def test_millimetre_entities(self):
        target = self.read(dxf())
        self.assertEqual(target["areas"][0]["layer"], "允许安装区")
        self.assertEqual(target["holes"][0]["diameter"], 3.2)
        self.assertEqual(target["holes"][0]["x"], 5)
        self.assertEqual(len(target["source_sha256"]), 64)

    def test_unknown_units_rejected(self):
        for units in ("0", "1", "6", ""):
            with self.subTest(units=units), self.assertRaises(ValidationError): self.read(dxf(units=units))

    def test_bulge_width_elevation_thickness_rejected(self):
        for code, value in [(42, .1), (40, .5), (41, .5), (43, .5), (38, 1), (39, 1), (230, -1)]:
            with self.subTest(code=code), self.assertRaises(ValidationError):
                self.read(dxf(entity_extra=[(code, value)]))

    def test_circle_non_planar_rejected(self):
        for extra in [[(30, 1)], [(39, .1)], [(210, 1)], [(230, -1)]]:
            with self.subTest(extra=extra), self.assertRaises(ValidationError): self.read(dxf(circle_extra=extra))

    def test_unsupported_geometry_rejected(self):
        for kind in ("ARC", "INSERT", "SPLINE", "LINE"):
            text = dxf().replace("0\nENDSEC\n0\nEOF", f"0\n{kind}\n8\n0\n0\nENDSEC\n0\nEOF")
            with self.subTest(kind=kind), self.assertRaises(ValidationError): self.read(text)

    def test_open_polyline_rejected(self):
        with self.assertRaises(ValidationError): self.read(dxf().replace("70\n1\n", "70\n0\n"))

    def test_non_rectangle_rejected(self):
        with self.assertRaises(ValidationError): self.read(dxf().replace("10\n61\n20\n41", "10\n60\n20\n41"))

    def test_annotation_is_explicitly_ignored(self):
        text = dxf().replace("0\nENDSEC\n0\nEOF", "0\nTEXT\n8\nNOTE\n1\nTest\n0\nENDSEC\n0\nEOF")
        self.assertIn("TEXT", self.read(text)["warnings"][0])


class NativeParsingTests(unittest.TestCase):
    def test_mil_outline(self):
        outline = _parse_outline([[0, 0, "L", 0, 1000, 2000, 1000, 2000, 0, 0, 0]])
        self.assertEqual(outline[2], [50.8, 25.4])

    def test_multiple_or_arc_outlines_rejected(self):
        for sources in ([], [[0, 0, "A", 1, 1, 2, 2, 0, 0]], [[0, 0, "L", 1, 1]] * 2):
            with self.subTest(sources=sources), self.assertRaises(ValidationError): _parse_outline(sources)

    def test_snapshot_only_known_associated_folders_and_original_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "input"; source.mkdir()
            (source / "pcb").mkdir(); (source / "pcb" / "board.epcb2").write_text("board", encoding="utf-8")
            (source / "private.txt").write_text("private", encoding="utf-8")
            file = source / "board.eprj3"
            original = json.dumps({"format": "folder", "profile": {"pcbs": {"x": {"uuid": "x"}}}}).encode()
            file.write_bytes(original)
            out = Path(folder) / "run"; out.mkdir()
            snapshot, name, sha = _snapshot_project(file, out)
            self.assertEqual(snapshot.read_bytes(), original)
            self.assertEqual(file.read_bytes(), original)
            self.assertFalse((snapshot.parent / "private.txt").exists())
            self.assertEqual((snapshot.parent / "pcb" / "board.epcb2").read_text(), "board")
            self.assertEqual(name, "board.eprj3")
            self.assertEqual(len(sha), 64)
            self.assertEqual(project_fingerprint(file), sha)
            result = {"source_files": _file_hashes(snapshot)}
            self.assertTrue(project_matches_snapshot(file, result))
            (source / "pcb" / "board.epcb2").write_text("changed", encoding="utf-8")
            self.assertFalse(project_matches_snapshot(file, result))
            (source / "pcb" / "board.epcb2").write_text("board", encoding="utf-8")
            (source / "pcb" / "new.epcb2").write_text("new", encoding="utf-8")
            self.assertFalse(project_matches_snapshot(file, result))

    def test_missing_association_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "board.eprj3"
            file.write_text(json.dumps({"format": "folder", "profile": {"pcbs": {"x": {"uuid": "x"}}}}), encoding="utf-8")
            with self.assertRaises(ValidationError): _snapshot_project(file, Path(folder))


if __name__ == "__main__":
    unittest.main(verbosity=2)
