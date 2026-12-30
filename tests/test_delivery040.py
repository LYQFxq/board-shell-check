"""Release evidence must fail closed on partial, stale or mislabeled native flows."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "src")]
import prepare_local_update_v040 as delivery
from check_native_flow_v040 import EXPECTED


class DeliveryTests(unittest.TestCase):
    def test_archived_inputs_match_complete_snapshot_after_omitting_only_non_runtime_files(self):
        inputs = {"cases.json":"a"*64, "control-board-family/normal/pcb/main.epcb2":"b"*64}
        inherited = {"control-board-family/library-discovery.json":"0"*64,
                     "control-board-family/library-discovery-exact.json":"1"*64,
                     "control-board-family/library-discovery-passives.json":"2"*64,
                     "control-board-family/native-build.json":"3"*64,
                     "control-enclosure/assembly-tall-cap.json":"4"*64}
        original = {**inputs, **inherited}
        self.assertTrue(delivery.samples_match(original,original))
        self.assertTrue(delivery.samples_match(original,inputs))
        for tree in ({"cases.json":"a"*64}, {**inputs,"cases.json":"changed"},
                     {**inputs,"private.json":"added"}, {**inputs,"control-board-family/native-build.json":"3"*64}):
            self.assertFalse(delivery.samples_match(original,tree))

    def test_control_comparison_keeps_origin_and_hole_identity_and_binds_the_stl_fingerprint(self):
        from crosscheck_controls_v040 import checked_engine_data
        def data(**extra):
            cfg={"area_id":"a","origin_x":20,"pairs":{"H1":"S1"},"selected_hole_ids":["H1"],
                 "mechanical_input":{"mode":"stl","axis":"z","units":"mm","level_mm":-1.5,**extra}}
            return {"pcb":{"pcb_id":"id"},"panel":{"format":"stl-section/1","source_sha256":"a"*64},
                    "config":cfg,"result":{"config":cfg,"rows":[{"dx":0}]}}
        plain=data()
        ui=data(source_sha256="a"*64,scope="selected-hole-section-not-full-3d")
        ui["config"]["independent_holes_confirmed"]=False
        self.assertEqual(checked_engine_data(plain),checked_engine_data(ui))
        self.assertIn("source_sha256",ui["config"]["mechanical_input"])
        for field,value in (("origin_x",21),("pairs",{"H1":"S2"})):
            changed=deepcopy(ui)
            changed["config"][field]=value
            self.assertNotEqual(checked_engine_data(plain),checked_engine_data(changed))
        for altered in (data(source_sha256="b"*64,scope="selected-hole-section-not-full-3d"),
                        data(source_sha256="a"*64,scope="unbounded")):
            with self.assertRaises(ValueError):
                checked_engine_data(altered)

    def test_archive_keeps_the_imports_of_every_included_source_test(self):
        import ast
        source = ROOT / "scripts"
        scripts = {p.stem: p for p in source.glob("*.py")}
        for folder in (ROOT / "tests", source):
            for path in folder.glob("*.py"):
                if not delivery.source_allowed(path):
                    continue
                for node in ast.walk(ast.parse(path.read_text("utf-8-sig"))):
                    imports = ([node.module] if isinstance(node, ast.ImportFrom) else
                               [n.name for n in node.names] if isinstance(node, ast.Import) else [])
                    for mod in imports:
                        if mod in scripts:
                            self.assertTrue(delivery.source_allowed(scripts[mod]), f"{path.name} needs {mod}")

    def test_pending_and_accepted_packages_need_separate_native_control_proof(self):
        self.assertIn("flow", delivery.gate_files(True))
        self.assertIn("flow", delivery.gate_files(False))
        self.assertIn("gui", delivery.gate_files(False))
        self.assertNotIn("gui", delivery.gate_files(True))

    def setUp(self):
        self.src = {"src/board_shell/ui.py": "a" * 64}
        fixtures = json.loads((ROOT / "samples/cases.json").read_text("utf-8"))
        self.ids = {"baseline", "h3-offset", "overrun", *(case["id"] for case in fixtures["cases"])}
        self.assertEqual(self.ids, set(EXPECTED))
        cases = [{"case": k, "status": v, "report_recomputed": True,
                  "pairs": 3 if k == "stl-h3-nonround-manual" else 4}
                 for k, v in EXPECTED.items()]
        data = {item["case"]: item for item in cases}
        data["h3-offset"].update(first_target="hole", x_mm=2.00014,
                                 comparison={"target":"H3", "change":"新增不通过"})
        data["stl-right-v-notch"]["first_target"] = "outline"
        data["local-rib"].update(first_target="obstacle", overlap_mm=1.8)
        self.proof = {
            "version":"0.4.0", "schema":"board-shell-native-controls/1", "passed":True, "completed":True,
            "application_source_files":self.src, "test_sha256":"b"*64, "visible_window_acceptance":False,
            "mode":"withdrawn-native-controls", "samples_unchanged":True, "callback_errors":0,
            "native_reads":{"list":27, "geometry":56}, "counts":{"pass":6, "fail":15, "incomplete":6},
            "cases":cases, "variants":[
                {"case":name, "gap_mm":gap, "status":status, "preview_matches_native_recheck":True,
                 "report_recomputed":True, "comparison":{"change":change, "target":"C4", "delta_mm":delta}}
                for name, gap, status, change, delta in
                (("variant-28.3", .5, "fail", "仍缺净距", .5), ("variant-29", 1.2, "pass", "已消除", .7))]
        }

    def check(self, data):
        from validate_flow_v040 import validate_flow
        validate_flow(data, self.src, "b"*64, self.ids)

    def test_current_control_proof_is_tied_to_the_writer_and_cannot_relabel_history(self):
        from board_shell import __version__, DESKTOP_BUILD
        from validate_flow_v040 import validate_flow
        current = dict(self.proof, version=__version__)
        validate_flow(current, self.src, "b"*64, self.ids, writer_version=__version__)
        for wrong in ("0.4.0", DESKTOP_BUILD, "unrelated "+__version__, None):
            with self.subTest(version=wrong), self.assertRaises(ValueError):
                validate_flow(dict(current, version=wrong), self.src, "b"*64, self.ids,
                              writer_version=__version__)
        with self.assertRaises(ValueError):
            self.check(current)

    def test_current_report_writer_round_trip_keeps_checks_for_wrong_version_and_geometry(self):
        from tempfile import TemporaryDirectory
        from board_shell import __version__, DESKTOP_BUILD
        from board_shell.core import check_geometry
        from board_shell.report import export_report
        from verify_reports_v040 import fixture, verify_one, Error
        pcb, panel, config = fixture()
        with TemporaryDirectory() as td:
            report = Path(td)/"case"
            export_report(report, pcb, panel, config, check_geometry(pcb, panel, config),
                          {"mechanical": "section-only.stl"})
            file = report/"检查结果.json"
            before = file.read_bytes()
            sample = json.loads(before.decode("utf-8-sig"))
            self.assertTrue(verify_one(file, analytical=True)["full_result_recomputation_equal"])
            self.assertEqual(before, file.read_bytes())
            with self.assertRaises(Error):
                verify_one(file)
            for version in ("0.4.0", DESKTOP_BUILD, "1"+__version__, "unknown "+__version__):
                wrong = dict(sample, software=sample["software"].replace(__version__, version))
                file.write_text(json.dumps(wrong, ensure_ascii=False), encoding="utf8")
                with self.subTest(version=version), self.assertRaises(Error):
                    verify_one(file, analytical=True)
            broken = deepcopy(sample)
            broken["result"]["status"] = "fail" if sample["result"]["status"] == "pass" else "pass"
            file.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf8")
            with self.assertRaises(Error):
                verify_one(file, analytical=True)

    def test_full_control_record_can_pass_without_claiming_final_window(self):
        self.check(self.proof)

    def test_malformed_or_old_proof_does_not_become_a_pass(self):
        for patch in ({"native_reads":{"list":27, "geometry":54}}, {"callback_errors":1},
                      {"samples_unchanged":False}, {"visible_window_acceptance":True},
                      {"mode":"fixtures"}, {"application_source_files":{}}, {"test_sha256":"c"*64}):
            with self.subTest(modified=patch), self.assertRaises(ValueError):
                self.check({**self.proof, **patch})

    def test_repeated_or_changed_case_never_counts_twice(self):
        for patch in ({"status":"incomplete"}, {"report_recomputed":False},
                      {"case":"control-normal"}, {"pairs":0}):
            data = deepcopy(self.proof)
            data["cases"][0].update(patch)
            with self.subTest(modified=patch), self.assertRaises(ValueError):
                self.check(data)

    def test_recheck_is_mandatory_and_false_resolution_is_rejected(self):
        for key, value in (("gap_mm", .3), ("gap_mm", float("nan")),
                           ("preview_matches_native_recheck",False), ("status","pass"),
                           ("comparison",{"target":"C4", "change":"已消除"})):
            data = deepcopy(self.proof)
            data["variants"][0][key] = value
            with self.subTest(modified=key), self.assertRaises(ValueError):
                self.check(data)


if __name__ == "__main__":
    unittest.main()
