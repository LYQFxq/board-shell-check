"""Avoid scanning distant faces or indexing a known good single shell twice."""
from pathlib import Path
import random
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))
from board_shell import curve_fit as fit, parts, tray
from board_shell.core import ValidationError

DOME = ROOT/"samples"/"curved"/"dome.stl"


class GeometryWorkTests(unittest.TestCase):
    def test_margin_roof_and_inside_match_an_ordered_full_scan(self):
        mesh = parts.select_part(DOME, "mm")
        data = fit._facets(mesh)
        plain = list(data)
        boxes = [[18, 2, 8, 25, 12, 9.6], [16, 12, -2, 90, 75, 80],
                 [60, 50, 0, 60, 50, 0], [-8, -7, -10, -2, -1, -2]]
        rng = random.Random(740)
        for i in range(24):
            a = [rng.uniform(-5, top) for top in (120, 100, 40)]
            boxes.append(a+[x+rng.uniform(.02, 12) for x in a])
        for box in boxes:
            with self.subTest(box=box):
                self.assertEqual(fit._distance(data, box), fit._distance(plain, box))
                self.assertEqual(fit._inside(data, box), fit._inside(plain, box))

    def test_distance_skips_remote_faces_but_keeps_overhead_and_tie_order(self):
        # Closest side and overhead triangle are in different blocks.
        # Several equal gaps are deliberately ordered. The first witness wins.
        side = ((0.,0.,0.),(0.,3.,0.),(0.,0.,3.))
        far = ((200.,0.,0.),(200.,3.,0.),(200.,0.,3.))
        roof = ((0.,0.,20.),(8.,0.,20.),(0.,8.,20.))
        tie = ((2.5,0.,0.),(2.5,3.,0.),(2.5,0.,3.))
        data = fit._facets(dict(triangles_mm=[side]+[far]*3500+[roof,tie]))
        box = [1.,.25,.25,1.5,1.,1.]
        want = fit._distance(list(data), box)
        self.assertEqual(want[0], 1.)
        self.assertEqual(want[2], 20.)
        self.assertEqual(want[1][0], 0.)
        self.assertEqual(fit._distance(data,box), want)
        self.assertTrue(hasattr(data,"blocks"))
        self.assertLess(len(data.blocks),len(data)//4)

    def test_clean_binary_can_be_validated_before_component_index(self):
        expected = parts.PartIndex(DOME,"mm").choose()
        with patch.object(parts.PartIndex, "_connected", side_effect=AssertionError("extra component labelling")):
            mesh = parts.select_part(DOME,"mm")
        self.assertEqual(mesh,expected)
        self.assertEqual(mesh,parts.read_single(DOME))
        self.assertIsInstance(mesh["triangles_mm"][0][0],tuple)
        with self.assertRaisesRegex(ValidationError,"原 STL 已变化"):
            parts.select_part(DOME,"mm",expected_sha="old")

    def test_multiple_shells_keep_their_selection_and_unit_rules(self):
        a,b,c,d = (0.,0.,0.),(1.,0.,0.),(0.,1.,0.),(0.,0.,1.)
        faces = [(a,c,b), (a,b,d), (a,d,c), (b,c,d)]
        moved = [[(x+3,y,z) for x,y,z in face] for face in faces]
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/"two.stl"
            src.write_bytes(tray._binary(faces+moved))
            with self.assertRaisesRegex(ValidationError, "2 个曲面壳"):
                parts.select_part(src, "mm")
            with self.assertRaises(ValidationError):
                parts.read_single(src)
            for n in [1,2]:
                for units in ["mm","inch"]:
                    self.assertEqual(parts.select_part(src,units,n),parts.PartIndex(src,units).choose(n))
            src.write_bytes(tray._binary(faces)[:-2]+b"\xff\xff")
            self.assertEqual(parts.select_part(src,"mm")["counts"]["triangles"],4)
            src.write_bytes(src.read_bytes()[:84]+bytes.fromhex("00 00 c0 7f")+src.read_bytes()[88:])
            with self.assertRaisesRegex(ValidationError,"NaN"):
                parts.select_part(src,"mm")
