"""Test the hand-off between the selected plan, fitting geometry and on-site readings."""
from dataclasses import replace
from pathlib import Path
import json
import tempfile
import unittest

from board_shell.assembly_choices import demo_job, plan_job
from board_shell.core import ValidationError
from board_shell.insertion import inspect_path
from board_shell.temperature_compare import compare_rises, read_sheet
from board_shell.plan_pack import export_plan


class FieldCheck(unittest.TestCase):
    def test_lid_demo_preserves_a_submillimetre_contact_between_clear_endpoints(self):
        from board_shell.field_check import demo_lid_case, evaluate, case_bytes, read_case
        case = demo_lid_case()
        self.assertTrue(case.sample)
        self.assertEqual(read_case(case_bytes(case)), case)
        r = evaluate(case)
        self.assertTrue(r["before"]["final_clear"])
        self.assertEqual(r["before"]["stages"]["board"]["issues"], [])
        pair = r["before"]["stages"]["lid"]["first_contact"]
        self.assertEqual((pair["moving"], pair["fixed"]), ("折边", "J1"))
        self.assertAlmostEqual(pair["contact_mm"], 25.698)
        self.assertAlmostEqual(pair["exit_mm"], 26.023)
        self.assertEqual(r["suggested_mm"], 2.7)
        self.assertEqual(r["after"]["status"], "clear")
        self.assertEqual(evaluate(case, 2.699)["after"]["status"], "blocked")

    def test_public_offline_commands_differentiate_trial_preview_and_unchecked_measurements(self):
        import io
        from contextlib import redirect_stdout, redirect_stderr
        from board_shell.field_cli import main
        with tempfile.TemporaryDirectory() as td, redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            root = Path(td)
            def args(mode, *inputs):
                return main([mode, *(str(v) for v in inputs)])
            self.assertEqual(args("path", "--demo", "--output", root/"hit"), 3)
            self.assertEqual(args("path", "--lid-demo", "--output", root/"lip"), 3)
            self.assertEqual(args("path", "--input", root/"lip"/"装入输入.json", "--adopt", "2.7",
                                  "--output", root/"lip-trim"), 0)
            self.assertEqual(args("check", root/"lip-trim"), 0)
            with self.assertRaises(SystemExit):
                args("path", "--lid-demo", "--goal", "cooling", "--output", root/"no")
            self.assertEqual(args("path", "--input", root/"hit"/"装入输入.json", "--adopt", "2",
                                  "--output", root/"trim"), 0)
            self.assertEqual(args("check", root/"trim"), 0)
            self.assertEqual(args("heat", "--demo", "--sealed", "--output", root/"test"), 0)
            csv = root/"test"/"温升记录.csv"
            self.assertEqual(args("heat", "--sheet", csv, "--output", root/"again"), 4)
            self.assertEqual(args("heat", "--sheet", csv, "--confirm", "--output", root/"ok"), 0)
            self.assertEqual(args("heat", "--blank", "--output", root/"blank"), 4)
            self.assertEqual(args("check", root/"blank"), 0)
            with self.assertRaises(SystemExit):
                args("path", "--demo", "--adopt", "1", "--output", root/"fail")
            self.assertFalse((root/"fail").exists())

    def test_temperature_packet_preserves_unfilled_and_mixed_rows_and_escapes_labels(self):
        from board_shell.field_check import demo_case, demo_readings
        from board_shell.temperature_compare import blank_rows
        from board_shell.field_pack import export_temperatures, replay
        ref = demo_case()[1]
        p, rows = demo_readings(ref)
        with tempfile.TemporaryDirectory() as td:
            empty = Path(td) / "未填"
            self.assertEqual(export_temperatures(ref, blank_rows(), empty)["status"], "pending")
            self.assertIsNone(replay(empty)["surface"])
            self.assertNotIn("−6.00", (empty/"温升对照.html").read_text(encoding="utf-8"))
            labelled = tuple(replace(r, unit="<b>上盖</b>") for r in rows)
            demo = Path(td) / "练习"
            r = export_temperatures(p, labelled, demo)
            self.assertEqual(r["status"], "compared")
            self.assertEqual(replay(demo), r)
            text = (demo/"温升对照.html").read_text(encoding="utf-8")
            self.assertIn("演示", text)
            self.assertIn("B2", text)
            self.assertNotIn("<b>上盖</b>", text)
            self.assertIn("&lt;b&gt;", text)
            self.assertIn("-6.00", text)
            csv = demo/"温升记录.csv"
            csv.write_bytes(csv.read_bytes().replace(b",41,", b",43,"))
            with self.assertRaises(ValidationError):
                replay(demo)
            cold = Path(td) / "补测"
            data = export_temperatures(p, rows[:-1]+(replace(rows[-1], stable="否"),), cold)
            self.assertEqual(data["status"], "recheck")
            self.assertFalse(data["surface"])
            self.assertIn("B3", (cold/"温升对照.html").read_text(encoding="utf-8"))

    def test_report_and_adopt_are_separate_and_only_the_selected_end_changes(self):
        from board_shell.field_check import demo_case, read_case
        from board_shell.field_pack import export_path, replay
        case = demo_case()[0]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            old = root/"仅定位"
            export_path(case, old)
            self.assertFalse((old/"试改输入.json").exists())
            self.assertFalse(list(old.glob("*.dxf")))
            self.assertEqual(replay(old)["before"]["status"], "blocked")
            self.assertIn("21.000", (old/"装入复查.html").read_text(encoding="utf-8"))
            with self.assertRaises(ValidationError):
                export_path(case, root/"超范围", adopt=2.3)
            with self.assertRaises(ValidationError):
                export_path(case, root/"不够", adopt=1.8)
            self.assertEqual(list(root.iterdir()), [old])
            new = root/"左筋复查"
            export_path(case, new, adopt=2.0)
            self.assertEqual(read_case((new/"装入输入.json").read_bytes()), case)
            changed = read_case((new/"试改输入.json").read_bytes())
            self.assertEqual(changed.scene.boxes[0].dx, 3.2)
            self.assertEqual(changed.scene.boxes[1:], case.scene.boxes[1:])
            self.assertIsNone(changed.limit)
            self.assertIn("试算", changed.scene.boxes[0].source)
            self.assertEqual(replay(new)["selected_mm"], 2)
            with self.assertRaises(ValidationError):
                export_path(case, new)
            drawing = new/"局部退让.dxf"
            content = drawing.read_text(encoding="ascii")
            self.assertIn("$INSUNITS\n70\n4", content)
            self.assertIn("3.200", content)
            self.assertIn("BEFORE", content)
            self.assertIn("AFTER", content)
            drawing.write_bytes(drawing.read_bytes()+b"x")
            with self.assertRaises(ValidationError):
                replay(new)
            with self.assertRaises(ValidationError):
                replay(root/"missing")

    def test_reread_manual_and_linked_paths_without_inferred_measurements(self):
        from board_shell.field_check import case_bytes, read_case, manual_case, demo_case, evaluate
        a = manual_case("卡尺 01", 66, 56, 6, 1.6, 27.3, .7)
        self.assertFalse(a.sample)
        self.assertEqual(evaluate(a)["before"]["status"], "pending")
        real = replace(a, scene=replace(a.scene, checked=("board", "fixed", "lid")))
        self.assertEqual(read_case(case_bytes(real)), real)
        sample = demo_case()[0]
        self.assertEqual(read_case(case_bytes(sample)), sample)
        self.assertEqual(evaluate(sample, 1.8)["after"]["status"], "blocked")
        with self.assertRaises(ValidationError):
            evaluate(sample, 2.3)
        bad = json.loads(case_bytes(sample))
        bad["scene"]["checked"].append("top")
        for payload in (json.dumps(bad).encode(), b'{"bad":1}', b'{"name":1,"name":2}',
                        case_bytes(real).replace(b'"sample": false',b'"sample": "false"')):
            with self.assertRaises(ValidationError):
                read_case(payload)

    def test_use_the_actual_selected_plan_without_inventing_the_rib_geometry(self):
        from board_shell.field_check import linked_case, demo_case, evaluate, demo_readings
        job, moves, other = demo_job()
        request = (job, moves, other, False)
        plan = plan_job(job, moves, other_height=other)
        for goal, height, total in (("margin", 6, 16.6), ("minimal", 6, 18.2), ("cooling", 5, 19.9)):
            case, protocol = linked_case(request, plan, goal)
            self.assertEqual((case.scene.height, case.scene.top_mm), (height, total))
            self.assertEqual(case.scene.outline, job.plate.outline)
            self.assertFalse(case.scene.boxes)
            self.assertIsNone(case.limit)
            self.assertEqual(inspect_path(case.scene)["status"], "pending")
            self.assertEqual(case.identity, protocol.identity)
            with tempfile.TemporaryDirectory() as td:
                target = Path(td) / "三档"
                expected = export_plan(job, moves, target, goal=goal, other_height=other)
                self.assertEqual(expected["identity"], case.identity)
                read_sheet((target/"待测记录.csv").read_bytes(), protocol)
            demo, training = demo_case(goal)
            self.assertTrue(demo.sample)
            preview = evaluate(demo)
            self.assertEqual(preview["before"]["status"], "blocked")
            self.assertEqual(preview["suggested_mm"], 1.9)
            self.assertEqual(preview["after"]["status"], "clear")
            settings, readings = demo_readings(training)
            self.assertTrue(settings.sample)
            self.assertEqual(compare_rises(settings, readings)["surface"]["mean_delta_k"], -6)
        dry = linked_case((job, moves, other, True), plan_job(job,moves,other_height=other,sealed=True), "margin")
        self.assertTrue(dry[1].sealed)
        self.assertFalse(dry[1].air_limit)
