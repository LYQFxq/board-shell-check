"""Read just the flat mechanical blank when a library, package or height is unavailable."""
import json
from pathlib import Path
import shutil
import sys
import subprocess
import tempfile
import unittest

from board_shell.core import ValidationError
from board_shell.eda import project_matches_snapshot
from board_shell.retrofit import study
from board_shell.retro_export import publish, replay
from board_shell.retro_board import pose
from board_shell.retro_input import snapshot, from_snapshot

ROOT=Path(__file__).resolve().parents[1]
COVER=ROOT/"samples"/"curved"/"dome.stl"
EDA=ROOT/"samples"/"control-board-family"/"normal"/"ControlInterface5V.eprj3"


class MechanicalBlank(unittest.TestCase):
    def test_blank_never_claims_component_or_air_clearance(self):
        from board_shell.native_blank import read_blank
        data,meta=read_blank(EDA)
        self.assertTrue(data.blank)
        self.assertEqual(len(data.holes),0)
        self.assertEqual(meta["candidates"],4)
        self.assertAlmostEqual(data.pcb["box"][3],80.,places=3)
        b,meta=read_blank(EDA,mount_diameter=3.2,z=6.2,thickness=1.2)
        self.assertEqual(len(b.holes),4)
        self.assertTrue(project_matches_snapshot(EDA,meta))
        check=from_snapshot(snapshot(pose(b,0,20,20,0)))
        self.assertTrue(check.blank)
        self.assertAlmostEqual(check.pcb["box"][5],7.4)
        a=study(COVER,check)
        self.assertEqual(a.report["decision"],"blank")
        self.assertFalse(a.report["allow_relief"])
        self.assertEqual(set(a.files),{"gauge.stl"})
        self.assertEqual(a.report["gauge"]["holes"],4)
        with self.assertRaisesRegex(ValidationError,"裸板"):
            study(COVER,check,hot="J1",sink_size=[12,10,4])
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/"blank"
            publish(a,COVER,dest)
            self.assertEqual(replay(COVER,dest).report["decision"],"blank")
            self.assertIn("仅裸板",(dest/"换板报告.html").read_text("utf8"))

    def test_cli_and_guard_detect_changed_companion(self):
        from board_shell.native_blank import read_blank
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp)
            target=home/"copy"
            shutil.copytree(EDA.parent,target)
            p=target/EDA.name
            _,meta=read_blank(p)
            r=subprocess.run([sys.executable,"-B",str(ROOT/"run.py"),"adapt","run",
                "--project",str(p),"--blank","--stl",str(COVER),"--mount-diameter","3.2",
                "--mode","register","--z","6.5","--output",str(home/"test")],
                capture_output=True)
            self.assertEqual(r.returncode,3,r.stderr.decode("utf-8","replace")[:500])
            out=json.loads(r.stdout)
            self.assertEqual(out["decision"],"blank")
            self.assertEqual(out["mounts"]["matched"],4)
            self.assertIn("仅裸板",out["summary"])
            self.assertTrue(project_matches_snapshot(p,meta))
            with next((target/"pcb").glob("*.epcb2")).open("ab") as stream:
                stream.write(b"\n")
            self.assertFalse(project_matches_snapshot(p,meta))

    def test_tombstones_and_unrelated_footprints_are_ignored_but_unknown_edges_stop(self):
        from board_shell.native_blank import pcb_rows, outline
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"test.epcb2"
            data=[]
            def add(tag,key,value,ticket=1):
                head=json.dumps(dict(type=tag,id=key,ticket=ticket))
                data.append(head+"||"+(json.dumps(value) if value is not None else "")+"|")
            add("DOCHEAD","a",dict(docType="FOOTPRINT",uuid="b"))
            add("POLY","library",dict(layerId=11,path=["R",0,500,500,500,0,0]))
            add("DOCHEAD","b",dict(docType="PCB",uuid="b"))
            add("POLY","deleted",dict(layerId=11,path=["R",0,500,500,500,0,0]))
            add("POLY","deleted",None,2)
            add("POLY","rect",dict(layerId=11,path=["R",0,800,1200,800,0,0]))
            p.write_text("\n".join(data)[:-1],"utf8")
            rows=pcb_rows(p,"b")
            self.assertEqual(list(rows),[("POLY","rect")])
            poly=outline(rows)
            self.assertEqual((min(x for x,y in poly),min(y for x,y in poly)),(0.,0.))
            self.assertAlmostEqual(max(x for x,y in poly),30.48)
            rows["LINE","bad"]=dict(layerId=11)
            with self.assertRaises(ValidationError):
                outline(rows)
            rows.pop(("LINE","bad"))
            rows["POLY","rect"]["path"][-1]=20
            with self.assertRaises(ValidationError):
                outline(rows)

    def test_unknown_shape_on_outline_layer_is_not_silently_dropped(self):
        from board_shell.native_blank import pcb_rows, outline
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"n.epcb2"
            def row(kind,data):
                return json.dumps(dict(type=kind,id=kind,ticket=1))+"||"+json.dumps(data)+"|"
            p.write_text("\n".join([row("DOCHEAD",dict(docType="PCB",uuid="test")),
                                    row("POLY",dict(layerId=11,path=["R",0,800,1200,800,0,0])),
                                    row("NEW_CURVE",dict(layerId=11,path=[0,0,10,10]))]),"utf-8")
            with self.assertRaisesRegex(ValidationError,"板框"):
                outline(pcb_rows(p,"test"))

    def test_bare_stl_is_for_board_fit_and_cannot_be_mistaken_for_an_assembly(self):
        from board_shell.retro_input import read_board
        from board_shell.retro_print import solid
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"board.stl"
            p.write_bytes(solid([[(12,12),(65,12),(65,50),(12,50)]],1.6))
            blank=read_board(p,z=7.)
            self.assertTrue(blank.blank)
            self.assertIn(study(COVER,blank).report["decision"],["blank","blank_blocked"])
