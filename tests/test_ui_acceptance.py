"""Pure acceptance boundary tests; no Tk instance, external EDA or replay UI."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.ui_acceptance import AcceptanceError, ReadGate, VisibilityGate, verify_configuration, verify_native


class ReadGateTests(unittest.TestCase):
    def test_idle_without_result_keeps_waiting(self):
        gate = ReadGate(10)
        self.assertFalse(gate.observe(now=11, busy=False, ready=False))

    def test_stale_result_without_started_worker_cannot_pass(self):
        gate = ReadGate(10)
        with self.assertRaisesRegex(AcceptanceError, "busy"):
            gate.observe(now=11, busy=False, ready=True)

    def test_ready_while_worker_busy_does_not_advance(self):
        gate = ReadGate(10)
        self.assertFalse(gate.observe(now=11, busy=True, ready=True))
        self.assertTrue(gate.observe(now=12, busy=False, ready=True))

    def test_worker_error_wins_over_stale_success_predicate(self):
        gate = ReadGate(10, saw_busy=True)
        with self.assertRaisesRegex(AcceptanceError, "原生读取失败"):
            gate.observe(now=11, busy=False, ready=True, error="原生读取失败")

    def test_finished_worker_without_expected_result_fails_immediately(self):
        gate = ReadGate(10, saw_busy=True)
        with self.assertRaisesRegex(AcceptanceError, "不符合"):
            gate.observe(now=11, busy=False, ready=False)

    def test_deadline_wins_over_late_result(self):
        gate = ReadGate(10, timeout=5, saw_busy=True)
        with self.assertRaisesRegex(AcceptanceError, "超时"):
            gate.observe(now=15.001, busy=False, ready=True)

    def test_busy_stall_has_bounded_deadline(self):
        gate = ReadGate(10, timeout=5)
        with self.assertRaisesRegex(AcceptanceError, "超时"):
            gate.observe(now=16, busy=True, ready=False)


class VisibilityGateTests(unittest.TestCase):
    def test_normal_viewable_window_advances_without_changing_clock(self):
        gate = VisibilityGate()
        self.assertTrue(gate.observe(now=10, state="normal", viewable=True))
        self.assertEqual(gate.active_time(11), 11)
        self.assertIsNone(gate.hidden_since)

    def test_iconic_window_never_passes_even_if_mapping_flag_is_stale(self):
        gate = VisibilityGate()
        self.assertFalse(gate.observe(now=10, state="iconic", viewable=True))
        self.assertFalse(gate.observe(now=11, state="iconic", viewable=False))
        self.assertEqual(gate.active_time(11), 10)
        self.assertEqual(gate.hidden_since, 10)

    def test_normal_but_unmapped_and_withdrawn_are_both_wait_states(self):
        for state, viewable in (("normal",False),("withdrawn",True),("withdrawn",False)):
            with self.subTest(state=state, viewable=viewable):
                gate = VisibilityGate()
                self.assertFalse(gate.observe(now=20, state=state, viewable=viewable))
                self.assertEqual(gate.active_time(30), 20)

    def test_restoring_window_resumes_remaining_full_visible_hold(self):
        gate = VisibilityGate()
        deadline = gate.active_time(10) + 14
        self.assertFalse(gate.observe(now=15, state="iconic", viewable=False))
        self.assertEqual(deadline-gate.active_time(100), 9)
        self.assertTrue(gate.observe(now=100, state="normal", viewable=True))
        self.assertEqual(gate.total_paused, 85)
        self.assertEqual(deadline-gate.active_time(100), 9)
        self.assertEqual(gate.active_time(109), deadline)

    def test_repeated_minimizations_accumulate_without_resetting_native_gate(self):
        visibility = VisibilityGate()
        read = ReadGate(visibility.active_time(10), timeout=30, saw_busy=True)
        self.assertFalse(visibility.observe(now=15, state="iconic", viewable=False))
        self.assertTrue(visibility.observe(now=115, state="normal", viewable=True))
        self.assertFalse(visibility.observe(now=120, state="iconic", viewable=False))
        self.assertTrue(visibility.observe(now=220, state="normal", viewable=True))
        self.assertEqual(visibility.total_paused, 200)
        self.assertTrue(read.observe(now=visibility.active_time(225), busy=False, ready=True))

    def test_hidden_state_has_bounded_240_second_wait(self):
        gate = VisibilityGate()
        gate.observe(now=10, state="iconic", viewable=False)
        self.assertFalse(gate.observe(now=250, state="iconic", viewable=False))
        with self.assertRaisesRegex(AcceptanceError, "不可见.*240"):
            gate.observe(now=250.001, state="iconic", viewable=False)

    def test_late_restore_cannot_bypass_visibility_deadline(self):
        gate = VisibilityGate()
        gate.observe(now=10, state="iconic", viewable=False)
        with self.assertRaisesRegex(AcceptanceError, "未.*记为通过"):
            gate.observe(now=251, state="normal", viewable=True)


class ExplicitSelectionTests(unittest.TestCase):
    def setUp(self):
        self.pcb = {"holes": [{"id": "p" + name, "name": name, "origin": "standalone", "metallized": False}
                              for name in ("H1", "H2", "H3", "H4")]}
        self.panel = {"holes": [{"id": "s" + name, "layer": name} for name in ("S1", "S2", "S3", "S4")]}
        self.config = {"origin_x": 20, "origin_y": 20, "rotation_deg": 0, "tolerance_mm": .3,
                       "edge_tolerance_mm": .01, "selected_hole_ids": ["pH1", "pH2", "pH3", "pH4"],
                       "pairs": {"pH1": "sS1", "pH2": "sS2", "pH3": "sS4", "pH4": "sS3"},
                       "mechanical_input": {"mode": "stl", "units": "mm", "axis": "z", "level_mm": -1.5,
                                            "max_chord_error_mm": .02}}

    def test_explicit_known_sample_configuration_is_accepted_without_mutation(self):
        original = deepcopy((self.pcb, self.panel, self.config))
        verify_configuration(self.pcb, self.panel, self.config)
        self.assertEqual((self.pcb, self.panel, self.config), original)

    def test_fitted_origin_cannot_hide_fault(self):
        self.config["origin_x"] = 20.5
        with self.assertRaisesRegex(AcceptanceError, "基准"):
            verify_configuration(self.pcb, self.panel, self.config)

    def test_swapped_h3_pair_is_rejected(self):
        self.config["pairs"]["pH3"] = "sS3"
        with self.assertRaisesRegex(AcceptanceError, "配对"):
            verify_configuration(self.pcb, self.panel, self.config)

    def test_electronic_pth_cannot_replace_mount(self):
        self.pcb["holes"][2]["metallized"] = True
        with self.assertRaisesRegex(AcceptanceError, "PTH"):
            verify_configuration(self.pcb, self.panel, self.config)

    def test_unselected_mount_cannot_be_called_four_checked(self):
        self.config["selected_hole_ids"].pop()
        with self.assertRaisesRegex(AcceptanceError, "四个"):
            verify_configuration(self.pcb, self.panel, self.config)

    def test_missing_native_coverage_is_rejected(self):
        pcb = {"eda_version": "4.1.126.e878aa07", "component_count": 13, "components": [{}] * 13,
               "holes": [{}] * 24, "coverage": {"status": "incomplete"},
               "source_files": {"board.epcb2": "digest"}, "source_sha256": "digest"}
        with self.assertRaisesRegex(AcceptanceError, "覆盖"):
            verify_native(pcb)


if __name__ == "__main__":
    unittest.main()
