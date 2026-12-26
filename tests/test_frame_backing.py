"""Independent lower gauges for physical clearance checks on routed supports."""
from pathlib import Path
import tempfile
import unittest

from board_shell.core import ValidationError
from board_shell.retro_board import board, sample
from board_shell.retrofit import study, _reopen
from board_shell.retro_export import publish, replay
from board_shell.retro_report import NAMES, guidance
from board_shell.trial_output import volume

COVER = Path(__file__).resolve().parents[1]/"samples"/"curved"/"dome.stl"


class UndersideTests(unittest.TestCase):
    def test_actual_frame_boss_is_separate_and_can_be_replayed(self):
        result = study(COVER,sample("bump"),drop=3.,frame=True,avoid=[[38,22,11,10]])
        self.assertEqual(result.report["decision"],"frame")
        self.assertIn("back-01.stl",list(result.files))
        self.assertIn("背面",NAMES["back-01.stl"])
        item, = result.report["frame"]["back_gauges"]
        self.assertEqual(item["ref"],"底部凸台")
        self.assertEqual(item["origin_mm"],[41.,40.,2.])
        self.assertEqual(item["board_offset_mm"],[10.,19.])
        self.assertEqual(item["size_mm"],[12.,9.,3.])
        self.assertEqual(item["file"],"back-01.stl")
        self.assertAlmostEqual(volume(_reopen(result.files[item["file"]],item["file"])["triangles_mm"]),324.)
        text=" ".join(guidance(result.report))
        for s in ("背面","俯视","back-01.stl","10，19","12 × 9 × 3"):
            self.assertIn(s,text)
        with tempfile.TemporaryDirectory() as root:
            dest=Path(root)/"fixture"
            report=publish(result,COVER,dest)
            self.assertIn('href="back-01.stl"',report.read_text(encoding="utf8"))
            self.assertEqual(replay(COVER,dest).files["back-01.stl"],result.files["back-01.stl"])
            (dest/item["file"]).write_bytes(b"not a gauge")
            with self.assertRaisesRegex(ValidationError,"back-01"):
                replay(COVER,dest)

    def test_indices_are_safe_and_projections_stay_in_board_frame(self):
        from board_shell.retro_print import backing
        raw=sample("bump")
        other=dict(ref="Q_2",box=[61,38,6,66,42,8])
        data=board("双面",raw.items+[other],raw.holes)
        files,items=backing(data,_reopen)
        self.assertEqual(set(files),{"back-01.stl","back-02.stl"})
        self.assertEqual(items[1]["board_offset_mm"],[30.,17.])
        self.assertEqual(items[1]["size_mm"],[5.,4.,2.])
        self.assertEqual(backing(sample("round"),_reopen),({},[]))

    def test_missing_contact_or_conflicting_footprint_never_yields_a_partial_set(self):
        from board_shell.retro_print import backing
        raw=sample("bump")
        for box in ([60,35,6,63,40,7],[43,42,5,52,48,8],[58,24,5,62,28,8],[31,21,5,34,23,8]):
            with self.subTest(box=box),self.assertRaises(ValidationError):
                backing(board("检查边界",raw.items+[dict(ref="Q",box=box)],raw.holes),_reopen)

    def test_stopped_frame_does_not_leave_false_positive_trial_blocks(self):
        result=study(COVER,sample("bump"),drop=3.,frame=True,avoid=[[21,21,8,8]])
        self.assertEqual(result.report["decision"],"noframe")
        self.assertFalse(any(n.startswith("back-") for n in result.files))
        self.assertNotIn("back_gauges",result.report["frame"])

    def test_rotated_block_uses_the_final_pose_for_position_and_size(self):
        from board_shell.retro_board import pose
        from board_shell.retro_print import backing
        _,items=backing(pose(sample("bump"),90,100,10,-3),_reopen)
        for actual,expected in ((items[0]["board_offset_mm"],[30.,10.]),
                                (items[0]["origin_mm"],[51.,51.,2.]),
                                (items[0]["size_mm"],[9.,12.,3.])):
            for a,b in zip(actual,expected):
                self.assertAlmostEqual(a,b,places=5)

    def test_bad_mesh_readback_is_rejected(self):
        from board_shell.retro_print import backing
        def damaged(raw,name):
            mesh=_reopen(raw,name)
            mesh["bounds_mm"]["max"][0]+=0.1
            return mesh
        with self.assertRaisesRegex(ValidationError,"回读"):
            backing(sample("bump"),damaged)

    def test_preexisting_tray_mode_has_no_new_files(self):
        result=study(COVER,sample("bump"),drop=3.,allow=False)
        self.assertNotIn("frame",result.report)
        self.assertFalse(any(n.startswith("back-") for n in result.files))
