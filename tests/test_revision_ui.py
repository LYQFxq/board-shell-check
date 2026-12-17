"""Revision list, live inspector, preview and export must share one committed report."""
from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

import test_layout_ui as layout_tests
from board_shell.layout_project import make_plan, baseline
from board_shell.layout_scene import manual_scene
from board_shell.module_library import read_catalog
from board_shell.ui_layout import open_layout

SAMPLES=Path(__file__).resolve().parents[1]/"samples/layout"


class ReviewUI(unittest.TestCase):
    setUp=layout_tests.LayoutControls.setUp
    wait=layout_tests.LayoutControls.wait

    def camera(self,remove=False,locked=False):
        w=open_layout(self.app,sample="empty")
        self.wait(w)
        scene=manual_scene([180,78,64])
        lib=read_catalog(SAMPLES/"modules.json")
        rows=[dict(id="LENS",part="CAM44",face="front",uv=[52,30],locked=locked,rotate=True),
              dict(id="NEXT",part="CAM44",face="front",uv=[126,30])]
        old=baseline(make_plan(scene,lib,rows))
        rows[0]["turn"]=180
        plan=make_plan(scene,lib,rows[1:] if remove else rows,baseline=old,
                       reuse=dict(hole=.30,edge=0,required=True))
        w.load(scene,plan,"旧壳复用")
        w.canvas.winfo_width=lambda:660
        w.canvas.winfo_height=lambda:320
        self.wait(w)
        return w

    def pick(self,w,kind):
        desk=w.review
        key=next(k for k,a in desk.rows.items() if a.kind==kind)
        desk.table.selection_set(key)
        self.wait(w)
        return desk.rows[key]

    def test_removed_window_never_edits_its_surviving_neighbour(self):
        w=self.camera(remove=True)
        self.assertEqual(w.selected,"NEXT")
        w.results.selection_set("0")
        self.wait(w)
        self.assertTrue(w.focused_cut)
        self.assertEqual(w.selected,"")
        self.assertIn("移除",w.selected_label.get())
        self.assertFalse(w.table.selection())
        self.assertTrue(all(w.inputs[x].instate(["disabled"]) for x in ("id","turn","face","u","v")))
        self.assertTrue(w.edit_project_part.instate(["disabled"]))
        w.review.open()
        self.pick(w,"cut")
        self.assertEqual(w.selected,"")
        self.assertIn("LENS",w.selected_label.get())
        self.assertTrue(w.review.act.instate(["disabled"]))
        self.assertTrue(w.canvas.find_withtag("delta"))
        w.update_buttons()
        self.assertTrue(w.edit_project_part.instate(["disabled"]))
        self.assertTrue(w.remove_button.instate(["disabled"]))
        w.table.selection_set("NEXT")
        self.wait(w)
        self.assertEqual(w.selected,"NEXT")
        self.assertFalse(w.review.table.selection())
        self.assertTrue(w.inputs["id"].instate(["!disabled"]))


    def test_component_dimensions_round_trip_without_precision_loss(self):
        w=self.camera()
        w.project_editor(True)
        e=w.editor
        exact=[44.00001245,26.000035,7.0089123]
        for key,v in zip("uvd",exact):
            e.vars[key].set(str(v))
        e.save_button.invoke()
        self.wait(w)
        self.assertIsNone(w.editor)
        key=w.selected_row()["part"]
        self.assertEqual(w.parts[key]["size"],exact)
        w.project_editor(True)
        w.editor.save_button.invoke()
        self.wait(w)
        self.assertEqual(w.parts[w.selected_row()["part"]]["size"],exact)
        target=self.folder/"尺寸复核.bscproj"
        w.save_to(target)
        self.wait(w)
        w.read_design(target)
        self.wait(w)
        self.assertEqual(w.parts[key]["size"],exact)

    def test_switching_rows_does_not_discard_or_retarget_a_draft(self):
        w=self.camera()
        w.project_editor(True)
        e=w.editor
        e.table.selection_set("0")
        self.wait(w)
        other=deepcopy(e.features[1])
        e.value.set("-18 -9 2.821")
        e.table.selection_set("1")
        self.wait(w)
        self.assertEqual(e.value.get(),"-18 -9 2.821")
        self.assertEqual(e.table.selection(),("0",))
        e.modify_button.invoke()
        self.wait(w)
        self.assertEqual(e.features[0][1][-1],2.821)
        self.assertEqual(e.features[1],other)
        e.table.selection_set("0","1")
        self.wait(w)
        self.assertEqual(e.value.get(),"")
        e.save_button.invoke()
        self.wait(w)
        self.assertIsNone(w.editor)
        self.assertEqual(w.parts[w.selected_row()["part"]]["holes"][0][-1],2.821)

    def test_draft_is_protected_on_batch_changes_and_can_be_reverted(self):
        w=self.camera()
        w.project_editor(True)
        e=w.editor
        e.table.selection_set("0")
        self.wait(w)
        before=deepcopy(e.features)
        e.value.set("1 2 3")
        e.change("window")
        self.wait(w)
        self.assertEqual(e.features,before)
        self.assertEqual(e.value.get(),"1 2 3")
        e.reset_button.invoke()
        self.wait(w)
        self.assertEqual(e.value.get(),"-18   -9   2.8")
        e.table.selection_set("0","1")
        self.wait(w)
        self.assertFalse(e.value.get())
        e.save_button.invoke()
        self.wait(w)
        self.assertIsNone(w.editor)

    def test_catalog_duplicate_names_never_hide_an_id(self):
        w=self.camera()
        original=w.shelf.all["CAM44"]
        for code in ("CAM_X","CAM_Y"):
            w.shelf.save(dict(original,id=code,name="同名安装片"))
        w.refresh_library("CAM_Y")
        self.assertEqual(set(w.labels.values()),set(w.shelf.all))
        self.assertEqual(w.labels[w.pick_part.get()],"CAM_Y")
        w.query.set("同名安装片")
        self.assertEqual(set(w.labels.values()),{"CAM_X","CAM_Y"})
        w.query.set("")
        self.assertEqual(set(w.labels.values()),set(w.shelf.all))

    def test_empty_panel_cannot_retarget_the_last_part(self):
        w=self.camera()
        from board_shell.layout import FACES
        plan=deepcopy(w.plan)
        w.review.open()
        self.pick(w,"cut")
        w.face.set(FACES["bottom"])
        w.view_changed()
        self.wait(w)
        self.assertIsNone(w.selected_row())
        self.assertEqual(w.plan,plan)
        self.assertFalse(w.table.selection())
        self.assertFalse(w.results.selection())
        self.assertFalse(w.review.table.selection())
        self.assertTrue(w.inputs["id"].instate(["disabled"]))
        self.assertTrue(w.edit_project_part.instate(["disabled"]))
        self.assertTrue(w.explore_button.instate(["disabled"]))
        self.assertTrue(w.replace_button.instate(["disabled"]))
        self.assertTrue(w.remove_button.instate(["disabled"]))
        self.assertTrue(w.apply_button.instate(["disabled"]))
        self.assertFalse(w.focused_cut)
        w.remove()
        self.assertEqual(w.plan,plan)
        w.face.set(FACES["front"])
        w.view_changed()
        self.wait(w)
        self.assertIn(w.selected,["LENS","NEXT"])
        self.assertTrue(w.inputs["id"].instate(["!disabled"]))

    def test_lock_filter_draft_reset_and_history(self):
        w=self.camera(locked=True)
        desk=w.review
        before=deepcopy(w.plan)
        desk.button.invoke()
        self.wait(w)
        self.assertTrue(desk.visible)
        self.assertEqual(desk.bad,1)
        desk.filter.set("需改")
        self.assertEqual(len(desk.rows),1)
        self.pick(w,"cut")
        self.assertEqual(w.view_face(),"front")
        self.assertTrue(w.show_old.get())
        self.assertIn("24.000",desk.detail.get("1.0","end"))
        self.assertEqual(w.focused_cut["delta"],[-6.,0.])
        desk.act.invoke()
        self.wait(w)
        self.assertEqual(w.plan,before)
        self.assertTrue(w.v["locked"].get())
        self.assertIsNone(w.proposal)
        w.v["locked"].set(False)
        self.assertFalse(desk.rows)
        self.assertNotIn("24.000",desk.detail.get("1.0","end"))
        self.assertTrue(desk.act.instate(["disabled"]))
        self.assertFalse(w.canvas.find_withtag("delta"))
        w.v["turn"].set("0")
        w.apply_button.invoke()
        self.wait(w)
        self.assertEqual(desk.bad,0)
        self.assertNotIn("24.000",desk.detail.get("1.0","end"))
        w.undo_button.invoke()
        self.wait(w)
        self.assertEqual(desk.bad,1)
        w.redo_button.invoke()
        self.wait(w)
        self.assertEqual(desk.bad,0)
        desk.filter.set("全部")
        self.pick(w,"trial")
        self.assertEqual(w.notebook.select(),str(w.trial_tab))
        self.assertEqual(w.print_mode.get(),"仅底图和报告")
        desk.act.invoke()
        self.assertEqual(w.print_mode.get(),"带孔窗面板小样")
        self.assertFalse(w.last)

    def test_preview_does_not_silently_change_report(self):
        w=self.camera()
        d=w.review
        d.open()
        item=self.pick(w,"cut")
        d.act.invoke()
        self.wait(w)
        self.assertTrue(w.proposal,w.status.get())
        self.assertEqual(d.bad,1)
        self.assertFalse(d.table.get_children())
        self.assertIn("预览",d.detail.get("1.0","end"))
        self.assertEqual(w.selected_row()["turn"],180)
        self.assertIn("固定 180°",w.axes_text.get())
        self.assertIn("原地转动",w.advice.get())
        self.assertIn("当前表格",w.reuse_text.get())
        self.assertEqual(d.compare.winfo_manager(),"grid")
        self.assertFalse(d.listing.winfo_manager())
        for name in ("需改","孔窗需改"):
            self.assertEqual([str(c["text"]) for c in d.stats[name]],["1","0"])
        self.assertIn("应用后可出机械参考图",d.detail.get("1.0","end"))
        with patch("tkinter.messagebox.askyesnocancel",return_value=None) as confirm:
            w.project_save.invoke()
            confirm.assert_called_once()
        self.assertTrue(w.proposal)
        w.dismiss_move.invoke()
        self.wait(w)
        self.assertTrue(d.rows)
        self.assertIn(item,d.rows.values())
        self.assertNotIn("当前表格",w.reuse_text.get())
        self.assertFalse(d.compare.winfo_manager())
        self.assertEqual(d.listing.winfo_manager(),"grid")
        self.pick(w,"cut")
        d.act.invoke()
        self.wait(w)
        w.accept_move.invoke()
        self.wait(w)
        self.assertEqual(d.bad,0)
        self.assertTrue(all(r.level!="需改" for r in d.rows.values()))
        w.undo_button.invoke()
        self.assertEqual(d.bad,1)
        w.load(manual_scene([160,80,64]),None,"新工程")
        self.wait(w)
        self.assertFalse(d.rows)
        self.assertFalse(d.visible)
        self.assertEqual(d.filter.get(),"全部")
        self.assertIsNone(w.focused_cut)

    def test_trials_follow_selection_and_do_not_travel_to_another_part(self):
        w=self.camera()
        w.v["turn"].set("0")
        w.apply_button.invoke()
        self.wait(w)
        w.select_member("NEXT")
        w.review.open()
        self.wait(w)
        trials=[a.part for a in w.review.rows.values() if a.kind=="trial"]
        self.assertEqual(trials,["NEXT","LENS"])
        self.pick(w,"trial")
        w.review.act.invoke()
        self.assertIn("NEXT",w.trial_status.get())
        self.assertEqual(w.print_mode.get(),"带孔窗面板小样")
        with patch("tkinter.filedialog.askdirectory",return_value="") as choose:
            w.trial_export.invoke()
            self.assertIn("NEXT",choose.call_args.kwargs["title"])
        w.select_member("LENS")
        self.assertEqual(w.print_mode.get(),"仅底图和报告")
        self.assertNotIn("NEXT",w.trial_status.get())

    def test_review_selection_survives_rerender_and_result_mode_switch(self):
        w=self.camera()
        d=w.review
        d.open()
        item=self.pick(w,"cut")
        d.open()
        self.wait(w)
        self.assertEqual(d.current,item)
        self.assertIn("24.000",d.detail.get("1.0","end"))
        w.toggle_review.invoke()
        self.wait(w)
        self.assertFalse(w.show_review)
        self.assertIsNone(d.current)
        self.assertFalse(d.table.selection())
        w.results.selection_set("0")
        self.wait(w)
        self.assertIsNone(w.focused_cut)
        w.toggle_review.invoke()
        self.wait(w)
        w.results.selection_set("0")
        self.wait(w)
        self.assertIs(d.current,d.rows[d.table.selection()[0]])
        self.assertEqual(d.current,item)

    def test_changed_projection_does_not_use_the_previous_pcb_row_index(self):
        w=self.camera()
        d=w.review
        d.open()
        self.pick(w,"cut")
        w.show_review=False
        w.fill_results()
        w.results.selection_set("0")
        w.focus_issue(object())
        self.wait(w)
        self.assertFalse(w.focused_cut)
        self.assertIsNone(d.current)

    def test_from_occupancy_to_air_to_comparison_and_back(self):
        w=open_layout(self.app)
        self.wait(w)
        d=w.review
        d.open()
        plan=deepcopy(w.plan)
        w.show_fixed.set(False)
        w.switch_view()
        item=self.pick(w,"space")
        self.assertEqual(w.selected,item.part)
        self.assertEqual(w.focused,w.report["issues"][item.index]["against"])
        self.assertFalse(w.iso)
        self.assertTrue(w.show_fixed.get())
        self.assertFalse(w.show_review)
        self.pick(w,"air")
        self.assertEqual(w.notebook.select(),str(w.air))
        self.pick(w,"datum")
        with patch("tkinter.filedialog.askopenfilename",return_value="") as choose:
            d.act.invoke()
            choose.assert_called_once()
        self.assertEqual(w.plan,plan)
        d.library_button.invoke()
        self.assertFalse(d.visible)
        self.assertEqual(w.plan,plan)
