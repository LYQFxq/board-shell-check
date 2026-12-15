"""Exercise the same entry points a packaged user can run."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class ServiceCommand(unittest.TestCase):
    def launch(self,*args,ok=True):
        p=subprocess.run([sys.executable,"-B","-X","utf8",str(ROOT/"run.py"),"service",*map(str,args)],
                         cwd=ROOT,capture_output=True,encoding="utf8",timeout=150)
        if not ok:
            self.assertNotEqual(p.returncode,0)
            self.assertNotIn("Traceback",p.stderr)
            return p.stderr
        self.assertEqual(p.returncode,0,p.stderr)
        return json.loads(p.stdout)

    def test_desktop_self_test_requires_a_new_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=subprocess.run([sys.executable,"-B","-X","utf8",str(ROOT/"run.py"),
                              "--service-self-test",tmp],cwd=ROOT,capture_output=True,encoding="utf8",timeout=40)
            self.assertNotEqual(p.returncode,0)
            self.assertIn("输出目录已存在",p.stderr)
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_projection_only_without_files_and_full_replay(self):
        raw=["check","--stl","samples/curved/palm.stl","--units","mm","--boxes","samples/curved/palm.json",
             "--direction=+X","--ref","侧键 SW1"]
        res=self.launch(*raw)
        self.assertEqual(res["axes"],"YZ")
        self.assertEqual(len(res["rows"]),2)
        self.launch(*raw,"--kind","tool",ok=False)
        with tempfile.TemporaryDirectory() as dest:
            out=Path(dest)/"out"
            opt=["--workspace",Path(dest)/"work"]
            job=self.launch(*raw,*opt,"--output",out)
            self.assertFalse(job["opened"])
            r=self.launch("replay","--stl","samples/curved/palm.stl","--record",out/"service.json",*opt)
            self.assertEqual(r,job)
            self.launch(*raw,*opt,"--output",out,ok=False)
            self.launch("replay","--stl","samples/curved/dome.stl","--record",out/"service.json",*opt,ok=False)
