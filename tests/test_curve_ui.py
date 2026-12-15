"""Operate the actual Tk pages, without using the user's mouse."""
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from board_shell.ui import App

ROOT=Path(__file__).resolve().parents[1]
MODELS=ROOT/"samples/curved"


class CurveWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.app=App(self.root,ROOT)
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.update_idletasks)

    def wait(self,p):
        end=time.monotonic()+80
        while p.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(p.busy)
        self.root.update()

    def start(self):
        self.app.curve_button.invoke()
        p=self.app.curve_page
        p.output_parent=Path(self.temp.name)
        self.wait(p)
        return p

    def test_rejected_input_does_not_erase_previous_rows_or_precision(self):
        from board_shell.core import ValidationError
        from board_shell.ui_curve import parse
        p=self.start()
        original=p.text.get("1.0","end")
        for bad in [None,{},dict(ref="F|1",box=[1,2,3,4,5,6]),dict(ref="J1",box=[1,2,3,1,4,5])]:
            with self.assertRaises(ValidationError):
                p.set_items([bad])
            self.assertEqual(original,p.text.get("1.0","end"))
        num=.43210123456789
        p.set_items([dict(ref="J1",box=[num,2,3,4,5,6])])
        self.assertEqual(float(parse(p.text.get("1.0","end"))[0]["box"][0]),num)
        self.root.update()
        self.assertIsNone(p.study)
        p.close()

    def test_direct_mm_open_uses_specified_model_and_never_loads_demo_points(self):
        from board_shell.ui_print import open_print
        from board_shell.ui_curve import open_curve
        src=MODELS/"lens-frame.stl"
        part=open_print(self.app,mm_path=src)
        self.wait(part)
        self.assertEqual(part.part.path,src)
        self.assertEqual(len(part.selected),4)
        part.back_button.invoke()
        p=open_curve(self.app,src)
        self.wait(p)
        self.assertEqual(p.path,src)
        self.assertFalse(p.text.get("1.0","end").strip())
        self.assertIsNone(p.study)
        self.assertIn("未校核",p.focus_title.get())
        self.assertTrue(p.preview_panel.winfo_manager())
        self.assertGreater(len(p.preview["XY"]),100)
        self.assertTrue(p.export_btn.instate(["disabled"]))
        p.units.set("inch")
        self.root.update()
        self.assertFalse(p.preview_panel.winfo_manager())
        self.assertTrue(p.run_btn.instate(["disabled"]))
        p.units.set("mm")
        self.root.update()
        self.assertTrue(p.preview_panel.winfo_manager())
        self.assertTrue(p.hint.winfo_manager())
        self.assertTrue(all(not getattr(b,"_choice_state",None) for b in p.demo_buttons.values()))
        p.load_demo("dome")
        self.wait(p)
        self.assertTrue(p.demo_buttons["dome"]._choice_state)
        self.assertFalse(p.preview_panel.winfo_manager())
        self.assertIn("追加",p.hint.cget("text"))
        p.load_demo("palm")
        self.wait(p)
        self.assertFalse(p.hint.winfo_manager())
        self.assertFalse(p.demo_buttons["dome"]._choice_state)
        self.assertTrue(p.demo_buttons["palm"]._choice_state)
        p.close()

    def test_replaced_source_cannot_inherit_crop_or_cross_into_new_load(self):
        from board_shell.ui_print import open_print
        src=MODELS/"palm.stl"
        t=open_print(self.app,source=(src,"mm",[0,1,2,8,9,12],"0"*64))
        self.wait(t)
        self.assertIsNone(t.part)
        self.assertIn("变化",t.status.get())
        t.load_stl(MODELS/"lens-frame.stl")
        self.wait(t)
        self.assertEqual(t.mode,"frame")
        self.assertEqual(len(t.selected),4)
        self.assertIsNone(t.trial)
        self.assertIn("中央",t.status.get())
        t.generate_button.invoke()
        self.wait(t)
        self.assertIsNotNone(t.trial,t.status.get())
        t.close()

    def test_table_and_section_follow_selection_and_parameters_invalidate_results(self):
        p=self.start()
        self.assertEqual(len(p.table.get_children()),5,p.status.get())
        self.assertIn("侧键",p.focus_title.get())
        self.assertIn("干涉",p.focus_title.get())
        p.table.selection_set(p.table.get_children()[1])
        self.root.update()
        self.assertNotIn("干涉",p.focus_title.get())
        for direction in ("XZ","XY","YZ"):
            p.set_plane(direction)
            self.assertEqual(p.plane,direction)
        p.gap.set("1.0")
        self.assertIsNone(p.study)
        self.assertTrue(p.export_btn.instate(["disabled"]))
        p.run_btn.invoke()
        self.wait(p)
        self.assertEqual(p.study.report["required_mm"],1.)
        p.export_btn.invoke()
        self.wait(p)
        self.assertTrue(p.paths["html"].is_file(),p.status.get())
        p.load_demo("dome")
        self.wait(p)
        self.assertEqual(len(p.table.get_children()),28,p.status.get())
        self.assertIn("B",p.focus_title.get())
        self.assertIn("J1",p.focus_title.get())
        p.load_demo("dome-clear")
        self.wait(p)
        self.assertEqual(p.study.report["counts"],{"clear":28})
        p.back_button.invoke()
        self.assertIsNone(self.app.curve_page)

    def test_irregular_examples_are_live_inputs_and_change_as_one(self):
        p=self.start()
        for i,(name,expected) in enumerate([("ergo","clear"),("pad","clear"),
                                              ("visor","clear"),("visor-tight","tight"),("visor-hit","hit")]):
            p.samples_picker.current(i)
            p.samples_picker.event_generate("<<ComboboxSelected>>")
            self.wait(p)
            self.assertEqual(p.path.name,name+".stl",p.status.get())
            self.assertIsNotNone(p.study,p.status.get())
            row=next(r for r in p.rows if r["ref"]=="PCB")
            self.assertTrue(row.get("outline_mm"))
            self.assertEqual(row["state"],expected)
            self.assertIsNone(p.paths)
        p.demo_buttons["dome-clear"].invoke()
        self.wait(p)
        self.assertEqual(p.study.report["counts"],{"clear":28})
        self.assertEqual(p.samples_picker.current(),-1)
        self.assertFalse(any("outline_mm" in r for r in p.rows))
        p.close()

    def test_invalid_mesh_never_retains_old_result(self):
        p=self.start()
        p.import_stl(ROOT/"samples/stl-original/open-mesh-binary.stl","mm")
        self.wait(p)
        self.assertIsNone(p.study)
        self.assertFalse(p.table.get_children())
        p.run_btn.invoke()
        self.wait(p)
        self.assertIn("开边",p.status.get())
        self.assertTrue(p.export_btn.instate(["disabled"]))
        p.close()

    def test_crop_handoff_preserves_selection_and_never_preapproves_split_holes(self):
        p=self.start()
        selected=p.focus_title.get()
        p.crop_btn.invoke()
        self.wait(p)
        trial=self.app.print_page
        self.assertIsNotNone(trial,p.status.get())
        self.wait(trial)
        self.assertEqual(trial.mode,"crop")
        self.assertEqual(trial.part.path.name,"palm.stl")
        self.assertFalse(trial.walls)
        self.assertFalse(trial.allow_split.get())
        self.assertIsNone(trial.trial)
        self.assertTrue(all(a<b for a,b in zip(trial.get_box()[:3],trial.get_box()[3:])))
        trial.back_button.invoke()
        self.assertTrue(p.active)
        self.assertEqual(p.focus_title.get(),selected)
        p.close()
