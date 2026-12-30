"""Exercise the actual stdio contract, including Chinese paths and optional inputs."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HesunMCP(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="合榫 预检 ")
        self.addCleanup(temp.cleanup)
        self.records = Path(temp.name)

    def exchange(self, *requests):
        messages = [
            {"jsonrpc":"2.0", "id":0, "method":"initialize", "params":{
                "protocolVersion":"2025-06-18", "capabilities":{},
                "clientInfo":{"name":"hesun-check","version":"1.0"}}},
            {"jsonrpc":"2.0","method":"notifications/initialized"},
            *({"jsonrpc":"2.0", "id":i, "method":name, "params":args}
              for i,(name,args) in enumerate(requests,1))
        ]
        out = subprocess.run([sys.executable, "-I","-B","-X","utf8",str(ROOT / "scripts/hesun_mcp.py"),
                              "--records", str(self.records)], cwd=self.records,
                             input="".join(json.dumps(m,ensure_ascii=False)+"\n" for m in messages),
                             encoding="utf-8",capture_output=True,timeout=12)
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = [json.loads(line) for line in out.stdout.splitlines()]
        self.assertEqual([row["id"] for row in rows], list(range(len(messages)-1)))
        return rows

    def calls(self,*cases):
        rows=self.exchange(*[("tools/call",{"name":n,"arguments":args}) for n,args in cases])
        return [row["result"] for row in rows[1:]]

    def good(self, name, **kwargs):
        result, = self.calls((name,kwargs))
        self.assertFalse(result.get("isError"),result)
        self.assertEqual(json.loads(result["content"][0]["text"]),result["structuredContent"])
        return result["structuredContent"]

    def test_codex_discovers_local_prechecks(self):
        ready,listing=self.exchange(("tools/list",{}))
        self.assertEqual(ready["result"]["protocolVersion"],"2025-06-18")
        tools={t["name"]:t for t in listing["result"]["tools"]}
        self.assertTrue(tools["list_boards"]["annotations"]["readOnlyHint"])
        catalog=self.good("list_boards")
        self.assertEqual([r["board_id"] for r in catalog["examples"]], ["A","B","C"])

    def test_same_outline_different_j1_locations(self):
        cases=[("check_board",{"board_id":k}) for k in "ABC"]
        a,b,c=[v["structuredContent"] for v in self.calls(*cases)]
        self.assertEqual(a["supports"][0]["gap_mm"],1.419)
        self.assertEqual(b["fingerprint"][:8],"30e6f6f7")
        self.assertEqual([b["tightest"],c["tightest"]],["S1","S2"])
        self.assertEqual(b["supports"][0]["nearest"],"J1.2")
        self.assertEqual(c["supports"][1]["nearest"],"J1.1")
        self.assertEqual(c["supports"][1]["gap_mm"],-1.540)
        self.assertEqual(b["supports"][0]["gap_mm"],-1.58)
        self.assertEqual(b["supports"][0]["moves_mm"]["右"],1.8)
        self.assertEqual(c["supports"][1]["moves_mm"]["下"],1.75)
        self.assertFalse(a["complete"])
        self.assertIn("投影", b["scope"])

    def test_proposed_shift_rechecks_other_supports_and_leaves_original_untouched(self):
        base={"board_id":"B"}
        before,shifted,reverse,after=self.calls(
            ("check_board",base),("check_board",dict(base,support="S1",dx_mm=1.8)),
            ("check_board",dict(base,support="S1",dx_mm=-1.8)),("check_board",base))
        self.assertEqual(before,after)
        new=shifted["structuredContent"]["supports"]
        self.assertTrue(new[0]["projection_clear"])
        self.assertEqual(new[0]["x_mm"],29.8)
        self.assertGreaterEqual(new[0]["gap_mm"],0.2)
        self.assertFalse(reverse["structuredContent"]["supports"][0]["projection_clear"])

    def test_air_budget_separates_absent_zero_low_and_adequate_flow(self):
        p={"power_w":12,"allowed_rise_k":10}
        runs=self.calls(*[("check_cooling",case) for case in
                        (p,dict(p,flow_m3h=0),dict(p,flow_m3h=3),dict(p,flow_m3h=4))])
        missing,zero,low,ok=[r["structuredContent"] for r in runs]
        self.assertEqual(missing["required_m3h"],3.575)
        self.assertIsNone(missing["estimated_rise_k"])
        self.assertIsNone(zero["estimated_rise_k"])
        self.assertEqual(zero["status"],"short")
        self.assertEqual(low["margin_m3h"],-0.575)
        self.assertEqual(ok["margin_m3h"],0.425)
        self.assertAlmostEqual(ok["estimated_rise_k"],8.937,places=3)
        self.assertIn("结温",ok["scope"])

    def test_stock_and_sink_choices_need_dimensions_and_keep_reserves(self):
        params=dict(inner_mm=25.3,board_mm=1.6,rear_mm=2.6,head_mm=1.2,
                    reserve_mm=.5,error_mm=.2,spacers_mm=[4,4.6,5,6],
                    fixed_mm=3.9,sinks_mm=[12,14,14.3,15])
        checked,unknown,impossible,missing=self.calls(
            ("fit_stack",dict(params,stack_mm=18.2)),
            ("fit_stack",params),
            ("fit_stack",dict(params,stack_mm=19.5)),
            ("fit_stack",{k:v for k,v in params.items() if k!="head_mm"}))
        ok=checked["structuredContent"]
        self.assertEqual((ok["min_spacer_mm"],ok["max_spacer_mm"]),(4.5,4.8))
        self.assertEqual(ok["selected_mm"],4.6)
        self.assertEqual(ok["rows"][1]["bottom_mm"],0.6)
        self.assertEqual(ok["rows"][1]["top_mm"],0.7)
        self.assertEqual(ok["rows"][1]["sink_options_mm"],[14.3,14,12])
        self.assertEqual(unknown["structuredContent"]["status"],"need_stack")
        self.assertIsNone(unknown["structuredContent"]["rows"][1]["top_mm"])
        self.assertEqual(impossible["structuredContent"]["status"],"no_fit")
        self.assertIsNone(impossible["structuredContent"]["selected_mm"])
        self.assertTrue(missing["isError"])
        self.assertIn("head_mm",missing["content"][0]["text"])

    def test_reuse_requires_shared_datum_and_finds_the_changed_pin(self):
        args={"before":"A","after":"B"}
        pending,ready,unconfirmed=self.calls(("compare_boards",args),
          ("compare_boards",dict(args,aligned=True)),("compare_boards",dict(args,aligned="true")))
        self.assertFalse(pending["structuredContent"]["aligned"])
        self.assertEqual(pending["structuredContent"]["centre_moves"],[])
        check=ready["structuredContent"]
        self.assertEqual(check["outline"],"沿用")
        self.assertEqual(check["mounting_holes"],"沿用")
        pin=next(m for m in check["centre_moves"] if m["ref"]=="J1.2")
        self.assertEqual((pin["dx_mm"],pin["dy_mm"]),(3,0))
        s1=next(s for s in check["support_changes"] if s["support"]=="S1")
        self.assertEqual((s1["before_mm"],s1["after_mm"]),(1.419,-1.58))
        self.assertTrue(unconfirmed["isError"])

    def test_local_edition_names_and_records_are_confined_and_validated(self):
        source=ROOT/"samples"/"hesun-mcp"/"B.json"
        valid=self.records/"我的测量 01.json"
        raw=source.read_bytes()
        valid.write_bytes(raw)
        bad=self.records/"修改.json"
        bad.write_bytes(raw.replace(b"5.7",b"7.7",1))
        (self.records/"无关.txt").write_text("PRIVATE-NOT-A-BOARD")
        listed=self.good("list_boards")
        self.assertIn({"board_id":"local:我的测量 01.json"},listed["records"])
        self.assertNotIn("无关",str(listed))
        inputs=[("check_board",{"board_id":x}) for x in (
            "local:修改.json","local:../outside.json","local:C:/Windows/win.ini",
            "local:我的测量 01.json")]
        results=self.calls(*inputs)
        for r in results[:-1]:
            self.assertTrue(r["isError"])
            self.assertNotIn(str(self.records),str(r))
        self.assertEqual(results[-1]["structuredContent"]["tightest"],"S1")
        self.assertEqual(valid.read_bytes(),raw)

    def test_wrong_arguments_fail_without_poisoning_the_next_call(self):
        test={"board_id":"B","support":"S1"}
        invalid=[dict(test,dx_mm=x) for x in [True,{},[],0.00001,-5001,"1.8"]]
        invalid += [dict(test,overwrite=True),dict(test,dx_mm=1,support="S13"),test]
        results=self.calls(*[("check_board",i) for i in invalid+[{"board_id":"C"}]])
        self.assertTrue(all(x.get("isError") for x in results[:-1]))
        self.assertEqual(results[-1]["structuredContent"]["tightest"],"S2")

    def test_unpaired_mount_cannot_be_reported_as_a_zero_gap(self):
        from dataclasses import replace
        from board_shell.reuse_sheet import load_job, save_job
        job=load_job(ROOT/"samples"/"hesun-mcp"/"B.json")
        wrong=replace(job.spots[0],mounted=True)
        save_job(replace(job,spots=(wrong,)),self.records/"待核安装孔.json")
        data=self.good("check_board",board_id="local:待核安装孔.json")
        self.assertIsNone(data["supports"][0]["gap_mm"])
        self.assertIsNone(data["tightest"])
        self.assertGreater(data["supports"][0]["pending"],0)

    def test_rounded_gap_never_masks_a_shortfall(self):
        b=self.good("check_board",board_id="B",support="S1",dx_mm=1.78)
        edge=b["supports"][0]
        self.assertEqual(edge["gap_mm"],.2)
        self.assertFalse(edge["projection_clear"])
        self.assertLess(edge["reserve_margin_mm"],0)
        self.assertIn("取整",edge["rounding_note"])
        c=self.good("check_board",board_id="B",support="S1",dx_mm=1.781)
        self.assertGreater(c["supports"][0]["reserve_margin_mm"],0)
        self.assertTrue(c["supports"][0]["projection_clear"])
        self.assertEqual(c["supports"][0]["rounding_note"],"")
