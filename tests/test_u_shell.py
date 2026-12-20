"""Measure actual exported files, including coordinates in both orientations."""
from copy import deepcopy
from math import dist, pi, isclose
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
import struct

from board_shell.core import read_dxf, ValidationError
from board_shell.eda import project_matches_snapshot
from board_shell.stl import read_stl, slice_stl
from board_shell.u_shell import plan, candidates, Settings, surface
from board_shell.u_shell_export import sample, export, verify, drawing

ROOT = Path(__file__).resolve().parents[1]


class ShellTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out=Path(temp.name)
        self.pcb=sample(ROOT,"四孔样板")
        self.ids=[h["id"] for h in candidates(self.pcb)]
        self.part=plan(self.pcb,self.ids)
        self.source=ROOT/"samples/baseline/四孔测试.eprj3"

    def save(self):
        return export(self.out,self.pcb,self.part,demo="四孔样板")

    def test_baseline(self):
        s=self.part
        self.assertTrue(project_matches_snapshot(self.source,self.pcb))
        self.assertLess(dist(s.outside,(68,46,20)),.00001)
        self.assertLess(dist(s.flat,(100+1.4*pi,46)),.00001)
        self.assertAlmostEqual(s.folds[0],18+.35*pi)
        self.assertAlmostEqual(sum(s.folds),s.flat[0])
        self.assertAlmostEqual(s.holes[0].x,9.00126)
        self.assertAlmostEqual(s.holes[0].y,8.00126)
        self.assertAlmostEqual(s.holes[0].x+s.shift,25.00126+.7*pi)

    def test_90_degree_rotation_and_nonzero_eda_origin(self):
        for x,y in self.pcb["outline"]:
            self.assertGreaterEqual(x,0)
        for p in self.pcb["outline"]:
            p[0]-=170
            p[1]+=80
        for h in self.pcb["holes"]:
            h["x"]-=170
            h["y"]+=80
        s=plan(self.pcb,self.ids,Settings(4,25,1.5,2,.35,90))
        self.assertLess(dist(s.outside,(51,68,25)),.00001)
        self.assertAlmostEqual(s.holes[0].x,40-5.00126+5.5,places=5)
        self.assertAlmostEqual(s.holes[0].y,5.00126+4,places=5)
        self.assertAlmostEqual(s.flat[0],44+43+pi*2.525,places=5)

    def test_offset_moves_only_the_actual_hole(self):
        b=sample(ROOT,"H3 改孔")
        s=plan(b,[h["id"] for h in candidates(b)])
        first={h.label:h for h in self.part.holes}
        for h in s.holes:
            self.assertAlmostEqual(h.y,first[h.label].y)
            self.assertAlmostEqual(h.x-first[h.label].x,2 if h.label=="H3" else 0,delta=.002)
        self.assertEqual(s.flat,self.part.flat)

    def test_parameters_and_radius(self):
        for key,value in [("k",0),("k",1.001),("height",2),("radius",4),("gap",.5),
                          ("height",float("nan")),("thickness",float("inf")),("gap",True),("rotation",180)]:
            with self.subTest(key=key,value=value),self.assertRaises(ValidationError):
                plan(self.pcb,self.ids,Settings(**{key:value}))
        with self.assertRaises(ValidationError):
            Settings.parse({})
        for k in (.2,.4,.5):
            s=plan(self.pcb,self.ids,Settings(k=k))
            self.assertEqual(s.outside,self.part.outside)
            self.assertAlmostEqual(s.flat[0]-self.part.flat[0],pi*(k-.4))
            self.assertEqual(surface(s),surface(self.part))

    def test_reject_cuts_and_degenerate_geometry(self):
        for pts in ([[0,0],[1,0],[1,1],[0,0]], [[0,0],[60,1],[60,40],[0,40],[0,0]],
                    [[0,0],[60,40],[0,40],[60,0],[0,0]], [[0,0],[60,0],[60,40],[0,40]]):
            with self.subTest(pts=pts),self.assertRaises(ValidationError):
                plan(dict(self.pcb,outline=pts),self.ids)
        for x in (0,54.,float("nan")):
            other=deepcopy(self.pcb)
            other["holes"][0]["x"]=x
            with self.subTest(x=x),self.assertRaises(ValidationError):
                plan(other,self.ids)

    def test_never_uses_electrical_or_footprint_holes(self):
        for invalid in [dict(origin="footprint"),dict(metallized=True),dict(net="GND"),
                        dict(source_kind="fill"),dict(component_id="J1"),dict(net=None)]:
            other=deepcopy(self.pcb)
            other["holes"][0].update(invalid)
            self.assertEqual(len(candidates(other)),3)
            with self.assertRaises(ValidationError):
                plan(other,self.ids)
        for ids in ([],self.ids[:1]*2,["unknown"],self.ids*4):
            with self.assertRaises(ValidationError):
                plan(self.pcb,ids)

    def test_export_roundtrip_no_extra_cut_layer(self):
        folder,record=self.save()
        self.assertEqual(len(list(folder.iterdir())),5)
        self.assertEqual(json.loads((folder/"dimensions.json").read_text(encoding="utf8"))["version"],record["version"])
        self.assertEqual(record["checks"]["topology"]["connected_surface_shells"],1)
        self.assertEqual(record["checks"]["topology"]["boundary_edges"],0)
        self.assertEqual(record["checks"]["topology"]["inconsistent_winding_edges"],0)
        self.assertEqual(len(record["checks"]["formed"]["rows"]),4)
        self.assertTrue(record["checks"]["formed"]["outline_passed"])
        self.assertLess(record["checks"]["formed"]["max_delta_mm"],.00001)
        flat=read_dxf(folder/"flat.dxf")
        self.assertEqual(len(flat["holes"]),4)
        self.assertNotIn(b"BEND_UP",(folder/"flat.dxf").read_bytes())
        guide=(folder/"fold-guide.dxf").read_text(encoding="ascii")
        parts=guide.split("\n0\nLINE\n")
        self.assertEqual(len(parts),3)
        for part,x in zip(parts[1:],self.part.folds):
            vals=part.splitlines()
            group=dict(zip(vals[::2],vals[1::2]))
            self.assertEqual(group['8'],'BEND_UP')
            self.assertAlmostEqual(float(group['10']),x)
            self.assertAlmostEqual(float(group['11']),x)
            self.assertAlmostEqual(float(group['20']),0)
            self.assertAlmostEqual(float(group['21']),self.part.flat[1])

    def test_volume_and_wall_orientation(self):
        w,d,h=self.part.outside
        volume=0
        for a,b,c in surface(self.part):
            volume+=sum(a[i]*(b[i-2]*c[i-1]-b[i-1]*c[i-2]) for i in range(3))/6
        # Two quarter-annuli, straight legs and web, minus four round holes.
        reference=d*(w-4+2*(h-2)+.5*pi*(4-1))-sum(pi*(q.diameter/2)**2 for q in self.part.holes)
        self.assertTrue(isclose(volume,reference,rel_tol=.0001),(volume,reference))

    def test_tamper_and_no_overwrite(self):
        folder,_=self.save()
        (folder/"flat.dxf").write_text("old",encoding="ascii")
        with self.assertRaises(ValidationError):
            verify(folder,self.part,self.pcb)
        second,_=self.save()
        self.assertNotEqual(second,folder)
        self.assertEqual((folder/"flat.dxf").read_text(),"old")
        (second/"tray.stl").write_bytes((second/"tray.stl").read_bytes()[:-50])
        with self.assertRaises(ValidationError):
            verify(second,self.part,self.pcb)

    def test_no_partial_output_on_readback_or_source_failure(self):
        with patch("board_shell.u_shell_export.verify",side_effect=ValidationError("rejected")):
            with self.assertRaises(ValidationError):
                self.save()
        with patch("board_shell.u_shell_export.project_matches_snapshot",side_effect=[True,False]):
            with self.assertRaises(ValidationError):
                export(self.out,self.pcb,self.part,project=self.source)
        self.assertEqual(list(self.out.iterdir()),[])

    def test_native_protected_paths_and_wrong_revision(self):
        with self.assertRaises(ValidationError):
            export(self.source.parent/"pcb",self.pcb,self.part,project=self.source)
        with self.assertRaises(ValidationError):
            export(self.out,self.pcb,self.part,project=ROOT/"samples/h3-offset/四孔测试.eprj3")
        self.pcb["holes"][0]["x"]+=1
        with self.assertRaises(ValidationError):
            self.save()
        self.assertEqual(list(self.out.iterdir()),[])

    def test_limits_and_reproducible_multiple_hole_counts(self):
        with self.assertRaisesRegex(ValidationError,"板边余量"):
            plan(self.pcb,self.ids,Settings(gap=.1,radius=.1))
        for count in (1,3,6,12):
            pcb=deepcopy(self.pcb)
            pcb["holes"]=[dict(pcb["holes"][0],id=f"b{i}",name=f"B{i}",x=5+(i%4)*16,y=6+(i//4)*12)
                          for i in range(count)]
            pcb["coverage"]["round_hole_candidate_count"]=count
            selected=[h["id"] for h in candidates(pcb)]
            s=plan(pcb,selected,Settings(rotation=90))
            with TemporaryDirectory() as temp:
                from board_shell.tray import _binary
                root=Path(temp)
                (root/"tray.stl").write_bytes(_binary(surface(s)))
                (root/"flat.dxf").write_bytes(drawing(s))
                (root/"fold-guide.dxf").write_bytes(drawing(s,True))
                result=verify(root,s,pcb)
                self.assertEqual(len(result["formed"]["rows"]),count)

    def test_geometry_edited_but_file_names_unchanged(self):
        folder,_=self.save()
        flat=folder/"flat.dxf"
        replace=flat.read_bytes().replace(b"1.600000610",b"2.600000610")
        self.assertNotEqual(replace,flat.read_bytes())
        flat.write_bytes(replace)
        with self.assertRaisesRegex(ValidationError,"直径"):
            verify(folder,self.part,self.pcb)

    def test_single_session_is_opt_in_and_refuses_changed_list(self):
        from board_shell import eda
        one={"pcbs":[{"id":"first"}]}
        two={"pcbs":[{"id":"first"},{"id":"second"}]}
        for opt,reply,unexpected in ((False,one,False),(True,two,False),(True,one,True)):
            with self.subTest(opt=opt,reply=reply),patch.object(eda,"_CLI") as client:
                commands=[]
                def invoke(cmd,**kw):
                    commands.append(cmd[0])
                    if cmd[0]=="--help":
                        return "JLCEDA Pro 4.1.126.e878aa07"
                    if cmd[0]=="invoke":
                        return two if "--args" in cmd else reply
                client.return_value.open_snapshot.return_value={"sessionId":"only"}
                client.return_value.run.side_effect=invoke
                opts=dict(exe="mock",project=self.source,work_dir=self.out,read_single=opt)
                if unexpected:
                    with self.assertRaisesRegex(ValidationError,"不一致"):
                        eda.read_project(**opts)
                else:
                    self.assertIsNone(eda.read_project(**opts)["pcb_id"])
                self.assertEqual(commands.count("invoke"),2 if unexpected else 1)
                self.assertEqual(commands[-1],"session")
                client.return_value.open_snapshot.assert_called_once()

    def test_demo_identity_and_html_are_not_editable_input(self):
        file=self.out/"samples/u-shell/baseline.json"
        file.parent.mkdir(parents=True)
        file.write_text("{}",encoding="utf8")
        with self.assertRaises(ValidationError):
            sample(self.out,"四孔样板")
        from board_shell.u_shell_report import render
        _,data=self.save()
        data["holes"][0]["name"]="<script>alert(1)</script>"
        self.assertNotIn("<script>",render(data))

    def test_offline_sources_match_native_and_preserve_non_pad_warnings(self):
        from board_shell.u_shell_export import SAMPLES, source_notice
        for name,(_,relative) in SAMPLES.items():
            pcb=sample(ROOT,name)
            self.assertTrue(project_matches_snapshot(ROOT/"samples"/relative,pcb),name)
            pcb["warnings"].append("须检查读取会话")
            self.assertIn("须检查读取会话",source_notice(pcb))

    def test_formed_translation_agrees_with_real_native_origins(self):
        from board_shell.core import transform_point
        for angle in (0,90):
            s=plan(self.pcb,self.ids,Settings(rotation=angle))
            for src,h in zip(self.pcb["holes"],s.holes):
                self.assertAlmostEqual(transform_point((src["x"],src["y"]),s.placement())[0],h.x)
                self.assertAlmostEqual(transform_point((src["x"],src["y"]),s.placement(True))[0],h.x+s.shift)
