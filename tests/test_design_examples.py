"""Tests the portable, editable release examples from the actual digital twin."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from board_shell.design_project import open_project
from board_shell.layout_project import assess
from board_shell.layout_reuse import output_allowed


class Examples(unittest.TestCase):
    def test_package_cases_are_self_contained_and_distinguish_thermal_from_assembly(self):
        with tempfile.TemporaryDirectory() as folder:
            export=Path(folder)/"新设计"
            cmd=[sys.executable,"-B","-I","-X","utf8",str(ROOT/"experiments/wiring/build.py"),
                 "--projects",str(export)]
            p=subprocess.run(cmd,capture_output=True,encoding="utf8",timeout=360)
            self.assertEqual(p.returncode,0,p.stderr[-680:])
            scenarios={p.name.split("-")[0]:p for p in export.glob("*.bscproj")}
            self.assertEqual(set(scenarios),{"A00","A01","A02","A03","C00","C01","C02","C03","C04",
                                              "T01","T02","T03","T04"})
            data=json.loads((export/"cases.json").read_text("utf8"))
            for name,path in scenarios.items():
                with self.subTest(case=name),open_project(path) as doc:
                    self.assertEqual(doc.scene["kind"],"dual")
                    result=assess(doc.scene,doc.plan)
                    want=name in {"A00","A01","C00","C03","T01","T02","T03"}
                    self.assertEqual(output_allowed(result),want)
                    self.assertTrue(result["reuse"]["rules"]["required"])
                    self.assertEqual(data[name]["drawings"],want)
                    if name[0]=="T":
                        thermal=result["cooling"]["thermal"]
                        self.assertEqual(thermal["status"],"short" if name in ("T02","T04") else "estimate")
                        self.assertEqual(len(thermal["cases"]),2)
                    else:self.assertEqual(len(result["reuse"]["rows"]),13)
                    if name=="A02":
                        self.assertTrue(result["passed"])
                        self.assertEqual(result["reuse"]["blocking"],1)
                    if name=="C03":
                        self.assertTrue(any(i["service_changed"] for i in result["impact"]))
                    if name=="T04":
                        self.assertFalse(result["passed"])
                        self.assertEqual(result["reuse"]["blocking"],1)
            self.assertFalse([p for p in export.iterdir() if p.is_dir()])
            before=(export/"cases.json").read_bytes()
            self.assertNotEqual(subprocess.run(cmd,capture_output=True,timeout=90).returncode,0)
            self.assertEqual((export/"cases.json").read_bytes(),before)
