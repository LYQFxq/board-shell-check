"""Standalone STL CLI and stale mechanical presets, without invoking the EDA host."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
STL = ROOT / "samples/stl-original/normal-binary.stl"
RUNNER = ROOT / "run.py"


class SectionContract(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.folder = self.base/"测试 结果"
        self.config = self.base/"pair.json"
        self.target = self.folder/"STL截面读取.json"
        self.args = ("--stl",STL,"--stl-units","mm","--section-axis","z","--section-mm","-1.5")

    def invoke(self, *args):
        return subprocess.run([sys.executable, "-B", "-X", "utf8", str(RUNNER), *map(str,args),
                               "--output",str(self.folder)], capture_output=True,
                              encoding="utf-8", timeout=30, cwd=ROOT)

    def test_existing_unrelated_document_survives_standalone_inspection(self):
        self.folder.mkdir()
        self.target.write_bytes(b'{"note":"do not overwrite"}')
        result=self.invoke(*self.args)
        self.assertEqual(self.target.read_bytes(),b'{"note":"do not overwrite"}')
        self.assertEqual(result.returncode,2)
        self.assertIn("已有",result.stderr)
        self.assertNotIn("Traceback",result.stderr)
        self.assertEqual(list(self.folder.iterdir()),[self.target])

    def test_exact_standalone_rerun_is_idempotent_but_a_different_section_keeps_prior_data(self):
        first=self.invoke(*self.args)
        self.assertEqual(first.returncode,0,first.stderr)
        original=self.target.read_bytes()
        self.assertEqual(json.loads(original),json.loads(first.stdout))
        self.assertEqual(json.loads(original)["status"],"read-not-checked")
        second=self.invoke(*self.args)
        self.assertEqual(second.returncode,0,second.stderr)
        self.assertEqual(json.loads(first.stdout),json.loads(second.stdout))
        different=self.invoke(*self.args[:-1],"-1")
        self.assertEqual(different.returncode,2)
        self.assertIn("已有",different.stderr)
        self.assertEqual(original,self.target.read_bytes())
        self.assertEqual(list(self.folder.iterdir()),[self.target])

    def test_stale_section_and_mesh_identity_rejected_before_native_reader(self):
        for key, given in (("mode","dxf"),("axis","x"),("level_mm",-2),("source_sha256","b"*64)):
            with self.subTest(key=key):
                self.config.write_text(json.dumps({"mechanical_input":{key:given}}),"utf-8")
                result=self.invoke(*self.args,"--project","absent.eprj3","--cli","absent.exe",
                                   "--pcb","PCB1","--config",self.config)
                self.assertEqual(result.returncode,2)
                self.assertIn(f"配置的 {key} 不一致",result.stderr)
                self.assertNotIn("Traceback",result.stderr)
                self.assertFalse(self.folder.exists())

    def test_stl_accuracy_option_cannot_be_silently_applied_to_dxf(self):
        self.config.write_text("{}","utf-8")
        result=self.invoke("--max-chord-error-mm","0.01","--project","absent.eprj3","--pcb","PCB1",
                           "--dxf",ROOT/"samples/panels/normal.dxf","--config",self.config,"--cli","absent.exe")
        self.assertEqual(result.returncode,2)
        self.assertIn("需同时指定 --stl",result.stderr)
        self.assertFalse(self.folder.exists())
