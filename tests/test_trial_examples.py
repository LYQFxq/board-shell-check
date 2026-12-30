"""Check the exact files a reviewer gets, including what must not be offered."""
from base64 import b64decode
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]


class TrialExamples(unittest.TestCase):
    def test_repeatable_safe_package_with_nine_independent_reports(self):
        from board_shell.plan_pack import replay_plan
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            def build(name):
                return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                                       ROOT/"scripts/build_trial_examples.py", "--output", name],
                                      cwd=base, capture_output=True, timeout=120)
            first = base/"试装.zip"
            result = build(first)
            self.assertEqual(result.returncode, 0, result.stderr)
            original = first.read_bytes()
            self.assertNotEqual(build(first).returncode, 0)
            self.assertEqual(first.read_bytes(), original)
            self.assertEqual(build("repeat.zip").returncode, 0)
            self.assertEqual((base/"repeat.zip").read_bytes(), original)
            with ZipFile(first) as z:
                self.assertIsNone(z.testzip())
                names = z.namelist()
                self.assertEqual(len(names), len(set(n.casefold() for n in names)))
                self.assertEqual(len(names), 46)
                self.assertEqual(sum(n.endswith(".stl") for n in names), 9)
                self.assertEqual(sum(n.endswith(".csv") for n in names), 3)
                self.assertEqual(sum(n.endswith("/plan.json") for n in names), 9)
                for n in names:
                    self.assertFalse(n.startswith("/") or ":" in n or "\\" in n or ".." in n.split("/"))
                    self.assertIn(Path(n).suffix, {".html", ".json", ".stl", ".csv"})
                home = z.read("先看这里.html").decode("utf-8")
                self.assertNotIn("@@", home)
                self.assertNotIn("file:", home)
                self.assertNotIn("http://localhost", home)
                self.assertNotIn("fetch(", home)
                data = json.loads(home.split("const data=", 1)[1].split(";\n", 1)[0])
                self.assertEqual((data["head"], data["offset"], data["extra"]), (5.7, .25, .2))
                self.assertEqual(len(data["marks"]), 4)
                self.assertEqual((data["heat"]["power_w"], data["heat"]["rise_k"],
                                  data["heat"]["measured_m3h"]), (18, 10, 6))
                self.assertEqual(round(data["hot"]["margin_m3h"], 3), -4.725)
                z.extractall(base/"copy")
            root = base/"copy"/"试装样例"
            seen = set()
            for goal, label in (("minimal", "少改动"), ("margin", "留余量"), ("cooling", "散热片空间")):
                row = data["cases"][goal]
                self.assertEqual(row["name"], label)
                self.assertEqual(round(row["move"]["before_gap_mm"], 3), -2.033)
                self.assertEqual(round(row["item"]["weakest_mm"], 3),
                                 {"minimal": .001, "margin": 1.413, "cooling": .1}[goal])
                for heat, status in (("18W", "trial_only"), ("36W", "blocked"), ("密闭", "measure")):
                    with self.subTest(goal=goal, heat=heat):
                        folder = root/label/heat
                        report = replay_plan(folder)
                        self.assertEqual(report["selected"], goal)
                        self.assertEqual(row["ids"][heat], report["identity"])
                        self.assertNotIn(report["identity"], seen)
                        seen.add(report["identity"])
                        self.assertEqual(report["status"], status)
                        self.assertFalse(report["production_ready"] or report["thermal_verified"])
                        trial = heat == "18W"
                        self.assertIs(report["can_export_gauge"], trial)
                        self.assertEqual((folder/"待测记录.csv").exists(), trial)
                        self.assertEqual((folder/"支点纸样.html").exists(), trial)
                        self.assertEqual(len(list(folder.glob("*.stl"))), 3 if trial else 0)
                        chosen = next(item for item in report["choices"] if item["goal"] == goal)
                        self.assertEqual(row["item"], chosen)
                        if trial:
                            self.assertEqual(row["move"], report["changes_review"]["moved"][0])
                            self.assertEqual(set(row["downloads"]), {"support-map.stl", "spacer-gauge.stl",
                                                                     "stack-gauge.stl", "待测记录.csv"})
                            for name, blob in row["downloads"].items():
                                self.assertEqual(b64decode(blob, validate=True), (folder/name).read_bytes())
                            self.assertEqual(data["heat"], report["heat"]["nominal"])
                            sheet = (folder/"待测记录.csv").read_text("utf-8-sig").splitlines()
                            self.assertEqual(len(sheet), 7)
                            for i, line in enumerate(sheet[1:]):
                                self.assertEqual(line.split(","), [report["identity"], "AB"[i//3],
                                                                  str(1+i%3)] + [""]*13)
                        elif heat == "36W":
                            self.assertEqual(data["hot"], report["heat"]["nominal"])
                            self.assertEqual(report["blockers"], ["airflow"])
                        else:
                            self.assertEqual(report["missing"], ["sealed_test"])
                            self.assertIsNone(report["heat"]["nominal"])
