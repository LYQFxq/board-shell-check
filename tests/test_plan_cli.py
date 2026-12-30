"""CLI and desktop must select and verify identical local artifacts."""
from pathlib import Path
import json
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]


class PlanCommand(unittest.TestCase):
    def setUp(self):
        space = TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.root = Path(space.name)

    def cli(self, rc, *args):
        p = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT/"run.py"), "plan",
                            *map(str, args)], cwd=self.root, capture_output=True,
                           encoding="utf8", timeout=30)
        self.assertEqual(p.returncode, rc, (p.stderr, p.stdout))
        self.assertNotIn("Traceback", p.stderr)
        return json.loads(p.stdout) if rc != 2 else p.stderr

    def test_compare_check_and_retry_different_workloads(self):
        folder = self.root/"留余量"
        r = self.cli(0, "--demo", "--output", folder)
        self.assertEqual(r["status"], "trial_only")
        self.assertEqual(r["selected"], "margin")
        self.assertEqual(r, self.cli(0, "--check", folder))
        self.cli(2, "--demo", "--output", folder)
        hot = self.cli(3, "--demo", "--power", 36, "--output", "hot")
        self.assertEqual(hot["blockers"], ["airflow"])
        self.assertEqual(hot, self.cli(3, "--check", "hot"))
        sealed = self.cli(4, "--demo", "--sealed", "--output", "sealed")
        self.assertIn("sealed_test", sealed["missing"])
        locked = self.cli(3, "--demo", "--lock", "--output", "locked")
        self.assertEqual(locked["positions"]["tested"], 1)
        self.assertIn("travel", locked["blockers"])
        target = self.cli(0, "--record", folder/"原始预检.json", "--move", "S2", "down", 3.5,
                          "--other-height", "16.6", "--goal", "cooling", "--output", "custom")
        self.assertEqual(target["positions"]["tested"], 71)
        self.assertEqual(target["selected"], "cooling")
        self.assertNotEqual(target["identity"], r["identity"])

    def test_no_unasked_motion_and_no_invalid_export(self):
        for args in (["--demo", "--move", "S2", "all", 0],
                     ["--demo", "--move", "S1", "up", "nan"],
                     ["--demo", "--lock", "--move", "S1", "left", 1],
                     ["--demo", "--sealed", "--flow", 4], ["--check", "."]):
            self.cli(2, *args, "--output", "bad")
            self.assertFalse((self.root/"bad").exists())
        demo = ROOT/"samples"/"hesun-mcp"/"B.json"
        item = self.cli(3, "--record", demo, "--output", "partial")
        self.assertIn("dimensions", item["missing"])
        self.assertEqual(item["positions"]["tested"], 1)
        self.assertFalse(item["choices"])
        self.assertFalse(list((self.root/"partial").glob("*.stl")))
