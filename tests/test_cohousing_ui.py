"""Native Tk integration, kept withdrawn. Baselines here are unit fixtures only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
import tkinter as tk
import time
import unittest

from test_cohousing_flow import ROOT, STUDY, boards
from board_shell.cohousing import bind_pair,load_study
from board_shell.ui import App
from board_shell.ui_cohousing import open_study


class JointWindowTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.app=App(self.root,ROOT)
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.update_idletasks)
        self.window=open_study(self.app,visible=False)
        self.assertEqual(self.window.top.state(),"withdrawn")
        self.assertIs(open_study(self.app,visible=False), self.window)
        self.a,self.b,self.rot=boards()

    def wait(self):
        end=time.monotonic()+10.
        while self.window.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(self.window.busy)
        self.root.update()

    def test_restrictions_persist_and_changing_inputs_drops_both_results_and_export(self):
        w=self.window
        self.assertTrue(w.save_button.instate(["disabled"]))
        w.accept_pair(bind_pair(load_study(STUDY),self.a,self.b))
        self.wait()
        self.assertEqual(w.result["status"],"pass")
        self.assertIn("14.56",w.summary.get())
        self.assertIn("1.7",w.reverse.get())
        for item in ("8e37378d72ac93fc","(20, 20)","左前","STL:HOLE:S1","c5d77f9e35d4fc6e"):
            self.assertIn(item,w.binding_text())
        self.assertGreater(len(w.plot.find_all()),5)
        w.lock.set("center")
        self.wait()
        self.assertIn("17.56",w.summary.get())
        w.cap.set("17.55")
        self.wait()
        self.assertEqual(w.result["status"],"blocked")
        self.assertIn("17.55",w.detail.get())
        self.assertIn("诊断",w.save_button["text"])
        w.cap.set("bad")
        self.wait()
        self.assertIsNone(w.result)
        self.assertTrue(w.save_button.instate(["disabled"]))
        w.cap.set("")
        w.lock.set("translate")
        w.extra.set("0")
        self.wait()
        self.assertIn("14.16",w.summary.get())
        with TemporaryDirectory() as d:
            w.output_parent=Path(d)
            w.save_button.invoke()
            self.assertTrue(w.busy)
            self.wait()
            self.assertTrue((w.last/"front-coupon.stl").is_file(),w.status.get())
            self.assertFalse(w.open_button.instate(["disabled"]))
            w.extra.set(".20")
            self.wait()
            self.assertIsNone(w.last)
            self.assertTrue(w.open_button.instate(["disabled"]))
            self.assertEqual(w.result["status"],"blocked")
            w.cap.set("-1")
            w.variant.set("rotate")
            self.assertEqual(w.cap.get(),"")
            self.assertEqual(w.lock.get(),"free")
            self.assertIsNone(w.result)
            self.assertIsNone(w.pair)
            self.assertIn("rot90",str(w.study.projects[1]))
            self.assertTrue(w.save_button.instate(["disabled"]))

    def test_edited_source_prevents_export_and_invalidates_the_preview(self):
        w=self.window
        with TemporaryDirectory() as d:
            source=Path(d)/"test.stl"
            source.write_bytes(w.study.shell.read_bytes())
            w.study=replace(w.study,shell=source)
            w.accept_pair(bind_pair(w.study,self.a,self.b))
            self.wait()
            source.write_bytes(b"changed")
            w.output_parent=Path(d)
            w.save_button.invoke()
            self.wait()
            self.assertIsNone(w.pair)
            self.assertIsNone(w.result)
            self.assertIsNone(w.last)
            self.assertIn("重新读取",w.status.get())
            self.assertEqual(list(Path(d).iterdir()),[source])


    def test_changed_reports_or_inputs_cannot_be_opened_as_current_results(self):
        from unittest.mock import patch
        w=self.window
        with TemporaryDirectory() as d,patch("board_shell.ui_cohousing.os.startfile",create=True) as opened:
            source=Path(d)/"copy.stl"
            source.write_bytes(w.study.shell.read_bytes())
            w.study=replace(w.study,shell=source)
            w.output_parent=Path(d)
            w.accept_pair(bind_pair(w.study,self.a,self.b))
            w.save_button.invoke()
            self.wait()
            w.show()
            opened.assert_called_once()
            opened.reset_mock()
            (w.last/"front-coupon.stl").write_bytes(b"tampered")
            w.show()
            opened.assert_not_called()
            self.assertIsNone(w.last)
            self.assertTrue(w.open_button.instate(["disabled"]))
            self.assertFalse(w.save_button.instate(["disabled"]))
            w.save_button.invoke()
            self.wait()
            source.write_bytes(b"modified")
            w.show()
            opened.assert_not_called()
            self.assertIsNone(w.pair)
            self.assertIsNone(w.last)

    def test_picker_cancellation_and_worker_start_failure_both_release_ui(self):
        from unittest.mock import patch
        w=self.window
        with TemporaryDirectory() as d:
            source=Path(d)/"copy.stl"
            source.write_bytes(w.study.shell.read_bytes())
            w.study=replace(w.study,shell=source)
            w.accept_pair(bind_pair(w.study,self.a,self.b))
            def cancel(**kw):
                source.write_bytes(b"invalid")
                return ""
            with patch("board_shell.ui_cohousing.filedialog.askdirectory",side_effect=cancel):
                w.choose("folder")
            self.assertIsNone(w.result)
            with patch("board_shell.ui_cohousing.threading.Thread.start",side_effect=RuntimeError("test-start-error")):
                w.cli="test-not-started"
                w.run()
            self.assertFalse(w.busy)
            self.assertIn("test-start-error",w.status.get())
            self.assertFalse(w.read_button.instate(["disabled"]))


    def test_joint_page_is_in_main_window_and_reentry_preserves_both_workflows(self):
        w=self.window
        self.assertIs(w.top,self.root)
        self.assertEqual(self.root.pack_slaves(),[w.page])
        self.assertIsNone(self.root.grab_current())
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        w.lock.set("center")
        self.wait()
        w.close()
        self.assertTrue(self.root.winfo_exists())
        self.assertFalse(w.active)
        self.assertGreater(len(self.root.pack_slaves()),1)
        self.assertNotIn(w.page,self.root.pack_slaves())
        self.app.origin_x.set("20.250")
        self.assertIs(open_study(self.app,visible=False),w)
        self.assertEqual(w.lock.get(),"center")
        self.assertEqual(w.result["selected"]["width_mm"],17.56)
        self.assertEqual(self.app.origin_x.get(),"20.250")
        self.assertEqual(self.root.pack_slaves(),[w.page])


    def test_named_examples_and_before_after_projection_follow_the_actual_board(self):
        w=self.window
        self.assertIn("右移",w.variant_box.get())
        self.assertIn("3 mm",w.variant_box.get())
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        self.wait()
        def labels():
            return " ".join(w.plot.itemcget(i,"text") for i in w.plot.find_all() if w.plot.type(i)=="text")
        self.assertIn("B 版",labels())
        self.assertIn("越出 1",labels())
        self.assertIn("0.7",labels())
        w.inspect_row(2)
        self.assertIn("A 版",labels())
        self.assertNotIn("越出",labels())
        w.next_problem()
        self.assertIn("B 版",labels())
        self.assertIn("J1",w.detail.get())
        w.select_view("ranges")
        self.assertIn("原前窗",labels())
        w.bindings()
        self.assertTrue(w.binding_panel.winfo_manager())
        w.variant_box.current(2)
        w.variant_box.event_generate("<<ComboboxSelected>>")
        self.wait()
        self.assertEqual(w.variant.get(),"rib")
        self.assertIsNone(w.result)
        self.assertEqual(w.study.assembly.name,"assembly-rib.json")
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        self.assertIn("C4",w.detail.get())
        self.assertEqual(w.result["status"],"blocked")
        w.inspect_row(3)
        self.assertIn("1.8",w.detail.get())
        self.assertIn("C4",w.detail.get())
        self.assertIn("诊断",w.save_button["text"])
        w.variant.set("missing")
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        self.assertEqual(w.result["status"],"blocked")
        self.assertEqual(w.matrix[0][-1].cget("text"),"待核")

    def test_invalid_budget_and_reselected_files_never_retain_stale_projection(self):
        w=self.window
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        self.wait()
        w.cap.set("not-a-number")
        self.wait()
        self.assertTrue(w.save_button.instate(["disabled"]))
        self.assertIsNone(w.result)
        self.assertNotIn("3",w.diff.get())
        self.assertFalse(w.plot.find_withtag("port"))
        w.cap.set("15")
        self.wait()
        self.assertTrue(w.plot.find_withtag("port"))
        w.lock.set("center")
        self.wait()
        self.assertNotIn("满足",w.detail.get())
        self.assertEqual(w.result["status"],"blocked")
        w.variant.set("rotate")
        self.assertEqual(w.cap.get(),"")
        self.assertFalse(w.plot.find_withtag("port"))


    def test_pin_is_explicit_scoped_to_joint_page_and_reversible_while_busy(self):
        from unittest.mock import patch
        w=self.window
        self.assertFalse(w.pinned)
        with patch.object(self.root,"attributes", wraps=self.root.attributes) as attrs:
            w.pin_button.invoke()
            self.assertTrue(w.pinned)
            attrs.assert_called_with("-topmost",True)
            w.busy=True
            w.sync()
            w.pin_button.invoke()
            self.assertFalse(w.pinned)
            attrs.assert_called_with("-topmost",False)
            w.busy=False
            w.pin_button.invoke()
            w.close()
            self.assertFalse(w.pinned)
            attrs.assert_called_with("-topmost",False)
            w.enter(False)
            self.assertIn("置顶",str(w.pin_button["text"]))


    def test_side_by_side_mode_keeps_measurements_and_restores_original_window(self):
        w=self.window
        original=w.top.minsize()
        w.size_button.invoke()
        self.assertTrue(w.narrow)
        self.assertEqual(w.side.winfo_manager(),"grid")
        self.assertFalse(w.review.winfo_manager())
        self.assertLess(w.top.minsize()[0],original[0])
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        self.wait()
        self.assertFalse(w.side.winfo_manager())
        self.assertTrue(w.review.winfo_manager())
        self.assertIn("14.56",w.summary.get())
        w.panel_button.invoke()
        w.lock.set("center")
        w.cap.set("17.55")
        self.wait()
        self.assertIn("0.01",w.detail.get())
        self.assertIn("两边可调",w.detail.get())
        self.assertIn("0.01",str(w.choices["center"]["text"]))
        self.assertTrue(w.side.winfo_manager())
        w.panel_button.invoke()
        self.assertTrue(w.review.winfo_manager())
        self.assertEqual(w.result["status"],"blocked")
        w.cap.set("17.56")
        self.wait()
        self.assertEqual(w.result["status"],"pass")
        w.close()
        self.assertEqual(w.top.minsize(),original)
        self.assertFalse(w.narrow)
        w.enter(False)
        self.assertTrue(w.side.winfo_manager() and w.review.winfo_manager())
        self.assertEqual(w.result["selected"]["width_mm"],17.56)

    def test_expand_and_back_restore_onscreen_geometry_via_same_policy(self):
        from unittest.mock import patch
        w=self.window
        small = dict(left=52,top=31,width=1640,height=966,dpi=96)
        with patch("board_shell.ui_cohousing_split.monitor_area",return_value=small):
            for action in (w.toggle_size,w.close):
                w.toggle_size()
                w.old_size = '1360x860+991+702'
                with patch.object(self.root,"geometry", wraps=self.root.geometry) as geom:
                    action()
                    self.assertIn("1360x860+300+73",[c.args[0] for c in geom.call_args_list if c.args])
                self.assertFalse(w.narrow)
                self.assertEqual(self.root.minsize(),w.old_minimum)

    def test_narrow_shortage_retains_both_alternatives_without_midword_ellipsis(self):
        w=self.window
        w.toggle_size()
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        w.switch_panel()
        w.lock.set("center")
        w.cap.set("17.55")
        self.wait()
        self.assertIn("两边可调、左边固定",w.small_detail.cget("text"))
        self.assertIn("17.56",w.small_detail.cget("text"))
        self.assertNotIn("…",w.small_detail.cget("text"))

    def test_height_bands_stay_out_of_numeric_label_columns(self):
        w=self.window
        w.variant.set("rib")
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        w.next_problem()
        c=w.plot
        marks=c.find_withtag("z-label")
        self.assertGreaterEqual(len(marks),2)
        for tag in ("overlap","threshold"):
            left,_,right,_=c.coords(c.find_withtag(tag)[0])
            for mark in marks:
                x1,y1,x2,y2=c.bbox(mark)
                self.assertTrue(x2<left or x1>right,(tag,x1,x2,left,right))

    def test_bindings_return_to_previous_projection_and_problem_context(self):
        w=self.window
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        w.inspect_row(2)
        w.bindings()
        self.assertEqual(w.view,"bindings")
        w.bindings()
        self.assertEqual(w.view,"A")
        self.assertEqual(w.selection,2)
        self.assertIn("A 版",w.detail.get())
        self.assertIn("A 版",w.reverse.get())
        w.select_view("B")
        self.assertIn("B 版",w.reverse.get())
        self.assertIn("1.7",w.reverse.get())


    def test_click_rib_shows_geometry_and_required_height_instead_of_terminal(self):
        w=self.window
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        self.wait()
        w.inspect_row(3,4)
        self.assertEqual(w.view,"local")
        self.assertIn("1.2",w.detail.get())
        self.assertIn("28.8",w.reverse.get())
        self.assertIn("0.2",w.reverse.get())
        self.assertTrue(w.plot.find_withtag("target"))
        self.assertTrue(w.plot.find_withtag("obstacle"))
        self.assertFalse(w.plot.find_withtag("port"))
        w.variant.set("rib")
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        w.next_problem()
        self.assertEqual(w.view,"local")
        self.assertIn("C4",w.detail.get())
        self.assertIn("1.8",w.detail.get())
        self.assertIn("28.8",w.reverse.get())
        self.assertIn("2.8",w.reverse.get())
        self.assertIn("两版",w.detail.get())
        self.assertTrue(w.plot.find_withtag("overlap"))
        w.inspect_row(1,5)
        self.assertTrue(w.plot.find_withtag("port"))
        self.assertFalse(w.plot.find_withtag("overlap"))
        w.variant.set("missing")
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        w.next_problem()
        self.assertEqual(w.view,"local")
        self.assertIn("缺少",w.detail.get())
        self.assertFalse(w.plot.find_withtag("obstacle"))
        self.assertFalse(w.plot.find_withtag("port"))

    def test_unchanged_results_keep_export_notice_across_projection_switches(self):
        w=self.window
        w.accept_pair(bind_pair(w.study,self.a,self.b))
        with TemporaryDirectory() as d:
            w.output_parent=Path(d)
            w.save_button.invoke()
            self.wait()
            self.assertIn("已",w.status.get())
            msg=w.status.get()
            for mode in ("ranges","A","B","local"):
                w.select_view(mode)
                self.assertEqual(w.status.get(),msg)
                self.assertFalse(w.open_button.instate(["disabled"]))


    def test_forward_button_uses_the_real_profiles_and_resets_old_custom_parameters(self):
        w = self.window
        for key,file in (("rotate","assembly-rib-clear.json"),("rib","assembly-rib.json"),
                         ("missing","assembly-normal.json"),("offset","assembly-rib-clear.json")):
            w.lock.set("center")
            w.cap.set("17.55")
            w.next_variant_button.invoke()
            self.wait()
            self.assertEqual(w.variant.get(),key)
            self.assertEqual(w.study.assembly.name,file)
            self.assertEqual(w.lock.get(),"free")
            self.assertEqual(w.cap.get(),"")
            self.assertIsNone(w.result)
            self.assertTrue(w.save_button.instate(["disabled"]))


    def test_f9_from_main_opens_narrow_study_without_disturbing_single_board(self):
        from types import SimpleNamespace
        w = self.window
        w.close()
        self.app.origin_x.set("9.990")
        key = SimpleNamespace(keysym="F9")
        self.app.busy = True
        try:
            self.app._page_shortcut(key)
            self.assertFalse(w.active)
        finally:
            self.app.busy = False
        self.app._page_shortcut(key)
        self.assertTrue(w.active and w.narrow)
        self.app._page_shortcut(key)
        self.assertTrue(w.active and not w.narrow)
        w.close()
        self.assertEqual(self.app.origin_x.get(),"9.990")
