"""Analytical section fixtures; no native, CAD or physical evidence is implied."""
import copy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.core import ValidationError, check_geometry


def example(distance=0., error=.02, quality="fine"):
    pcb = {"outline": [[0,0],[4,0],[4,4],[0,4],[0,0]],
           "holes": [{"id":"H", "name":"H1", "x":2., "y":2., "diameter":3.2}]}
    panel = {"format":"stl-section/1", "units":"mm", "unsupported_features":[],
             "areas":[{"id":"A", "layer":"外轮廓", "points":[[-1,-1],[5,-1],[5,5],[-1,5]]}],
             "holes":[{"id":"S1", "layer":"S1", "x":2.+distance, "y":2., "diameter":3.2,
                       "approximation_mm":error, "quality":quality}]}
    config = {"area_id":"A", "pairs":{"H":"S1"}, "origin_x":0., "origin_y":0.,
              "rotation_deg":0, "tolerance_mm":.3, "edge_tolerance_mm":.01}
    return pcb, panel, config


class StlSectionGeometryTests(unittest.TestCase):
    def test_fine_mesh_result_records_declared_error_interval(self):
        pcb, panel, config = example(.1, .02)
        result = check_geometry(pcb, panel, config)
        self.assertTrue(result["passed"])
        row = result["rows"][0]
        self.assertAlmostEqual(row["distance_interval_mm"][0], .08)
        self.assertAlmostEqual(row["distance_interval_mm"][1], .12)
        self.assertEqual(row["error_budget_mm"], .02)
        self.assertEqual(row["status"], "pass")
        self.assertEqual(result["mechanical_scope"], "selected-stl-section-and-fitted-round-hole-candidates")

    def test_only_a_whole_interval_beyond_tolerance_is_a_definite_failure(self):
        pcb, panel, config = example(.35, .02)
        result = check_geometry(pcb, panel, config)
        self.assertEqual(result["status"], "fail")
        self.assertAlmostEqual(result["rows"][0]["distance_interval_mm"][0], .33)
        pcb, panel, config = example(.32, .02)
        result = check_geometry(pcb, panel, config)
        self.assertEqual(result["status"], "incomplete")

    def test_interval_touching_pass_boundary_is_inclusive(self):
        pcb, panel, config = example(.28, .02)
        self.assertTrue(check_geometry(pcb, panel, config)["passed"])
        pcb, panel, config = example(.29, .02)
        result = check_geometry(pcb, panel, config)
        self.assertEqual(result["status"], "incomplete")
        self.assertFalse(result["passed"])

    def test_coarse_or_unknown_quality_cannot_pass_even_if_nominal_distance_zero(self):
        for quality in ("coarse", None, "unverified"):
            pcb, panel, config = example(0, .12, quality)
            result = check_geometry(pcb, panel, config)
            self.assertEqual(result["status"], "incomplete")
            self.assertEqual(result["rows"][0]["status"], "incomplete")
            self.assertFalse(result["passed"])

    def test_negative_nonfinite_or_missing_error_budget_is_rejected(self):
        for error in (-.01, float("nan"), float("inf"), None):
            pcb, panel, config = example(error=error)
            with self.assertRaises(ValidationError):
                check_geometry(pcb, panel, config)

    def test_unresolved_inner_feature_prevents_whole_model_pass(self):
        pcb, panel, config = example()
        panel["unsupported_features"] = [{"id":"slot1", "reason":"非圆形内轮廓，未校核"}]
        result = check_geometry(pcb, panel, config)
        self.assertTrue(result["rows"][0]["passed"])
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["mechanical_issues"][0]["id"], "slot1")

    def test_nonrectangular_convex_outer_is_checked_as_a_polygon(self):
        pcb, panel, config = example()
        panel["areas"][0]["points"] = [[-1,-1],[10,-1],[-1,10]]
        self.assertTrue(check_geometry(pcb, panel, config)["outline_passed"])
        panel["areas"][0]["points"] = [[-1,-1],[5,-1],[-1,5]]
        result = check_geometry(pcb, panel, config)
        self.assertFalse(result["outline_passed"])
        self.assertEqual(max(result["board_overrun"].values()), 0)

    def test_all_vertices_inside_is_insufficient_for_a_concave_outer(self):
        pcb, panel, config = example()
        pcb["outline"] = [[1,1],[9,1],[9,9],[1,9],[1,1]]
        panel["areas"][0]["points"] = [[0,0],[10,0],[10,10],[7,10],[7,3],[3,3],[3,10],[0,10]]
        result = check_geometry(pcb, panel, config)
        self.assertFalse(result["outline_passed"])
        self.assertEqual(max(result["board_overrun"].values()), 0)
        self.assertTrue(any(v["kind"] == "outside_edge" for v in result["outline_violations"]))
        self.assertFalse(any(v["kind"] == "outside_vertex" for v in result["outline_violations"]))

    def test_euclidean_boundary_tolerance_covers_whole_parallel_edge(self):
        pcb, panel, config = example()
        panel["areas"][0]["points"] = [[0,0],[10,0],[10,10],[0,10]]
        pcb["outline"] = [[-.005,1],[3,1],[3,4],[-.005,4],[-.005,1]]
        self.assertTrue(check_geometry(pcb, panel, config)["outline_passed"])
        pcb["outline"] = [[-.015,1],[3,1],[3,4],[-.015,4],[-.015,1]]
        self.assertFalse(check_geometry(pcb, panel, config)["outline_passed"])

    def test_concavity_is_covered_only_when_entire_edge_is_within_numeric_buffer(self):
        pcb, panel, config = example()
        pcb["outline"] = [[1,1],[9,1],[9,9],[1,9],[1,1]]
        panel["areas"][0]["points"] = [[0,0],[10,0],[10,10],[7,10],[7,3],[3,3],[3,10],[0,10]]
        config["edge_tolerance_mm"] = 1.99
        self.assertFalse(check_geometry(pcb, panel, config)["outline_passed"])
        config["edge_tolerance_mm"] = 2.0
        self.assertTrue(check_geometry(pcb, panel, config)["outline_passed"])

    def test_boundary_corner_uses_distance_instead_of_two_independent_axis_limits(self):
        pcb, panel, config = example()
        panel["areas"][0]["points"] = [[0,0],[10,0],[10,10],[0,10]]
        pcb["outline"] = [[-.008,-.008],[3,-.008],[3,3],[-.008,3],[-.008,-.008]]
        result = check_geometry(pcb, panel, config)
        self.assertFalse(result["outline_passed"])
        self.assertTrue(all(v < .01 for v in result["board_overrun"].values()))

    def test_height_pass_does_not_erase_an_incomplete_stl_hole(self):
        from test_assembly import fixture
        native, placement, assembly = fixture()
        pcb, panel, config = example(quality="coarse")
        pcb["components"] = native["components"]
        config.update(placement)
        config["assembly"] = assembly
        panel["areas"][0]["points"] = [[19,19],[25,19],[25,25],[19,25]]
        panel["holes"][0].update(x=22, y=22)
        result = check_geometry(pcb, panel, config)
        self.assertTrue(result["assembly"]["passed"])
        self.assertEqual(result["status"], "incomplete")

    def test_no_input_mutation_and_invalid_outer_rejected(self):
        pcb, panel, config = example()
        snapshot = copy.deepcopy((pcb, panel, config))
        check_geometry(pcb, panel, config)
        self.assertEqual((pcb, panel, config), snapshot)
        panel["areas"][0]["points"] = [[0,0],[5,5],[0,5],[5,0]]
        with self.assertRaises(ValidationError):
            check_geometry(pcb, panel, config)


if __name__ == "__main__":
    unittest.main()
