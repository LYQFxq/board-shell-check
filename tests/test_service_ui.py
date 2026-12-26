"""Operate the real Tk controls in an isolated window. No system input."""
from pathlib import Path
import tempfile
import time
import tkinter as tk
import unittest
from board_shell.ui import App


ROOT=Path(__file__).resolve().parents[1]


class ServiceUI(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest=Path(temp.name)
        self.root=tk.Tk()
        self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda exc,value,tb:self.errors.append(str(value))
        self.app=App(self.root,ROOT)
        self.app.runtime_dir=self.dest/"runtime"
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.update_idletasks)

    def wait(self,p):
        end=time.monotonic()+90
        self.root.update()
        while p.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.015)
        self.root.update()
        self.assertFalse(p.busy)
        self.assertFalse(self.errors,self.errors)

    def start(self):
        self.app.service_button.invoke()
        p=self.app.service_page
        p.output_parent=self.dest/"out"
        p.note_folder=self.dest/"notes"
        self.wait(p)
        self.assertIsNotNone(p.result,p.status.get())
        return p

    def test_offline_self_check_reopens_gui_exports_and_leaves_no_mock_measurement(self):
        from board_shell.service_acceptance import exercise
        from board_shell.service_export import load_record
        folder=self.dest/"独立自检"
        data=exercise(self.app,folder)
        self.assertTrue(data["passed"])
        self.assertFalse(data["physical_test"])
        self.assertFalse(data["live_eda"])
        self.assertEqual(data["samples"],51)
        self.assertEqual(data["stages"][-1],"重开原方案")
        first,second=(load_record(folder/name) for name in data["records"])
        self.assertEqual(first["exported"],["Z05"])
        self.assertEqual(data["cropped_sha256"],first["files"]["trials/Z05/source-crop.stl"])
        self.assertEqual(first["sweep"],[-3,2,.1])
        self.assertEqual(second["result"]["after"]["rows"][1]["body_conflicts"][0]["ref"],"D2")
        self.assertFalse(list(folder.rglob("fit-*.json")))
        self.assertRaises(FileExistsError,exercise,self.app,folder)

    def test_a_change_of_object_or_dimensions_revokes_display_and_export(self):
        p=self.start()
        self.assertEqual(p.result["ref"],"J1")
        self.assertIn("受阻",p.headline.get())
        self.assertEqual(len(p.table.get_children()),2)
        p.v["move"].set("0.5")
        self.assertIsNone(p.result)
        self.assertTrue(p.export_btn.instate(["disabled"]))
        p.check_btn.invoke()
        self.wait(p)
        self.assertEqual(p.result["window_mm"],[34.26,7.6,49.32,25.4])
        self.assertIn("试移",p.detail.get())
        p.v["ref"].set("C4")
        self.assertIsNone(p.result)
        self.assertEqual(float(p.v["move"].get()),0.)
        p.check_btn.invoke()
        self.wait(p)
        self.assertEqual(p.result["ref"],"C4")
        p.back_button.invoke()
        self.assertIsNone(self.app.service_page)
        self.assertFalse(self.errors)

    def test_print_selection_survives_a_round_trip_and_change_of_limits(self):
        p=self.start()
        p.model_btn.invoke()
        self.wait(p)
        self.assertIsNotNone(p.job,p.status.get())
        p.trials_btn.invoke()
        self.assertEqual(p.tab,"zones")
        self.assertEqual(p.zone_table.selection(),("Z05",))
        self.assertEqual(len(p.zone_table.get_children()),5)
        p.export_btn.invoke()
        self.wait(p)
        self.assertIsNotNone(p.paths,p.status.get())
        self.assertEqual(len(list(p.paths["record"].parent.rglob("*.stl"))),2)
        p.print_btn.invoke()
        self.wait(p)
        t=self.app.print_page
        self.assertIsNotNone(t,p.status.get())
        self.wait(t)
        self.assertEqual(t.part.mesh["source_sha256"],p.job.report["shell_sha256"])
        t.back_button.invoke()
        self.assertTrue(p.active)
        self.assertEqual(p.tab,"zones")
        self.assertEqual(p.zone_table.selection(),("Z05",))
        p.zcoord[0].set("26")
        self.assertTrue(p.export_btn.instate(["disabled"]))
        p.update_zone.invoke()
        self.assertTrue(p.job is None)
        self.assertEqual(p.areas[-1]["box"][0],26.)
        p.back_button.invoke()
        self.assertIsNone(self.app.service_page)

    def test_feedback_screen_does_not_treat_demo_numbers_as_a_print(self):
        p=self.start()
        p.model_btn.invoke()
        self.wait(p)
        p.trials_btn.invoke()
        p.notes_btn.invoke()
        self.assertEqual(p.tab,"notes")
        self.assertEqual(p.nkey.get(),"Z05")
        self.assertIn("14.56",p.expected.get())
        p.note_save.invoke()
        self.assertFalse(p.note_folder.exists())
        p.nv["actual"].set("14.32")
        p.nv["limit"].set("0.15")
        p.nv["fit"].set("偏紧")
        for k,s in dict(machine="测试机",material="PLA",orientation="朝上",mate="J1 量规",
                        layer_mm="0.2",purpose="试装").items():
            p.nv[k].set(s)
        p.note_save.invoke()
        self.wait(p)
        self.assertEqual(len(list(p.note_folder.glob("fit-*.json"))),1)
        self.assertIn("练习",p.note_status.get())
        self.assertTrue(p.note_apply.instate(["disabled"]))
        self.assertIn("0.24",p.note_delta.get())
        p.note_apply.invoke()
        self.assertEqual(p.job.report["physical_test"],"pending")
        p.trials_btn.invoke()
        self.assertEqual(p.zkey,"Z05")
        p.zcoord[0].set("28")
        p.notes_btn.invoke()
        self.assertEqual(p.tab,"zones")

    def test_curve_opens_selected_side_key_not_an_unrelated_demo_face(self):
        self.app.curve_button.invoke()
        curve=self.app.curve_page
        self.wait(curve)
        i=next(i for i,v in enumerate(curve.rows) if v["ref"]=="侧键 SW1" and v["board"]=="A")
        curve.table.selection_set(str(i))
        self.root.update()
        curve.service_btn.invoke()
        p=self.app.service_page
        self.wait(p)
        self.assertIs(p.study,curve.study)
        self.assertEqual(p.result["ref"],"侧键 SW1")
        self.assertEqual(p.result["settings"]["direction"],"+X")
        self.assertEqual(p.result["rows"][p.index]["board"],"A")
        p.back_button.invoke()
        self.assertEqual(curve.row["board"],"A")
        curve.gap.set("0.45")
        self.assertTrue(curve.service_btn.instate(["disabled"]))

    def test_layout_transfers_applied_selection_and_does_not_change_it(self):
        from board_shell.ui_layout import open_layout
        panel=open_layout(self.app,sample="triad")
        self.wait(panel)
        panel.select_member("LENS")
        panel.service_study(ROOT/"samples/curved/dome-clear.stl")
        p=self.app.service_page
        self.wait(p)
        self.assertEqual(p.result["ref"],"LENS")
        self.assertEqual(p.result["rows"][0]["datum_mm"],[63.,50.,0.])
        self.assertEqual(len(p.study.report["rows"]),31)
        p.back_button.invoke()
        self.assertEqual(panel.selected,"LENS")
        self.assertFalse(panel.changed)

    def test_handoff_saves_the_current_cohousing_revision_on_demand(self):
        from test_cohousing_flow import STUDY,boards
        from board_shell.cohousing import bind_pair,load_study
        from board_shell.ui_cohousing import open_study
        w=open_study(self.app,visible=False)
        self.assertTrue(w.service_button.instate(["disabled"]))
        w.output_parent=self.dest/"joint"
        a,b,_=boards()
        w.accept_pair(bind_pair(load_study(STUDY),a,b))
        self.wait(w)
        w.service_button.invoke()
        self.wait(w)
        p=self.app.service_page
        self.assertIsNotNone(p,w.status.get())
        self.wait(p)
        self.assertIsNotNone(p.result,p.status.get())
        self.assertEqual(p.review,w.last)
        self.assertEqual(p.study.path,w.last/"revised-tray.stl")
        self.assertEqual(p.result["ref"],"J1")
        self.assertEqual(p.result["rows"][0]["reference_window_mm"],w.result["selected"]["window"])
        p.back_button.invoke()
        self.assertTrue(w.active)
        w.cap.set("11")
        self.wait(w)
        self.assertTrue(w.service_button.instate(["disabled"]))

    def test_cancelled_edit_never_reuses_a_different_component_zone_or_loses_note_draft(self):
        p=self.start()
        self.assertEqual(len(p.areas),5)
        p.v["ref"].set("C4")
        p.check_btn.invoke()
        self.wait(p)
        p.trials_btn.invoke()
        self.assertEqual(len(p.areas),1)
        self.assertIn("C4",p.zone_name.get())
        p.check_tab.invoke()
        p.v["ref"].set("J1")
        p.model_btn.invoke()
        self.wait(p)
        p.notes_btn.invoke()
        self.assertEqual(p.nkey.get(),"Z05")
        p.nv["actual"].set("14.30")
        p.nv["comment"].set("待记录")
        p.confirmed.set(True)
        p.trials_btn.invoke()
        p.notes_btn.invoke()
        self.assertEqual(p.nv["actual"].get(),"14.30")
        self.assertEqual(p.nv["comment"].get(),"待记录")
        self.assertFalse(p.confirmed.get())
        p.nkey.set("Z02")
        self.assertEqual(p.nv["actual"].get(),"")
        p.nkey.set("Z05")
        self.assertEqual(p.nv["actual"].get(),"14.30")

    def test_refresh_on_failure_drops_stale_geometry_and_revokes_all_outputs(self):
        import shutil
        from board_shell.ui_service import open_service
        shell=self.dest/"source.stl"
        shutil.copyfile(ROOT/"samples/curved/dome-clear.stl",shell)
        p=open_service(self.app,path=shell,review=ROOT/"samples/layout/dual")
        self.wait(p)
        p.model_btn.invoke()
        self.wait(p)
        self.assertIsNotNone(p.job,p.status.get())
        p.output_parent=self.dest/"out"
        shell.write_bytes(b"edited")
        p.export_btn.invoke()
        self.wait(p)
        self.assertTrue(p.job is None)
        self.assertIsNone(p.result)
        self.assertTrue(p.export_btn.instate(["disabled"]))
        self.assertFalse(p.output_parent.exists())
        self.assertIn("变化",p.status.get())

    def test_load_complete_saved_study_and_reject_a_different_candidate(self):
        p=self.start()
        p.v["move"].set(".5")
        p.model_btn.invoke()
        self.wait(p)
        p.export_btn.invoke()
        self.wait(p)
        record=p.paths["record"]
        stamp=p.job.stamp
        p.change_shell(ROOT/"samples/curved/dome-rib.stl")
        self.wait(p)
        self.assertTrue(p.job is None)
        self.assertEqual(p.study.path.name,"dome-rib.stl")
        self.assertEqual(p.result["settings"]["move_b"],.5)
        self.assertEqual(p.result["ref"],"J1")
        p.reopen_record(record,ROOT/"samples/curved/dome-clear.stl",ROOT/"samples/layout/dual")
        self.wait(p)
        self.assertIsNotNone(p.job,p.status.get())
        self.assertEqual(p.job.stamp,stamp)
        self.assertEqual(p.paths["record"],record)
        p.trials_btn.invoke()
        self.assertEqual(p.zone_table.selection(),("Z05",))
        self.assertEqual(p.job.report["counts"],{"same":4,"reprint":1})
        p.check_tab.invoke()
        p.paths["html"].write_text("altered","utf8")
        p.reopen_record(record,ROOT/"samples/curved/dome-clear.stl",ROOT/"samples/layout/dual")
        self.wait(p)
        self.assertTrue(p.job is None)
        self.assertIsNone(p.paths)
        self.assertIn("不一致",p.status.get())

    def test_clickable_range_uses_fixed_shell_and_applies_to_original_only_on_request(self):
        p=self.start()
        p.model_btn.invoke()
        self.wait(p)
        p.sweep_btn.invoke()
        self.wait(p)
        self.assertEqual(p.tab,"sweep")
        self.assertIsNotNone(p.trace,p.status.get())
        self.assertEqual(p.trace["source_sha256"],p.job.report["shell_sha256"])
        self.assertEqual(p.trace["runs"]["body"],[[-3.,1.4]])
        p.select_sample(50)
        self.assertIn("D2",p.at_point.get())
        self.assertEqual(p.result["settings"]["move_b"],0.)
        p.apply_sample.invoke()
        self.wait(p)
        self.assertEqual(p.tab,"check")
        self.assertEqual(p.result["settings"]["move_b"],2.)
        self.assertIn("干涉",p.headline.get())
        self.assertIn("D2",p.explanation.get())
        self.assertIn("0.550",p.explanation.get())
        self.assertIsNone(p.trace)
        self.assertTrue(p.job is None)
        self.assertTrue(p.export_btn.instate(["disabled"]))
        p.sweep_btn.invoke()
        self.wait(p)
        p.sweep_parameters[2].set("0")
        self.assertTrue(p.apply_sample.instate(["disabled"]))
        p.scan_start.invoke()
        self.wait(p)
        self.assertIsNone(p.trace)
        self.assertIn("步长",p.status.get())

    def test_3d_keeps_zoom_and_drops_the_previous_cut_when_inputs_change(self):
        from types import SimpleNamespace as Event
        p=self.start()
        p.model_btn.invoke()
        self.wait(p)
        p.display_btn.invoke()
        self.wait_render(p)
        self.assertTrue(p.volume)
        self.assertIs(p.model3d.triangles,p.job.proposal.window.mesh["triangles_mm"])
        zoom=p.scale3d
        yaw,pitch=p.angles
        p.grab_scene(Event(x=20,y=30))
        p.drag_scene(Event(x=100,y=30))
        p.release_scene()
        self.wait_render(p)
        self.assertEqual(zoom,p.scale3d)
        self.assertNotEqual(yaw,p.angles[0])
        self.assertEqual(pitch,p.angles[1])
        p.navigation.wheel(Event(delta=-120,x=20,y=30))
        self.assertGreater(p.scale3d,zoom)
        p.original_view.invoke()
        self.wait_render(p)
        self.assertIs(p.model3d.triangles,p.study.mesh["triangles_mm"])
        p.table.selection_set("0")
        self.wait_render(p)
        self.assertEqual(p.model3d.board,"A")
        p.v["move"].set("2")
        self.assertTrue(p.model3d is None)
        self.assertTrue(p.rendered_image is None)
        p.back_button.invoke()
        self.root.update()
        self.assertFalse(self.errors)

    def wait_render(self,p):
        stop=time.monotonic()+20
        self.root.update()
        while (p.frame_timer or p.painting) and time.monotonic()<stop:
            self.root.update()
            time.sleep(.01)
        self.root.update()
        self.assertFalse(self.errors,self.errors)
        self.assertIsNotNone(p.rendered_image,p.status.get())

    def test_stale_input_cannot_open_measurement_dialog_or_keep_a_trial_alive(self):
        import shutil
        from board_shell.ui_service import open_service
        shell=self.dest/"case.stl"
        shutil.copyfile(ROOT/"samples/curved/dome-clear.stl",shell)
        p=open_service(self.app,path=shell,review=ROOT/"samples/layout/dual")
        p.output_parent=self.dest/"out"
        p.note_folder=self.dest/"private-notes"
        self.wait(p)
        p.model_btn.invoke()
        self.wait(p)
        p.trials_btn.invoke()
        shell.write_bytes(b"new revision")
        p.notes_btn.invoke()
        self.wait(p)
        self.assertEqual(p.tab,"check")
        self.assertIn("变化",p.status.get())
        self.assertTrue(p.job is None)
        self.assertTrue(p.note_apply.instate(["disabled"]))
        self.assertFalse(p.note_folder.exists())

    def test_fit_trial_is_explicit_and_rechecks_the_proposed_size_without_overwrite(self):
        # Synthetic UI input exists only in this temporary directory and is not a physical test.
        p=self.start()
        p.model_btn.invoke()
        self.wait(p)
        p.notes_btn.invoke()
        self.assertEqual(p.nkey.get(),"Z05")
        for key,value in dict(machine="单元测试设备",material="PLA",orientation="前窗朝上",
                              mate="虚拟量规",layer_mm=".2",purpose="自动化回归，无实物",
                              actual="14.32",limit=".15",fit="偏紧").items():
            p.nv[key].set(value)
        p.confirmed.set(True)
        p.origin_change()
        p.note_save.invoke()
        self.wait(p)
        self.assertTrue(p.note_apply.instate(["!disabled"]),p.note_status.get())
        p.nv["material"].set("ABS")
        self.assertTrue(p.note_apply.instate(["disabled"]))
        p.use_process()
        self.assertTrue(p.note_apply.instate(["!disabled"]))
        p.note_apply.invoke()
        self.wait(p)
        self.assertEqual(p.tab,"check")
        self.assertEqual(p.result["window_mm"],[34.14,7.6,48.94,25.4])
        self.assertTrue(p.job is None)
        p.model_btn.invoke()
        self.wait(p)
        self.assertEqual(p.job.report["physical_test"],"pending")
        p.notes_btn.invoke()
        self.wait(p)
        self.assertFalse(p.confirmed.get())
        self.assertEqual(p.nv["actual"].get(),"")
        self.assertIn("重新生成",p.note_status.get())
        self.assertTrue(p.note_apply.instate(["disabled"]))
