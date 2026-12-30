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
    def test_same_shell_downloads_reproduce_the_six_displayed_examples(self):
        from dataclasses import asdict, replace
        from math import sqrt
        from board_shell.field_check import evaluate, read_case
        from board_shell.temperature_compare import compare_rises, read_sheet

        html = (ROOT/"docs"/"同壳换板.html").read_text(encoding="utf8")
        data, _ = json.JSONDecoder().raw_decode(html.split("const example=", 1)[1])
        files = {key: b64decode(v, validate=True) for key, v in data["downloads"].items()}
        self.assertEqual(len(files), 6)
        self.assertEqual(len(data["boards"]), 4)
        self.assertEqual(len(data["heat"]), 2)
        self.assertEqual(set(files), {r["file"] for r in data["boards"] + data["heat"]})
        common = None
        ids = []
        # Left rib ends at (1.2, 16). The bevel is x + y = 18.
        expected = [(0, 1.9), (.8, None), (.8/sqrt(2), .19), (0, 1.9)]
        for row, (gap, cut) in zip(data["boards"], expected):
            case = read_case(files[row["file"]])
            self.assertTrue(case.sample)
            self.assertEqual(case.identity, row["code"])
            ids.append(case.identity)
            self.assertEqual(row["points"], [list(pair) for pair in case.scene.outline])
            shape = replace(case.scene, outline=())
            if common is None:
                common = shape
            self.assertEqual(common, shape)
            result = evaluate(case)
            self.assertTrue(result["before"]["final_clear"])
            original = result["before"]["stages"]["board"]["closest"]
            self.assertEqual(original, row["initial"])
            self.assertAlmostEqual(original["min_gap_mm"], gap)
            interval = (21, 24.6) if gap == 0 else (None, None)
            self.assertEqual((original["contact_mm"], original["exit_mm"]), interval)
            self.assertEqual(original["kind"], "contact" if not gap else "clearance" if cut else "clear")
            self.assertEqual((result["suggested_mm"], row["trim"]), (cut, cut))
            if cut is None:
                self.assertIsNone(row["after"])
                self.assertEqual(result["before"]["status"], "clear")
            else:
                self.assertEqual(result["after"]["status"], "clear")
                self.assertEqual(result["after"]["stages"]["board"]["closest"], row["after"])
                smaller = evaluate(case, round(cut - .001, 3))
                self.assertEqual(smaller["after"]["status"], "blocked")
        self.assertEqual(len(set(ids)), 4)
        for demo, status in zip(data["heat"], ("compared", "recheck")):
            setup, values = read_sheet(files[demo["file"]])
            self.assertTrue(setup.sample)
            self.assertFalse(setup.confirmed)
            self.assertEqual(setup.identity, ids[1])
            self.assertEqual([asdict(r) for r in values], demo["rows"])
            self.assertIsNone(compare_rises(setup, values)["air"])
            result = compare_rises(replace(setup, confirmed=True), values)
            self.assertEqual((demo["status"], result["status"]), (status, status))
            self.assertEqual((demo["air"], demo["skin"]), (result["air"], result["surface"]))
        valid, mismatch = data["heat"]
        self.assertIn("B2", valid["air"]["above_limit"])
        self.assertEqual(valid["air"]["mean_a_k"], 12)
        self.assertAlmostEqual(valid["air"]["mean_b_k"], 26/3)
        # The counterexample must differ only in B2 power, preserving all readings.
        base, same = read_sheet(files[valid["file"]])
        changed, different = read_sheet(files[mismatch["file"]])
        self.assertEqual(base, changed)
        self.assertEqual([r.power for r in same], ["18"] * 6)
        self.assertEqual(different, tuple(replace(r, power="17.9") if r.label == "B2" else r for r in same))
        self.assertEqual(valid["skin"]["mean_delta_k"], -6)
        self.assertIsNone(mismatch["air"])
        self.assertIsNone(mismatch["skin"])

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

    def verify_field_examples(self, folder):
        from board_shell.field_pack import replay
        from board_shell.temperature_compare import read_sheet, blank_rows
        names = ("01-装板受阻", "02-左筋退让", "03-合盖受阻", "04-折边退让",
                 "05-通风温升", "06-密闭温升", "07-通风空表", "08-密闭空表")
        page = (folder/"练习.html").read_text(encoding="utf8")
        self.assertNotIn("@@", page)
        self.assertNotIn("fetch(", page)
        self.assertNotIn("file:", page)
        guide = json.loads(page.split("const data=", 1)[1].split(";\n", 1)[0])
        self.assertEqual(set(guide["downloads"]), {"02-左筋退让/局部退让.dxf", "04-折边退让/局部退让.dxf",
                                                 "07-通风空表/温升记录.csv", "08-密闭空表/温升记录.csv"})
        for name, body in guide["downloads"].items():
            self.assertEqual(b64decode(body, validate=True), (folder/name).read_bytes())
        results = []
        for i, name in enumerate(names):
            root = folder/name
            self.assertIn(name+"/", page)
            data = replay(root)
            results.append(data)
            self.assertEqual(data["sample"], i < 6)
            self.assertFalse(data["production_ready"])
            self.assertEqual((root/"局部退让.dxf").is_file(), i in (1, 3))
            if i < 4:
                self.assertTrue(data["before"]["final_clear"])
                self.assertEqual(data["before"]["status"], "blocked")
                self.assertEqual(data["after"]["status"], "clear")
            elif i < 6:
                self.assertEqual(data["surface"]["differences_k"], [-5,-6,-7])
            else:
                p, rows = read_sheet((root/"温升记录.csv").read_bytes())
                self.assertFalse(p.sample or p.confirmed)
                self.assertEqual((p.sealed, rows), (i == 7, blank_rows()))
        self.assertAlmostEqual(results[2]["before"]["stages"]["lid"]["first_contact"]["contact_mm"], 25.698)
        self.assertIn("B2", results[4]["air"]["above_limit"])
        self.assertIsNone(results[5]["air"])
        self.assertNotEqual(results[6]["identity"], results[7]["identity"])

    def test_portable_exercises_replay_and_refuse_to_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root/"装入与温升"
            def run():
                return subprocess.run([sys.executable, "-I", "-B", "-X", "utf8",
                                       ROOT/"scripts/build_trial_examples.py", "--field-dir", target],
                                      cwd=root, capture_output=True, timeout=100)
            p = run()
            self.assertEqual(p.returncode, 0, p.stderr)
            self.verify_field_examples(target)
            original = (target/"练习.html").read_bytes()
            self.assertNotEqual(run().returncode, 0)
            self.assertEqual((target/"练习.html").read_bytes(), original)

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
                self.assertEqual(len(names), 80)
                self.assertEqual(sum(n.endswith(".stl") for n in names), 9)
                self.assertEqual(sum(n.endswith(".csv") for n in names), 7)
                self.assertEqual(sum(n.endswith(".dxf") for n in names), 2)
                self.assertEqual(sum(n.endswith("/plan.json") for n in names), 9)
                for n in names:
                    self.assertFalse(n.startswith("/") or ":" in n or "\\" in n or ".." in n.split("/"))
                    self.assertIn(Path(n).suffix, {".html", ".json", ".stl", ".csv", ".dxf"})
                home = z.read("先看这里.html").decode("utf-8")
                self.assertIn("装入与温升/练习.html", home)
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
            self.verify_field_examples(base/"copy"/"装入与温升")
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
