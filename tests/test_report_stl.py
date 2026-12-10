"""Report contracts using analytical geometry, never native/physical evidence."""
from copy import deepcopy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.core import check_geometry
from board_shell.report import export_report


def fixture():
    pcb = {"pcb_id": "analytical-only", "outline": [[1,1],[19,1],[19,19],[1,19],[1,1]],
           "holes": [{"id":"h1", "name":"H1", "x":5, "y":5, "diameter":3.2}]}
    panel = {"format":"stl-section/1", "units":"mm", "source_name":"analytical.stl", "source_sha256":"a"*64,
             "areas":[{"id":"area", "layer":"STL_AREA_1", "points":[[0,0],[20,0],[20,20],[0,20]]}],
             "holes":[{"id":"p1", "layer":"S1", "x":5.29, "y":5, "diameter":3.2, "quality":"fine",
                       "approximation_mm":.02, "fit_residual_mm":.005, "max_chord_error_mm":.01}],
             "unsupported_features":[], "mesh_metadata":{"source_format":"binary-stl", "declared_units":"mm", "scale_to_mm":1,
               "bounds_mm":{"min":[0,0,0], "max":[20,20,2]}, "counts":{"triangles":256}, "quality":{"watertight":True},
               "axis":"z", "level_mm":1, "basis":{"normal":"Z", "u":"X", "v":"Y"}, "max_chord_error_mm":.05,
               "observed_max_chord_error_mm":.01, "scope":"selected-section-only", "source_geometry_error_mm":None}}
    config = {"area_id":"area", "pairs":{"h1":"p1"}, "origin_x":0, "origin_y":0, "rotation_deg":0,
              "tolerance_mm":.3, "edge_tolerance_mm":.01}
    return pcb, panel, config


class StlReportContractTests(unittest.TestCase):
    def export(self, pcb, panel, config, directory):
        result = check_geometry(pcb, panel, config)
        files = export_report(directory, pcb, panel, config, result, {"mechanical":"C:/private-source/analytical.stl"})
        payload = json.loads(Path(files["json"]).read_text("utf-8"))
        document = Path(files["html"]).read_text("utf-8")
        self.assertEqual(check_geometry(payload["pcb"], payload["panel"], payload["config"]), payload["result"])
        return payload, document

    def test_uncertain_distance_is_not_presented_as_certain_failure_or_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            payload, document = self.export(*fixture(), directory)
        row = payload["result"]["rows"][0]
        self.assertEqual(row["status"], "incomplete")
        self.assertFalse(row["passed"])
        self.assertAlmostEqual(row["distance_interval_mm"][0], .27)
        self.assertAlmostEqual(row["distance_interval_mm"][1], .31)
        self.assertIn("<td>信息不完整</td>", document)
        self.assertIn('stroke="#9a6619"', document)
        self.assertIn("[0.270000, 0.310000]", document)
        self.assertIn("原 CAD / 实物几何误差：未知，不能按零处理", document)

    def test_concave_boundary_failure_is_shown_even_when_bounding_box_contains_board(self):
        pcb, panel, config = fixture()
        panel["holes"][0]["x"] = 5
        panel["areas"][0]["points"] = [[0,0],[20,0],[20,20],[12,20],[12,12],[8,12],[8,20],[0,20]]
        with tempfile.TemporaryDirectory() as directory:
            payload, document = self.export(pcb, panel, config, directory)
        self.assertEqual(max(payload["result"]["board_overrun"].values()), 0)
        self.assertFalse(payload["result"]["outline_passed"])
        self.assertIn("板框越出实际截面边界", document)
        self.assertIn("outside_edge", document)
        self.assertNotIn("实际截面简单多边形边界未检出越出项", document)

    def test_mesh_summary_preserves_units_basis_counts_but_omits_arrays_and_private_paths(self):
        pcb, panel, config = fixture()
        panel["mesh_metadata"]["quality"]["debug_path"] = "C:/secret-stl-file/input.stl"
        panel["mesh_metadata"]["quality"]["triangles"] = [[[0,0,0],[1,0,0],[0,1,0]]]
        panel["triangles"] = deepcopy(panel["mesh_metadata"]["quality"]["triangles"])
        with tempfile.TemporaryDirectory() as directory:
            payload, document = self.export(pcb, panel, config, directory)
        self.assertEqual(payload["panel"]["mesh_metadata"]["counts"]["triangles"], 256)
        self.assertEqual(payload["panel"]["mesh_metadata"]["basis"], {"normal":"Z", "u":"X", "v":"Y"})
        self.assertIsNone(payload["panel"]["mesh_metadata"]["source_geometry_error_mm"])
        self.assertNotIn("triangles", payload["panel"])
        self.assertNotIn("triangles", payload["panel"]["mesh_metadata"]["quality"])
        self.assertEqual(payload["sources"]["mechanical"], {"filename":"analytical.stl", "sha256":"a"*64})
        for content in (json.dumps(payload, ensure_ascii=False), document):
            self.assertNotIn("private-source", content)
            self.assertNotIn("secret-stl-file", content)


if __name__ == "__main__":
    unittest.main()
