"""黑盒验证同一条旧壳改造请求的 MCP 输入、建议和边界。"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="合榫 集成检查 ")
        self.addCleanup(tmp.cleanup)
        self.records = Path(tmp.name)

    def rpc(self, *messages, version="2025-11-25"):
        items = [{"method":"initialize", "id":0, "params":{
            "protocolVersion":version, "capabilities":{},
            "clientInfo":{"name":"acceptance","version":"1"}}},
            {"method":"notifications/initialized"}]
        items += [dict(method=m, id=i, params=p) for i,(m,p) in enumerate(messages,1)]
        data = "".join(json.dumps(dict(jsonrpc="2.0", **r),ensure_ascii=False)+"\n" for r in items)
        p = subprocess.run([sys.executable, "-I","-B","-X","utf8",str(ROOT/"scripts"/"hesun_mcp.py"),
                            "--records",str(self.records)],cwd=self.records, input=data,
                           encoding="utf8",capture_output=True,check=True,timeout=15)
        results = [json.loads(line) for line in p.stdout.splitlines()]
        self.assertEqual([r["id"] for r in results],list(range(len(messages)+1)))
        return results

    def review(self, **args):
        response = self.rpc(("tools/call",{"name":"review_retrofit","arguments":args}))[1]
        self.assertIn("result",response)
        r = response["result"]
        self.assertFalse(r["isError"], r)
        self.assertEqual(json.loads(r["content"][0]["text"]),r["structuredContent"])
        return r["structuredContent"]

    def test_new_board_recheck_each_choice_from_original(self):
        r = self.review(before="A", board_id="B", aligned=True, support="S1",
                        direction="right", shifts_mm=[1.5,1.78,1.8])
        self.assertEqual(r["change"]["mounting_holes"],"沿用")
        self.assertEqual(r["change"]["changed_centres"],2)
        plane=r["plane"]
        self.assertEqual(plane["current"][0]["nearest"],"J1.2")
        self.assertEqual(plane["current"][0]["gap_mm"],-1.58)
        self.assertEqual([i["usable"] for i in plane["trials"]],[False,False,True])
        self.assertEqual(plane["trials"][1]["gap_mm"],0.2)
        self.assertLess(plane["trials"][1]["reserve_margin_mm"],0)
        self.assertEqual(plane["candidate"]["shift_mm"],1.8)
        self.assertEqual(plane["candidate"]["gap_mm"],0.22)
        self.assertEqual(r["status"],"need_measurements")
        self.assertFalse(r["production_ready"])

    def test_measured_stack_and_air_control_overall_decision(self):
        dims=dict(inner_mm=25.3,board_mm=1.6,rear_mm=2.6,head_mm=1.2,
                  reserve_mm=.5,error_mm=.2,spacers_mm=[4,4.6,5,6],stack_mm=18.2)
        air=dict(kind="vented",power_w=18,allowed_rise_k=10,flow_m3h=4.2)
        r=self.review(board_id="B",support="S1",direction="right",shifts_mm=[1.8],
                      stack=dims,cooling=air)
        self.assertEqual(r["stack"]["selected_mm"],4.6)
        self.assertEqual((r["stack"]["bottom_mm"],r["stack"]["top_mm"]),(.6,.7))
        self.assertEqual(r["cooling"]["estimated_rise_k"],12.768)
        self.assertEqual(r["cooling"]["required_m3h"],5.362)
        self.assertEqual(r["status"],"blocked")
        self.assertIn("airflow_short",r["blockers"])
        self.assertFalse(r["production_ready"])

    def test_fan_nameplate_is_not_an_installed_measurement(self):
        r=self.review(board_id="B",support="S1",direction="right",shifts_mm=[1.8],
                      cooling=dict(kind="vented",power_w=18,allowed_rise_k=10,rated_flow_m3h=4.2))
        c=r["cooling"]
        self.assertEqual(c["status"],"unknown")
        self.assertIsNone(c["estimated_rise_k"])
        self.assertEqual(c["required_m3h"],5.362)
        self.assertIn("cooling.flow_m3h",r["missing"])
        self.assertEqual(r["status"],"need_measurements")
        self.assertTrue(any("标称" in s and "装机" in s for s in r["next_steps"]))


    def test_sealed_case_never_uses_ventilation_or_passes_thermal(self):
        dims=dict(inner_mm=25.3,board_mm=1.6,rear_mm=2.6,head_mm=1.2,
                  reserve_mm=.5,error_mm=.2,spacers_mm=[4.6],stack_mm=18.2)
        r=self.review(board_id="A",stack=dims,
                      cooling=dict(kind="sealed",power_w=18,allowed_rise_k=10,flow_m3h=8))
        self.assertEqual(r["cooling"]["status"],"not_applicable")
        self.assertIsNone(r["cooling"]["estimated_rise_k"])
        self.assertIsNone(r["cooling"]["required_m3h"])
        self.assertEqual(r["status"],"need_measurements")
        self.assertIn("cooling.sealed_test",r["missing"])
        self.assertTrue(any("密闭" in s and "实测" in s for s in r["next_steps"]))



    def test_shift_limit_finds_earliest_rectified_step_without_overstepping(self):
        ctrl=dict(board_id="B",support="S1",direction="right")
        no=self.review(**ctrl,max_shift_mm=1.78)
        self.assertIsNone(no["plane"]["candidate"])
        self.assertIn("plane_unresolved",no["blockers"])
        edge=self.review(**ctrl,max_shift_mm=1.79)
        self.assertEqual(edge["plane"]["candidate"]["shift_mm"],1.79)
        full=self.review(**ctrl,max_shift_mm=2)
        self.assertEqual(full["plane"]["candidate"]["shift_mm"],1.8)
        self.assertEqual(full["plane"]["step_mm"],0.05)
        other=self.review(board_id="C",support="S2",direction="down",max_shift_mm=2.5)
        self.assertEqual(other["plane"]["candidate"]["shift_mm"],1.75)
        self.assertEqual(other["plane"]["candidate"]["nearest"],"J1.1")



    def test_resume_incomplete_other_support(self):
        from dataclasses import replace
        from board_shell.reuse_sheet import load_job, save_job
        job=load_job(ROOT/"samples"/"hesun-mcp"/"B.json")
        spot, other = job.spots
        mismatch=replace(other,mounted=True)
        path=self.records/"其他支点待核.json"
        save_job(replace(job,spots=(spot,mismatch)),path)
        before=path.read_bytes()
        r=self.review(board_id="local:"+path.name,support="S1",direction="right",shifts_mm=[1.8])
        self.assertTrue(r["plane"]["trials"][0]["projection_clear"])
        self.assertEqual(r["plane"]["trials"][0]["unresolved"],["S2"])
        self.assertIsNone(r["plane"]["candidate"])
        self.assertIn("plane_unresolved",r["blockers"])
        self.assertTrue(any("S2" in line for line in r["next_steps"]))
        self.assertEqual(path.read_bytes(),before)



    def test_shared_demo_and_legacy_client_use_the_same_contract(self):
        name="hesun_retrofit_demo"
        result=self.rpc(("prompts/list",{}),("prompts/get",{"name":name}),
                        ("prompts/get",{"name":name,"arguments":{"anything":1}}),
                        ("tools/call",{"name":"review_retrofit","arguments":{"board_id":"A"}}),
                        version="2024-11-05")
        self.assertIn("prompts",result[0]["result"]["capabilities"])
        self.assertIn(name,[p["name"] for p in result[1]["result"]["prompts"]])
        answer=result[2]["result"]["messages"][0]
        self.assertEqual(answer["role"],"user")
        self.assertTrue(all(k in answer["content"]["text"] for k in ("S1","S2","标称","密闭")))
        self.assertEqual(result[3]["error"]["code"],-32602)
        self.assertNotIn("structuredContent",result[4]["result"])
        self.assertEqual(json.loads(result[4]["result"]["content"][0]["text"])["board_id"],"A")



    def test_changed_mounting_and_outline_cannot_be_treated_as_accepted(self):
        from dataclasses import replace
        from board_shell.reuse_sheet import load_job, save_job
        job=load_job(ROOT/"samples"/"hesun-mcp"/"A.json")
        edited=replace(job.plate,holes=job.plate.holes[:-1])
        save_job(replace(job,plate=edited),self.records/"少一个孔.json")
        r=self.review(board_id="local:少一个孔.json",before="A",aligned=True,
                      stack=dict(inner_mm=25.3,board_mm=1.6,rear_mm=2.6,head_mm=1.2,
                                 reserve_mm=.5,error_mm=.2,spacers_mm=[4.6],stack_mm=18.2),
                      cooling=dict(kind="vented",power_w=12,allowed_rise_k=10,flow_m3h=4))
        self.assertEqual(r["change"]["mounting_holes"],"待补量")
        self.assertEqual(r["status"],"need_measurements")
        self.assertIn("change.mounting_holes",r["missing"])
        self.assertTrue(any("安装孔" in s for s in r["next_steps"]))



    def test_positive_gap_short_of_target_is_not_contact(self):
        r=self.review(board_id="B",support="S1",direction="right",shifts_mm=[1.5,1.78,1.8])
        base,near,ok=r["plane"]["trials"]
        self.assertEqual([p["relation"] for p in (base,near,ok)],
                         ["overlap","separated_below_reserve","separated"])
        self.assertAlmostEqual(near["calculated_gap_mm"],0.199661929,places=8)
        self.assertIn("未接触",near["note"])
        self.assertNotIn("或相切",near["note"])
        self.assertIn("0.000338",near["note"])
        r=self.rpc(("tools/call",dict(name="check_board",arguments={
            "board_id":"B","support":"S1","dx_mm":1.78})))[1]["result"]["structuredContent"]
        self.assertEqual(r["supports"][0]["relation"],near["relation"])
        self.assertEqual(r["supports"][0]["rounding_note"],near["note"])



    def test_comparison_reports_only_uniquely_matched_pin_centres(self):
        values = self.rpc(*[("tools/call",dict(name="compare_boards",
            arguments=dict(before="A",after="B",aligned=on))) for on in (True,False)])
        yes, no = (v["result"]["structuredContent"] for v in values[1:])
        self.assertEqual((yes["matched_centres"],yes["changed_centres"]),(19,2))
        self.assertEqual([m["ref"] for m in yes["centre_moves"]],["J1.1","J1.2"])
        self.assertIsNone(no["matched_centres"])
        self.assertIsNone(no["changed_centres"])
        r = self.review(before="A",board_id="B",aligned=True)
        self.assertEqual(r["change"]["matched_centres"],19)



    def test_sealed_case_flags_foreign_measurements(self):
        r = self.review(board_id="A",cooling=dict(kind="sealed",power_w=18,
                         allowed_rise_k=10,flow_m3h=4.2,rated_flow_m3h=6))
        c = r["cooling"]
        self.assertEqual(c["power_w"],18)
        self.assertEqual(c["ignored_fields"],["allowed_rise_k","flow_m3h","rated_flow_m3h"])
        self.assertIsNone(c["estimated_rise_k"])
        self.assertIn("结温",c["scope"])
        self.assertIn("忽略",c["scope"])
        self.assertEqual(self.review(board_id="A",cooling={"kind":"sealed"})["cooling"]["ignored_fields"],[])



    def test_missing_production_geometry_survives_good_height_and_air(self):
        dims=dict(inner_mm=25.3, board_mm=1.6, rear_mm=2.6,head_mm=1.2,
                  reserve_mm=.5,error_mm=.2,spacers_mm=[4.6],stack_mm=18.2)
        r=self.review(board_id="A",stack=dims,
                      cooling=dict(kind="vented",power_w=18,allowed_rise_k=10,flow_m3h=8))
        self.assertFalse(r["plane"]["complete"])
        self.assertTrue(r["plane"]["current_usable"])
        self.assertIn("plane.coverage",r["missing"])
        self.assertTrue(any("焊锡" in step for step in r["next_steps"]))
        self.assertEqual(r["status"],"need_measurements")
        self.assertFalse(r["production_ready"])
