"""Public workflow against the independent 120 x 100 mm test enclosure."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from board_shell.core import ValidationError
from board_shell.stl import read_stl, slice_stl
from board_shell.trial import inspect_part, skeleton, crop

SAMPLES = Path(__file__).resolve().parents[1]/"samples"
TRAY = SAMPLES/"cohousing"/"front-tray.stl"
PLATES = SAMPLES/"stl-original"


class TrialTests(unittest.TestCase):
    def test_detect_four_vertical_openings_on_the_floor_without_picking_a_plane(self):
        part = inspect_part(TRAY, "mm")
        self.assertTrue(-1.5 < part.level < 0)
        self.assertEqual([(h.label, round(h.u, 3), round(h.v, 3)) for h in part.holes],
                         [("P1", 25, 25), ("P2", 95, 25), ("P3", 25, 75), ("P4", 95, 75)])
        self.assertTrue(all(abs(h.diameter-3.2) < .0001 for h in part.holes))
        self.assertTrue(all(h.origin == "mesh" for h in part.holes))

    def test_four_hole_x_roundtrips_as_one_gauge_with_six_distances(self):
        part = inspect_part(TRAY, "mm")
        action = skeleton(part.holes)
        self.assertEqual(action.report["shape"], "X")
        with TemporaryDirectory() as d:
            path = Path(d)/"x.stl"
            path.write_bytes(action.data)
            result = read_stl(path, "mm")
            self.assertEqual(result["quality"]["connected_surface_shells"], 1)
            self.assertEqual(result["quality"]["status"], "topology-clean")
            section = slice_stl(result, "z", 1.15)
        self.assertEqual(len(section["holes"]), 4)
        self.assertAlmostEqual(result["bounds_mm"]["max"][2], 2.4, 5)
        self.assertEqual(sorted(round(pair["measured_mm"], 4) for pair in action.report["pairs"]),
                         [50., 50., 70., 70., 86.0233, 86.0233])
        self.assertEqual(sum(pair["diagonal"] for pair in action.report["pairs"]), 2)
        self.assertTrue(all(round(h["diameter"], 4)==3.2 for h in section["holes"]))

    def test_a_blind_bore_is_not_an_auto_selected_mount(self):
        # Solid cylinder radius 10 with a 1.6 mm radius pocket from z=0 to 2.
        import math
        import struct
        tris = []
        for i in range(48):
            def point(step, radius, z):
                angle = 2*math.pi*step/48
                return (radius*math.cos(angle), radius*math.sin(angle), z)
            a, b = i, (i+1)%48
            low, low2 = point(a, 10, -1), point(b, 10, -1)
            high, high2 = point(a, 10, 2), point(b, 10, 2)
            rim, rim2 = point(a, 1.6, 2), point(b, 1.6, 2)
            cap, cap2 = point(a, 1.6, 0), point(b, 1.6, 0)
            tris.extend([((0,0,-1),low2,low), (low,low2,high2), (low,high2,high),
                         (high,high2,rim2), (high,rim2,rim), (rim,rim2,cap2),
                         (rim,cap2,cap), ((0,0,0),cap,cap2)])
        with TemporaryDirectory() as d:
            path = Path(d)/"blind.stl"
            path.write_bytes(struct.pack("<80sI", b"blind", len(tris)) + b"".join(
                struct.pack("<12fH", 0,0,0,*a,*b,*c,0) for a,b,c in tris))
            part = inspect_part(path, "mm", "z", 1)
            self.assertEqual(len(part.section["holes"]), 1)
            self.assertEqual(part.holes, ())
            self.assertIn("遮挡", "".join(part.notes))

    def test_box_cut_keeps_real_front_wall_aperture_and_front_pair(self):
        part = inspect_part(TRAY, "mm")
        original = TRAY.read_bytes()
        cut = crop(part, (20,16.5,-1.5,100,31,32))
        self.assertEqual(cut.report["mode"], "crop")
        self.assertEqual(cut.report["size_mm"], [80.,14.5,33.5])
        self.assertEqual([p["label"] for p in cut.report["holes"]], ["P1","P2"])
        self.assertAlmostEqual(cut.report["pairs"][0]["measured_mm"], 70, 4)
        with TemporaryDirectory() as d:
            path = Path(d)/"cut.stl"
            path.write_bytes(cut.data)
            result = read_stl(path, "mm")
            self.assertEqual(result["quality"]["status"], "topology-clean")
            self.assertEqual(result["quality"]["connected_surface_shells"], 1)
            wall = slice_stl(result, "y", .54)
            self.assertEqual(len(wall["unsupported_features"]), 1)
            original_window = slice_stl(part.mesh, "y", 17.04)["unsupported_features"][0]["points"]
            after = [(round(z-1.5, 3), round(x+20, 3)) for z,x in wall["unsupported_features"][0]["points"]]
            self.assertEqual(sorted(after), sorted((round(z, 3), round(x, 3)) for z,x in original_window))
        self.assertEqual(TRAY.read_bytes(), original)

    def test_box_through_triangulation_diagonals_preserves_the_four_holes(self):
        part = inspect_part(TRAY, "mm")
        trial = crop(part, (20,20,-1.5,100,80,32))
        self.assertEqual(trial.report["size_mm"], [80,60,1.5])
        self.assertEqual(len(trial.report["holes"]), 4)
        self.assertEqual(trial.report["topology"]["nonmanifold_edges"], 0)
        # 80 x 60 flange, four regular 64-sided cutouts, extruded 1.5 mm.
        self.assertAlmostEqual(trial.report["volume_mm3"], 7151.8225, delta=.02)

    def test_2d_dxf_fallback_is_the_loaded_panel_and_cannot_be_confused_with_a_3d_shell(self):
        from board_shell.trial import inspect_dxf
        from board_shell.trial_link import design
        p = inspect_dxf(SAMPLES/"panels/normal.dxf")
        self.assertEqual([h.label for h in p.holes],["H1","H2","H3","H4"])
        trial=design(p,"frame",["H1","H3"])
        self.assertAlmostEqual(trial.report["pairs"][0]["measured_mm"],58.30952,4)
        self.assertEqual(trial.report["source"]["format"],"dxf")
        self.assertNotIn("source_volume_mm3",trial.report)
        with self.assertRaises(ValidationError):
            design(p,"upright")
        with self.assertRaises(ValidationError):
            design(p,"crop",box=[0,0,-1,70,40,1])
