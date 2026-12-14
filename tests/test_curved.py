"""Public shell inspection, envelope checks and print hand-off, in millimetres."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))
from board_shell.core import ValidationError
from board_shell.stl import read_stl
from board_shell.trial import inspect_part
from board_shell.tray import _binary

SAMPLES = ROOT/"samples"/"stl-original"


class ImportTests(unittest.TestCase):
    def test_center_port_is_left_out_only_for_a_clear_rectangle(self):
        from dataclasses import replace
        from board_shell.trial_link import design
        part=inspect_part(ROOT/"samples/curved/lens-frame.stl","mm")
        self.assertEqual(len(part.holes),5)
        port=next(h for h in part.holes if h.diameter>10)
        corners=[h for h in part.holes if h!=port]
        labels=[h.label for h in corners]
        self.assertEqual(list(part.suggested),labels)
        self.assertIn("中央",part.selection_hint)
        self.assertEqual(design(part,"frame").report["selected"],labels)
        self.assertEqual(design(part,"frame",[port.label]).report["selected"],[port.label])
        # Rotated rectangles are the same pattern, unequal XY corners must not be fitted.
        turned=replace(part,holes=tuple(replace(h,u=.6*h.u-.8*h.v,v=.8*h.u+.6*h.v) for h in part.holes))
        self.assertEqual(list(turned.suggested),labels)
        for i,h in enumerate((replace(port,u=6),replace(port,diameter=3.2),replace(corners[2],u=corners[2].u+.3))):
            holes=[port,*corners]
            holes[3 if i==2 else 0]=h
            suspect=replace(part,holes=tuple(holes))
            self.assertEqual(suspect.suggested,())
            with self.assertRaisesRegex(ValidationError,"指定"):
                design(suspect,"frame")

    def test_different_remedies_for_disconnected_faces_and_damaged_mesh(self):
        with self.assertRaisesRegex(ValidationError, "2 个独立.*分件"):
            inspect_part(SAMPLES/"multishell-solid-pillar-binary.stl", "mm")
        with self.assertRaisesRegex(ValidationError, r"开边 [1-9].*修复"):
            inspect_part(SAMPLES/"open-mesh-binary.stl", "mm")

    def test_explicit_separation_preserves_assembly_origin_and_refuses_silent_replacement(self):
        from board_shell.parts import inventory, select_part, export_part
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"assembly.stl"
            plate = read_stl(SAMPLES/"normal-binary.stl", "mm")["triangles_mm"]
            shift = [tuple((x+200, y, z-10) for x, y, z in tri) for tri in plate]
            path.write_bytes(_binary(plate+shift))
            source = path.read_bytes()
            index = inventory(path, "mm")
            self.assertEqual(len(index["parts"]), 2)
            with self.assertRaisesRegex(ValidationError, "选择"):
                select_part(path, "mm")
            mesh = select_part(path, "mm", 2, index["source_sha256"])
            result = Path(folder)/"separate.stl"
            export_part(mesh, result)
            chosen = inspect_part(result, "mm", "z", -11.5)
            self.assertEqual(len(chosen.holes), 4)
            self.assertAlmostEqual(min(h.u for h in chosen.holes), 225.)
            self.assertEqual(path.read_bytes(), source)
            with self.assertRaises((ValidationError, FileExistsError)):
                export_part(mesh, result)
            path.write_bytes(_binary(plate))
            with self.assertRaisesRegex(ValidationError, "变化"):
                select_part(path, "mm", 1, index["source_sha256"])

    def test_optical_aperture_remains_manually_selectable_without_becoming_a_mount(self):
        from board_shell.trial_link import design
        source = ROOT/"samples"/"curved"/"dome.stl"
        lens = inspect_part(source, "mm", "z", 50.6)
        self.assertAlmostEqual(lens.holes[0].diameter, 25, places=3)
        with self.assertRaisesRegex(ValidationError, "确认"):
            design(lens, "frame")
        explicit = design(lens, "frame", ["P1"])
        self.assertEqual(explicit.report["selected"], ["P1"])
        posts = inspect_part(source, "mm", "z", 10.7)
        self.assertEqual(len(design(posts, "frame").report["holes"]), 4)

    def test_dense_four_sided_curvature_is_sectioned_without_decimation(self):
        import math
        # An annular optical shroud with 2816 edges on one plane.
        n = 704
        rings = [[(r*math.cos(i*math.tau/n), r*math.sin(i*math.tau/n), z)
                  for i in range(n)] for r,z in ((32.,0.),(30.,6.),(12.5,6.),(12.5,0.))]
        faces = []
        for j, row in enumerate(rings):
            prev = rings[j-1]
            for i in range(n):
                faces.extend([(prev[i-1],prev[i],row[i]), (prev[i-1],row[i],row[i-1])])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"密网.stl"
            path.write_bytes(_binary(faces))
            part = inspect_part(path, "mm", "z", 2.7)
            self.assertEqual(part.section["mesh_metadata"]["section_segment_count"], 4*n)
            self.assertAlmostEqual(part.holes[0].diameter, 25, places=4)
            self.assertEqual(part.suggested, ())
