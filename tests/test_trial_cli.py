"""Exercise the same application command used by the portable Windows CLI."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class TrialCommands(unittest.TestCase):
    def cli(self,*args):
        return subprocess.run([sys.executable,"-B","-X","utf8","run.py","trial",*args],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, encoding="utf-8", timeout=40)

    def test_marked_subset_and_input_protection(self):
        with TemporaryDirectory() as d:
            folder = Path(d)/"立板"
            src = ["--stl","samples/cohousing/front-tray.stl","--units","mm"]
            args = ["upright",*src,"--select","P1","P2","--output",str(folder)]
            p = self.cli(*args)
            self.assertEqual(p.returncode,0,p.stderr)
            self.assertEqual(json.loads(p.stdout)["selected"], ["P1","P2"])
            self.assertTrue((folder/"upright-strip.stl").is_file())
            self.assertNotEqual(self.cli(*args).returncode,0)
            self.assertNotEqual(self.cli("scan",*src[:2]).returncode,0)
            self.assertNotEqual(self.cli("crop",*src,"--box","22","22","-1.5","25","30","32",
                                         "--output",str(Path(d)/"bad")).returncode,0)
            self.assertEqual(self.cli("replay",*src,"--record",str(folder/"trial.json")).returncode,0)
