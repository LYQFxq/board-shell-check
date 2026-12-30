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
    def test_same_centres_do_not_imply_same_clearance(self):
        """An order-only edit stays clear. A wider opening consumes the reserve."""
        from dataclasses import replace
        from math import hypot
        from board_shell.assembly_choices import demo_job
        from board_shell.mcp_tools import Files, invoke
        from board_shell.reuse_sheet import save_job

        job, _, _ = demo_job()
        s1, s2 = job.spots
        job = replace(job, spots=(s1, replace(s2, y=31.75)))
        plate = job.plate
        self.assertEqual(len(plate.holes), 4)
        reordered = replace(plate, outline=plate.outline[2:] + plate.outline[:2],
                            holes=plate.holes[::-1], marks=plate.marks[::-1])
        # u is a half-size. Extend both edges of J2.1 by 0.05 mm.
        wider = replace(plate, marks=tuple(replace(m, u=m.u + .05) if m.ref == "J2.1" else m
                                           for m in plate.marks))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            files = Files(base/"examples", base)
            for label, p in (("原记录", plate), ("重排", reordered), ("加宽", wider)):
                save_job(replace(job, plate=p), base/(label + ".json"))

            def snapshot():
                return {p.name: p.read_bytes() for p in base.iterdir()}

            original = snapshot()
            a, b, c = ("local:" + label + ".json" for label in ("原记录", "重排", "加宽"))
            unknown = invoke("compare_boards", files, dict(before=a, after=c))
            self.assertIsNone(unknown["changed_centres"])
            self.assertEqual(unknown["support_changes"], [])
            for key, clear in ((b, True), (c, False)):
                comparison = invoke("compare_boards", files, dict(before=a, after=key, aligned=True))
                self.assertEqual((comparison["outline"], comparison["mounting_holes"]), ("沿用", "沿用"))
                self.assertTrue(comparison["same_support_settings"])
                self.assertEqual((comparison["matched_centres"], comparison["changed_centres"]), (20, 0))
                by_ref = {row["support"]: row for row in comparison["support_changes"]}
                self.assertIs(by_ref["S2"]["after_projection_clear"], clear)
                self.assertEqual(by_ref["S1"]["before_mm"], by_ref["S1"]["after_mm"])

            # Derive each gap from the point-to-rounded-corner distance, independently of the solver.
            for board, dy, x, y in ((a, 0, 2.34, 2.40), (c, 0, 2.29, 2.40), (c, -.05, 2.29, 2.45)):
                view = invoke("check_board", files, dict(board_id=board, support="S2", dy_mm=dy))
                mark = view["supports"][1]
                self.assertEqual(mark["nearest"], "J2.1")
                self.assertAlmostEqual(mark["calculated_gap_mm"], hypot(x, y) - 3.1508, places=8)
                if board == c and not dy:
                    self.assertEqual(mark["relation"], "separated_below_reserve")

            def options(board, **permission):
                return invoke("compare_installations", files,
                              dict(board_id=board, use_saved_conditions=True, **permission))

            baseline = options(a)
            self.assertEqual(baseline["status"], "trial_only")
            self.assertEqual(options(b)["choices"], baseline["choices"])
            locked = options(c)
            self.assertEqual(locked["status"], "blocked")
            self.assertFalse(locked["choices"])
            trial = options(c, first_move=dict(support="S2", direction="down", maximum_mm=.05))
            self.assertEqual(trial["status"], "trial_only")
            self.assertEqual(trial["positions"]["least"]["travel_mm"], .05)
            self.assertFalse(trial["production_ready"] or trial["thermal_verified"] or trial["files_written"])
            self.assertEqual(options(c), locked)
            self.assertEqual(snapshot(), original)

    def verify_clearance_example(self, exercise):
        from board_shell.mcp_tools import Files, invoke

        base = exercise / "同孔位试验"
        labels = ("原记录", "重排", "加宽")
        self.assertEqual({p.name for p in base.iterdir()},
                         {"四孔复查.html", "核验结果.json"} | {n + ".json" for n in labels})
        home = (exercise / "先看这里.html").read_text("utf-8")
        self.assertIn('href="同孔位试验/四孔复查.html"', home)
        page = (base / "四孔复查.html").read_text("utf-8")
        self.assertIn('href="../先看这里.html"', page)
        self.assertNotIn("@@", page)
        self.assertNotIn("file:", page)
        self.assertNotIn("fetch(", page)
        data = json.loads(page.split("const data=", 1)[1].split(";\n", 1)[0])
        self.assertEqual((data["offset"], data["extra"], len(data["others"])), (.25, .2, 3))
        self.assertEqual(len(data["rows"]), 4)
        log = json.loads((base / "核验结果.json").read_bytes())
        self.assertEqual((len(log["requests"]), len(log["replies"])), (11, 11))
        files = Files(exercise / "samples", base)
        actual = [invoke(name, files, args) for name, args in log["requests"]]
        self.assertEqual(json.loads(json.dumps(actual)), log["replies"])
        self.assertEqual(actual[4], actual[10])
        self.assertEqual([r["changed_centres"] for r in actual[:3]], [0, 0, None])
        for i, (key, gap, expected) in enumerate(((3, .201154654, "trial_only"),
                                                  (3, .201154654, "trial_only"),
                                                  (4, .166442831, "blocked"),
                                                  (9, .202795086, "trial_only"))):
            row = data["rows"][i]
            self.assertEqual(row["status"], expected)
            self.assertEqual(row["status"], actual[i+5]["status"])
            self.assertEqual(row["spot"], actual[key]["supports"][1])
            self.assertEqual(row["spot"]["calculated_gap_mm"], gap)
            self.assertEqual(row["mark"]["ref"], "J2.1")
            self.assertAlmostEqual(row["mark"]["u"], .85 if i < 2 else .9)
            self.assertEqual(row["spot"]["y_mm"], 31.70 if i == 3 else 31.75)
            self.assertIs(actual[i+5]["thermal_verified"], False)
            self.assertIs(actual[i+5]["production_ready"], False)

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
                self.assertEqual(len(names), 51)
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
            self.verify_clearance_example(base / "copy")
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
