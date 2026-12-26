"""Solve only discrete mechanical configurations. Recheck both successes and refusals."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from board_shell.core import ValidationError
from board_shell.retro_board import sample
from board_shell.retro_export import publish, replay
from board_shell.retro_input import read_board, snapshot
from board_shell.retrofit import study
from board_shell.spacer_compare import compare, export_comparison, verify_comparison

SAMPLE=Path(__file__).resolve().parents[1]/"samples/curved"
COVER=SAMPLE/"dome.stl"


class SpacerComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b=read_board(SAMPLE/"jlc-b-registered.json")
        cls.base=study(COVER,cls.b,power=8,rise=12,flow=2.4,hot="C4")
        cls.params=dict(spacers=[2,3.5,4,4.5],floor_z=0,max_edits=1,power=16,rise=12,flow=4)
        cls.run1=compare(COVER,cls.base,**cls.params)

    def test_b_board_locks_xy_removes_one_boss_neck_and_keeps_actual_pin_clearance(self):
        r=self.run1.report
        self.assertEqual(r["baseline"]["edits"],5)
        self.assertEqual(r["selected_mm"],4)
        self.assertEqual(r["status"],"trial")
        self.assertEqual(r["physical"],"pending")
        rows={v["spacer_mm"]:v for v in r["rows"]}
        self.assertIn("budget",rows[2]["blocked"])
        self.assertIn("floor",rows[4.5]["blocked"])
        self.assertLess(rows[4.5]["bottom_mm"],1)
        self.assertEqual(round(rows[4.5]["bottom_mm"],2),1)
        self.assertGreater(rows[4]["bottom_mm"],1.49)
        self.assertEqual(rows[4]["edits"],1)
        self.assertAlmostEqual(rows[4]["removed_mm3"],50.24965,places=3)
        self.assertAlmostEqual(rows[4]["closest"]["margin_mm"],1.04186,places=3)
        self.assertEqual(rows[4]["closest"]["ref"],"J2")
        self.assertEqual(self.run1.best.report["board"]["holes"],self.b.holes)
        self.assertEqual(self.base.report["board"],snapshot(self.b))
        self.assertEqual(self.run1.best.report["seats"]["count"],4)
        self.assertIn("spacer.stl",self.run1.best.files)
        self.assertEqual(r["air"]["minimum_rounded_up_m3h"],3.98)

    def test_no_unearned_approval_when_air_or_edits_are_limited(self):
        for changes,reason in (({"flow":2.4},"air_short"),({"flow":None},"air_unknown"),
                               ({"max_edits":0},"budget"),({"floor_z":1},"floor")):
            result=compare(COVER,self.base,**dict(self.params,spacers=[4],**changes))
            self.assertIn(reason,result.report["rows"][0]["blocked"])
            self.assertIsNone(result.best)
            self.assertIsNone(result.report["selected_mm"])
            self.assertNotEqual(result.report["status"],"trial")

    def test_cooling_keeps_required_sink_and_retests_allowance(self):
        base=study(COVER,sample("cool"),allow=False,hot="U2",sink_size=[18,12,16.8],drop=3)
        args=dict(self.params,spacers=[3.9,5],max_edits=0)
        run=compare(COVER,base,**args)
        self.assertIn("sink",run.report["rows"][0]["blocked"])
        self.assertEqual(run.report["selected_mm"],5)
        self.assertEqual(run.best.report["sink"]["rotation"],90)
        self.assertIn("sink-gauge.stl",run.best.files)
        run=compare(COVER,base,**args,reserve=.2)
        self.assertIsNone(run.best)
        self.assertEqual(run.report["rows"][-1]["sink_cap_mm"],16.7)

    def test_refuses_bad_inputs_missing_board_data_and_another_shell(self):
        for substitutions in (dict(spacers=[]),dict(spacers=[4,4]),dict(spacers=[float("nan")]),
                              dict(spacers=[11]),dict(spacers=[1]*13),dict(max_edits=-1),
                              dict(max_edits=True),dict(reserve=-.1),dict(floor_z=None)):
            with self.subTest(substitutions),self.assertRaises(ValidationError):
                compare(COVER,self.base,**dict(self.params,**substitutions))
        with self.assertRaises(ValidationError):
            compare(SAMPLE/"dome-clear.stl",self.base,**self.params)
        other=study(COVER,sample("bump"),frame=True)
        with self.assertRaises(ValidationError):
            compare(COVER,other,**self.params)

    def test_replay_verifies_comparison_print_and_original_without_overwrite(self):
        with TemporaryDirectory() as place:
            root=Path(place)
            original=root/"原始结果"
            publish(self.base,COVER,original)
            dest=root/"新目录"
            report=export_comparison(self.run1,COVER,dest)
            self.assertTrue(report.is_file())
            self.assertEqual(json.loads((dest/"compare.json").read_bytes()),self.run1.report)
            with self.assertRaises(ValidationError):
                export_comparison(self.run1,COVER,dest)
            verified=verify_comparison(COVER,original,dest)
            self.assertEqual(verified.report["selected_mm"],4)
            self.assertEqual(replay(COVER,dest/"trial").report["decision"],"relieve")
            (dest/"trial"/"spacer.stl").write_bytes(b"stale")
            with self.assertRaises(ValidationError):
                verify_comparison(COVER,original,dest)
            (original/"board.json").write_bytes(b"changed")
            with self.assertRaises(ValidationError):
                verify_comparison(COVER,original,dest)

    def test_cli_blocked_when_heat_increases_and_replay_requires_no_private_input(self):
        from board_shell.retro_cli import main
        from contextlib import redirect_stdout
        import io
        with TemporaryDirectory() as place:
            original,dest=Path(place)/"original",Path(place)/"blocked"
            publish(self.base,COVER,original)
            with redirect_stdout(io.StringIO()) as fd:
                code=main(["compare","--stl",str(COVER),"--record",str(original),
                           "--floor-z","0","--max-edits","1","--spacers","4",
                           "--power","16","--rise","12","--flow","2.4","--output",str(dest)],SAMPLE)
                self.assertEqual(code,3)
                self.assertIn("air_short",fd.getvalue())
            self.assertFalse((dest/"trial").exists())
            self.assertTrue((dest/"compare.html").is_file())
            args=["verify-compare","--stl",str(COVER),"--comparison",str(dest)]
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(args,SAMPLE),0)
            (dest/"trial").mkdir()
            with self.assertRaises(ValidationError):
                verify_comparison(COVER,None,dest)

    def test_report_is_offline_keeps_critical_digits_escapes_board_and_marks_scope(self):
        from board_shell.spacer_report import html
        from copy import deepcopy
        rec=deepcopy(self.run1.report)
        rec["baseline"]["label"]='测试</script><img src=x onerror=alert(1)>'
        data=html(rec)
        self.assertNotIn("<img src=x",data)
        self.assertNotIn("https://",data)
        for token in ("0.99995","底盖","隔套","试装","有效风量","未实测","J2","trial/换板报告.html"):
            self.assertIn(token,data)


class InventoryEntry(unittest.TestCase):
    def test_standalone_launcher_selects_registered_sample_only(self):
        from contextlib import redirect_stderr
        import io
        import sys
        from unittest.mock import patch
        from importlib.util import spec_from_file_location, module_from_spec
        spec=spec_from_file_location("desktop_test",SAMPLE.parents[1]/"run.py")
        run=module_from_spec(spec)
        self.addCleanup(sys.path.__setitem__,slice(None),sys.path.copy())
        spec.loader.exec_module(run)
        with patch.object(sys,"argv",["run.py","--spacer-ui"]), patch("tkinter.Tk") as root, \
                patch("board_shell.window_icons.set_app_user_model_id"), \
                patch("board_shell.display.enable_system_dpi_awareness"), \
                patch("board_shell.ui.App") as app, patch("board_shell.ui_retrofit.open_retro") as start:
            root.return_value.after_idle.side_effect=lambda f:f()
            with redirect_stderr(io.StringIO()):
                run.main()
                start.assert_called_once_with(app.return_value,"jlc-b")
                sys.argv.append("--frame-ui")
                with self.assertRaises(SystemExit):
                    run.main()

    def test_input_guard_does_not_offer_results_for_an_empty_or_unknown_plate(self):
        from board_shell.spacer_compare import seating
        with self.assertRaises(ValidationError):
            seating(dict(options={},board=dict(items=[{}],missing=[])))
