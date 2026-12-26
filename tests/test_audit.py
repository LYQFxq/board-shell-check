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

    def test_windows_platform_pins_are_limited_to_verified_x64_builds(self):
        self.assertEqual(auditor.WINDOWS_PLATFORM_HELPERS, {
            "1a105311a5ed88a31472b141b4b6daa388a1cd359fe705d9a7a4aba793c5749f",
            "a980f1e7a29842bd946863fc2693fbeb555a9dc0f9e1630dfed9a2fcdef3ece2",
        })

    def test_windows_platform_helper_requires_approved_bytes_and_packaged_location(self):
        from unittest.mock import patch
        import hashlib
        content = "mock bytes for module-level verification"
        with patch.dict(auditor.__dict__, {"WINDOWS_PLATFORM_HELPERS": {hashlib.sha256(content.encode()).hexdigest()}}):
            valid = self.audit_files({"_internal/_wmi.pyd": content})
            self.assertEqual(valid["status"], "pass", valid["findings"])
            for case in ({"_internal/_wmi.pyd": content+"X"}, {"_internal/_WMI.PYD": content+"X"}, {"_wmi.pyd": content},
                         {"_internal/_wmi.x64.pyd":content}, {"_internal/private_addon.pyd":content}):
                failure = self.audit_files(case)
                self.assertTrue(any(f["rule"] == "unknown-python-extension" for f in failure["findings"]),case)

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

    def test_new_project_helpers_must_resolve_in_the_source_tree_only(self):
        files={"src/board_shell/__init__.py":"", "tests/test_any.py":"import validate_flow_v040\n",
               "scripts/validate_flow_v040.py":"def check(): return True\n"}
        result=self.audit_files(files)
        self.assertEqual(result["status"],"pass",result["findings"])
        for case in ({**files,"src/other.py":"import validate_flow_v040\n"},
                     {k:v for k,v in files.items() if not k.startswith("scripts/")},
                     {**files,"scripts/other.py":"import unknown_helper\n","scripts/unknown_helper.py":""}):
            self.assertIn("python-dependency-whitelist",{f["rule"] for f in self.audit_files(case)["findings"]})

    def test_icon_validation_tools_need_declaration_and_must_never_enter_runtime(self):
        name="scripts/verify_exe_icon_resources_v040.py"
        tools="import pefile\nfrom PIL import Image\n"
        files={"src/board_shell/__init__.py":"",name:tools,
               "requirements-build.txt":"Pillow==12.0.0\npefile==2024.8.26\n"}
        good=self.audit_files(files)
        self.assertEqual(good["status"],"pass",good["findings"])
        self.assertEqual([r["classification"] for r in good["dependency_inventory"]["python_imports"]],
                         ["verification-tool"]*2)
        for changed in ({"src/board_shell/ui.py":tools}, {"scripts/other.py":tools},
                        {"requirements-build.txt":"pefile==2024.8.26\n"},
                        {"requirements-build.txt":"Pillow==0.1.0\npefile==2024.8.26\n"},
                        {name:tools+"import requests\n"}):
            issues=self.audit_files({**files,**changed})["findings"]
            self.assertTrue(any(r["rule"]=="python-dependency-whitelist" for r in issues))

    def test_detect_personal_workspace_on_another_drive_without_embedding_real_names(self):
        for suffix in ("Users/ExampleUser/Documents/file.json", "Codex数据/新聊天项目/xx/file.py",
                       "Codex数据/项目/Example/path.txt", "xwechat_files/id/temp/xx.png"):
            candidate="Z:"+"/"+suffix
            for path in (candidate, candidate.replace("/","\\"),candidate.replace("/","\\\\")):
                issues=self.audit_files({"report.json":path})["findings"]
                self.assertIn("private-source-path",{item["rule"] for item in issues},path)
        self.assertEqual(self.audit_files({"说明.md":"E:"+"/电脑软件/lceda-pro/lceda-pro.exe"})["status"],"pass")


if __name__ == "__main__":
    unittest.main()
