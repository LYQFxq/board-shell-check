import copy
import html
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
    def test_public_datasheet_urls_survive_export_and_result_remains_exact(self):
        from test_assembly import fixture
        pcb_components, _, assembly = fixture()
        urls = ["http://example.com/datasheet.pdf",
                "https://mediap.industry.panasonic.eu/assets/imported/industrial.panasonic.com/cdbs/www-data/pdf/RDF0000/RDF0000C1266.pdf",
                "https://www.phoenixcontact.com/en-us/products/printed-circuit-board-terminal-mkds-15-2-508-1715721?type=pdf&lang=en",
                "https://www.jst-mfg.com/product/pdf/eng/eXH.pdf?download=1&source=https%3A%2F%2Fwww.jst-mfg.com"]
        urls.extend(["https://example.org/home/abc.pdf", "https://host/users/a.pdf",
                     "公开规格书见 https://example.org/home/abc.pdf 原始尺寸表"])
        for profile, url in zip(assembly["component_profiles"].values(), urls):
            profile["source"] = {**profile["source"], "url": url}
        assembly["ports"][0]["source"] = {**assembly["ports"][0]["source"], "url": urls[2],
                                               "additional_public_documents": urls[3:]}
        panel = read_dxf(ROOT / "samples" / "panels" / "normal.dxf")
        pcb = {"pcb_id": "analytical-public-datasheets", "outline": [[0,0],[60,0],[60,40],[0,40],[0,0]],
               "components": pcb_components["components"],
               "holes": [{"id": h["layer"], "name": h["layer"], "x": h["x"], "y": h["y"],
                          "diameter": h["diameter"]} for h in panel["holes"]]}
        config = {"area_id": panel["areas"][0]["id"], "pairs": {h["layer"]: h["id"] for h in panel["holes"]},
                  "origin_x": 0, "origin_y": 0, "rotation_deg": 0, "tolerance_mm": .3, "assembly": assembly}
        result = check_geometry(pcb, panel, config)
        original = copy.deepcopy((pcb, panel, config, result))
        with tempfile.TemporaryDirectory() as tmp:
            paths = export_report(tmp, pcb, panel, config, result)
            content = Path(paths["json"]).read_text("utf-8")
            document = Path(paths["html"]).read_text("utf-8")
        payload = json.loads(content)
        self.assertEqual(payload["result"], result)
        self.assertEqual(check_geometry(payload["pcb"], payload["panel"], payload["config"]), result)
        self.assertEqual((pcb, panel, config, result), original)
        for url in urls:
            self.assertIn(url, content)
            self.assertIn(html.escape(url), document)

    def test_custom_assembly_private_paths_are_sanitized_without_mutating_geometry(self):
        from test_assembly import fixture
        pcb_components, _, assembly = fixture()
        panel = read_dxf(ROOT / "samples" / "panels" / "normal.dxf")
        pcb = {"pcb_id": "analytical-private-provenance", "outline": [[0,0],[60,0],[60,40],[0,40],[0,0]],
               "components": pcb_components["components"],
               "holes": [{"id": h["layer"], "name": h["layer"], "x": h["x"], "y": h["y"],
                          "diameter": h["diameter"]} for h in panel["holes"]]}
        source = assembly["component_profiles"]["J1"]["source"]
        source.update(title=r"尺寸依据 D:\客户项目\privatepaths\connector.step",
                      notes=r"\\customer-server\privatepaths\规格书.pdf",
                      extra={r"D:\客户项目\privatepaths\key": "sensitive-key-value",
                             "nested": ["file:///D:/privatepaths/model.stl", "/private/privatepaths/data.json"],
                             "draft": r"spec-D:\privatepaths\private.xlsx",
                             "embedded_drive": r"refC:\privatepaths\component.pdf",
                             "embedded_unix": "说明 /opt/privatepaths/plate.stl",
                             "drive_after_url": r"https://public.example/spec.pdf (refD:\privatepaths\file)",
                             "embed_key": {r"STEPfileZ:\privatepaths\key": "sensitive-key-value"},
                             "local_notes": "来源 /home/privatepaths/drawing.pdf",
                             "server_ref": r"本机 \\customer-server\privatepaths\c.pdf",
                             r"spec-D:\privatepaths\key": "sensitive-key-value",
                             "来源 /tmp/privatepaths/key": "sensitive-key-value",
                             "//customer-server/privatepaths/key": "sensitive-key-value",
                             "relative_sample": "samples/assembly/original.json", "sha256": "a"*64})
        pcb["components"][0]["extra"] = {r"\\server\privatepaths\key": "private-component-key"}
        panel["holes"][0]["extra"] = {"drawing": "D:/privatepaths/plate.dxf"}
        assembly["source_files"] = {"original.json": "b"*64, "side.dxf": "c"*64,
                                    r"D:\客户项目\privatepaths\old.json": "d"*64}
        config = {"area_id": panel["areas"][0]["id"], "pairs": {h["layer"]: h["id"] for h in panel["holes"]},
                  "origin_x": 0, "origin_y": 0, "rotation_deg": 0, "tolerance_mm": .3, "assembly": assembly,
                  "extra": {"unc": "//server/privatepaths/source.json"}}
        result = check_geometry(pcb, panel, config)
        original = copy.deepcopy((pcb, panel, config, result))
        with tempfile.TemporaryDirectory() as tmp:
            paths = export_report(tmp, pcb, panel, config, result,
                                  {"assembly_json": "D:/privatepaths/assembly.json"})
            content = Path(paths["json"]).read_text("utf-8")
            document = Path(paths["html"]).read_text("utf-8")
        for text in (content, document):
            for private in ("privatepaths", "客户项目", "customer-server", "sensitive-key-value", "private-component-key"):
                self.assertNotIn(private, text)
        payload = json.loads(content)
        self.assertEqual(check_geometry(payload["pcb"], payload["panel"], payload["config"]), payload["result"])
        self.assertEqual((pcb, panel, config, result), original)
        self.assertEqual(payload["pcb"]["outline"], pcb["outline"])
        self.assertEqual(payload["config"]["assembly"]["stack"], assembly["stack"])
        self.assertEqual(payload["config"]["assembly"]["walls"], assembly["walls"])
        for clean, before in zip(payload["result"]["assembly"]["height_rows"], result["assembly"]["height_rows"]):
            for key in ("z_min_mm", "z_max_mm", "clearance_mm", "max_height_mm", "status", "passed"):
                self.assertEqual(clean[key], before[key])
        safe_source = payload["config"]["assembly"]["component_profiles"]["J1"]["source"]
        self.assertEqual(safe_source["extra"]["relative_sample"], "samples/assembly/original.json")
        self.assertEqual(safe_source["extra"]["sha256"], "a"*64)
        self.assertEqual(payload["sources"]["assembly_json"]["files"], {"original.json":"b"*64, "side.dxf":"c"*64})

    def test_component_report_recomputes_and_shows_incomplete_height(self):
        from test_assembly import fixture
        pcb_components, _, assembly = fixture()
        panel = read_dxf(ROOT / "samples" / "panels" / "normal.dxf")
        pcb = {"pcb_id": "analytical-test-only", "outline": [[0,0],[60,0],[60,40],[0,40],[0,0]],
               "components": pcb_components["components"],
               "holes": [{"id": h["layer"], "name": h["layer"], "x": h["x"], "y": h["y"],
                          "diameter": h["diameter"]} for h in panel["holes"]]}
        assembly["component_profiles"]["C4"]["max_height_mm"] = None
        config = {"area_id": panel["areas"][0]["id"], "pairs": {h["layer"]: h["id"] for h in panel["holes"]},
                  "origin_x": 0, "origin_y": 0, "rotation_deg": 0, "tolerance_mm": .3, "assembly": assembly}
        result = check_geometry(pcb, panel, config)
        with tempfile.TemporaryDirectory() as tmp:
            paths = export_report(tmp, pcb, panel, config, result)
            payload = json.loads(Path(paths["json"]).read_text("utf-8"))
            self.assertEqual(check_geometry(payload["pcb"], payload["panel"], payload["config"]), result)
            self.assertEqual(payload["result"]["status"], "incomplete")
            document = Path(paths["html"]).read_text("utf-8")
            for text in ("信息不完整", "安装包络高", "侧板接口开孔", "机械输入依据", "max_height_mm"):
                self.assertIn(text, document)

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
