"""Offline native adapter tests. No EDA process or external library is used."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from board_shell import eda
from board_shell.core import ValidationError
from test_components import payload


class ProjectSnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT / "work")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.project = self.base / "input" / "sample.eprj3"
        self.board = self.project.parent / "pcb" / "test.epcb2"
        self.board.parent.mkdir(parents=True)
        self.board.write_bytes(b"test local data")
        self.project.write_text(json.dumps({"format":"folder", "profile":{"pcbs":{"B":{"uuid":"B"}}}}), "utf-8")

    def mock_read(self, reply, *, project_change=False, workspace=None):
        def run(command, **kwargs):
            if command[0] == "--help":
                return "JLCEDA Pro 4.1.126.e878aa07"
            if command[0] == "invoke":
                if project_change:
                    self.board.write_bytes(b"new revision")
                return reply
            self.assertEqual(command[:2], ["session", "close"])
        with patch.object(eda, "_CLI") as cli:
            cli.return_value.run.side_effect = run
            cli.return_value.open_snapshot.return_value = {"sessionId":"fake-unit-session"}
            return eda.read_project("mock-only", self.project, work_dir=workspace or self.base / "read")

    def test_listing_requires_nonempty_unique_pcb_ids(self):
        for ids in ([], [" "], ["B", "B"]):
            with self.subTest(ids=ids), self.assertRaises(ValidationError):
                self.mock_read({"pcbs": [{"id": ident} for ident in ids]})

    def test_project_changed_during_native_read_invalidates_result(self):
        with self.assertRaisesRegex(ValidationError, "变化|改变"):
            self.mock_read({"pcbs":[{"id":"B"}]}, project_change=True)

    def test_workspace_inside_original_pcb_directory_rejected_before_writing(self):
        workspace = self.board.parent / "read-attempt"
        with self.assertRaisesRegex(ValidationError, "关联目录"):
            self.mock_read({"pcbs":[{"id":"B"}]}, workspace=workspace)
        self.assertFalse(workspace.exists())

    def test_native_metadata_rejects_invalid_profile_and_duplicate_fields(self):
        for i, raw in enumerate((
            '{"format":"folder","profile":null}',
            '{"format":"folder","profile":{"pcbs":{"B":{},"B":{}}}}',
        )):
            self.project.write_text(raw, "utf-8")
            target = self.base / str(i)
            target.mkdir()
            with self.subTest(raw=raw), self.assertRaises(ValidationError):
                eda._snapshot_project(self.project, target)

    def test_prevalidated_metadata_must_be_the_one_copied(self):
        read = Path.read_bytes
        def change(path):
            raw = read(path)
            if path == self.project:
                path.write_bytes(b'{"format":"folder","profile":{"pcbs":{"B":{}}},"path":"../external"}')
            return raw
        with patch.object(Path, "read_bytes", change), self.assertRaises(ValidationError):
            eda._snapshot_project(self.project, self.base)

    def test_nested_and_top_level_junctions_refused_before_descent(self):
        nested = self.board.parent / "nested"
        nested.mkdir()
        for directory in (self.board.parent, nested):
            with self.subTest(directory=directory), patch.object(
                    Path, "is_junction", lambda item: item == directory), self.assertRaises(ValidationError):
                eda._associated_files(self.project)

    def test_contradictory_overall_and_individual_digests_rejected(self):
        snapshot, _, digest = eda._snapshot_project(self.project, self.base)
        record = {"source_files": eda._file_hashes(snapshot), "source_sha256": digest}
        self.assertTrue(eda.project_matches_snapshot(self.project, record))
        record["source_sha256"] = "f" * 64
        self.assertFalse(eda.project_matches_snapshot(self.project, record))

    def test_root_local_device_revision_is_snapshot_input(self):
        device = self.project.parent / "local.edev2"
        device.write_bytes(b"local device")
        snapshot, _, _ = eda._snapshot_project(self.project, self.base)
        self.assertTrue((snapshot.parent / device.name).is_file())
        record = {"source_files": eda._file_hashes(snapshot)}
        self.assertTrue(eda.project_matches_snapshot(self.project, record))
        device.write_bytes(b"changed")
        self.assertFalse(eda.project_matches_snapshot(self.project, record))


class NativeCoverageTests(unittest.TestCase):
    def test_pin_candidate_and_scan_counts_must_agree_even_if_marked_complete(self):
        for case in ("dropped", "moved", "metallized", "fill", "count", "layer"):
            data = payload()
            if case == "dropped":
                data["holes"].pop()
                data["coverage"]["round_hole_candidate_count"] = 1
            elif case == "moved":
                data["holes"][1]["x"] += 2
            elif case == "metallized":
                data["holes"][1]["metallized"] = False
            elif case == "fill":
                data["components"][0]["coverage"]["fill_hole_count"] = 1
            elif case == "count":
                data["coverage"]["component_pad_count"] = 2
            else:
                data["components"][0]["layer"] = True
            with self.subTest(case=case), self.assertRaises(ValidationError):
                eda._validate_geometry_payload(data)

    def test_eccentric_hole_uses_pin_drill_center(self):
        data = payload()
        pin = data["components"][0]["pins"][0]
        pin.update(hole_center_x=10.25, hole_center_y=21)
        data["holes"][1]["x"] = 10.25
        self.assertEqual(eda._validate_geometry_payload(data)["holes"][1]["x"], 10.25)
        pin["hole_center_y"] = None
        with self.assertRaises(ValidationError):
            eda._validate_geometry_payload(data)

    def test_board_outline_rejects_trailing_or_repeated_line_command(self):
        source = [0,0,"L",10,0,10,10,0,10,0,0]
        for bad in (source + ["L"], source[:3] + ["L"] + source[3:]):
            with self.subTest(source=bad), self.assertRaises(ValidationError):
                eda._parse_outline([bad])
