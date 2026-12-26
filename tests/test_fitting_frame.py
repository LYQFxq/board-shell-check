"""An immutable old shell, relocated mounting holes and a real underside obstruction."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from board_shell.core import ValidationError
from board_shell.retrofit import study
from board_shell.retro_board import board, pose, sample
from board_shell.stl import read_stl, slice_stl, mesh_issue

COVER = Path(__file__).resolve().parents[1]/"samples"/"curved"/"dome.stl"


def blocked_plate():
    data = sample("round")
    return board("带背面凸台的圆板", data.items + [
        dict(ref="底部凸台", box=[41,40,5,53,49,8])], data.holes)


class FittingFrame(unittest.TestCase):
    def test_bypasses_part_that_prevents_a_flat_adapter(self):
        data = blocked_plate()
        original = hashlib.sha256(COVER.read_bytes()).digest()
        old = study(COVER, data, drop=3., allow=False)
        self.assertNotIn("adapter.stl", old.files.keys())
        self.assertIn("底部凸台", old.report["adapter"]["reason"])
        r = study(COVER, data, drop=3., frame=True)
        self.assertEqual(r.report["decision"], "frame", str(r.report.get("frame")))
        self.assertEqual(original, hashlib.sha256(COVER.read_bytes()).digest())
        self.assertNotIn("cover.stl", r.files.keys())
        self.assertFalse(r.report["allow_relief"])
        self.assertEqual(r.report["physical"], "pending")
        frame = r.report["frame"]
        self.assertEqual(len(frame["supports"]), 8)
        self.assertGreater(frame["saved_pct"], 10)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"架.stl"
            p.write_bytes(r.files["frame.stl"])
            solid = read_stl(p,"mm")
            self.assertFalse(mesh_issue(solid["quality"]))
            section = slice_stl(solid, "z", 1.0)
            x, y, z = frame["origin_mm"]
            self.assertAlmostEqual(z, 1.)
            actual = {(round(h["x"]+x,2), round(h["y"]+y,2)) for h in section["holes"]}
            self.assertEqual(actual, {(25,25),(95,25),(25,75),(95,75),(60,26),(84,50),(60,74),(36,50)})
            for left, bottom, right, top in frame["strips_mm"]:
                self.assertTrue(right<=40 or left>=54 or top<=39 or bottom>=50)

    def test_reserved_ribbon_channel_rebuilds_frame_and_never_modifies_old_shell(self):
        r = study(COVER, blocked_plate(), drop=3.,frame=True,avoid=[[38,22,11,10]])
        self.assertIn("frame.stl",r.files.keys(),str(r.report["frame"]))
        f = r.report["frame"]
        # Previously the lower beam passed directly through this reserve.
        self.assertTrue(any(y<=17 or y>=37 for path in f["paths_mm"] for x,y in path))
        for left,bottom,right,top in f["strips_mm"]:
            self.assertTrue(right<=37 or left>=50 or top<=21 or bottom>=33)
        self.assertFalse(r.report["changes"])
        self.assertEqual(r.report["options"]["avoid"], [[38.,22.,11.,10.]])

    def test_unroutable_is_not_a_success_and_explains_the_failed_mount(self):
        data = sample("round")
        bad = study(COVER,data,drop=3.,frame=True,avoid=[[21,21,8,8]])
        self.assertEqual(bad.report["decision"], "noframe")
        self.assertNotIn("frame.stl",bad.files.keys())
        self.assertIn("支座 1",bad.report["frame"]["reason"])
        with self.assertRaisesRegex(ValidationError,"宽和深"):
            study(COVER,data,frame=True,avoid=[[0,1,0,6]])
        with self.assertRaisesRegex(ValidationError,"禁入区"):
            study(COVER,data,avoid=[[0,1,3,4]])
        info=study(COVER,data,frame=True,drop=3.,avoid=[[0,-20,130,150]])
        self.assertEqual(info.report["decision"], "noframe")
        self.assertFalse(info.report["changes"])
        # Even before an adapter can be attempted, frame mode must name
        # the other constraint that makes it impossible.
        no_room=study(COVER, data,frame=True)
        self.assertIn("J1",no_room.report["frame"]["reason"])
        self.assertNotIn("frame.stl",no_room.files.keys())

    def test_exported_frame_can_be_replayed_and_its_drill_map_is_not_mistaken_for_an_stl(self):
        from board_shell.retro_export import publish, replay
        from board_shell.core import read_dxf
        r=study(COVER,blocked_plate(),frame=True,drop=3.,avoid=[[38,22,11,10]])
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)/"第一次试装"
            publish(r,COVER,dest)
            report=(dest/"换板报告.html").read_text(encoding="utf-8")
            self.assertIn("frame.stl",report)
            self.assertIn("frame.dxf",report)
            self.assertIn("底部凸台",report)
            self.assertIn("禁入区 1",report)
            self.assertIn("体积",report)
            self.assertIn("支架",report)
            self.assertEqual(len(read_dxf(dest/"frame.dxf")["holes"]),8)
            self.assertEqual(replay(COVER,dest).report["decision"],"frame")
            with (dest/"frame.stl").open("ab") as stream:
                stream.write(b"!")
            with self.assertRaisesRegex(ValidationError,"frame.stl"):
                replay(COVER,dest)
