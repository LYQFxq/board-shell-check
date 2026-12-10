"""Candidate-audit semantic regressions; no candidate program is executed."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("candidate_auditor", ROOT / "scripts" / "audit_candidate.py")
auditor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auditor)

SYSTEM_LIBRARY_UUID = "0819f05c4eef4c71" + "ace90d822a990e87"


class CandidateAuditTests(unittest.TestCase):
    def audit_files(self, files):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, "utf-8")
            return auditor.audit(root, root / "audit.json")

    def test_system_library_binding_is_not_an_account(self):
        data = {"format": "folder", "owner_uuid": "", "creator_uuid": None, "modifier_uuid": "",
                "profile": {"owner": {"uuid": ""}, "libraryUuid": SYSTEM_LIBRARY_UUID},
                "footprint": {"libraryUuid": SYSTEM_LIBRARY_UUID, "uuid": "required-footprint"}}
        result = self.audit_files({"samples/example/project.eprj3": json.dumps(data)})
        self.assertEqual(result["status"], "pass", result["findings"])

    def test_owner_creator_modifier_and_profile_owner_are_semantic_blockers(self):
        for data in ({"owner_uuid": "nonempty-owner"}, {"creator_uuid": "nonempty-creator"},
                     {"modifier_uuid": SYSTEM_LIBRARY_UUID}, {"profile": {"owner": {"uuid": "nonempty-owner"}}}):
            result = self.audit_files({"samples/example/project.eprj3": json.dumps(data)})
            owners = [item for item in result["findings"] if item["rule"] == "native-owner-metadata"]
            self.assertEqual(len(owners), 1)
            self.assertNotIn("nonempty-owner", json.dumps(owners))

    def test_jsonl_dochead_and_all_local_source_library_types_are_scanned(self):
        for suffix in (".epcb2", ".esch2", ".efoo", ".efoo2", ".esym", ".esym2", ".edev", ".edev2", ".edevice"):
            content = json.dumps({"type": "DOCHEAD", "ticket": 1}) + "||" + json.dumps({
                "docType": "FOOTPRINT", "creator_uuid": "private-owner", "libraryUuid": SYSTEM_LIBRARY_UUID}) + "|\n"
            result = self.audit_files({"samples/example/library/item" + suffix: content})
            owners = [item for item in result["findings"] if item["rule"] == "native-owner-metadata"]
            self.assertEqual(len(owners), 1, suffix)
            self.assertEqual(owners[0]["line"], 1)

    def test_malformed_native_metadata_cannot_pass(self):
        result = self.audit_files({"samples/example/footprint/bad.efoo": "not native json"})
        self.assertFalse(result["scan_complete"])
        self.assertTrue(any(item["rule"] == "native-metadata-unreadable" for item in result["findings"]))

    def test_valid_native_tombstone_has_no_owner_payload(self):
        result = self.audit_files({"samples/example/pcb/board.epcb2":
            json.dumps({"type": "RULE_SELECTOR", "ticket": 1, "id": "rule"}) + "|||\n"})
        self.assertEqual(result["status"], "pass", result["findings"])

    def test_only_real_same_directory_test_modules_are_allowed(self):
        result = self.audit_files({
            "tests/test_report.py": "from test_assembly import fixture\n",
            "tests/test_assembly.py": "def fixture():\n    return None\n",
        })
        self.assertEqual(result["status"], "pass", result["findings"])
        record = next(item for item in result["dependency_inventory"]["python_imports"] if item["module"] == "test_assembly")
        self.assertEqual(record["classification"], "test-local")
        for files in ({"tests/test_report.py": "from test_absent import fixture\n"},
                      {"tests/test_report.py": "import requests\n"},
                      {"src/main.py": "from test_assembly import fixture\n", "src/test_assembly.py": "pass\n"}):
            failed = self.audit_files(files)
            self.assertTrue(any(item["rule"] == "python-dependency-whitelist" for item in failed["findings"]))

    def test_old_module_private_path_and_remote_rules_remain_active(self):
        result = self.audit_files({
            "src/main.py": "import win32com\n",
            ".git/config": '[remote "origin"]\nurl = https://example.invalid/repository.git\n',
            "sample.txt": auditor.PRIVATE_PROJECT_PATH + "/retained-file\n",
        })
        rules = {item["rule"] for item in result["findings"]}
        self.assertIn("python-dependency-whitelist", rules)
        self.assertIn("private-source-path", rules)
        self.assertIn("git-remote-configuration", rules)


if __name__ == "__main__":
    unittest.main()
