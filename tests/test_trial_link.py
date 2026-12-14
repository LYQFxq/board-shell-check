"""A/B link uses the public study export; snapshots here are test inputs only."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_cohousing import boards, ROOT
from board_shell.cohousing import analyse, bind_pair, load_study
from board_shell.core import ValidationError
from board_shell.shared_export import publish
from board_shell.trial_link import from_review, design


class LinkedStudyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.review = Path(cls.directory.name)/"source"
        a, b, _ = boards()
        study = load_study(ROOT/"samples/cohousing/study.json")
        pair = bind_pair(study, a, b)
        publish(pair, analyse(pair), cls.review)

    def test_two_selected_holes_are_compared_to_both_boards_without_a_whole_board_pass(self):
        part = from_review(self.review)
        self.assertEqual([h.label for h in part.holes], ["H1", "H2", "H4", "H3"])
        trial = design(part, "frame", ["H1","H3"], compensation=.15)
        r = trial.report
        self.assertEqual(r["shape"], "strip")
        self.assertEqual(r["scope"], "selected-features-only")
        self.assertEqual(r["omitted"], ["H2","H4"])
        self.assertAlmostEqual(r["pairs"][0]["measured_mm"], 86.02325, 4)
        for board in "AB":
            review = r["boards"][board]
            self.assertEqual(review["status"], "within")
            self.assertEqual([s["label"] for s in review["rows"]], ["H1","H3"])
            self.assertAlmostEqual(review["rows"][0]["delta_uv_mm"][0], .00126, 5)
            self.assertAlmostEqual(review["rows"][0]["measured_diameter_mm"], 3.35, 4)
            self.assertNotIn("passed", review)

    def test_linked_crop_checks_actual_exported_window_for_each_board(self):
        trial = design(from_review(self.review), "crop", box=[20,16.5,-1.5,100,31,32])
        window = trial.report["front"]
        self.assertEqual([round(n, 3) for n in window["measured_mm"]], [34.26,7.6,48.82,25.4])
        self.assertEqual(window["boards"]["A"]["critical"], "left")
        self.assertEqual(window["boards"]["B"]["critical"], "right")
        for board in window["boards"].values():
            self.assertAlmostEqual(board["gap_mm"], .70, 4)
        self.assertAlmostEqual(trial.report["volume_mm3"], 5167.159, 2)

    def test_export_is_portable_replayable_and_rejects_a_stale_source(self):
        from board_shell.trial_export import save, replay
        part = from_review(self.review)
        trial = design(part, "frame")
        with TemporaryDirectory() as d:
            dest = Path(d)/"X"
            paths = save(part, trial, dest)
            self.assertEqual(paths["stl"].read_bytes(), trial.data)
            self.assertEqual(replay(part, paths["json"]).data, trial.data)
            page = paths["html"].read_text("utf-8")
            self.assertIn("86.023", page)
            self.assertIn("A 版", page)
            self.assertIn("B 版", page)
            self.assertNotIn(str(Path(d)), page)
            self.assertNotIn("https://", page)
            with self.assertRaises(ValidationError):
                save(part, trial, dest)
            from dataclasses import replace
            with self.assertRaises(ValidationError):
                save(part, replace(trial, data=trial.data[:-1]), Path(d)/"damaged")
            fake = Path(d)/"stale.stl"
            fake.write_bytes(b"changed")
            with self.assertRaises(ValidationError):
                save(replace(part, path=fake), trial, Path(d)/"old")
            self.assertFalse((Path(d)/"old").exists())

    def test_single_connected_x_includes_original_upright_window_and_keeps_floor_datum(self):
        part = from_review(self.review)
        t = design(part, "upright", side="front", thickness=2.4)
        r = t.report
        self.assertEqual(r["topology"]["connected_surface_shells"], 1)
        self.assertEqual(len(r["pairs"]), 6)
        self.assertEqual(r["selected"], ["H1","H2","H4","H3"])
        self.assertEqual([round(x,3) for x in r["front"]["measured_mm"]], [34.26,7.6,48.82,25.4])
        self.assertGreater(r["upright"]["relief_count"], 0)
        self.assertEqual(r["upright"]["hole_tabs"], ["H1","H2"])
        self.assertAlmostEqual(r["size_mm"][2],34.4,4)
        self.assertAlmostEqual(r["origin_mm"][2],-2.4,5)
        from board_shell.stl import read_stl, slice_stl
        with TemporaryDirectory() as d:
            path = Path(d)/"both.stl"
            path.write_bytes(t.data)
            mesh = read_stl(path,"mm")
            self.assertEqual(mesh["quality"]["status"], "topology-clean")
            self.assertEqual(len(slice_stl(mesh, "z", 1.12)["holes"]), 4)
            wall = slice_stl(mesh, "y", .75)
            windows = [[(round(z,3),round(x+r["origin_mm"][0],3)) for z,x in i["points"]]
                       for i in wall["unsupported_features"]]
            self.assertIn(sorted([(10.,34.26),(10.,48.82),(27.8,48.82),(27.8,34.26)]), list(map(sorted,windows)))
        self.assertEqual(r["front"]["boards"]["B"]["critical"], "right")

    def test_upright_one_hole_export_only_contains_the_selected_mount_and_one_window(self):
        from board_shell.trial_export import replay, save
        part = from_review(self.review)
        t = design(part, "upright", ["H2"], side="front", lighten=False, thickness=1.5)
        r = t.report
        self.assertEqual(r["upright"]["hole_tabs"], ["H2"])
        self.assertEqual(r["upright"]["relief_count"], 0)
        self.assertEqual(len(r["holes"]), 1)
        self.assertEqual(r["pairs"], [])
        self.assertEqual(r["omitted"], ["H1","H4","H3"])
        self.assertEqual(r["size_mm"][2],33.5)
        with TemporaryDirectory() as d:
            out = save(part,t,Path(d)/"one")
            self.assertIn("upright",out["stl"].name)
            self.assertIn("立板",out["html"].read_text("utf-8"))
            self.assertEqual(replay(part,out["json"]).data,t.data)

    def test_a_shifted_H3_stays_outside_after_generation_and_unchecked_points_never_pass(self):
        from board_shell.trial_link import from_single
        from board_shell.trial import inspect_part
        doc=json.loads((ROOT/"evidence/v0.2-native-regression/01-normal/检查结果.json").read_text("utf-8"))
        p=inspect_part(ROOT/"samples/stl-original/h3-plus2x-binary.stl","mm")
        c=doc["config"].copy()
        c.pop("assembly")
        c.update(area_id=p.section["areas"][0]["id"],
                 pairs={h["id"]:"STL:HOLE:S"+str({"H1":1,"H2":2,"H4":3,"H3":4}[h["name"]])
                        for h in doc["pcb"]["holes"] if h["id"] in c["selected_hole_ids"]},
                 mechanical_input=dict(mode="stl",units="mm",axis="z",level_mm=p.level,max_chord_error_mm=.02))
        board=ROOT/"samples/control-board-family/normal/ControlInterface5V.eprj3"
        ref=from_single(p,doc["pcb"],p.section,c,board)
        two=design(ref,"frame",["H1","H3"]).report
        row=two["boards"]["PCB"]
        self.assertEqual(row["status"],"outside")
        self.assertAlmostEqual(row["rows"][1]["delta_uv_mm"][0],-1.99888,4)
        good=design(ref,"frame",["H1","H2"]).report
        self.assertEqual(good["boards"]["PCB"]["status"],"within")
        self.assertIn("H3",good["omitted"])
        self.assertEqual(good["boards"]["PCB"]["original_status"],"fail")

    def test_support_height_uses_assembly_stack_and_moves_port_margins_with_the_board(self):
        from board_shell.stl import read_stl,slice_stl
        part=from_review(self.review)
        t=design(part,"upright",["H1","H2"])
        self.assertEqual(t.report["upright"]["post_height_mm"],8)
        self.assertEqual(t.report["upright"]["post_count"],2)
        with TemporaryDirectory() as d:
            path=Path(d)/"post.stl"
            path.write_bytes(t.data)
            mesh=read_stl(path,"mm")
            low=slice_stl(mesh,"z",10.39)
            high=slice_stl(mesh,"z",10.41)
            self.assertEqual(len(low["holes"]),2)
            self.assertEqual(len(high["holes"]),0)
            # The other outlines are separated by the front cutout and lattice.
            self.assertEqual(sum(len(a["points"])==64 for a in low["areas"]),2)
            self.assertFalse(any(len(a["points"])==64 for a in high["areas"]))
        too_high=design(part,"upright",["H1","H2"],post_height=12.)
        for board in too_high.report["front"]["boards"].values():
            self.assertAlmostEqual(board["gap_mm"],-2.,4)
            self.assertFalse(board["within"])
            self.assertEqual(board["critical"],"top")
        manual=design(part,"upright",["H1","H2"],post_height=0.)
        self.assertEqual(manual.report["upright"]["post_count"],0)
        self.assertEqual(manual.report["upright"]["external_spacer_mm"],8)
        self.assertIn("隔柱","".join(manual.report["unverified"]))

    def test_review_does_not_allow_silent_change_of_board_height_or_clearance(self):
        from shutil import copytree
        with TemporaryDirectory() as tmp:
            changed=copytree(self.review,Path(tmp)/"copy")
            meta=changed/"review.json"
            for key in ("height","gap","window"):
                record=json.loads((self.review/"review.json").read_text("utf-8"))
                if key=="height":
                    record["trial"]["standoff_mm"]+=4
                elif key=="gap":
                    record["post_constraints"]["B"]["port"]["required_clearance_mm"]=0
                else:
                    record["revised_shell"]["window"][1]+=1
                meta.write_text(json.dumps(record),"utf-8")
                with self.subTest(key=key), self.assertRaisesRegex(ValidationError,"前窗|柱高"):
                    from_review(changed)
