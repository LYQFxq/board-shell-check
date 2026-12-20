"""Workshop data is independent of model clearance and tied to the exact design."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from board_shell.bench import prepare, evaluate
from board_shell.bench_geometry import example
from board_shell.bench_cli import edited_form
from board_shell.bench_fit import blank, inspect, rebase, LEGACY, legacy_reference
from board_shell.bench_record import DOCUMENT, SHEET, COUPON, replay, verify, export
from board_shell.core import ValidationError
from board_shell.layout_project import as_bytes, open_plan
from board_shell.layout_scene import review_scene
from board_shell.module_library import read_catalog

ROOT = Path(__file__).resolve().parents[1]/"samples/layout"


class WorkOrders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = prepare(review_scene(ROOT/"dual"))
        cls.report = evaluate(cls.base, example())

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)/"复测 1"
        self.form = dict(blank(), batch="测试", material="样件", gauge="量具")
        self.b = self.form["boards"]["B"]
        self.b.update(seated=True, readings=[["2", ".75", "2", "2"] for _ in range(3)], error=".05")

    def state(self):
        return inspect(self.report, self.form)["B"]["state"]

    def test_replay_092_recalculates_and_checks_unchanged_record(self):
        from unittest.mock import patch
        with patch("board_shell.bench_record.__version__", "0.9.2"):
            old = export(self.base, example(), self.form, self.out)
        self.assertEqual(verify(self.base, self.out/DOCUMENT), old)
        old["form"]["material"] += "x"
        (self.out/DOCUMENT).write_bytes(as_bytes(old))
        with self.assertRaises(ValidationError):
            replay(self.base, self.out/DOCUMENT)

    def test_cli_distinguishes_a_blocked_design_from_a_failed_command(self):
        def call(*args):
            return subprocess.run([sys.executable, "-B", "-X", "utf8", ROOT.parents[1]/"run.py", "bench", *args],
                                  cwd=self.out.parent, capture_output=True, encoding="utf-8", timeout=60)
        result = call("--output", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("受阻", result.stdout)
        before = (self.out/DOCUMENT).read_bytes()
        result = call("--output", self.out)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("不会覆盖", result.stderr)
        self.assertEqual((self.out/DOCUMENT).read_bytes(), before)
        self.assertEqual(call("--verify", self.out/SHEET).returncode, 2)

    def test_error_envelope_and_mixed_measurements(self):
        self.assertEqual(self.state(), "满足")
        self.b["readings"][0][1] = ".74"
        self.assertEqual(self.state(), "待复测")
        for row in self.b["readings"]:
            row[1] = ".65"
        self.assertEqual(self.state(), "待复测")
        self.b["error"] = ".049"
        self.assertEqual(self.state(), "不足")
        self.b["seated"] = False
        self.assertEqual(self.state(), "待补")
        self.b["error"] = "0"
        with self.assertRaises(ValidationError):
            self.state()

    def test_operation_change_does_not_wipe_window_or_certify_new_tool(self):
        self.b.update(actions=dict(wire="yes", drive="no", **{"return":"no"}))
        new = evaluate(self.base, dict(example(), shaft_d=3.5))
        changed = rebase(self.report, new, self.form)
        self.assertEqual(inspect(new, changed)["B"]["trial"], "未试")
        self.assertEqual(inspect(new, changed)["B"]["state"], "满足")
        self.assertEqual(inspect(self.report, self.form)["B"]["trial"], "受阻")
        self.assertEqual(rebase(self.report, dict(new, trial_sha256="0"*64), self.form), blank())

    def test_export_reopen_resume_and_no_overwrite(self):
        self.b["note"] = "<script>not_markup()</script>"
        self.b["readings"][2][1] = ""
        d = export(self.base, example(), self.form, self.out)
        self.assertEqual(d["observations"]["B"]["state"], "待补")
        self.assertNotIn("<script>", (self.out/SHEET).read_text(encoding="utf-8"))
        self.assertEqual(verify(self.base, self.out/DOCUMENT)["form"], self.form)
        self.assertEqual(replay(self.base, self.out/DOCUMENT)["result"]["status"], "blocked")
        with self.assertRaises(ValidationError):
            export(self.base, example(), self.form, self.out)
        for name in (SHEET, COUPON, DOCUMENT):
            path = self.out/name
            content = path.read_bytes()
            path.write_bytes(content+b"!" if name != DOCUMENT else content.replace(b"47.0", b"49.0"))
            with self.subTest(name=name), self.assertRaises(ValidationError):
                verify(self.base, self.out/DOCUMENT)
            path.write_bytes(content)

    def test_cli_input_must_be_a_copy_of_the_same_job_and_fixture(self):
        doc = export(self.base, example(), self.form, self.out)
        p = self.out/"填写.json"
        for source in (self.form, dict(doc, result=dict(doc["result"], settings=dict(example(), length=32))),
                       dict(doc, form=dict(self.form, gauge="新量具"))):
            p.write_bytes(as_bytes(source))
            with self.assertRaises(ValidationError):
                edited_form(doc, p)
        self.b["readings"][1][1] = ".73"
        p.write_bytes(as_bytes(dict(doc, form=self.form)))
        self.assertEqual(edited_form(doc, p)["boards"]["B"]["readings"][1][1], ".73")

    def test_wrong_project_and_malformed_form(self):
        export(self.base, example(), self.form, self.out)
        another = prepare(*open_plan(ROOT/"thermal.json", read_catalog(ROOT/"modules.json"), ROOT/"dual"))
        with self.assertRaises(ValidationError):
            replay(another, self.out/DOCUMENT)
        for key, bad in [("readings", [[None]]), ("note", 10), ("actions", {}), ("error", "NaN")]:
            with self.subTest(key=key), self.assertRaises(ValidationError):
                inspect(self.report, dict(self.form, boards=dict(self.form["boards"], B=dict(self.b, **{key:bad}))))

    def test_old_sheet_is_reference_only_and_does_not_combine_fixture_types(self):
        p = self.out.with_suffix(".json")
        row = dict(gate="yes", num=0, photo="", err="0.03",
                   measures=[["2","14.96","25.12","16.26","30.82","12","29.8","14","27.8"]]*3)
        p.write_bytes(as_bytes(dict(schema="bsc-fit-091/1", fields=["试验", "", ""],
                                    names=LEGACY, model=[row]*8)))
        summary = legacy_reference(p, self.report)
        self.assertIn("X1 配 A", summary)
        self.assertNotIn("X2", summary)
        self.assertIn("0.670", summary)
        with self.assertRaises(ValidationError):
            legacy_reference(p, dict(self.report, window=[1,2,3,4]))
