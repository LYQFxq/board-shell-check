"""Package-harness planning tests; no EXE, EDA, UI or acceptance evidence."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("stl_package_plan_under_test",ROOT/"scripts/package_regression_stl.py")
plan=importlib.util.module_from_spec(spec)
spec.loader.exec_module(plan)


class PackagePlanningTests(unittest.TestCase):
    def test_three_pairs_are_preserved_without_a_fourth_or_nearest_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);samples=base/"samples";mesh=samples/"stl-original/partial.stl"
            mesh.parent.mkdir(parents=True);mesh.write_bytes(b"unit-test-source-hash-only")
            case=base/"10-partial";case.mkdir();path=case/"检查结果.json"
            config={"pairs":{"A":"STL:S1","B":"STL:S2","D":"STL:S3"},"selected_hole_ids":["A","B","D"],
                    "mechanical_input":dict(plan.SECTION)}
            report={"software":"Unit-test 0.3.1","pcb":{"pcb_id":plan.EXPECTED_PCB},
                    "panel":{"format":"stl-section/1","source_sha256":hashlib.sha256(mesh.read_bytes()).hexdigest()},
                    "config":copy.deepcopy(config),"sources":{"mechanical_stl":{"filename":mesh.name,"sha256":hashlib.sha256(mesh.read_bytes()).hexdigest()}}}
            path.write_text(json.dumps(report),encoding="utf-8")
            (case/"config.json").write_text(json.dumps(config),encoding="utf-8")
            resolved=plan.resolve_case(path,samples)
            self.assertEqual(resolved["config"],config)
            self.assertEqual(len(resolved["config"]["pairs"]),3)
            self.assertNotIn("C",resolved["config"]["pairs"])
            self.assertEqual(resolved["stl_relative"].as_posix(),"stl-original/partial.stl")
            report["sources"]["mechanical_stl"]["filename"]="../partial.stl"
            path.write_text(json.dumps(report),encoding="utf-8")
            with self.assertRaises(plan.helper.PackageRegressionError):
                plan.resolve_case(path,samples)

    def test_development_environment_is_removed_and_restored_after_error(self):
        supplied={name:"unit-test-value" for name in plan.REMOVED_ENVIRONMENT}
        with patch.dict(os.environ,supplied):
            with self.assertRaisesRegex(RuntimeError,"test interruption"):
                with plan.development_environment_removed():
                    self.assertTrue(all(key not in os.environ for key in supplied))
                    raise RuntimeError("test interruption")
            self.assertEqual({key:os.environ[key] for key in supplied},supplied)

    def test_negative_checks_do_not_request_a_native_project(self):
        class FakeHarness:
            commands=[]
            def invoke(self,label,arguments,expect_success=True):
                self.commands.append((label,arguments,expect_success))
                return {"exit_code":2,"diagnostic":"--stl-units 不能猜; STL 截面不在网格内部; 开边 请重新导出闭合网格"}
        fake=FakeHarness()
        outcomes=plan.reject_invalid_inputs(fake,Path("unit-test-inputs"))
        self.assertEqual(len(outcomes),3)
        self.assertTrue(all("--project" not in command and not expected for _,command,expected in fake.commands))
        self.assertTrue(all(outcome["actual_frozen_exe_native_read"] is False for outcome in outcomes))

    def test_unrelated_exe_failure_cannot_pass_as_input_rejection(self):
        class FakeBrokenHarness:
            def invoke(self,*_args,**_kwargs):
                return {"exit_code":1,"diagnostic":"Missing DLL: launch failed"}
        with self.assertRaises(plan.helper.PackageRegressionError):
            plan.reject_invalid_inputs(FakeBrokenHarness(),Path("unit-test-inputs"))


if __name__=="__main__":
    unittest.main()
