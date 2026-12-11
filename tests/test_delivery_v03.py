"""Pure delivery policy/gate checks. No copying, archiving, EDA or UI."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("v03_delivery_gates_under_test",ROOT/"scripts/finalize_delivery_v03.py")
delivery=importlib.util.module_from_spec(spec)
spec.loader.exec_module(delivery)


def records():
    labels=[f"{i:02}-test-only" for i in range(1,11)]
    native={"status":"completed","actual_native_cases_completed":10,"input_files_unchanged":True,
            "cases":[{"case":label,"actual_native_cli_read":True,"json_recomputed_equal":True,"status":"incomplete","expected_status":"incomplete"} for label in labels]}
    package={"passed":True,"version":"0.3.1","cases":[{"case":label,"actual_frozen_exe_native_read":True,
        "json_recomputed_equal":True,"matches_source_native_numeric_result":True,"explicit_pairs_preserved":True} for label in labels]}
    for key in ("input_files_unchanged","original_samples_unchanged","original_runtime_unchanged","copied_runtime_unchanged","native_source_reports_unchanged"):package[key]=True
    report={"passed":True,"reports_unchanged":True,"reports":[{"case":label,"full_result_recomputation_equal":True} for label in labels]}
    gui={"passed":True,"version":"0.3.1","same_host":True,"cases":[{"case":"unit-test-only"}]}
    build={"version":"0.3.1","application_source_files":{"fixture":"not-real-evidence"},"entry_sha256":"unit-test"}
    video={"technical_checks_passed":True,"manual_visual_review":{"passed":True},"input_media_unchanged":True,
           "no_synthetic_ui":True,"jobs":[{"id":"review"},{"id":"promo"}]}
    return [native,package,report,gui,build,video]


class DeliveryGateTests(unittest.TestCase):
    def test_previous_version_acceptance_is_rejected(self):
        for index in (1,3,4):
            data=records();data[index]["version"]="0.3.0"
            with self.subTest(index=index),self.assertRaises(delivery.prep.DeliveryError):delivery.validate_record_flags(*data)

    def test_expected_incomplete_cases_can_be_accepted_without_claiming_design_pass(self):
        data=records()
        self.assertEqual(len(delivery.validate_record_flags(*data)),10)
        self.assertTrue(all(case["status"]=="incomplete" for case in data[0]["cases"]))

    def test_missing_or_failed_required_gate_is_never_assumed_passed(self):
        fields=[(0,"status"),(0,"input_files_unchanged"),(1,"passed"),(1,"original_runtime_unchanged"),
                (1,"native_source_reports_unchanged"),(2,"reports_unchanged"),(3,"passed"),(3,"same_host"),
                (4,"application_source_files"),(5,"technical_checks_passed"),(5,"manual_visual_review"),(5,"no_synthetic_ui")]
        for index,key in fields:
            for missing in (True,False):
                with self.subTest(index=index,key=key,missing=missing):
                    data=records()
                    if missing:data[index].pop(key)
                    else:data[index][key]=False
                    with self.assertRaises(delivery.prep.DeliveryError):delivery.validate_record_flags(*data)

    def test_case_counts_sets_and_actual_native_flags_are_required(self):
        for mutation in ("count","different-case","not-native","wrong-expected"):
            with self.subTest(mutation=mutation):
                data=records()
                if mutation=="count":data[0]["cases"].pop()
                elif mutation=="different-case":data[1]["cases"][0]["case"]="other"
                elif mutation=="not-native":data[0]["cases"][0]["actual_native_cli_read"]=False
                else:data[0]["cases"][0]["expected_status"]="pass"
                with self.assertRaises(delivery.prep.DeliveryError):delivery.validate_record_flags(*data)

    def test_white_lists_keep_current_docs_and_exclude_research_inputs(self):
        prep=delivery.prep
        self.assertTrue(prep.current_doc(Path("v0.3安装与复现.md")))
        self.assertTrue(prep.current_doc(Path("v0.2读取适配实测说明.md")))
        self.assertFalse(prep.current_doc(Path("安装与复现.md")))
        self.assertFalse(prep.current_doc(Path("v0.2视频脚本.md")))
        for name in ("library-discovery.json","library-discovery-extras.json","native-build.json","assembly-tall-cap.json"):
            self.assertFalse(prep.sample_allowed(Path(name)))
        self.assertIn("private-runtime",prep.BLOCKED)
        self.assertIn("research",prep.BLOCKED)
        self.assertIn("recording-v031-final",prep.LOCAL_RECORDING_DIRS)
        self.assertTrue(prep.media_authoring_allowed(Path("work/recording-v03/narration.wav")))
        self.assertFalse(prep.media_authoring_allowed(Path("work/recording-v03/models/config.json")))
        self.assertFalse(prep.media_authoring_allowed(Path("work/recording-v03/weights.onnx")))
        self.assertFalse(prep.media_authoring_allowed(Path("work/recording-v03/.venv/site-packages/tool.py")))

    def test_all_six_current_gui_exports_must_have_independent_numeric_checks(self):
        fields=("passed","whole_gui_result_recomputed_equal","whole_native_result_recomputed_equal",
                "native_numeric_result_exactly_equal","input_sources_equal","geometry_and_coverage_equal",
                "configuration_equal_after_documented_ui_metadata_normalization")
        record={"version":"0.3.1","passed":True,"all_six_gui_reports_verified":True,"report_files_unchanged":True,
                "reports":[dict(case=case,native_case=native,**{field:True for field in fields})
                           for case,native in delivery.GUI_CASES.items()]}
        delivery.validate_gui_report_flags(record)
        for mutation in ("old-version","one-case","missing-case","wrong-baseline","not-recomputed","changed-input"):
            with self.subTest(mutation=mutation):
                changed=copy.deepcopy(record)
                if mutation=="old-version":changed["version"]="0.3.0"
                elif mutation=="one-case":changed["reports"]=changed["reports"][:1]
                elif mutation=="missing-case":changed["reports"][0]["case"]="other"
                elif mutation=="wrong-baseline":changed["reports"][0]["native_case"]="other"
                elif mutation=="not-recomputed":changed["reports"][0]["whole_gui_result_recomputed_equal"]=False
                else:changed["report_files_unchanged"]=False
                with self.assertRaises(delivery.prep.DeliveryError):delivery.validate_gui_report_flags(changed)

    def test_file_gate_rejects_stale_hash_and_path_escape_without_copying(self):
        file=ROOT/"src/board_shell/__init__.py"
        self.assertEqual(delivery.verify_file_record(file.parent,{"filename":file.name,"sha256":delivery.sha(file)},"unit-test"),file)
        for record in ({"filename":file.name,"sha256":"0"*64},{"filename":"../__init__.py","sha256":delivery.sha(file)}):
            with self.assertRaises(delivery.prep.DeliveryError):delivery.verify_file_record(file.parent,record,"unit-test")


if __name__=="__main__":unittest.main()
