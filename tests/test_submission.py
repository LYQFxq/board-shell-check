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
            for field in ("目标验收表", "安装", "演示视频", "test-hot", "test-fit", "test-stop"):
                self.assertIn(field, p.stderr)

    def test_offline_check_verifies_saved_results_not_just_return_codes(self):
        check_case = runpy.run_path(str(CHECK))["check_case"]
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            (out / "retrofit.json").write_text('{"decision":"retain","air":{"status":"short"}}',
                                                 encoding="utf8")
            (out / "换板报告.html").write_text("不完整", encoding="utf8")
            self.assertTrue(list(check_case("test-fit", 0, out)))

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
