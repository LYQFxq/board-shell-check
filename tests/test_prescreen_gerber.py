"""Manufacturing archive cases are generated in memory, with no customer projects."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from zipfile import ZipFile

from board_shell.core import ValidationError
from board_shell.rear_map import probe


HDR = "G04 Test*%FSLAX45Y45*%%MOMM*%"
RIM = (HDR + "%ADD10C,0.1016*%G75*G54D10*G01X0Y0D02*G01X0Y5600000D01*"
       "G01X6600000Y5600000D01*G01X6600000Y0D01*G01X0Y0D01*M02*")
MASK = (HDR + "%ADD10C,2.8016*%%ADD11R,1.8X1.7*%%ADD12C,1.9016*%%ADD13O,2X1*%"
        "G75*G54D10*X500000Y500000D03*G54D12*G01X4927000Y3600000D03*"
        "G54D11*X1700000Y1900000D03*D13*X1800000Y1000000D03*M02*")
DRILL = ";TYPE=NON_PLATED\nM48\nMETRIC,LZ,0000.00000\nT01C2.70000\n%\nG05\nG90\nT01\nX5.0Y5.0\nM30"
PTH = DRILL.replace("NON_", "").replace("2.70000","1.1").replace("X5.0Y5.0","X49.27Y36.0")
PINS = json.dumps(dict(lengthUnit="mil",
                       pins=dict(fields=["PIN_NO","PIN_NAME","PIN_X","PIN_Y","LAYER","PIN_TYPE"],
                                 rows=[[1,"JP2_2",49.27/.0254,36/.0254,"T","DIP"]]*2)))
LAYERS = {"abc/outline.gko":RIM, "abc/Bottom.GBS":MASK, "abc/Drill_NPTH_Through.DRL":DRILL,
          "abc/Drill_PTH_Through.DRL":PTH, "abc/FlyingProbeTesting.json":PINS}


def manufacture(file, data=None):
    with ZipFile(file,"w") as z:
        for name,raw in (LAYERS if data is None else data).items():
            z.writestr(name,raw)
    return file


class Gerber(unittest.TestCase):
    def read(self,**updates):
        from board_shell.rear_gerber import read_archive
        with TemporaryDirectory() as d:
            path=manufacture(Path(d)/"plate.zip",{n:v for n,v in dict(LAYERS,**updates).items() if v is not None})
            raw=path.read_bytes()
            plate=read_archive(path)
            self.assertEqual(raw,path.read_bytes())
            self.assertEqual(list(Path(d).iterdir()),[path])
            return plate

    def test_derives_exact_openings_and_pin_names(self):
        b=self.read()
        self.assertEqual(b.holes,((5,5,2.7),))
        self.assertEqual(len(b.outline),4)
        self.assertTrue(b.complete)
        self.assertEqual(len(b.digest),64)
        p=probe(b,49,32,5.7,.25,.20)
        self.assertEqual((p.nearest,p.limit),("JP2.2",5.21))
        self.assertEqual(len([q for q in b.marks if q.kind=="开窗"]),3)
        self.assertAlmostEqual(probe(b,17,20,2,0,.1).gap,-.85)
        self.assertAlmostEqual(probe(b,18,12,1,0,.1).gap,1.)

    def test_partial_data_is_marked_and_geometry_is_still_usable(self):
        b=self.read(**{"abc/Bottom.GBS":None})
        self.assertFalse(b.complete)
        self.assertEqual(b.marks[0].kind,"钻孔")
        self.assertIn("GBS","".join(b.notes))
        b=self.read(**{"abc/Drill_NPTH_Through.DRL":None, "abc/FlyingProbeTesting.json":None})
        self.assertFalse(b.complete)
        self.assertFalse(b.holes)
        self.assertIn("开窗",probe(b,49,32,5.7,.25,.2).nearest)
        self.assertIn("位号","".join(b.notes))

    def test_unsupported_formats_and_mixed_sets_stop(self):
        tests=[("abc/outline.gko",None),("abc/outline.gko",RIM.replace("G01X66","G02X66")),
               ("abc/outline.gko",RIM.replace("X0Y0D01","X0Y10000D01")),
               ("abc/Bottom.GBS",MASK.replace("D03*","D01*")),
               ("abc/Bottom.GBS",MASK.replace("MOMM","MOIN")),
               ("abc/Bottom.GBS",MASK.replace("G75*","%LPC*%")),
               ("abc/Bottom.GBS",MASK.replace("X4927000","X9927000")),
               ("abc/Drill_NPTH_Through.DRL",DRILL.replace("G90","G91")),
               ("abc/Drill_NPTH_Through.DRL",DRILL.replace("X5.0","X50000")),
               ("abc/Drill_NPTH_Through.DRL",DRILL.replace("X5.0","G85X5.0")),
               ("other/board.gko",RIM),("board.gbs",MASK),("abc/other.DRL",DRILL)]
        for name,raw in tests:
            with self.subTest(name=name),self.assertRaises(ValidationError):
                self.read(**{name:raw})
        with self.assertRaises(ValidationError):
            self.read(**{"abc/Bottom.GBS":None, "abc/Drill_PTH_Through.DRL":None,
                         "abc/Drill_NPTH_Through.DRL":None})

    def test_unmatched_drill_is_an_independent_unknown_not_an_invented_pin(self):
        b=self.read(**{"abc/Drill_PTH_Through.DRL":PTH.replace("M30","X49.0Y32.0\nM30")})
        self.assertFalse(b.complete)
        q=probe(b,49,32,5.7,0,.2)
        self.assertEqual(q.nearest,"JP2.2")
        self.assertEqual(q.pending,("待核孔 2",))
        self.assertFalse(q.usable)
        self.assertTrue(q.clear)
        self.assertTrue(probe(self.read(),49,32,5.7,0,.2).usable)
        from board_shell.rear_map import shifts
        self.assertNotIn("下",shifts(b,49,34,5.7,.25,.2))

    def test_equal_to_contact_does_not_make_a_valid_recommendation(self):
        from board_shell.rear_map import Plate
        b=Plate("板",((0,0),(30,0),(30,20),(0,20)),(),())
        q=probe(b,10,3,6,0,0)
        self.assertEqual(q.limit,5.99)
        self.assertFalse(q.clear)


    def test_only_a_deliberately_selected_concentric_hole_may_be_excluded(self):
        from board_shell.rear_map import shifts
        b=self.read()
        self.assertTrue(probe(b,5,5,5.7,.25,.2,mount=1).clear)
        self.assertFalse(probe(b,5,5,5.7,.25,.2).clear)
        for n in (-1,1,2):
            with self.subTest(n=n), self.assertRaises(ValidationError):
                probe(b,6,5,5.7,.25,.2,mount=n)
        self.assertEqual(shifts(b,5,5,11,.25,.2,mount=1),{})


    def test_only_a_matching_bottom_mask_in_front_view_is_used(self):
        with self.subTest(layer="X2"):
            p=self.read(**{"abc/Bottom.GBS":"%TF.FileFunction,Soldermask,Bot*%%TF.FilePolarity,Negative*%"+MASK})
            self.assertEqual(probe(p,49,32,5.7,.25,.2).nearest,"JP2.2")
        for header in ("G04 Layer: TopSolderMaskLayer*","G04 Layer: BottomLayer*",
                       "G04 Scale: 100 percent, Rotated: No, Reflected: Yes*",
                       "G04 Scale: 100 percent, Rotated: 90, Reflected: No*",
                       "G04 #@! TF.FileFunction,Soldermask,Top*","%TF.FileFunction,Copper,L2,Bot*%",
                       "%TF.FilePolarity,Positive*%","%TF.FileFunction,Soldermask,Top*%"):
            with self.subTest(header=header),self.assertRaises(ValidationError):
                self.read(**{"abc/Bottom.GBS":header+MASK})
        with self.assertRaises(ValidationError):
            self.read(**{"abc/outline.gko":"%TF.FileFunction,Soldermask,Bot*%"+RIM})

    def test_separate_board_pin_list_never_names_the_wrong_aperture(self):
        b=self.read(**{"abc/FlyingProbeTesting.json":None,"b/FlyingProbeTesting.json":PINS})
        self.assertEqual(probe(b,49,32,5.7,.25,.20).nearest,"开窗 2")

    def test_mask_cannot_hide_a_hole_when_the_head_has_no_seating_ring(self):
        b=self.read()
        for d in (2,2.7,3.15,3.2):
            with self.subTest(d=d):
                q=probe(b,5,5,d,.25,.20,mount=1)
                self.assertFalse(q.usable)
                self.assertTrue(q.pending)
        self.assertTrue(probe(b,5,5,3.8,.25,.20,mount=1).usable)
