"""Fail-closed adapter contract tests; these do not replace native CLI runs."""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from board_shell.core import ValidationError
from board_shell.eda import _validate_geometry_payload, _snapshot_project, project_matches_snapshot


def payload():
    return {
        "component_count": 1,
        "components": [{"id": "component-1", "ref": "J1", "x": 10, "y": 20, "rotation": 90,
            "layer": 1, "footprint_id": "local-footprint", "pins": [{"id": "component-1-pad-1",
                "pad_number": "1", "net": "VCC", "x": 10, "y": 21, "metallized": True,
                "hole_type": "ROUND", "diameter": 1}], "coverage": {"status": "complete", "pad_count": 1}}],
        "holes": [{"id": "H1", "name": "H1", "x": 5, "y": 5, "diameter": 3.2,
            "origin": "standalone", "source_kind": "pad", "metallized": False,
            "component_id": None, "pad_number": "H1", "local_id": "H1", "source_method": "pad-api"},
            {"id": "fp-pad:component-1:pad-1", "name": "J1.1", "x": 10, "y": 21, "diameter": 1,
            "origin": "footprint", "source_kind": "pad", "metallized": True,
            "component_id": "component-1", "component_ref": "J1", "footprint_id": "local-footprint",
            "pad_number": "1", "local_id": "pad-1", "source_method": "component-pins+local-source"}],
        "coverage": {"status": "complete", "missing": [], "component_total": 1,
            "component_scanned": 1, "round_hole_candidate_count": 2},
        "footprint_sources": [{"footprint_id": "local-footprint", "document_source": "native-test-source"}],
        "default_selected_hole_ids": ["H1"],
    }


class ComponentsContractTests(unittest.TestCase):
    def test_returns_provenance_and_fingerprint_without_raw_library_source(self):
        result = _validate_geometry_payload(payload())
        self.assertEqual(result["hole_scope"], "explicit-round-hole-candidates")
        self.assertEqual(result["default_selected_hole_ids"], ["H1"])
        self.assertEqual(result["components"][0]["pins"][0]["net"], "VCC")
        self.assertNotIn("footprint_sources", result)
        self.assertEqual(result["footprint_source_hashes"], {
            "local-footprint": hashlib.sha256(b"native-test-source").hexdigest()})

    def test_rejects_missing_or_incomplete_coverage(self):
        for change in (lambda p: p.pop("coverage"), lambda p: p["coverage"].update(status="partial"),
                       lambda p: p["coverage"].update(missing=["J1"]),
                       lambda p: p["coverage"].update(component_scanned=0)):
            data = payload(); change(data)
            with self.assertRaises(ValidationError):
                _validate_geometry_payload(data)

    def test_never_defaults_electronic_pth_to_installation_hole(self):
        data = payload(); data["default_selected_hole_ids"].append(data["holes"][1]["id"])
        with self.assertRaisesRegex(ValidationError, "不能被自动当作安装孔"):
            _validate_geometry_payload(data)

    def test_rejects_missing_component_or_pad_fields(self):
        changes = [lambda p: p["components"][0].pop("footprint_id"),
                   lambda p: p["components"][0]["pins"][0].pop("net"),
                   lambda p: p["components"][0]["pins"][0].update(metallized=None),
                   lambda p: p["holes"][1].update(component_id="absent"),
                   lambda p: p.update(footprint_sources=[])]
        for change in changes:
            data = payload(); change(data)
            with self.assertRaises(ValidationError):
                _validate_geometry_payload(data)

    def test_rejects_duplicate_refs_and_invalid_candidate_numbers(self):
        data = payload(); data["components"].append(copy.deepcopy(data["components"][0])); data["component_count"] = 2
        with self.assertRaisesRegex(ValidationError, "位号重复"):
            _validate_geometry_payload(data)
        for value in (float("nan"), float("inf"), -1):
            data = payload(); data["holes"][1]["diameter"] = value
            with self.assertRaises(ValidationError):
                _validate_geometry_payload(data)

    def test_native_snapshot_includes_and_guards_local_footprint_symbol_device_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "source" / "sample.eprj3"
            project.parent.mkdir()
            project.write_text(json.dumps({"format": "folder", "profile": {"pcbs": {"board": {}}}}), "utf-8")
            for folder, name in (("pcb", "board.epcb2"), ("footprint", "fp.efoo"),
                                 ("symbol", "symbol.esym"), ("device", "device.json")):
                (project.parent / folder).mkdir()
                (project.parent / folder / name).write_text(folder, "utf-8")
            run = root / "run"; run.mkdir()
            snapshot, _, _ = _snapshot_project(project, run)
            self.assertEqual((snapshot.parent / "footprint" / "fp.efoo").read_text("utf-8"), "footprint")
            from board_shell.eda import _file_hashes
            record = {"source_files": _file_hashes(snapshot)}
            self.assertTrue(project_matches_snapshot(project, record))
            (project.parent / "footprint" / "fp.efoo").write_text("changed-footprint", "utf-8")
            self.assertFalse(project_matches_snapshot(project, record))


if __name__ == "__main__":
    unittest.main()
