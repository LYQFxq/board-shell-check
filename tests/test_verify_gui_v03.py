"""Offline verifier mutation tests; actual normal exports stay read-only."""
import copy
import importlib.util
import json
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("gui_verifier_under_test",ROOT/"scripts/verify_gui_v03.py")
verify=importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)
# Exact historical exports are test fixtures, not current GUI acceptance.
# Keep them with the tests so a clean source package does not silently skip.
GUI=ROOT/"tests/fixtures/v031-normal/gui-normal.json"
NATIVE=ROOT/"tests/fixtures/v031-normal/native-normal.json"


@unittest.skipUnless(GUI.is_file() and NATIVE.is_file(),"Actual normal GUI export/native baseline not present")
class GuiVerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        gui=json.loads(GUI.read_text("utf-8"));native=json.loads(NATIVE.read_text("utf-8"))
        if not str(gui.get("software","")).endswith(verify.VERSION) or not str(native.get("software","")).endswith(verify.VERSION):
            raise unittest.SkipTest("Actual current-version GUI/native exports not present; historical evidence is not upgraded")
    def setUp(self):
        self.gui=json.loads(GUI.read_text("utf-8"))
        self.native=json.loads(NATIVE.read_text("utf-8"))

    def test_actual_normal_metadata_difference_keeps_exact_numeric_comparison(self):
        record=verify.compare_reports(self.gui,self.native)
        self.assertTrue(record["whole_gui_result_recomputed_equal"])
        self.assertTrue(record["native_numeric_result_exactly_equal"])
        self.assertEqual(record["selected_holes"],4)

    def test_self_consistent_changed_geometry_cannot_pass_native_comparison(self):
        changed=copy.deepcopy(self.gui)
        changed["pcb"]["holes"][0]["x"]+=.1
        changed["result"]=verify.check_geometry(changed["pcb"],changed["panel"],changed["config"])
        with self.assertRaises(verify.VerificationError):verify.compare_reports(changed,self.native)

    def test_unknown_mechanical_option_is_not_silently_normalized_away(self):
        changed=copy.deepcopy(self.gui)
        changed["config"]["mechanical_input"]["unreviewed_transform"]=True
        changed["result"]=verify.check_geometry(changed["pcb"],changed["panel"],changed["config"])
        with self.assertRaises(verify.VerificationError):verify.compare_reports(changed,self.native)


class VersionGateTests(unittest.TestCase):
    def test_historical_report_cannot_be_accepted_as_current(self):
        with self.assertRaises(verify.VerificationError):verify.compare_reports({"software":"历史0.3.0"},{"software":"历史0.3.0"})


if __name__=="__main__":unittest.main()
