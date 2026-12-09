import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.core import read_dxf, check_geometry
from board_shell.report import export_report


class ShareableReportTests(unittest.TestCase):
    def test_report_contains_recomputable_geometry_and_omits_private_paths(self):
        panel = read_dxf(ROOT / "samples" / "panels" / "normal.dxf")
        pcb = {"pcb_id": "test", "outline": [[0,0],[60,0],[60,40],[0,40],[0,0]],
               "holes": [{"id": h["layer"], "name": h["layer"], "x": h["x"], "y": h["y"],
                          "diameter": h["diameter"]} for h in panel["holes"]],
               "private_work_path": "C:/secret/account/temporary-session"}
        config = {"area_id": panel["areas"][0]["id"],
                  "pairs": {h["layer"]: h["id"] for h in panel["holes"]},
                  "tolerance_mm": 0.3, "origin_x": 0, "origin_y": 0, "rotation_deg": 0}
        result = check_geometry(pcb, panel, config)
        with tempfile.TemporaryDirectory() as tmp:
            paths = export_report(tmp, pcb, panel, config, result,
                                  {"project": "C:/secret/account/test.eprj3",
                                   "dxf": str(ROOT / "samples" / "panels" / "normal.dxf")})
            content = Path(paths["json"]).read_text("utf-8")
            payload = json.loads(content)
            self.assertNotIn("secret", content)
            self.assertNotIn(str(ROOT), content)
            self.assertEqual(payload["sources"]["project"]["filename"], "test.eprj3")
            self.assertEqual(check_geometry(payload["pcb"], payload["panel"], payload["config"]), result)
            document = Path(paths["html"]).read_text("utf-8")
            self.assertIn("<svg", document)
            self.assertNotIn("secret", document)
            self.assertNotIn("http", document.replace('xmlns="http://www.w3.org/2000/svg"', ''))


if __name__ == "__main__":
    unittest.main()
