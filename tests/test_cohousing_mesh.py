"""Model-space acceptance for a supported front wall and a local, datum-preserving coupon."""
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))
from board_shell.core import ValidationError
from board_shell.stl import read_stl, slice_stl
from board_shell.tray import Tray, read_tray, stl_bytes

TRAY = dict(base=(0,0,120,100), inside=(18,18,102,82), floor=1.5, wall=1.5, height=32,
            window=(32.96,7.6,47.12,25.4), holes=((25,25),(95,25),(25,75),(95,75)), diameter=3.2)


class SolidTests(unittest.TestCase):
    def test_full_housing_is_a_watertight_source_with_real_window_and_reference_holes(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"test.stl"
            p.write_bytes(stl_bytes(Tray(**TRAY)))
            raw=read_stl(p,"mm")
            self.assertEqual(raw["quality"]["connected_surface_shells"],1)
            self.assertEqual(raw["quality"]["status"],"topology-clean")
            self.assertEqual(raw["bounds_mm"],{"min":[0.,0.,-1.5],"max":[120.,100.,32.]})
            self.assertEqual(len(slice_stl(raw,"z",-.55)["holes"]),4)
            model,panel=read_tray(p)
            self.assertEqual(model,Tray(**TRAY))
            self.assertEqual(len(panel["holes"]),4)
            self.assertEqual(set(map(tuple,panel["areas"][0]["points"])),{(18,18),(18,82),(102,18),(102,82)})


    def test_coupon_rereads_window_and_both_mounts_in_the_assembly_frame(self):
        from board_shell.tray import coupon_bytes, inspect_coupon
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"print.stl"
            model=Tray(**{**TRAY,"window":(34.26,7.6,48.82,25.4)})
            data,origin=coupon_bytes(model)
            self.assertEqual(origin,(20,16.5,-1.5))
            p.write_bytes(data)
            proof=inspect_coupon(p,model)
            self.assertEqual(proof["datum_holes_mm"],[[25,25],[95,25]])
            self.assertEqual(proof["print_size_mm"],[80,14.5,33.5])
            self.assertEqual(proof["wall_mm"],1.5)
            self.assertEqual(proof["floor_mm"],1.5)
            self.assertLess(proof["max_deviation_mm"],.00002)
            self.assertAlmostEqual(proof["measured_window_mm"][0],34.26,places=5)
            with self.assertRaises(ValidationError):
                inspect_coupon(p,Tray(**TRAY))

    def test_changed_wall_and_hole_are_read_and_unrecognised_stock_is_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"edited.stl"
            other=Tray(**{**TRAY,"wall":2.5,"floor":2.0,"diameter":3.4,
                          "window":(26.14,5,44,25.4)})
            p.write_bytes(stl_bytes(other))
            self.assertEqual(read_tray(p)[0],other)
            with self.assertRaises(ValidationError):
                read_tray(ROOT/"samples/stl-original/normal-binary.stl")
