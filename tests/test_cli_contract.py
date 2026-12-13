"""CLI input errors must not open EDA or fall back to the desktop GUI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CommandLineTests(unittest.TestCase):
    def invoke(self, *args):
        return subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "run.py"), *map(str, args)],
                              capture_output=True, encoding="utf-8", timeout=15, cwd=ROOT)

    def test_incomplete_project_arguments_fail_before_reading_project(self):
        proc = self.invoke("--project", "absent.eprj3", "--dxf", "plate.dxf", "--cli", "absent.exe")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("--config", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_stale_inline_assembly_and_wrong_mode_fail_before_reading_project(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            config = root / "check.json"
            for values, term in (({"assembly": {"schema":"outdated"}}, "--assembly"),
                                 ({"mechanical_input": None}, "mechanical_input"),
                                 ({"mechanical_input":{"mode":"stl"}}, "DXF")):
                config.write_text(json.dumps(values), "utf-8")
                proc = self.invoke("--project", "absent.eprj3", "--pcb", "sample",
                                   "--dxf", ROOT / "samples/panels/normal.dxf", "--config", config,
                                   "--output", root / "out", "--cli", "absent.exe")
                self.assertEqual(proc.returncode, 2)
                self.assertIn(term, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertFalse((root / "out").exists())

    def test_read_only_stl_inspection_is_explicit_and_finite(self):
        args = ("--stl", ROOT / "samples/stl-original/normal-binary.stl",
                "--stl-units", "mm", "--section-axis", "z", "--section-mm")
        trial = self.invoke(*args, "-1.5")
        self.assertEqual(trial.returncode, 0, trial.stderr)
        self.assertEqual(json.loads(trial.stdout)["status"], "read-not-checked")
        bad = self.invoke(*args, "nan")
        self.assertEqual(bad.returncode, 2)
        self.assertNotIn("Traceback", bad.stderr)
