"""Snapshot-only trials must never publish or persist an unconfirmed result."""
from copy import deepcopy
import json
from pathlib import Path
from tkinter import ttk
from unittest.mock import patch
import unittest

import test_ui_logic as hidden
import test_ui_review as fixture
from board_shell.ui_variant import VariantForm
from board_shell.assembly import load_assembly_file
from board_shell.core import ValidationError

ROOT=Path(__file__).resolve().parents[1]


class TrialTests(unittest.TestCase):
    setUp=hidden.HiddenStateTests.setUp
    local_fixture=fixture.ReviewWorkflow.local_fixture

    def prepare(self,*,extra=False):
        app=self.local_fixture()
        source=ROOT/"samples/control-enclosure/assembly-rib.json"
        doc=json.loads(source.read_text("utf-8-sig"))
        refs=("J1","C4","U1") if extra else ("J1","C4")
        doc["component_profiles"]={ref:doc["component_profiles"][ref] for ref in refs}
        path=self.project/"trial.json"
        path.write_text(json.dumps(doc),encoding="utf-8")
        for wall in doc["walls"]:
            side=wall["openings_dxf"]
            (self.project/side).write_bytes((source.parent/side).read_bytes())
        app._set_assembly(path)
        for component in app.pcb["components"]:
            component["footprint_id"]=app.assembly_data["component_profiles"][component["ref"]]["footprint_id"]
            component["x"]={"J1":20.04,"C4":58.5}[component["ref"]]
        app._on_geometry(app.pcb,app._make_config())
        self.assertIsNotNone(app.result)
        return VariantForm(app,ttk.Frame(self.root),lambda:None,"RIB1")

    def test_before_save_preview_and_edit_invalidation(self):
        form=self.prepare()
        app=self.app
        before=deepcopy((app.config,app.result,app.assembly_data))
        files=set(self.project.rglob("*"))
        form.values["z0"].set("29")
        with patch.object(app,"_sources_current",return_value=True) as current:
            with patch("board_shell.ui_variant.filedialog.askdirectory") as dialog:
                form.preview_button.invoke()
                dialog.assert_not_called()
            current.assert_called()
        self.assertIn("仅试算",form.preview_text.get())
        self.assertIn("C4",form.preview_text.get())
        self.assertIn("1.200",form.preview_text.get())
        self.assertEqual(form.trial["status"],"pass")
        self.assertFalse(app.dirty)
        self.assertEqual(before, (app.config,app.result,app.assembly_data))
        self.assertEqual(files,set(self.project.rglob("*")))
        form.values["z0"].set("28.3")
        self.assertNotIn("1.200",form.preview_text.get())
        self.assertIsNone(form.trial)
        with patch.object(app,"_sources_current",return_value=True):
            form.preview_button.invoke()
        self.assertIn("0.500",form.preview_text.get())
        self.assertIn("净距不足",form.preview_text.get())
        self.assertTrue(app.export_button.instate(["!disabled"]))
        self.native.assert_not_called()

    def test_missing_profile_is_not_hidden_by_a_successful_local_change(self):
        form=self.prepare(extra=True)
        form.values["z0"].set("29")
        with patch.object(self.app,"_sources_current",return_value=True):
            form.preview_button.invoke()
        self.assertIn("资料不足",form.preview_text.get())
        self.assertIn("U1",form.preview_text.get())
        self.assertEqual(form.trial["status"],"incomplete")

    def test_invalid_dimension_never_inherits_previous_preview(self):
        form=self.prepare()
        with patch.object(self.app,"_sources_current",return_value=True):
            form.preview_button.invoke()
            self.assertIsNotNone(form.trial)
            form.values["pcb_thickness_mm"].set("0")
            form.preview_button.invoke()
            self.assertIsNone(form.trial)
            self.assertIn("大于零",form.preview_text.get())

    def test_changed_input_discards_preview_and_does_not_approve(self):
        form=self.prepare()
        with patch.object(self.app,"_sources_current",side_effect=[True,False]):
            form.preview_button.invoke()
        self.assertIsNone(form.trial)
        self.assertIn("重新检查",form.preview_text.get())
        self.app.origin_x.set("8")
        with patch.object(self.app,"_sources_current") as read:
            form.preview_button.invoke()
            read.assert_not_called()
        self.assertIsNone(form.trial)
        self.assertTrue(self.app.export_button.instate(["disabled"]))

    def test_side_change_inside_save_dialog_retracts_both_green_previews(self):
        form=self.prepare()
        form.values["z0"].set("29")
        with patch.object(self.app,"_sources_current",return_value=True):
            form.preview_button.invoke()
        self.assertEqual(form.trial["status"],"pass")
        def change(**_):
            side=self.project/"side-front.dxf"
            side.write_bytes(side.read_bytes()+b"\n")
            return str(self.project)
        with patch("board_shell.ui_variant.filedialog.askdirectory",side_effect=change):
            form.save()
        self.assertIsNone(self.app.result)
        self.assertIsNone(form.trial)
        self.assertNotIn("通过",form.preview_text.get())
        self.assertTrue(self.app.export_button.instate(["disabled"]))
        self.assertFalse(list(self.project.glob("板壳试算_*")))

    def test_source_changed_during_folder_picker_blocks_writes_even_on_cancellation(self):
        for parent in ("",str(self.project)):
            form=self.prepare()
            app=self.app
            app.project_path=self.project/"example.eprj3"
            form.values["z0"].set("29")
            with patch.object(app,"_sources_current",return_value=True):
                form.preview_button.invoke()
            self.assertEqual(form.trial["status"],"pass")
            with patch.object(app,"_sources_current",return_value=False) as verify,\
                    patch("board_shell.ui_variant.filedialog.askdirectory",return_value=parent),\
                    patch("board_shell.ui_variant.save_variant") as write:
                form.save()
            verify.assert_called_once()
            write.assert_not_called()
            self.assertIsNone(form.trial)
            self.assertNotIn("通过",form.preview_text.get())

    def test_preview_measures_full_scope_and_matches_real_saved_variant(self):
        form=self.prepare()
        form.values["z0"].set("29")
        form.values["lid_inner_z_mm"].set("22")
        with patch.object(self.app,"_sources_current",return_value=True):
            form.preview_button.invoke()
        self.assertIsNotNone(form.trial)
        self.assertIn("不通过",form.preview_text.get())
        self.assertEqual(form.trial["status"],"fail")
        old=deepcopy(form.trial)
        with patch("board_shell.ui_variant.filedialog.askdirectory",return_value=str(self.project)):
            form.save()
        self.assertIsNone(self.app.result)
        self.app._on_geometry(self.app.pcb,self.app._make_config())
        for key in ("height_rows","port_rows","obstacle_check","stack"):
            self.assertEqual(self.app.result["assembly"][key],old["assembly"][key])

    def test_manual_trial_needs_a_confirmed_check_and_valid_source(self):
        app=self.app
        app._set_assembly(ROOT/"samples/control-enclosure/assembly-rib.json")
        form=VariantForm(app,ttk.Frame(self.root),lambda:None)
        with patch.object(app,"_sources_current") as guard:
            form.preview_button.invoke()
            guard.assert_not_called()
        self.assertIsNone(form.trial)
        self.assertIn("检查",form.preview_text.get())
        self.native.assert_not_called()

    def test_trial_uses_exact_identity_not_id_substrings(self):
        self.prepare()
        app=self.app
        row=app.assembly_data["obstacles"][0]
        row["id"]="P1"
        other=deepcopy(row)
        other["id"]="P10"
        row["z_range_mm"]=[29,32]
        app.assembly_data["obstacles"].append(other)
        app._on_geometry(app.pcb,app._make_config())
        form=VariantForm(app,ttk.Frame(self.root),lambda:None,"P1")
        with patch.object(app,"_sources_current",return_value=True):
            form.preview_button.invoke()
        self.assertIn("P1 × C4",form.preview_text.get())
        self.assertIn("P10 × C4",form.preview_text.get())
        self.assertIn("干涉",form.preview_text.get())

    def test_declared_rib_with_missing_stack_explains_why_it_was_not_checked(self):
        self.prepare()
        app=self.app
        app.assembly_data["stack"].pop("standoff_mm")
        app._on_geometry(app.pcb,app._make_config())
        self.assertIn("资料不足",str(app.scope_buttons["obstacle"]["text"]))
        self.assertIn("资料不足",app.scope_var.get())
        self.assertIn("堆叠",app.obstacle_view.detail.get())
        app.scope_buttons["obstacle"].invoke()
        self.assertEqual(app.tabs.select(),str(app.assembly_tab))
        self.assertIn("高度",app.assembly_detail.get())

    def test_dimension_validation_is_shared_with_save_and_keeps_snapshot_immutable(self):
        from board_shell.review_variant import apply_dimensions
        doc=load_assembly_file(ROOT/"samples/control-enclosure/assembly-rib.json")
        original=deepcopy(doc)
        rib=deepcopy(doc["obstacles"][0])
        with self.assertRaisesRegex(ValidationError,"已存在"):
            apply_dimensions(doc,{},rib)
        with self.assertRaisesRegex(ValidationError,"高于"):
            apply_dimensions(doc,{"lid_inner_z_mm":doc["stack"]["base_z_mm"]})
        self.assertEqual(original,doc)
        sample=apply_dimensions(doc,{"lid_inner_z_mm":36})
        self.assertEqual(sample["stack"]["lid_inner_z_mm"],36)
        self.assertNotIn("source_files",sample)
        self.assertNotIn("source_name",sample)
        self.assertEqual(original,doc)


if __name__=="__main__":
    unittest.main()
