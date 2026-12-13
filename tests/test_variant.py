"""Independent local variant authoring, no EDA or mapped windows."""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.assembly import load_assembly_file
from board_shell.core import ValidationError
from board_shell.review_variant import save_variant


class VariantTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root / "inputs"
        self.folder.mkdir()
        original = ROOT/"samples/control-enclosure/assembly-rib.json"
        for filename in load_assembly_file(original)["source_files"]:
            (self.folder/filename).write_bytes((original.parent/filename).read_bytes())
        self.file = self.folder / original.name
        self.loaded = load_assembly_file(self.file)

    def test_save_adjustment_is_independent_preserves_sources_and_never_reuses_directory(self):
        before = deepcopy(self.loaded)
        obstacle = deepcopy(self.loaded["obstacles"][0])
        obstacle["z_range_mm"] = [29,32]
        item = save_variant(self.root, self.file, self.loaded, {"standoff_mm":7.5}, obstacle, 0)
        second = save_variant(self.root, self.file, self.loaded, {}, None, None)
        self.assertNotEqual(item.parent, second.parent)
        self.assertEqual(load_assembly_file(self.file), before)
        self.assertEqual(self.loaded, before)
        data = load_assembly_file(item)
        self.assertEqual(data["stack"]["standoff_mm"],7.5)
        self.assertEqual(data["obstacles"][0]["z_range_mm"], [29,32])
        self.assertEqual(data["walls"][0]["openings"], before["walls"][0]["openings"])
        self.assertEqual(len(list(item.parent.iterdir())),2)
        self.assertNotIn(str(self.root), item.read_text("utf-8"))

    def test_incomplete_or_stale_input_is_refused_before_any_write(self):
        for updates in ({"standoff_mm":-1}, {"base_z_mm":55}, {"lid_inner_z_mm":float("nan")}):
            with self.subTest(values=updates), self.assertRaises(ValidationError):
                save_variant(self.root, self.file, self.loaded, updates)
        with self.assertRaises(ValidationError):
            save_variant(self.root, self.file, self.loaded, {}, self.loaded["obstacles"][0])
        side = self.folder/self.loaded["walls"][0]["openings_dxf"]
        side.write_bytes(side.read_bytes()+b"\n")
        with self.assertRaises(ValidationError):
            save_variant(self.root, self.file, self.loaded, {})
        self.assertEqual(list(self.root.iterdir()), [self.folder])

    def test_original_project_dependencies_are_never_a_variant_output(self):
        with self.assertRaises(ValidationError):
            save_variant(self.root / "pcb" / "trial", self.file, self.loaded, {}, project=self.root/"board.eprj3")
        self.assertFalse((self.root / "pcb").exists())
