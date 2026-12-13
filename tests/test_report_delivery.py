"""Exercise export failures and history without EDA or visible widgets."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from board_shell.core import check_geometry, read_dxf
from board_shell.report import export_report
from board_shell.report_delivery import REPORT_NAMES, export_report_batch, publish_report_pair
from board_shell.ui import App


class Value:
    def __init__(self, value=""):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class Button:
    disabled = True

    def state(self, value):
        self.disabled = "disabled" in value


def fixture():
    path = ROOT / "samples" / "panels" / "normal.dxf"
    panel = read_dxf(path)
    pcb = {"pcb_id": "test", "outline": [[0, 0], [60, 0], [60, 40], [0, 40], [0, 0]],
           "holes": [{"id": h["layer"], "name": h["layer"], "x": h["x"], "y": h["y"],
                      "diameter": h["diameter"]} for h in panel["holes"]]}
    config = {"area_id": panel["areas"][0]["id"], "pairs": {h["layer"]: h["id"] for h in panel["holes"]},
              "tolerance_mm": .3, "origin_x": 0, "origin_y": 0, "rotation_deg": 0}
    return pcb, panel, config, check_geometry(pcb, panel, config)


class PreferencesTests(unittest.TestCase):
    def make_app(self, directory):
        app = App.__new__(App)
        app.runtime_dir = Path(directory)
        app.edge_tolerance = Value("0.01")
        app.exe_var = Value("D:/lceda/lceda-pro.exe")
        app.status_var = Value()
        return app

    def test_saved_edge_tolerance_survives_reload_and_invalid_save_preserves_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self.make_app(tmp)
            app.edge_tolerance.set("0.025")
            self.assertTrue(app._save_preferences())
            saved = (Path(tmp) / "preferences.json").read_bytes()
            app.edge_tolerance.set("8")
            app._load_preferences()
            self.assertEqual(float(app.edge_tolerance.get()), .025)
            for value in ("nan", "inf", "-0.1", "", "no number"):
                app.edge_tolerance.set(value)
                self.assertFalse(app._save_preferences())
                self.assertEqual((Path(tmp) / "preferences.json").read_bytes(), saved)

    def test_old_or_malformed_edge_preferences_use_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = self.make_app(tmp)
            for document in ("not JSON", "[]", '{}', '{"edge_tolerance_mm": null}',
                             '{"edge_tolerance_mm": true}', '{"edge_tolerance_mm": -1}',
                             '{"edge_tolerance_mm": NaN}', '{"edge_tolerance_mm": Infinity}'):
                with self.subTest(document=document):
                    (Path(tmp) / "preferences.json").write_text(document, "utf-8")
                    app.edge_tolerance.set("1")
                    app._load_preferences()
                    self.assertEqual(float(app.edge_tolerance.get()), .01)
            (Path(tmp) / "preferences.json").write_text('{"edge_tolerance_mm": 0}', "utf-8")
            app._load_preferences()
            self.assertEqual(float(app.edge_tolerance.get()), 0)
            (Path(tmp) / "preferences.json").write_text(json.dumps({"edge_tolerance_mm": 10 ** 1000}), "utf-8")
            app._load_preferences()
            self.assertEqual(float(app.edge_tolerance.get()), .01)


class ReportDeliveryTests(unittest.TestCase):
    def test_fixed_names_cannot_replace_an_input_or_write_into_project_dependencies(self):
        pcb, panel, config, result = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "检查结果.json"
            source.write_text("original", encoding="utf-8")
            project = root / "demo.eprj3"
            project.write_text("original pcb", encoding="utf-8")
            sources = {"assembly_json": source, "eda_project": project}
            for target in (root, root / "pcb" / "history", root / "library"):
                with self.subTest(target=target), self.assertRaisesRegex(ValueError, "输入|关联"):
                    export_report(target, pcb, panel, config, result, sources)
            self.assertEqual(source.read_text("utf-8"), "original")
            self.assertFalse((root / "pcb").exists())
            self.assertFalse((root / "library").exists())
            self.assertTrue(Path(export_report(root / "reports", pcb, panel, config, result, sources)["json"]).is_file())

    def test_render_failure_preserves_old_pair_and_does_not_publish_new_directory(self):
        def fail_after_first_file(stage):
            (stage / REPORT_NAMES["json"]).write_text("new JSON", "utf-8")
            raise OSError("simulated HTML rendering failure")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "existing"
            target.mkdir()
            for filename in REPORT_NAMES.values():
                (target / filename).write_text("previous " + filename, "utf-8")
            previous = {p.name: p.read_bytes() for p in target.iterdir()}
            for destination in (target, root / "new"):
                with self.assertRaises(OSError):
                    publish_report_pair(destination, fail_after_first_file)
            self.assertEqual({p.name: p.read_bytes() for p in target.iterdir()}, previous)
            self.assertFalse((root / "new").exists())
            self.assertFalse(list(root.glob(".board-shell-report-*")))

    def test_second_replacement_failure_rolls_back_old_pair_and_preserves_other_files(self):
        def render(stage):
            for filename in REPORT_NAMES.values():
                (stage / filename).write_text("new " + filename, "utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp)
            for filename in (*REPORT_NAMES.values(), "unrelated.txt"):
                (target / filename).write_text("old " + filename, "utf-8")
            previous = {p.name: p.read_bytes() for p in target.iterdir()}
            original_replace = os.replace

            def replace(source, destination):
                if Path(source).parent.name == "complete" and Path(source).name == REPORT_NAMES["json"]:
                    raise OSError("simulated locked JSON target")
                return original_replace(source, destination)

            with patch("board_shell.report_delivery.os.replace", side_effect=replace), self.assertRaises(OSError):
                publish_report_pair(target, render)
            self.assertEqual({p.name: p.read_bytes() for p in target.iterdir()}, previous)

    def test_real_html_render_failure_keeps_existing_pair(self):
        pcb, panel, config, result = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            paths = export_report(tmp, pcb, panel, config, result)
            previous = {key: Path(path).read_bytes() for key, path in paths.items()}
            with patch("board_shell.report._svg", side_effect=ValueError("bad rendering")), self.assertRaises(ValueError):
                export_report(tmp, pcb, panel, config, result)
            self.assertEqual({key: Path(path).read_bytes() for key, path in paths.items()}, previous)

    def test_unique_batches_keep_history_and_explicit_target_has_fixed_names(self):
        pcb, panel, config, result = fixture()
        with tempfile.TemporaryDirectory() as tmp:
            export = lambda target: export_report(target, pcb, panel, config, result)
            first = export_report_batch(tmp, export)
            previous = Path(first["json"]).read_bytes()
            second = export_report_batch(tmp, export)
            self.assertNotEqual(Path(first["html"]).parent, Path(second["html"]).parent)
            self.assertEqual(Path(first["json"]).read_bytes(), previous)
            direct = export(Path(tmp) / "fixed")
            self.assertEqual(Path(direct["json"]), Path(tmp) / "fixed" / "检查结果.json")
            payload = json.loads(Path(direct["json"]).read_text("utf-8"))
            self.assertEqual(check_geometry(payload["pcb"], payload["panel"], payload["config"]), result)

    def test_gui_export_keeps_batches_and_only_button_action_opens_report(self):
        pcb, panel, config, result = fixture()
        app = App.__new__(App)
        app.pcb, app.panel, app.config, app.result = pcb, panel, config, result
        app.dirty = False
        app.root = None
        app.assembly_path = None
        app.panel_source_mode = "dxf"
        app.panel_path = ROOT / "samples" / "panels" / "normal.dxf"
        app.panel["source_sha256"] = hashlib.sha256(app.panel_path.read_bytes()).hexdigest()
        app.project_path = Path("synthetic-test-only.eprj3")
        app.open_report_button = Button()
        app.status_var = Value()
        app._last_report_paths = None
        with tempfile.TemporaryDirectory() as tmp, patch("board_shell.eda.project_matches_snapshot", return_value=True), \
                patch("board_shell.ui.filedialog.askdirectory", return_value=tmp), patch("board_shell.ui.os.startfile") as startfile:
            first = app.export_current_report()
            second = app.export_current_report()
            self.assertNotEqual(Path(first["html"]).parent, Path(second["html"]).parent)
            self.assertEqual(app._last_report_paths, second)
            self.assertFalse(app.open_report_button.disabled)
            startfile.assert_not_called()
            self.assertTrue(app.open_last_report())
            startfile.assert_called_once_with(second["html"])
            startfile.reset_mock()
            app.dirty = True
            self.assertFalse(app.open_last_report())
            startfile.assert_not_called()
            self.assertIsNone(app._last_report_paths)
            self.assertTrue(app.open_report_button.disabled)


if __name__ == "__main__":
    unittest.main()
