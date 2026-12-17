"""Native Tk controls, real model reads and files. Only Windows pickers are substituted."""
from pathlib import Path
import unittest
from unittest.mock import patch
import test_layout_ui as layout_tests

from board_shell.ui_layout import open_layout
from board_shell.design_project import open_project

SAMPLES = Path(__file__).resolve().parents[1]/"samples"/"layout"


class DesignerUI(unittest.TestCase):
    setUp = layout_tests.LayoutControls.setUp
    wait = layout_tests.LayoutControls.wait

    def save_new(self, w, path):
        with patch("tkinter.filedialog.asksaveasfilename", return_value=str(path)):
            w.project_save.invoke()
        self.wait(w)
        self.assertTrue(path.is_file(), w.status.get())
        self.assertFalse(w.changed)

    def test_empty_start_take_a_part_correct_and_reopen_without_a_private_library(self):
        w = open_layout(self.app, sample="empty")
        self.wait(w)
        self.assertFalse(w.rows)
        self.assertEqual(w.scene["kind"], "manual")
        w.v["x"].set("120")
        w.v["z"].set("60")
        w.apply_button.invoke()
        self.assertEqual(w.scene["box"][3], 120)
        w.face.set("前板")
        w.view_changed()
        w.import_button.invoke()
        e = w.editor
        with patch("tkinter.filedialog.askopenfilename", return_value=str(SAMPLES/"camera-44.stl")):
            e.scan_button.invoke()
        self.wait(w)
        self.assertEqual(len(e.features), 5)
        e.vars["id"].set("LENS")
        e.vars["name"].set("试装镜头")
        e.vars["kind"].set("摄像头")
        e.all_holes.invoke()
        e.table.selection_set("2")
        e.to_window.invoke()
        e.save_button.invoke()
        self.wait(w)
        self.assertIsNone(w.editor)
        self.assertEqual(w.selected_row()["face"], "front")
        self.assertEqual(w.report["members"][0]["cuts"][0][:2], [63.,30.])
        self.assertNotIn("LENS", w.shelf.users)
        w.freeze_button.invoke()
        w.v["turn"].set("180")
        w.apply_button.invoke()
        self.assertTrue(w.report["passed"])
        self.assertIn("需改动", w.reuse_text.get())
        self.assertEqual(w.report["reuse"]["blocking"], 1)
        self.assertEqual(w.report["changes"][0]["delta"], [-6., 0.])
        saved = self.folder/"我的测试工程.bscproj"
        self.save_new(w, saved)
        w.close()
        other = open_layout(self.app, sample="empty")
        with patch("tkinter.filedialog.askopenfilename", return_value=str(saved)):
            other.project_open.invoke()
        self.wait(other)
        self.assertEqual(other.report["reuse"]["blocking"], 1, other.status.get())
        self.assertEqual(other.view_face(), "front")
        self.assertEqual(other.selected, "LENS1")
        other.edit_project_part.invoke()
        e = other.editor
        e.table.selection_set("4")
        self.root.update()
        e.mode.set("圆窗")
        e.value.set("-3 0 12")
        e.modify_button.invoke()
        e.save_button.invoke()
        self.wait(other)
        self.assertEqual(other.report["reuse"]["status"], "ok")
        self.assertEqual(other.report["changes"], [])
        other.undo_button.invoke()
        self.assertEqual(other.report["reuse"]["blocking"], 1)
        other.redo_button.invoke()
        self.assertEqual(other.report["reuse"]["status"], "ok")
        other.project_save.invoke()
        self.wait(other)
        self.assertFalse(other.changed)
        with open_project(saved) as data:
            self.assertEqual(data.plan, other.plan)
        self.assertFalse(other.shelf.users)

    def test_dual_fan_preview_export_is_not_save_and_recovery(self):
        from copy import deepcopy
        from board_shell.layout_export import replay_bundle
        w = open_layout(self.app)
        self.wait(w)
        before = deepcopy(w.plan)
        old = self.folder/"风扇 · R1.bscproj"
        self.save_new(w, old)
        w.explore_button.invoke()
        self.wait(w)
        self.assertEqual(w.notebook.select(), str(w.moves))
        self.assertTrue(w.proposal, w.status.get())
        self.assertIn("遮挡", w.advice.get())
        self.assertIn("U", w.axes_text.get())
        self.assertEqual(w.plan, before)
        self.assertFalse(w.changed)
        self.assertFalse(w.report["passed"])
        pending = w.proposal["report"]
        self.assertTrue(pending["passed"])
        self.assertNotEqual(pending["cooling"]["vent"], w.report["cooling"]["vent"])
        w.accept_move.invoke()
        self.assertTrue(w.changed)
        self.assertFalse(w.proposal)
        self.assertEqual(w.report, pending)
        self.assertTrue(w.accept_move.instate(["disabled"]))
        w.export_to(self.folder/"给结构组", ["frame","panel"])
        self.wait(w)
        self.assertTrue(w.changed)
        self.assertTrue(replay_bundle(w.last, SAMPLES/"dual")["passed"])
        with patch.object(w, "confirm", return_value=False) as dialog:
            self.assertFalse(w.close())
            dialog.assert_called_once()
        w.undo_button.invoke()
        self.assertEqual(before, w.plan)
        w.redo_button.invoke()
        self.assertEqual(w.report, pending)
        new = self.folder/"风扇 · R2.bscproj"
        with patch("tkinter.filedialog.asksaveasfilename", return_value=str(new)):
            w.project_save_as.invoke()
        self.wait(w)
        self.assertTrue(new.exists())
        self.assertFalse(w.changed)
        with open_project(old) as first:
            self.assertEqual(first.plan, before)
        w.read_design(new)
        self.wait(w)
        self.assertEqual(w.report, pending)
        proof = w.scene.proof.path
        self.assertTrue(proof.is_file())
        new.write_bytes(b"revision saved by a second designer")
        w.v["step"].set("1.5")
        w.project_save.invoke()
        self.wait(w)
        self.assertTrue(w.changed)
        self.assertIn("另存", w.status.get())
        self.assertEqual(new.read_bytes(), b"revision saved by a second designer")
        w.read_design(new)
        self.wait(w)
        self.assertEqual(w.report, pending)
        self.assertTrue(proof.exists())
        self.assertTrue(w.close())
        self.assertFalse(proof.parent.exists())

    def test_lock_draft_focus_and_clear_stale_move(self):
        w = open_layout(self.app, sample="triad")
        self.wait(w)
        w.freeze_button.invoke()
        w.v["edge"].set(".25")
        w.v["hole"].set(".17")
        w.apply_button.invoke()
        self.assertEqual(w.plan["reuse"], {"edge": .25, "hole": .17})
        w.explore_button.invoke()
        self.wait(w)
        self.assertTrue(w.proposal, w.status.get())
        w.v["u"].set("47.")
        self.assertFalse(w.proposal)
        self.assertFalse(w.results.get_children())
        self.assertTrue(w.accept_move.instate(["disabled"]))
        w.select_member(w.selected)
        self.assertEqual(w.v["u"].get(), "47.")
        w.table.selection_set("LENS")
        self.root.update()
        self.assertEqual(w.selected, "FAN1")
        self.assertEqual(w.v["u"].get(), "47.")
        w.undo_button.invoke()
        w.select_member("LENS")
        self.assertTrue(w.explore_button.instate(["disabled"]))
        w.v["turn"].set("180")
        self.assertFalse(w.apply())
        self.assertIn("锁定", w.status.get())
        w.v["locked"].set(False)
        self.assertTrue(w.apply())
        self.assertEqual(w.plan["reuse"], {"edge": .25, "hole": .17})
        self.assertIn("窗", w.details.get())
        self.assertIn("-6.00", w.details.get())

    def test_switch_and_same_catalogue_edit_touch_only_one_placement(self):
        self.app.layout_button.invoke()
        w = self.app.layout_page
        self.wait(w)
        self.assertFalse(w.rows)
        w.refresh_library("CAM44")
        w.add_button.invoke()
        first = w.selected
        w.add_button.invoke()
        other = w.selected
        w.edit_project_part.invoke()
        e = w.editor
        e.vars["d"].set("22")
        e.save_button.invoke()
        self.assertIsNone(w.editor)
        self.assertNotEqual(w.parts["CAM44"]["size"][2],22)
        self.assertEqual(w.parts[w.selected_row()["part"]]["size"][2],22)
        w.select_member(first)
        self.assertEqual(w.selected_row()["part"], "CAM44")
        w.select_member(other)
        w.undo()
        self.assertEqual(w.selected_row()["part"], "CAM44")

    def test_selected_component_fit_does_not_hide_other_conflicts(self):
        from board_shell.layout_project import make_plan
        from board_shell.layout_scene import manual_scene
        w = open_layout(self.app, sample="empty")
        scene = manual_scene([160,90,60])
        rows = [dict(id="CAM", part="CAM44", face="front", uv=[24,28]),
                dict(id="P1", part="SW", face="front", uv=[125,30], locked=True),
                dict(id="P2", part="SW", face="front", uv=[126,30], locked=True)]
        w.load(scene, make_plan(scene, w.shelf.all, rows), "测试")
        w.explore_button.invoke()
        self.wait(w)
        self.assertTrue(w.proposal)
        self.assertIn("全局仍有", w.advice.get())
        self.assertEqual(w.proposal["plan"]["placements"][1:], w.rows[1:])
        w.accept_move.invoke()
        self.assertFalse(w.report["passed"])
        self.assertEqual(w.export_button.cget("text"), "导出问题报告")

    def test_drawn_lens_offset_preview_and_drag_use_the_same_units(self):
        from types import SimpleNamespace
        w = open_layout(self.app, sample="empty")
        w.face.set("前板")
        w.refresh_library("CAM44")
        w.add_button.invoke()
        w.freeze_button.invoke()
        w.v["turn"].set("180")
        w.v["rotate"].set(True)
        w.apply_button.invoke()
        w.results.selection_set("0")
        self.root.update()
        self.assertEqual(w.focused_cut["delta"], [-6., 0.])
        self.assertIn("-6.000",w.status.get())
        with patch.object(w.canvas,"winfo_width",return_value=740), patch.object(w.canvas,"winfo_height",return_value=410):
            w.paint()
            self.assertTrue(w.canvas.find_withtag("delta"))
            w.explore_button.invoke()
            self.wait(w)
            self.assertTrue(w.canvas.find_withtag("preview"))
            self.assertEqual(w.proposal["report"]["reuse"]["status"],"ok")
            w.accept_move.invoke()
            self.assertFalse(w.canvas.find_withtag("preview"))
            self.assertFalse(w.canvas.find_withtag("delta"))
            w.paint()
            x,y = w.to_xy(80,30)
            a,b = w.to_xy(77.5,30)
            w.press(SimpleNamespace(x=x,y=y))
            w.drag(SimpleNamespace(x=a,y=b))
            self.assertTrue(w.canvas.find_withtag("target"))
            self.assertIn("孔窗",w.status.get())
            self.assertEqual(w.selected_row()["uv"],[80.,30.])
            w.release(SimpleNamespace(x=a,y=b))
            self.assertEqual(w.selected_row()["uv"],[77.5,30.])
            self.assertEqual(w.report["reuse"]["blocking"],5)
            self.assertFalse(w.canvas.find_withtag("target"))

    def test_load_real_old_geometry_and_export_only_diagnostics_for_fixed_panel(self):
        from board_shell.layout_project import make_plan, baseline, write_plan
        from board_shell.module_library import read_catalog
        from board_shell.layout_scene import manual_scene
        from board_shell.design_project import save_project
        w=open_layout(self.app, sample="empty")
        self.wait(w)
        scene=manual_scene([120,76,60])
        lib=read_catalog(SAMPLES/"modules.json")
        def make(turn):
            return make_plan(scene, lib, [dict(id="LENS",part="CAM44",face="front",uv=[60,30],turn=turn)])
        now=make(180)
        old=dict(make(0),baseline=baseline(now))
        json_file=self.folder/"旧排布.json"
        write_plan(scene,old,json_file)
        target=self.folder/"旧壳.bscproj"
        save_project(target,scene,old)
        wrong=self.folder/"另一内腔.bscproj"
        other=manual_scene([121,76,60])
        save_project(wrong,other,make_plan(other,lib,old["placements"]))
        w.load(scene,now,"我的改版")
        self.assertTrue(w.require_reuse.instate(["disabled"]))
        for path in (json_file,target):
            with patch("tkinter.filedialog.askopenfilename",return_value=str(path)):
                w.compare_button.invoke()
            self.wait(w)
            self.assertTrue(w.show_review,w.status.get())
            self.assertEqual(w.report["reuse"]["blocking"],1)
            self.assertEqual(w.report["changes"][0]["delta"],[-6.,0.])
            self.assertEqual(w.selected,"LENS")
            w.undo()
            self.assertEqual(w.plan,now)
        w.redo()
        w.require_reuse.invoke()
        w.apply_button.invoke()
        self.assertEqual(w.export_button.cget("text"),"导出问题报告")
        self.assertEqual(w.trial_export.cget("text"),"导出问题报告")
        self.assertIn("不生成", w.trial_status.get())
        w.print_mode.set("两种都要")
        with patch("tkinter.filedialog.askdirectory",return_value=str(self.folder)):
            w.export_button.invoke()
        self.wait(w)
        self.assertTrue((w.last/"机械复核.html").is_file(),w.status.get())
        self.assertFalse(list(w.last.glob("*.dxf")))
        self.assertIn("问题报告",w.status.get())
        save=self.folder/"改后.bscproj"
        self.save_new(w,save)
        w.read_design(save)
        self.wait(w)
        self.assertTrue(w.v["require_reuse"].get())
        self.assertIn("必须",w.reuse_text.get())
        before=w.plan
        with patch.object(w,"confirm",return_value=True):
            w.compare_with(wrong)
            self.wait(w)
        self.assertIn("内腔",w.status.get())
        self.assertEqual(before,w.plan)
        with patch.object(w,"confirm",return_value=False):
            w.remove()
        self.assertEqual(before,w.plan)
        w.v["x"].set("121")
        self.assertFalse(w.apply())
        self.assertEqual(before,w.plan)

    def test_escape_cancels_preview_and_quick_apply_cannot_rearrange_other_parts(self):
        from types import SimpleNamespace
        w=open_layout(self.app,sample="lid")
        self.wait(w)
        old=w.plan
        w.explore_button.invoke()
        self.wait(w)
        self.assertIsNotNone(w.proposal)
        self.app._page_shortcut(SimpleNamespace(keysym="Escape"))
        self.wait(w)
        self.assertIsNone(w.proposal)
        self.assertEqual(old,w.plan)
        self.assertTrue(w.accept_move.instate(["disabled"]))
        w.move_list.selection_set("0")
        self.wait(w)
        self.assertIsNotNone(w.proposal)
        final=w.proposal["plan"]
        self.app._page_shortcut(SimpleNamespace(keysym="Return"))
        self.wait(w)
        self.assertEqual(final,w.plan)
        self.assertFalse(w.options)
        w.undo()
        w.explore_button.invoke()
        self.wait(w)
        w.notebook.select(w.air)
        self.wait(w)
        self.assertIsNone(w.proposal)
        self.assertEqual(old,w.plan)

    def test_compare_only_changed_service_boxes_and_locate_in_both_views(self):
        from board_shell.module_library import read_catalog
        from board_shell.layout_project import make_plan, baseline
        from board_shell.layout_scene import manual_scene
        scene = manual_scene([120,76,60])
        lib = read_catalog(SAMPLES/"modules.json")
        row = dict(id="LENS",part="CAM44",face="front",uv=[60,30])
        lib["CAM44"]["service"] = [[22,-4,3,30,4,4]]
        old = make_plan(scene,lib,[row])
        lib["CAM44"]["service"] = [[-30,-4,3,-22,4,4]]
        current = make_plan(scene,lib,[row],baseline=baseline(old),reuse=dict(hole=.3,edge=0))
        w = open_layout(self.app,sample="empty")
        self.wait(w)
        w.load(scene,current,"镜头换型")
        w.canvas.winfo_width=lambda:780
        w.canvas.winfo_height=lambda:400
        w.paint()
        self.assertEqual(w.report["reuse"]["status"],"ok")
        self.assertEqual(w.report["changes"],[])
        self.assertTrue(w.wire_button.instate(["!disabled"]))
        w.wire_button.invoke()
        self.wait(w)
        self.assertEqual(w.view_face(),"front")
        self.assertIn("接线预留",w.status.get())
        self.assertIn("改前",w.legend.get())
        self.assertEqual(len(w.canvas.find_withtag("prior-service")),1)
        self.assertEqual(len(w.canvas.find_withtag("current-service")),1)
        a=w.canvas.coords(w.canvas.find_withtag("prior-service")[0])
        b=w.canvas.coords(w.canvas.find_withtag("current-service")[0])
        self.assertGreater(a[0],b[2])
        w.view_button.invoke()
        self.assertEqual(len(w.canvas.find_withtag("prior-service")),12)
        self.assertEqual(len(w.canvas.find_withtag("current-service")),12)
        w.proposal=dict(report=w.report)
        w.paint()
        self.assertEqual(len(w.canvas.find_withtag("preview-service")),12)
        self.assertFalse(w.canvas.find_withtag("prior-service"))
        w.cancel_preview()
        w.show_old.set(False)
        w.paint()
        self.assertFalse(w.canvas.find_withtag("prior-service"))
        w.v["gap"].set("1.5")
        self.assertTrue(w.wire_button.instate(["disabled"]))
        w.load(scene,old,"旧款")
        self.assertTrue(w.wire_button.instate(["disabled"]))
        self.assertEqual(w.trial_export.cget("text"),"导出复核包")

        other=dict(row,id="CAM2",uv=[45,30])
        after=make_plan(scene,lib,[other],baseline=baseline(old),reuse=dict(hole=.3,edge=0))
        w.load(scene,after,"替代编号")
        self.wait(w)
        w.wire_button.invoke()
        self.wait(w)
        w.wire_button.invoke()
        self.wait(w)
        self.assertIn("LENS",w.status.get())
        self.assertNotIn("CAM2",w.selected_label.get())
        self.assertEqual(w.table.selection(),())
        self.assertFalse(w.selected)
        self.assertIn("移除",w.selected_label.get())

    def test_choose_which_position_to_save_export_or_transfer_during_a_trial(self):
        w = open_layout(self.app, sample="lid")
        self.wait(w)
        old = w.plan
        w.explore_button.invoke()
        self.wait(w)
        candidate = w.proposal["plan"]
        self.assertNotEqual(old, candidate)
        with (patch("tkinter.messagebox.askyesnocancel", return_value=None) as pick,
              patch("tkinter.filedialog.asksaveasfilename", return_value="") as save,
              patch("tkinter.filedialog.askdirectory", return_value="") as export,
              patch("tkinter.filedialog.askopenfilename", return_value="") as shell):
            for button in (w.project_save, w.project_save_as, w.export_button, w.service_btn, w.freeze_button):
                button.invoke()
                self.wait(w)
                self.assertEqual(w.plan, old)
                self.assertEqual(w.proposal["plan"], candidate)
            self.assertEqual(pick.call_count, 5)
            self.assertIn("FAN1", pick.call_args.args[1])
            self.assertFalse(save.called or export.called or shell.called)
        original = self.folder/"原位.bscproj"
        with patch("tkinter.messagebox.askyesnocancel", return_value=False) as pick:
            self.save_new(w, original)
            pick.assert_called_once()
        self.assertFalse(w.proposal)
        with open_project(original) as project:
            self.assertEqual(project.plan, old)
        w.explore_button.invoke()
        self.wait(w)
        with (patch("tkinter.messagebox.askyesnocancel", return_value=True) as pick,
              patch("tkinter.filedialog.askdirectory", return_value=str(self.folder))):
            w.export_button.invoke()
            self.wait(w)
            pick.assert_called_once()
        self.assertFalse(w.proposal)
        self.assertEqual(w.plan, candidate)
        self.assertTrue(w.changed)
        self.assertTrue(list(w.last.glob("*.dxf")), w.status.get())
        from board_shell.layout_export import replay_bundle
        self.assertEqual(replay_bundle(w.last, SAMPLES/"dual", expected_plan=candidate), w.report)
        w.undo()
        self.assertEqual(w.plan, old)

    def test_saved_project_stays_editable_with_unavailable_private_library(self):
        w=open_layout(self.app,sample="seven")
        self.wait(w)
        path=self.folder/"七件.bscproj"
        self.save_new(w,path)
        w.close()
        lib=self.folder/"库"/"自建元件.json"
        lib.parent.mkdir(exist_ok=True)
        lib.write_bytes(b"bad private library")
        w=open_layout(self.app,sample="empty")
        self.assertIsNotNone(w)
        self.assertIn("元件库",w.status.get())
        w.read_design(path)
        self.wait(w)
        self.assertEqual(len(w.rows),7)
        w.v["gap"].set("1.1")
        w.project_save.invoke()
        self.wait(w)
        with open_project(path) as doc:
            self.assertEqual(doc.plan["rules"]["gap"],1.1)
        self.assertEqual(lib.read_bytes(),b"bad private library")
        self.assertRaises(ValueError,w.shelf.verify)

    def test_empty_roundtrip_and_exact_position_lock(self):
        from board_shell.layout_project import make_plan
        w=open_layout(self.app,sample="empty")
        self.wait(w)
        path=self.folder/"空工程.bscproj"
        self.save_new(w,path)
        w.read_design(path)
        self.wait(w)
        self.assertFalse(w.rows)
        self.assertFalse(w.selected)
        p=make_plan(w.scene,w.shelf.all,[dict(id="CAM",face="front",part="CAM44",
                            locked=True,uv=[50.123456789,30.123456789])])
        w.load(w.scene,p,"精度")
        w.v["gap"].set("1.5")
        self.assertTrue(w.apply(),w.status.get())
        self.assertEqual(w.plan["placements"],p["placements"])
        self.assertTrue(w.inputs["watts"].instate(["disabled"]))
