"""Same AABB, different material. Dimensions in mm, tests use public interfaces."""
from pathlib import Path
import unittest

from board_shell.curve_fit import fit
from board_shell.parts import select_part

ROOT = Path(__file__).resolve().parents[1]
DOME = ROOT/"samples/curved/dome.stl"
BOX = [40, 27, 21, 58, 40, 22.7]
NOTCH = [[40,27],[45,27],[45,37.4],[51,37.4],[51,27],[58,27],[58,40],[40,40]]


class IrregularBoardTests(unittest.TestCase):
    def test_xy_local_rib_overlap_is_not_the_board_thickness(self):
        from board_shell.curve_study import analyse,read_boxes
        from board_shell.ui_curve_plot import segments,local_overlap
        for key in ("visor-hit","visor-tight","visor"):
            p=ROOT/"samples/curved/irregular"/(key+".stl")
            study=analyse(p,"mm",items=read_boxes(p.with_suffix(".json")),gap=1)
            row=study.report["rows"][0]
            section=list(segments(study.mesh["triangles_mm"],(0,1,2),row["witness_mm"][2]))
            result=local_overlap(section,row)
            if key=="visor-hit":
                self.assertEqual(result[0],1)
                self.assertAlmostEqual(result[2],66.75,places=5)
                self.assertAlmostEqual(result[3],68,places=5)
                self.assertAlmostEqual(row["roof_delta_mm"],-1.6)
                self.assertIsNone(local_overlap(section[:-1],dict(row,state="unknown")))
                self.assertIsNone(local_overlap([],row))
                self.assertIsNone(local_overlap([[54,60,54,75]],row))
            else:
                self.assertIsNone(result)

    @classmethod
    def setUpClass(cls):
        cls.dome = select_part(DOME, "mm")

    def test_notch_is_air_even_when_the_other_board_fills_the_same_bounds(self):
        # Rib x=46.8..49.2, y=27.8..35.4, from Z=22. The 1.8 mm
        # clearance comes from either side wall, not the 2 mm back wall.
        rows = fit(self.dome, [
            dict(ref="PCB",board="A",box=BOX),
            dict(ref="PCB",board="B",box=BOX,outline_mm=NOTCH)], 1.)["rows"]
        self.assertEqual([r["state"] for r in rows],["hit","clear"])
        self.assertAlmostEqual(rows[1]["margin_mm"],1.8,places=4)
        self.assertGreater(rows[1]["roof_delta_mm"],2)
        self.assertEqual(rows[1]["outline_mm"],NOTCH)

    def test_curve_editor_import_shift_and_replay_keep_the_same_rim(self):
        from board_shell.curve_study import analyse, read_boxes, replay, save
        from board_shell.ui_curve import text_boxes, parse
        from tempfile import TemporaryDirectory
        import json
        with TemporaryDirectory() as dest:
            src = Path(dest)/"板框.json"
            raw = dict(ref="PCB",board="B",box=[x-2 for x in BOX],outline_mm=[[x-2,y-2] for x,y in NOTCH])
            src.write_text(json.dumps(dict(schema="board-shell/boxes-1",units="mm",items=[raw])),"utf8")
            rows = read_boxes(src)
            spec = parse(text_boxes(rows))
            study = analyse(DOME,"mm",items=spec,shift=(2,2,2))
            row, = study.report["rows"]
            self.assertEqual(row["outline_mm"],NOTCH)
            self.assertEqual(row["state"],"clear")
            self.assertEqual(study.report["manual"],rows)
            saved = save(study,Path(dest)/"case")
            self.assertEqual(replay(DOME,saved["json"]).report,study.report)

    def test_invalid_or_inconsistent_outline_fails_closed(self):
        from board_shell.core import ValidationError
        for points in ([],None,NOTCH[1:4],NOTCH[:4]+NOTCH[5:]+[NOTCH[4]],[[40,27],[58,40],[40,40],[58,27]]):
            with self.subTest(points=points), self.assertRaises(ValidationError):
                fit(self.dome,[dict(ref="PCB",board="A",box=BOX,outline_mm=points)])
        with self.assertRaises(ValidationError):
            fit(self.dome,[dict(ref="U1",box=BOX,outline_mm=NOTCH)])

    def test_slanted_prism_distance_is_axis_padding_not_a_vertex_distance(self):
        # x+y=86.6. Largest x+y on the rib equals 49.2+35.4=84.6.
        # Each additional mm covers two mm of the x+y coordinate.
        cut = [[40,46.6],[59.6,27],[59.6,48],[40,48]]
        row, = fit(self.dome,[dict(ref="PCB",box=[40,27,21,59.6,48,22.7],
                                    outline_mm=list(reversed(cut)))],1.1)["rows"]
        self.assertEqual(row["state"],"tight")
        self.assertAlmostEqual(row["margin_mm"],1,places=4)

    def test_service_distinguishes_missing_support_and_a_path_through_the_notch(self):
        from board_shell.curve_study import analyse
        from board_shell.service import assess
        parts=[dict(ref="PCB",board="B",box=BOX,outline_mm=NOTCH),
               dict(ref="J2",board="B",box=[42,30,22.7,44,32,24])]
        study = analyse(DOME,"mm",items=parts)
        mounts=[]
        for move in (0,2,5,10):
            row, = assess(study,"J2",direction="-Y",move_b=move)["rows"]
            mounts.append(row["mounting"])
            if move==5:
                self.assertEqual(row["peer_hits"],[])
                self.assertNotEqual(row["state"],"clear")
        self.assertEqual(mounts,["within","overhang","outside","within"])
        # A probe inside the notch at board level can escape -Y, but hits
        # the back edge after 5.4 mm in +Y, not immediately at the AABB.
        parts[-1]["box"] = [47,30,21.1,49,32,21.8]
        probe = analyse(DOME,"mm",items=parts)
        escape, = assess(probe,"J2",direction="-Y")["rows"]
        self.assertFalse(escape["body_conflicts"] or escape["peer_hits"])
        rear, = assess(probe,"J2",direction="+Y")["rows"]
        self.assertAlmostEqual(rear["peer_hits"][0]["travel_mm"],5.4)
        self.assertEqual(rear["peer_hits"][0]["state"],"blocked")

    def test_small_cutout_inside_a_large_device_is_detected_even_when_corners_are_supported(self):
        from board_shell.curve_study import analyse
        from board_shell.service import assess
        study = analyse(DOME,"mm",items=[dict(ref="PCB",board="A",box=BOX,outline_mm=NOTCH),
                                             dict(ref="MOD",board="A",box=[42,32,22.7,55,39,25])])
        self.assertEqual(assess(study,"MOD")["rows"][0]["mounting"],"overhang")

    def test_visible_material_and_section_follow_real_rim_and_stale_edits_cannot_be_exported(self):
        from board_shell.curve_study import analyse, save
        from board_shell.core import ValidationError
        from board_shell.service import assess
        from board_shell.service_view import scene, edges
        from board_shell.ui_curve_plot import sections
        from tempfile import TemporaryDirectory
        study=analyse(DOME,"mm",items=[dict(ref="PCB",board="A",box=BOX,outline_mm=NOTCH),
                                          dict(ref="J",board="A",box=[41,30,22.7,43,32,24])])
        model=scene(study,assess(study,"J"),0)
        board=next(r for r in model.members if r["ref"]=="PCB")
        self.assertEqual(board["outline_mm"],NOTCH)
        self.assertEqual(len(edges(BOX,NOTCH)),3*len(NOTCH))
        self.assertEqual(sections(NOTCH,1,30),[(40,45),(51,58)])
        self.assertEqual(sections(NOTCH,0,48),[(37.4,40)])
        self.assertEqual(sections(NOTCH,1,37.4),[(40,58)])
        self.assertEqual(sections(NOTCH,1,40),[(40,58)])
        self.assertEqual(sections(NOTCH,1,39),[(40,58)])
        self.assertEqual(sections(NOTCH,0,45),[(27,40)])
        with TemporaryDirectory() as dest:
            saved = save(study,Path(dest)/"valid")
            self.assertIn("r.outline_mm",saved["html"].read_text("utf8"))
            study.report["rows"][0]["outline_mm"][1][0]+=1
            with self.assertRaises(ValidationError):
                save(study,Path(dest)/"stale")
            with self.assertRaises(ValidationError):
                assess(study,"J")

    def test_board_notch_transfers_to_layout_front_and_top_air_paths_and_dxf(self):
        from board_shell.layout_scene import manual_scene, target
        from board_shell.layout import check
        from board_shell.layout_cooling import screen
        from board_shell.layout_dxf import _draw
        scene = manual_scene([70,60,30])
        scene["kind"]="dual"
        src = dict(ref="PCB",type="board",xy=dict(shape="polygon",points=NOTCH),z_range_mm=[21,22.7])
        scene["fixed"]=[target(src,"A",False)]
        lib={"F":dict(id="F",name="几何风口",size=[4,4,10],kind="fan",cuts=[[0,0,3]],
                      source="直投影几何测试，非实物风扇")}
        row=dict(id="F",part="F",uv=[48,32],face="top")
        free=check(scene,lib,[row])
        self.assertTrue(free["passed"])
        self.assertAlmostEqual(free["closest"][0]["actual"],1.)
        self.assertFalse(check(scene,lib,[dict(row,uv=[45,32])])["passed"])
        drawing = _draw(scene,free,"top").decode("ascii")
        self.assertIn("90\n8\n70\n1",drawing.replace("\r",""))
        lib["F"]["size"]=[4,4,2]
        for face,uv,depth,pct in [("top",[48,32],15,0.), ("top",[45,32],15,50.),("top",[43,32],15,100.),
                                  ("front",[48,21.85],35,0.),("front",[48,21.85],37,1.)]:
            config=check(scene,lib,[dict(row,uv=uv,face=face)])
            result=screen(scene,lib,config,dict(fan="F",watts=1,rise=10,depth=depth))
            self.assertEqual(result["projection_pct"]["B"],0.)
            cover=result["projection_pct"]["A"]
            if face=="front" and depth==37:
                self.assertGreater(cover,0.)
                self.assertAlmostEqual(result["obstructions"][0]["distance_mm"],35.4)
            else:
                self.assertAlmostEqual(cover,pct,places=3)


class LinkedShellTests(unittest.TestCase):
    GROUP = ROOT/"samples/curved/irregular"

    def test_withdraw_board_down_the_wheel_fork_uses_the_slot_not_the_outer_box(self):
        from board_shell.curve_study import analyse,read_boxes
        from board_shell.service import assess
        plate=read_boxes(self.GROUP/"ergo.json")[0]
        study=analyse(self.GROUP/"ergo.stl","mm",items=[plate,dict(ref="POST",box=[-1,26,0,2,30,2])])
        def sweep(direction,pad=0.):
            return assess(study,"PCB",direction=direction,kind="extract",reserve=pad)["rows"][0]
        down=sweep("-Z",1.)
        self.assertEqual(down["shell"],"clear")
        self.assertFalse(down["peer_hits"])
        self.assertEqual(down["state"],"clear")
        self.assertIsNone(down["travel_mm"])
        self.assertEqual(sweep("-Z",1.5)["shell"],"tight")
        self.assertEqual(sweep("+Z")["shell"],"blocked")
        self.assertEqual(sweep("+Z")["travel_mm"],sweep("+Z")["point_mm"][2]-plate["box"][5])

    def test_opening_a_port_does_not_clear_an_unrelated_rib_collision(self):
        from board_shell.curve_study import analyse,read_boxes
        from board_shell.service import assess
        from board_shell.service_opening import open_window
        from board_shell.service_report import verdict
        from board_shell.service_sweep import scan
        study=analyse(self.GROUP/"visor-hit.stl","mm",items=read_boxes(self.GROUP/"visor.json"),gap=1)
        before=assess(study,"J1",reserve=1.)
        self.assertEqual(before["rows"][0]["shell"],"blocked")
        opened=open_window(study,before)
        self.assertEqual(opened.after["rows"][0]["shell"],"clear")
        self.assertEqual(opened.window.report["rows"][0]["state"],"hit")
        self.assertEqual(opened.after["rows"][0]["state"],"blocked")
        self.assertIn("板框",verdict(opened.after))
        from board_shell.service_view import scene
        model=scene(opened.window,opened.after,0)
        board=next(b for b in model.members if b["ref"]=="PCB")
        self.assertEqual(board["contact_mm"],opened.window.report["rows"][0]["witness_mm"])
        self.assertTrue(46-1e-5<=board["contact_mm"][0]<=54+1e-5)
        self.assertTrue(66.75-1e-5<=board["contact_mm"][1]<=68+1e-5)
        trace=scan(opened.window,"J1",low=-.1,high=.1,step=.1,reserve=.5)
        self.assertEqual([r["overall"] for r in trace["samples"]],["blocked"]*3)
