"""Use the current arrangement and a real rotated mounting pattern, not catalogue sizes."""
from pathlib import Path
import unittest
from board_shell.core import ValidationError
from board_shell.layout_project import open_plan
from board_shell.module_library import read_catalog
from board_shell.service_layout import transfer, suggested_zone
from board_shell.curve_study import analyse
from board_shell.service import assess

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT/"samples/layout"


class Transfer(unittest.TestCase):
    def test_real_three_face_workbench_keeps_both_boards_and_current_lens_axis(self):
        scene,plan=open_plan(LIB/"triad.json",read_catalog(LIB/"modules.json"), LIB/"dual")
        src=transfer(scene,plan,"LENS")
        self.assertEqual(src.ref,"LENS")
        self.assertEqual(src.options["direction"],"-Z")
        self.assertEqual(src.options["size"],[12.,12.])
        self.assertEqual(src.options["offset"],[3.,0.])
        self.assertEqual(len(src.items),3)
        shell=ROOT/"samples/curved/dome-clear.stl"
        study=analyse(shell,"mm",items=src.items,review=src.review)
        d=assess(study,src.ref,**src.options)
        self.assertEqual(len(study.report["rows"]),31)
        self.assertEqual(d["rows"][0]["datum_mm"],[63.,50.,0.])
        self.assertEqual(d["axes"],"XY")
        self.assertIn("外接",src.note)
        plan["placements"][1]["turn"]=90
        again=transfer(scene,plan,"LENS")
        self.assertEqual(again.options["offset"],[0.,3.])
        self.assertEqual(again.items[1]["box"],[47.,28.,0.,73.,72.,7.])
        self.assertRaises(ValidationError,transfer,scene,plan,"deleted")

    def test_suggestion_tracks_the_new_opening_in_assembly_coordinates(self):
        study=analyse(ROOT/"samples/curved/dome-clear.stl","mm",review=LIB/"dual")
        a=suggested_zone(study,assess(study,"J1"))
        b=suggested_zone(study,assess(study,"J1",move_b=1.))
        self.assertEqual(b["box"][3]-a["box"][3],1.)
        self.assertLess(a["box"][0],34.26)
        self.assertGreater(a["box"][5],25.4)
        self.assertLess(a["box"][4],27.4)
