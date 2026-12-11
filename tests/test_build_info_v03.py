"""Read-only build-fingerprint schema test; never builds or runs an EXE."""
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("v03_build_info_schema_under_test",ROOT/"scripts/write_build_info_v03.py")
writer=importlib.util.module_from_spec(spec)
spec.loader.exec_module(writer)


class BuildInfoSchemaTests(unittest.TestCase):
    def test_application_entry_and_noncode_build_inputs_are_separate(self):
        record=writer.source_fingerprints(ROOT)
        self.assertEqual(writer.VERSION,"0.3.1")
        self.assertTrue(record["application_source_files"])
        self.assertTrue(all(key.startswith("src/") and Path(key).suffix in {".py",".js"} for key in record["application_source_files"]))
        self.assertNotIn("run.py",record["application_source_files"])
        self.assertNotIn("BoardShell.spec",record["application_source_files"])
        self.assertNotIn("assets/workbench.ico",record["application_source_files"])
        self.assertEqual(record["entry_sha256"],writer.sha(ROOT/"run.py"))
        self.assertEqual(record["build_inputs"],{name:writer.sha(ROOT/name) for name in ("BoardShell.spec","assets/workbench.ico","assets/BoardShell.manifest")})


if __name__=="__main__":unittest.main()
