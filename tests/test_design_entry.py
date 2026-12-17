"""Design file and self-check entry points used by frozen and source builds."""
from contextlib import redirect_stderr
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import test_layout_ui as layout_tests

ROOT=Path(__file__).resolve().parents[1]


class EntryPoints(unittest.TestCase):
    def test_accepts_a_dropped_design_and_rejects_mixed_source_flags(self):
        spec=importlib.util.spec_from_file_location("desktop_entry",ROOT/"run.py")
        app=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(app)
        self.assertEqual(app.desktop_args(["工程 B.BSCPROJ"]),["--design-project","工程 B.BSCPROJ"])
        self.assertEqual(app.desktop_args(["--project","a.eprj3"]),["--project","a.eprj3"])
        for args in (["--design-ui","--trial-ui"],["--design-project","p.bscproj","--version"],
                     ["--design-self-test","new","--design-ui"]):
            with patch.object(sys,"argv",["run.py",*args]),redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                app.main()



class DesignControls(unittest.TestCase):
    setUp=layout_tests.LayoutControls.setUp
    wait=layout_tests.LayoutControls.wait

    def test_self_check_outputs_roundtrip_and_does_not_modify_sample(self):
        from board_shell.design_acceptance import exercise
        from board_shell.ui_layout import start_design
        dest=self.folder/"新目录"
        exercise(self.app,dest)
        data=json.loads((dest/"self-test.json").read_text("utf8"))
        self.assertTrue(data["passed"])
        self.assertFalse(data["live_eda"])
        self.assertGreaterEqual(len(data["stages"]),7)
        self.assertFalse(list((dest/"错窗").glob("*.dxf")))
        self.assertEqual(len(list((dest/"复位").glob("*.stl"))),2)
        src=dest/"镜头错窗.bscproj"
        before=src.read_bytes()
        w=start_design(self.app,src,as_copy=True)
        self.wait(w)
        self.assertIsNone(w.project_path)
        self.assertTrue(w.changed)
        self.assertEqual(w.report["reuse"]["status"],"change")
        self.assertEqual(src.read_bytes(),before)
        w.close()
        w=start_design(self.app,src)
        self.wait(w)
        self.assertEqual(w.project_path,src)
        self.assertFalse(w.changed)
        self.assertRaises(FileExistsError,exercise,self.app,dest)
