"""Re-fit to one imported cover. Test geometry by reopening the generated STL."""
from pathlib import Path
import tempfile
import unittest

from board_shell.core import ValidationError
from board_shell.curve_fit import fit
from board_shell.parts import select_part

SAMPLES = Path(__file__).resolve().parents[1]/"samples"
COVER = SAMPLES/"curved"/"dome.stl"
BOARD = [
    dict(ref="PCB", box=[20,20,8,100,80,9.6]),
    dict(ref="J1", box=[37.96,27.4,9.6,48.12,36.6,23.9]),
    dict(ref="J2", box=[81,28,9.6,92,36,19.9])
]


class RetrofitTests(unittest.TestCase):
    def test_clear_existing_rib_without_replacing_cover(self):
        original = select_part(COVER, "mm")
        self.assertEqual(fit(original, BOARD, 1)["counts"], {"tight":2,"hit":1})
        from board_shell.relief import propose
        data, changes, holds = propose(original, BOARD, 1)
        self.assertFalse(holds)
        self.assertEqual(len(changes), 5)
        self.assertEqual(sum(x["kind"]=="rib" for x in changes), 1)
        self.assertEqual(sum("neck_mm" in x for x in changes), 1)
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)/"cover.stl"
            out.write_bytes(data)
            actual = select_part(out, "mm")
            self.assertEqual(actual["bounds_mm"], original["bounds_mm"])
            self.assertEqual(fit(actual, BOARD, 1)["counts"], {"clear":3})
            self.assertNotEqual(actual["source_sha256"], original["source_sha256"])
        self.assertEqual(fit(original, BOARD, 1)["counts"], {"tight":2,"hit":1})

    def test_l_shape_keeps_empty_corner_and_printed_holes(self):
        from board_shell.retro_board import sample
        from board_shell.relief import propose
        from board_shell.retro_print import gauge
        from board_shell.stl import slice_stl
        b = sample("notch")
        self.assertEqual(len(b.holes), 3)
        original = select_part(COVER, "mm")
        data, changes, holds = propose(original, b.items, 1)
        self.assertFalse(holds)
        self.assertEqual(len(changes), 4)
        self.assertFalse(any(x["center_mm"]==[25,75] for x in changes))
        with tempfile.TemporaryDirectory() as folder:
            test = Path(folder)/"gauge.stl"
            test.write_bytes(gauge(b))
            part = select_part(test, "mm")
            section = slice_stl(part,"z",.8)
            self.assertEqual(len(section["holes"]), 3)
            self.assertEqual([round(n,2) for n in part["bounds_mm"]["max"]], [80,60,1.6])
            self.assertEqual(fit(part,[dict(ref="corner",box=[1,40,.1,11,50,1])],1)["counts"],{"clear":1})

    def test_rotated_pcb_travels_with_components_and_bore_pattern(self):
        from board_shell.retro_board import sample, pose, alignments
        from board_shell.relief import features
        posts = features(select_part(COVER,"mm"))
        before = sample("notch")
        other = pose(before,90,142,-14,2)
        recovered = alignments(other,posts)
        self.assertTrue(recovered)
        alignment = next(r for r in recovered if r["rotation"]==270)
        self.assertEqual(alignment["matched"], 3)
        b = pose(other, alignment["rotation"],*alignment["shift"],-2)
        for old, new in zip(before.items,b.items):
            self.assertEqual(old["ref"],new["ref"])
            for a,c in zip(old["box"], new["box"]):
                self.assertAlmostEqual(a,c,places=4)
        self.assertEqual([list(map(round,h[:2])) for h in b.holes],
                         [[25,25],[95,25],[95,75]])
        self.assertFalse(alignments(sample("round"),posts))

    def test_native_import_never_invents_missing_casework_or_heights(self):
        from board_shell.retro_input import native, snapshot, from_snapshot
        pcb = dict(outline=[[0,0],[80,0],[80,60],[0,60],[0,0]],
                   components=[dict(id="v",ref="D3",x=30,y=40,layer=1,rotation=90),
                               dict(id="u",ref="J4",x=10,y=11,layer=2,rotation=0)],
                   holes=[dict(id="h",origin="standalone",source_kind="pad",metallized=False,
                               x=5,y=5,diameter=3.2,net="")],
                   default_selected_hole_ids=["h"])
        b = native(pcb)
        self.assertEqual(set(b.missing), {"D3","J4"})
        self.assertEqual(b.holes,[[5,5,3.2]])
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder)/"录入.csv"
            file.write_text("ref,x_mm,y_mm,h_mm,offset_x,offset_y\nD3,10,4,2,2,0\nJ4,6,4,3,0,0\n",
                            encoding="utf-8-sig")
            b = native(pcb,file)
            self.assertEqual(b.items[1]["box"],[28,37,9.6,32,47,11.6])
            self.assertEqual(b.items[2]["box"],[7,9,5,13,13,8])
            self.assertFalse(b.missing)
            self.assertEqual(from_snapshot(snapshot(b)),b)
            file.write_text("ref,x_mm,y_mm,h_mm,offset_x,offset_y\nD3,1,1,0,0,0\n",encoding="utf8")
            with self.assertRaises(ValidationError):
                native(pcb,file)

    def test_old_cover_rechecks_modified_mesh_and_refuses_oversize(self):
        from board_shell.retro_board import sample
        from board_shell.retrofit import study
        result = study(COVER,sample("notch"),gap=1.)
        self.assertEqual(result.report["decision"],"relieve")
        self.assertEqual(result.report["after"]["counts"],{"clear":5})
        self.assertEqual(result.report["mounts"]["matched"],3)
        self.assertIn("cover.stl",list(result.files))
        self.assertIn("gauge.stl",list(result.files))
        bad = study(COVER,sample("wide"),gap=1.)
        self.assertEqual(bad.report["decision"],"blocked")
        self.assertNotIn("cover.stl",bad.files)
        self.assertTrue(bad.report["after"]["rows"][0]["outside_bounds"])
        self.assertEqual(bad.report["physical"],"pending")
        unchanged = study(SAMPLES/"curved"/"dome-clear.stl",sample("rect"),gap=1.)
        self.assertEqual(unchanged.report["decision"],"retain")
        self.assertNotIn("cover.stl",unchanged.files)

    def test_round_card_gets_a_printable_transfer_plate_for_the_old_posts(self):
        from board_shell.retrofit import study
        from board_shell.retro_board import sample
        from board_shell.stl import slice_stl
        r=study(COVER,sample("round"))
        self.assertEqual(r.report["decision"],"adapter")
        self.assertFalse(r.report["mounts"]["aligned"])
        self.assertIn("adapter.stl",list(r.files),str(r.report.get("adapter")))
        with tempfile.TemporaryDirectory() as folder:
            test = Path(folder)/"adapter.stl"
            test.write_bytes(r.files["adapter.stl"])
            m = select_part(test,"mm")
            self.assertEqual(len(slice_stl(m,"z",1)["holes"]),8)
            self.assertEqual(len(slice_stl(m,"z",3)["areas"]),8)
            self.assertEqual(len(slice_stl(m,"z",5)["areas"]),4)
        self.assertAlmostEqual(r.report["adapter"]["origin_mm"][2],4)
        self.assertEqual(len(r.report["adapter"]["supports"]),8)

    def test_trial_cut_preserves_real_rib_before_and_after(self):
        from board_shell.retrofit import study
        from board_shell.retro_board import sample
        r = study(COVER,sample("rect"))
        coupon = r.report["coupon"]
        self.assertEqual(coupon["kind"],"rib")
        self.assertGreater(coupon["before_mm3"],coupon["after_mm3"])
        with tempfile.TemporaryDirectory() as folder:
            for k in ("before","after"):
                path = Path(folder)/f"{k}.stl"
                path.write_bytes(r.files[f"section-{k}.stl"])
                mesh=select_part(path,"mm")
                self.assertLess(max(mesh["bounds_mm"]["max"]),40.)
                self.assertTrue(all(abs(a)<.001 for a in mesh["bounds_mm"]["min"]))

    def test_find_spare_module_and_check_hotspot_without_moving_existing_parts(self):
        from board_shell.retrofit import study
        from board_shell.retro_board import sample
        from board_shell.retro_options import air, accessory
        b=sample("notch")
        r=study(COVER,b,module=[14,8,7],power=8,rise=12,flow=1,hot="C4")
        self.assertEqual(b.items, r.board.items)
        candidate = r.report["accessory"]["options"][0]
        self.assertGreaterEqual(candidate["margin_mm"],1.)
        self.assertEqual(candidate["box"][2],9.6)
        self.assertTrue(candidate["box"][0]>=41 or candidate["box"][4]<=49)
        self.assertEqual(r.report["air"]["status"],"short")
        self.assertAlmostEqual(r.report["air"]["required_m3h"],1.9861,places=3)
        self.assertEqual(r.report["sink"]["ref"],"C4")
        self.assertGreater(r.report["sink"]["height_mm"],0)
        self.assertEqual(air(8,12,None)["status"],"unknown")
        self.assertEqual(air(8,12,4)["status"],"estimate")
        self.assertEqual(accessory(select_part(COVER,"mm"),b,[200,2,3],1)["options"],[])
        with self.assertRaises(ValidationError):
            air(8,0,1)

    def test_export_recomputes_and_detects_replaced_output(self):
        from board_shell.retrofit import study
        from board_shell.retro_board import sample
        from board_shell.retro_export import publish, replay
        result=study(COVER,sample("notch"),module=[12,6,8],hot="U1",power=8,flow=1.5)
        with tempfile.TemporaryDirectory() as folder:
            dest=Path(folder)/"换板"
            publish(result,COVER,dest)
            self.assertTrue((dest/"换板报告.html").is_file())
            self.assertEqual(replay(COVER,dest).report["decision"],"relieve")
            with self.assertRaises(ValidationError):
                publish(result,COVER,dest)
            (dest/"gauge.stl").write_bytes(b"wrong")
            with self.assertRaises(ValidationError):
                replay(COVER,dest)
            with self.assertRaises(ValidationError):
                publish(result,SAMPLES/"curved"/"dome-clear.stl",dest.parent/"另一份")
            self.assertFalse((dest.parent/"另一份").exists())

    def test_real_monitor_outline_visible_and_replayable_from_cli(self):
        import subprocess,sys,json
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/"换板"
            cli=[sys.executable,"-B",str(SAMPLES.parent/"run.py"),"adapt"]
            run=subprocess.run(cli+["run","--sample","bevel","--output",str(out)],capture_output=True)
            self.assertEqual(run.returncode,0,run.stderr.decode("utf8","replace")[:400])
            self.assertEqual(json.loads(run.stdout)["decision"],"relieve")
            self.assertGreater(len(json.loads((out/"retrofit.json").read_bytes())["silhouette"]),100)
            check=subprocess.run(cli+["replay","--stl",str(COVER),"--record",str(out)],capture_output=True)
            self.assertEqual(check.returncode,0,check.stderr.decode("utf8","replace")[:400])

    def test_no_fictitious_heat_sink_limit_through_a_lens_aperture(self):
        from board_shell.retro_board import sample
        from board_shell.retro_options import sink
        m=select_part(COVER,"mm")
        b=sample("rect")
        under_lens=sink(m,b,"U1",1)
        self.assertIsNone(under_lens["height_mm"])
        self.assertIn("开口",under_lens["reason"])
        self.assertGreater(sink(m,b,"C4",1)["height_mm"],0)

    def test_aligned_holes_with_floating_seats_need_a_separate_trial_spacer(self):
        from board_shell.retrofit import study
        from board_shell.retro_board import sample
        from board_shell.stl import slice_stl
        r=study(COVER,sample("notch"))
        plan=r.report["seats"]
        self.assertEqual(plan["count"],3)
        self.assertAlmostEqual(plan["height_mm"],1.06,places=4)
        self.assertLessEqual(plan["outer_mm"],5.54)
        self.assertEqual(len(plan["locations"]),3)
        with tempfile.TemporaryDirectory() as folder:
            file=Path(folder)/"shim.stl"
            file.write_bytes(r.files["spacer.stl"])
            mesh=select_part(file,"mm")
            section=slice_stl(mesh,"z",.52)
            self.assertEqual(len(section["holes"]),1)
            self.assertAlmostEqual(section["holes"][0]["diameter"],plan["bore_mm"],places=3)
            self.assertAlmostEqual(mesh["bounds_mm"]["max"][2],1.06,places=4)

    def test_compare_rechecked_alternatives_before_selecting_a_rotation(self):
        from board_shell.retrofit import study
        from board_shell.retro_board import sample
        r=study(COVER,sample("rect"),mode="register").report
        self.assertEqual(len(r["trials"]),2)
        chosen=r["trials"][r["chosen"]-1]
        self.assertEqual(chosen["rotation"],0)
        self.assertTrue(all(q["verified_clear"] for q in r["trials"]))
        self.assertLess(chosen["removed_mm3"],max(q["removed_mm3"] for q in r["trials"]))
        self.assertEqual(chosen["removed_mm3"],r["removed_mm3"])

    def test_unmatched_native_origin_searches_inside_instead_of_leaving_it_outside(self):
        from board_shell.retrofit import study
        from board_shell.retro_board import sample,pose
        r=study(COVER,pose(sample("round"),0,390,-75),mode="register")
        self.assertEqual(r.report["decision"],"adapter")
        self.assertFalse(r.report["mounts"]["aligned"])
        self.assertIn("adapter.stl",list(r.files))
        self.assertGreaterEqual(len(r.report["trials"]),4)
        self.assertAlmostEqual((r.board.pcb["box"][0]+r.board.pcb["box"][3])/2,60)
        self.assertAlmostEqual((r.board.pcb["box"][1]+r.board.pcb["box"][4])/2,50)

    def test_bounded_drop_avoids_rib_and_rechecks_minimum_floor_and_replay(self):
        from board_shell.retro_board import sample,board
        from board_shell.retrofit import study
        from board_shell.retro_export import publish,replay
        b=sample("rect")
        r=study(COVER,b,drop=3)
        self.assertEqual(r.report["decision"],"relieve")
        self.assertEqual(len(r.report["changes"]),1)
        self.assertEqual(r.report["changes"][0]["kind"],"boss")
        self.assertEqual(r.board.pcb["box"][2],5.)
        self.assertEqual(r.report["trials"][0]["changes"],5)
        self.assertEqual(r.report["trials"][r.report["chosen"]-1]["drop_mm"],3)
        self.assertIn("spacer.stl",r.files)
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/"study"
            publish(r,COVER,folder)
            self.assertEqual(r.report,replay(COVER,folder).report)
        through=board(b.label,[*b.items,dict(ref="P1",box=[51,43,2,52,44,7.8])],b.holes)
        q=study(COVER,through,drop=10,allow=False)
        self.assertTrue(all(row["drop_mm"]<=1.001 for row in q.report["trials"]))
        self.assertEqual(q.report["decision"],"blocked")
        self.assertNotIn("cover.stl",q.files)
        with self.assertRaises(ValidationError):
            study(COVER,b,drop=-1)

    def test_mockup_is_one_printable_body_with_true_top_levels_and_mounting_bores(self):
        from board_shell.retro_board import sample,board
        from board_shell.retrofit import study
        from board_shell.stl import slice_stl
        b=sample("notch")
        result=study(COVER,b)
        self.assertIn("mockup.stl",list(result.files),str(result.report.get("mockup")))
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"test.stl"
            path.write_bytes(result.files["mockup.stl"])
            mesh=select_part(path,"mm")
            self.assertEqual(mesh["quality"]["connected_surface_shells"],1)
            self.assertAlmostEqual(mesh["bounds_mm"]["max"][2],
                                   max(i["box"][5] for i in b.items)-b.pcb["box"][2],places=4)
            self.assertEqual(len(slice_stl(mesh,"z",.8)["holes"]),len(b.holes))
            self.assertEqual(len(slice_stl(mesh,"z",1.61)["areas"]),len(b.items)-1)
        missing=study(COVER,board("待补",b.items,b.holes,["R1"]))
        self.assertNotIn("mockup.stl",list(missing.files))
        self.assertIn("缺少",missing.report["mockup"]["reason"])
        over=board("伸出的端子",[b.pcb,dict(ref="J",box=[15,25,9.6,35,32,16])],b.holes)
        bad=study(COVER,over)
        self.assertNotIn("mockup.stl",list(bad.files))
        self.assertIn("板边",bad.report["mockup"]["reason"])

    def test_identical_renamed_cover_replays_without_trusting_modified_outputs(self):
        from board_shell.retro_board import sample
        from board_shell.retro_export import publish,replay
        from board_shell.retrofit import study
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            renamed=root/"监控 上盖.stl"
            renamed.write_bytes(COVER.read_bytes())
            for key in ("rect","wide"):
                dest=root/key
                original=study(COVER,sample(key))
                publish(original,COVER,dest)
                reopened=replay(renamed,dest)
                self.assertEqual(original.report,reopened.report)
                (dest/"换板报告.html").write_text("已被改写","utf8")
                with self.assertRaisesRegex(ValidationError,"换板报告"):
                    replay(renamed,dest)
            renamed.write_bytes(b"not-the-original")
            with self.assertRaisesRegex(ValidationError,"当时使用"):
                replay(renamed,root/"rect")
