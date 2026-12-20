"""Exercise the real Tk editor without operating the user's desktop."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import time
import tkinter as tk

from board_shell.ui import App
from board_shell.ui_u_shell import open_shell
from board_shell.u_shell_export import sample

ROOT=Path(__file__).resolve().parents[1]


class EditorTests(TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest=Path(temp.name)
        self.root=tk.Tk()
        self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda kind,e,tb:self.errors.append(e)
        self.app=App(self.root,ROOT)
        self.addCleanup(self.finish)

    def finish(self):
        self.wait(lambda: not self.app.shell_page or not self.app.shell_page.busy)
        self.root.update_idletasks()
        self.app.close()
        self.assertFalse(self.errors,self.errors)

    def wait(self,fn):
        end=time.monotonic()+15
        while not fn() and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.root.update()
        self.assertTrue(fn())
        self.assertFalse(self.errors,self.errors)

    def test_home_shortcut_and_original_work_preserved(self):
        old=self.root.pack_slaves()
        self.app.origin_x.set("12.75")
        self.app.start_shell.invoke()
        page=self.app.shell_page
        self.assertIs(open_shell(self.app),page)
        self.assertEqual(len(page.shell.holes),4)
        self.assertEqual(self.root.pack_slaves(),[page.page])
        self.assertEqual(page.back_button.master.pack_slaves()[0],page.back_button)
        page.rotations[90].invoke()
        self.assertAlmostEqual(page.shell.width,40,places=4)
        page.defaults_btn.invoke()
        self.assertAlmostEqual(page.shell.width,60,places=4)
        self.app._page_shortcut(SimpleNamespace(keysym="F3"))
        self.assertEqual(old,self.root.pack_slaves())
        self.assertIsNone(self.app.shell_page)
        self.assertEqual(self.app.origin_x.get(),"12.75")
        self.app._page_shortcut(SimpleNamespace(keysym="F3"))
        self.assertTrue(self.app.shell_page)
        self.app._cancel_preview(SimpleNamespace(keysym="Escape"))
        self.assertIsNone(self.app.shell_page)

    def test_sample_and_invalid_edit_withdraw_every_old_result(self):
        page=open_shell(self.app)
        before=page.shell.holes[2].x
        page.sample_buttons["H3 改孔"].invoke()
        self.assertAlmostEqual(page.shell.holes[2].x-before,2,delta=.002)
        page.save_to(self.dest)
        self.assertFalse(page.close())
        self.wait(lambda:not page.busy)
        self.assertTrue((page.last/"tray.stl").is_file())
        page.vars["gap"].set(".2")
        self.assertIsNone(page.shell)
        self.assertIsNone(page.last)
        self.assertFalse(page.links.winfo_manager())
        self.assertTrue(page.export_btn.instate(["disabled"]))
        page.vars["gap"].set("4")
        self.assertAlmostEqual(page.shell.outside[0],70,places=5)
        self.assertTrue(page.export_btn.instate(["!disabled"]))
        page.table.selection_set("2")
        page.toggle()
        self.assertFalse(page.confirmed.get())
        self.assertEqual(len(page.shell.holes),3)
        page.confirm.invoke()
        self.assertTrue(page.confirmed.get())
        page.save_to(self.dest)
        self.wait(lambda:not page.busy)
        self.assertEqual(len(page.record["holes"]),3)

    def test_current_pcb_reused_but_never_auto_approved(self):
        app=self.app
        app._set_project(ROOT/"samples/baseline/四孔测试.eprj3")
        pcb=sample(ROOT,"四孔样板")
        app._on_project_list(pcb)
        app.pcb=pcb
        with patch("board_shell.ui_u_shell.read_project",side_effect=AssertionError("unexpected reread")) as read:
            page=open_shell(app)
            self.wait(lambda:not page.busy)
            self.assertIs(page.pcb,pcb)
            self.assertFalse(page.confirmed.get())
            self.assertIsNone(page.demo)
            page.save_to(self.dest)
            self.assertEqual(list(self.dest.iterdir()),[])
            page.confirm.invoke()
            page.save_to(self.dest)
            self.wait(lambda:not page.busy)
            self.assertTrue(page.last)
            self.assertFalse(page.record["source"]["demo"])
            read.assert_not_called()
        page.back_button.invoke()
        self.assertIs(app.pcb,pcb)

    def test_multiboard_requires_explicit_choice_and_failure_clears_demo(self):
        page=open_shell(self.app)
        pcb=sample(ROOT,"四孔样板")
        listing=dict(pcbs=[{"name":"PCB1","id":"another"},*pcb["pcbs"]],pcb_id=None)
        self.app.exe_var.set("local-test")
        with patch("board_shell.ui_u_shell.read_project",side_effect=[listing,pcb,ValueError("read failed")]) as read:
            page.load(ROOT/"samples/baseline/四孔测试.eprj3")
            self.wait(lambda:not page.busy)
            self.assertFalse(page.shell)
            self.assertEqual(page.board_combo.current(),-1)
            page.read_btn.invoke()
            self.assertEqual(read.call_count,1)
            page.board_combo.current(1)
            page.read_btn.invoke()
            self.wait(lambda:not page.busy)
            self.assertTrue(page.shell)
            self.assertEqual(read.call_args.args[2],pcb["pcb_id"])
            page.reload_btn.invoke()
            self.wait(lambda:not page.busy)
            self.assertIsNone(page.pcb)
            self.assertIsNone(page.shell)
            self.assertTrue(page.export_btn.instate(["disabled"]))
            self.assertIn("read failed",page.status.cget("text"))

    def test_demo_delta_and_no_stale_reference_after_board_switch(self):
        page=open_shell(self.app)
        page.sample_buttons["H3 改孔"].invoke()
        self.root.update()
        self.assertEqual(page.mode,"plan")
        self.assertIsNotNone(page.reference)
        self.assertEqual(page.table.selection(),("2",))
        page.rotations[90].invoke()
        self.assertAlmostEqual(page.shell.holes[2].y-page.reference["x"]-3,2,delta=.002)
        page.sample_buttons["四孔样板"].invoke()
        self.assertIsNone(page.reference)
        self.assertEqual(page.table.selection(),())
        page.view("solid")
        page.orbit_key(SimpleNamespace(keysym="Up"))
        self.assertGreater(page.pitch,49)
        page.fit()
        self.assertEqual(page.pitch,49)

    def test_populated_demo_and_native_reload_keep_the_same_board_and_subset(self):
        page=open_shell(self.app)
        page.sample_buttons["控制板"].invoke()
        self.assertEqual(len(page.pcb["holes"]),24)
        self.assertEqual(page.pcb["component_count"],13)
        self.assertEqual([h.label for h in page.shell.holes],["H1","H2","H3","H4"])
        self.assertIn("24 个圆孔中有 4 个",page.notice.cget("text"))
        self.assertAlmostEqual(page.shell.outside[0],88,places=4)
        page.save_to(self.dest)
        self.wait(lambda:not page.busy)
        report=(page.last/"尺寸复核.html").read_text("utf8")
        self.assertIn("24 个圆孔中有 4 个",report)
        self.assertNotIn("PTH 仅列为候选",report)
        self.app.exe_var.set("local-test")
        with patch("board_shell.ui_u_shell.read_project",return_value=page.pcb) as reader:
            page.reload_btn.invoke()
            self.wait(lambda:not page.busy)
            path=ROOT/"samples/control-board-family/normal/ControlInterface5V.eprj3"
            self.assertEqual(reader.call_args.args[1],path)
            self.assertIsNone(page.demo)
            self.assertFalse(page.confirmed.get())

    def test_reopen_actual_sample_requires_ack_and_uses_single_board_option(self):
        page=open_shell(self.app)
        self.app.exe_var.set("local-test")
        with patch("board_shell.ui_u_shell.read_project",return_value=sample(ROOT,"四孔样板")) as reader:
            page.reload_btn.invoke()
            self.wait(lambda:not page.busy)
            self.assertEqual(reader.call_args.args[1],ROOT/"samples/baseline/四孔测试.eprj3")
            self.assertTrue(reader.call_args.kwargs["read_single"])
            self.assertIsNone(page.demo)
            self.assertFalse(page.confirmed.get())

    def test_cache_reuses_users_subset_and_hides_confirmed_on_change(self):
        app=self.app
        app._set_project(ROOT/"samples/baseline/四孔测试.eprj3")
        pcb=sample(ROOT,"四孔样板")
        app._on_project_list(pcb)
        app.pcb=pcb
        app.hole_selected_vars={h["id"]: tk.BooleanVar(self.root, i<3) for i,h in enumerate(pcb["holes"])}
        page=open_shell(app)
        self.wait(lambda:not page.busy)
        self.assertEqual(len(page.shell.holes),3)
        page.confirm.invoke()
        with patch("board_shell.u_shell_export.project_matches_snapshot",return_value=False):
            page.save_to(self.dest)
            self.wait(lambda:not page.busy)
        self.assertFalse(page.confirmed.get())
        self.assertFalse(page.shell)
        self.assertIsNone(page.last)
        self.assertEqual(list(self.dest.iterdir()),[])
