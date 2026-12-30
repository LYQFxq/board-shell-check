"""The entrant and reviewers should be able to repeat the checks in a clean copy."""
import subprocess
import runpy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "scripts" / "check_submission.py"
TOPIC = "#嘉立创EDA AI生态热身赛"


class Submission(unittest.TestCase):
    def check(self, root):
        return subprocess.run([sys.executable, "-B", "-X", "utf8", str(CHECK),
                               "--materials-only", "--root", str(root)],
                              cwd=root, encoding="utf8", capture_output=True, timeout=30)

    def test_offline_widget_baselines_include_all_19_matched_report_pairs(self):
        # An earlier README command worked only on the developer's machine.
        # Accept a recorded snapshot only with inputs and independently replayable reports.
        from hashlib import sha256
        import json
        from unittest.mock import patch
        with patch.object(sys, "path", [str(ROOT/"scripts"), str(ROOT/"src"), *sys.path]):
            from verify_reports_v040 import verify_one
            from board_shell import __version__ as writer

        def read(path):
            return json.loads(path.read_text("utf-8-sig"))

        # Pin the independent target table. Changing the generator must never
        # silently change what the submission tests count as a successful run.
        def stl(case, status, model="normal-binary", assembly="normal"):
            return (case, "control-board-family/normal/ControlInterface5V.eprj3",
                    f"stl-original/{model}.stl", f"control-enclosure/assembly-{assembly}.json", status)

        suite = [
            stl("01-normal-binary", "pass"),
            stl("02-normal-ascii", "pass", "normal-ascii"),
            stl("03-h3-plus2", "fail", "h3-plus2x-binary"),
            stl("04-narrow-right", "fail", "narrow-right-binary"),
            stl("05-coarse", "incomplete", "coarse8-binary"),
            stl("06-h3-nonround", "incomplete", "h3-nonround-inner-binary"),
            stl("07-boundary-plus0p3", "incomplete", "h3-plus0p3x-binary"),
            stl("08-low-lid", "fail", assembly="low-lid"),
            stl("09-bad-opening", "fail", assembly="bad-opening"),
            stl("10-missing-height", "incomplete", assembly="missing-height"),
            stl("11-right-v-notch", "fail", "right-v-notch-binary"),
            stl("12-pillar", "fail", assembly="pillar"),
            stl("13-rib", "fail", assembly="rib"),
            stl("14-rib-tight", "fail", assembly="rib-tight"),
            stl("15-rib-clear", "pass", assembly="rib-clear"),
            stl("16-rib-unknown", "incomplete", assembly="rib-unknown"),
            ("17-dxf-normal", "baseline/四孔测试.eprj3", "panels/normal.dxf", None, "pass"),
            ("18-dxf-h3", "h3-offset/四孔测试.eprj3", "panels/normal.dxf", None, "fail"),
            ("19-dxf-edge", "baseline/四孔测试.eprj3", "panels/narrow.dxf", None, "fail"),
        ]
        base = ROOT/"evidence/v0.4.0-native-regression"
        summary = read(base/"regression-summary.json")
        self.assertEqual((summary["version"], summary["mode"], summary["status"]),
                         (writer, "source", "completed"))
        self.assertIs(summary["passed"], True)
        self.assertIs(summary["input_files_unchanged"], True)
        self.assertEqual(summary["input_sha256_before"], summary["input_sha256_after"])
        self.assertEqual(len(suite), 19)
        self.assertEqual(len(summary["cases"]), len(suite))
        self.assertFalse((base/"private-runtime").exists())
        for row, (case, project, plate, assembly, status) in zip(summary["cases"], suite):
            with self.subTest(case=case):
                self.assertEqual((row["case"], row["project"], row["mechanical"], row["assembly"],
                                  row["status"], row["expected_status"]),
                                 (case, project, plate, assembly, status, status))
                self.assertIs(row["actual_native_cli_read"], True)
                for source in filter(None, (project, plate, assembly)):
                    self.assertEqual(sha256((ROOT/"samples"/source).read_bytes()).hexdigest(),
                                     summary["input_sha256_before"][source])
                file = base/case/"检查结果.json"
                proof = verify_one(file)
                self.assertEqual(proof["result_status"], status)
                for kind in ("json", "html"):
                    self.assertEqual(proof[kind+"_sha256"], row["report_files"][kind]["sha256"])
                cfg = read(file)["config"]
                self.assertEqual(read(base/case/"config.json"),
                                 {k:v for k, v in cfg.items() if k != "assembly"})

    def test_missing_exact_topic_is_reported_in_the_readme(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = (ROOT / "README.md").read_text(encoding="utf8")
            (root / "README.md").write_text(source.replace(TOPIC, TOPIC.replace(" ", "")),
                                            encoding="utf8")
            p = self.check(root)
            self.assertEqual(p.returncode, 1, p.stderr)
            self.assertIn(TOPIC, p.stderr)
            self.assertIn("README.md", p.stderr)

    def test_missing_acceptance_and_video_description_are_reported_separately(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "README.md").write_text(TOPIC + "\n", encoding="utf8")
            p = self.check(root)
            self.assertEqual(p.returncode, 1)
            for field in ("目标验收表", "安装", "演示视频", "test-hot", "test-fit",
                          "test-pad", "test-frame", "test-stop", "adapt replay"):
                self.assertIn(field, p.stderr)

    def test_offline_check_verifies_saved_results_not_just_return_codes(self):
        check_case = runpy.run_path(str(CHECK))["check_case"]
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "retrofit.json").write_text('{"decision":"retain","air":{"status":"short"}}',
                                                 encoding="utf8")
            (out / "换板报告.html").write_text("不完整", encoding="utf8")
            self.assertTrue(list(check_case("test-fit", 0, out)))

    def test_contact_and_frame_must_match_their_measurements_and_files(self):
        import json
        checks = runpy.run_path(str(CHECK))
        for name, key, field, wrong, filenames in (
            ("test-pad", "contact", "flat_possible", True, ("contact-gauge.stl",)),
            ("test-frame", "frame", "size_mm", [78, 66, 10], ("frame.stl", "frame.dxf", "frame-profile.dxf")),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                self.assertIn(name, checks["CASES"])
                args, rc, _ = checks["CASES"][name]
                result = Path(tmp) / name
                run = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", ROOT/"run.py",
                                      "adapt", "run", "--sample", *args.split(), "--output", result],
                                     cwd=tmp, capture_output=True, timeout=180)
                self.assertEqual(run.returncode, rc, run.stderr)
                verify = lambda: list(checks["check_case"](name, rc, result))
                self.assertEqual(verify(), [])
                record = result/"retrofit.json"
                saved = record.read_bytes()
                report = json.loads(saved)
                report[key][field] = wrong
                record.write_text(json.dumps(report), encoding="utf8")
                self.assertTrue(verify(), field)
                record.write_bytes(saved)
                for filename in filenames:
                    path = result / filename
                    content = path.read_bytes()
                    path.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
                    self.assertTrue(verify(), filename)
                    path.write_bytes(content)
                self.assertEqual(verify(), [])

    def test_publish_rejects_foreign_destinations_even_without_credentials(self):
        validate_destination = runpy.run_path(str(CHECK.with_name("publish_checked.py")))["validate_destination"]
        repo = "https://github.com/LYQFxq/board-shell-check.git"
        validate_destination("main", [repo], [repo])
        for branch, fetch, push in [("test", [repo], [repo]),
                                    ("main", [repo], [repo, repo + ".test"]),
                                    ("main", [repo + "x"], [repo]),
                                    ("main", [repo], ["https://example.org/board-shell-check.git"])]:
            with self.assertRaises(ValueError):
                validate_destination(branch, fetch, push)

    def test_plan_check_enforces_three_distinct_states_and_matches_packaging(self):
        m = runpy.run_path(str(CHECK))
        self.assertEqual(set(m["PLANS"]), {"plan-fit", "plan-hot", "plan-closed"})
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = (ROOT/"README.md").read_text(encoding="utf8")
            (root/"README.md").write_text(source.replace("plan-closed", "wrong"), encoding="utf8")
            self.assertTrue(any("plan-closed" in s for s in m["materials"](root)))
            self.assertTrue(list(m["check_plan"]("plan-hot", 3, root)))
            self.assertTrue(list(m["check_plan"]("plan-fit", 0, root)))

    def test_plausible_summary_cannot_hide_wrong_clearances_or_temperature(self):
        from copy import deepcopy
        import json
        from board_shell.assembly_choices import demo_job
        from board_shell.plan_pack import export_plan

        check = runpy.run_path(str(CHECK))["check_plan"]
        with tempfile.TemporaryDirectory() as d:
            job, moves, other = demo_job()
            dest = Path(d)/"trial"
            export_plan(job, moves, dest, other_height=other)
            self.assertFalse(list(check("plan-fit", 0, dest)))
            path = dest/"plan.json"
            original = json.loads(path.read_bytes())
            # Leave status, the selected travel and the rounded headline untouched.
            for keys, wrong in [
                (("choices", 0, "weakest_mm"), .011154654),
                (("choices", 1, "margin_mm"), 1.4131),
                (("choices", 1, "moves", 0, "x_mm"), 49.1),
                (("choices", 2, "top_mm"), .7),
                (("choices", 2, "bottom_mm"), .9),
                (("heat", "nominal", "estimated_rise_k"), 3.2),
                (("heat", "doubled", "required_m3h"), 10),
                (("thermal_verified",), True),
            ]:
                with self.subTest(field=keys):
                    record = deepcopy(original)
                    item = record["result"]
                    for key in keys[:-1]:
                        item = item[key]
                    item[keys[-1]] = wrong
                    path.write_text(json.dumps(record), encoding="utf-8")
                    self.assertTrue(any("独立验算" in p for p in check("plan-fit", 0, dest)))

    def test_demo_trial_boundary_at_two_adjacent_stroke_limits(self):
        import json
        # At J2.1 compare squared distances in 1/10000 mm units, with no
        # production geometry code and no rounding to the displayed clearance.
        with tempfile.TemporaryDirectory() as d:
            for stroke in (2248, 2249):
                with self.subTest(micrometres=stroke):
                    clear = 23400**2 + (1500 + 10*stroke)**2 > 33508**2
                    dest = Path(d)/str(stroke)
                    command = [sys.executable, "-B", "-X", "utf8", "run.py", "plan", "--demo",
                               "--goal", "minimal", "--move", "S2", "down", f"{stroke/1000:.3f}",
                               "--output", str(dest)]
                    run = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=90)
                    self.assertEqual(run.returncode, 0 if clear else 3, run.stderr)
                    result = json.loads((dest/"plan.json").read_bytes())["result"]
                    self.assertIs(result["can_export_gauge"], clear)
                    self.assertFalse(result["production_ready"])
                    self.assertEqual(len(list(dest.glob("*.stl"))), 3 if clear else 0)
                    if clear:
                        self.assertEqual(result["positions"]["least"]["travel_mm"], stroke/1000)
                        self.assertEqual(result["positions"]["least"]["nearest"], "J2.1")
                    else:
                        self.assertEqual(result["blockers"], ["travel"])

    def test_plan_verification_expects_an_independent_readback(self):
        from board_shell.assembly_choices import demo_job
        from board_shell.plan_pack import export_plan
        import json
        m = runpy.run_path(str(CHECK))
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d)/"one"
            job, moves, other = demo_job()
            export_plan(job, moves, dest, other_height=other)
            check = lambda: list(m["check_plan"]("plan-fit", 0, dest))
            self.assertFalse(check())
            path = dest/"plan.json"
            info = json.loads(path.read_bytes())
            info["result"]["changes_review"]["fixed"] = []
            path.write_text(json.dumps(info), encoding="utf8")
            self.assertTrue(any("复核" in p for p in check()))

    def test_loading_guide_must_show_end_clear_collisions_and_individual_overheating(self):
        import json
        from board_shell.field_check import demo_lid_case, demo_case, demo_readings
        from board_shell.field_pack import export_path, export_temperatures
        m = runpy.run_path(str(CHECK))
        check = m["check_field"]
        self.assertEqual(len(m["FIELD"]), 7)
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            for name, case, trim in (("field-board", demo_case()[0], None),
                                     ("field-lid", demo_lid_case(), None),
                                     ("field-cut", demo_case()[0], 2.0),
                                     ("field-lip", demo_lid_case(), 2.7)):
                out = folder/name
                r = export_path(case, out, adopt=trim)
                code = 3 if trim is None else 0
                self.assertEqual(list(check(name, code, out, r)), [])
                self.assertTrue(list(check(name, 4, out, r)))
                step = "board" if name in ("field-board", "field-cut") else "lid"
                r["before"]["stages"][step]["first_contact"]["contact_mm"] += .01
                self.assertTrue(list(check(name, code, out, r)))
            out = folder/"air"
            p, rows = demo_readings(demo_case()[1])
            data = export_temperatures(p, rows, out)
            self.assertEqual(list(check("field-air", 0, out, data)), [])
            data["air"]["above_limit"].remove("B2")
            info = json.loads((out/"复算.json").read_bytes())
            info["result"] = data
            (out/"复算.json").write_text(json.dumps(info), encoding="utf8")
            self.assertTrue(list(check("field-air", 0, out, data)))
            self.assertTrue(list(check("field-air", 0, out, {})))

    def test_loading_guide_checks_readme_commands_and_expected_outcomes(self):
        m = runpy.run_path(str(CHECK))
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/"README.md").write_text((ROOT/"README.md").read_text(encoding="utf8")
                .replace("field path --lid-demo", "field path --demo")
                .replace("25.698", "25.699"), encoding="utf8")
            issues = list(m["materials"](root))
            self.assertTrue(any("命令 field-lid" in x for x in issues))
            self.assertTrue(any("field-lid 的预期结果" in x for x in issues))

    def test_mcp_replay_catches_silent_changes_even_with_identical_status(self):
        from copy import deepcopy
        from dataclasses import replace
        import json
        from board_shell.assembly_choices import demo_job
        from board_shell.plan_pack import export_plan

        m = runpy.run_path(str(CHECK))
        run, verify = m["call_mcp"], m["verify_mcp"]
        with tempfile.TemporaryDirectory() as d:
            job, moves, other = demo_job()
            root = Path(d)
            for name in ("plan-fit", "plan-hot", "plan-closed"):
                sample = replace(job, thermal=dict(job.thermal, watts="36")) if name == "plan-hot" else job
                export_plan(sample, moves, root/name, other_height=other, sealed=name == "plan-closed")
            launch = [sys.executable, "-I", "-B", "-X", "utf8", ROOT/"run.py", "mcp"]
            original = run(launch, root)
            verify(original, root)
            self.assertEqual(len(original), 18)  # handshake, list and 16 real tool requests
            for index, path, wrong in [
                (0, ["production_ready"], True),
                (0, ["files_written"], True),
                (1, ["heat", "nominal", "margin_m3h"], -.01),
                (2, ["heat", "nominal"], {"power_w": 18}),
                (5, ["positions", "least", "travel_mm"], 2.248),
                (7, ["used_saved_conditions"], True),
                (10, ["choices", 1, "margin_mm"], .9),
                (15, ["snapshot"], "0"*64),
            ]:
                with self.subTest(index=index, path=path):
                    altered = deepcopy(original)
                    answer = altered[index+2]["result"]
                    item = answer["structuredContent"]
                    for step in path[:-1]:
                        item = item[step]
                    item[path[-1]] = wrong
                    answer["content"][0]["text"] = json.dumps(answer["structuredContent"])
                    with self.assertRaises(ValueError):
                        verify(altered, root)
            for path, wrong in [
                ([0, "result", "serverInfo", "name"], "unexpected"),
                ([1, "result", "tools", 0, "annotations", "readOnlyHint"], False),
                ([2, "result", "content", 0, "text"], "{}"),
                ([3, "id"], 3),
                ([8, "result"], original[2]["result"]),
                ([15, "result"], original[8]["result"]),
            ]:
                with self.subTest(path=path):
                    altered = deepcopy(original)
                    item = altered
                    for step in path[:-1]:
                        item = item[step]
                    item[path[-1]] = wrong
                    with self.assertRaises(ValueError):
                        verify(altered, root)
            with self.assertRaises(ValueError):
                verify(original[:-1], root)

    def test_video_needs_a_real_link_in_its_description(self):
        materials = runpy.run_path(str(CHECK))["materials"]
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/"README.md").write_bytes((ROOT/"README.md").read_bytes())
            (root/"docs").mkdir()
            description = root/"docs"/"演示视频.md"
            def issues(link):
                description.write_text(TOPIC+"\n场景 操作 结果 异常 限制 复现\n"+link+"\n", encoding="utf8")
                return list(materials(root))
            for link in ("稍后补上", "[演示视频](../video.mp4)", "[封面](https://github.com/x/f.jpg)",
                         "[演示视频](https://localhost/x.mp4)", "[演示视频](https://example.com/soon.mp4)",
                         "[演示视频](https://github.com/x/README.md)"):
                self.assertTrue(any("视频链接" in s for s in issues(link)), link)
            for link in ("[演示视频](https://www.bilibili.com/video/BVabc1234567/)",
                         "[演示视频](https://raw.githubusercontent.com/a/b/c/d.mp4)"):
                self.assertEqual(issues(link), [], link)
