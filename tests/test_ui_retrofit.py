"""Drive the real editor against the shipped curved mesh."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import time
import tkinter as tk
import unittest

from board_shell.ui import App

ROOT = Path(__file__).resolve().parents[1]


class SwapEditor(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk()
        self.root.withdraw()
        self.errors=[]
        self.root.report_callback_exception=lambda kind,e,tb:self.errors.append(e)
        self.app=App(self.root,ROOT)
        self.addCleanup(self.finish)

    def finish(self):
        if not self.app._closing:
            self.wait()
        if not self.app._closing:
            self.app.close()
        self.assertFalse(self.errors)

    def wait(self):
        end=time.monotonic()+35
        while time.monotonic()<end:
            self.root.update()
            if not getattr(self.app,"retro_page",None) or not self.app.retro_page.busy:
                return
            time.sleep(.012)
        self.fail("换板页面没有结束")

    def test_preview_dirty_state_and_reopen(self):
        self.app.origin_x.set("99.2")
        self.app.start_retro.invoke()
        page=self.app.retro_page
        self.wait()
        self.assertIsNotNone(page.result,page.status.cget("text"))
        self.assertEqual(page.result.report["decision"],"relieve")
        page.vars["gap"].set("0")
        self.assertIsNone(page.result)
        self.assertTrue(page.save_btn.instate(["disabled"]))
        page.run_btn.invoke()
        self.wait()
        self.assertIsNone(page.result)
        self.assertIn("预留",page.status.cget("text"))
        page.vars["gap"].set("1")
        page.example("round")
        self.wait()
        self.assertEqual(page.result.report["decision"],"adapter")
        with TemporaryDirectory() as folder:
            place=Path(folder)/"new"
            page.save(place)
            self.wait()
            self.assertTrue((place/"adapter.stl").exists(),page.status.cget("text"))
            page.recheck(place/"retrofit.json")
            self.wait()
            self.assertEqual(page.result.report["decision"],"adapter")
        self.app._page_shortcut(SimpleNamespace(keysym="F2"))
        self.assertIsNone(self.app.retro_page)
        self.assertEqual(self.app.origin_x.get(),"99.2")

    def test_3d_changes_part_without_leaking_frames(self):
        self.root.deiconify()
        self.app.home_retro.invoke()
        page=self.app.retro_page
        self.wait()
        self.assertIn("cover.stl",page.meshes)
        page.show_view("gauge.stl")
        self.until(lambda:page.preview.photo is not None)
        previous=page.preview.photo
        page.show_view("section-after.stl")
        self.assertIsNone(page.preview.photo)
        self.until(lambda:page.preview.photo is not None)
        self.assertIsNot(page.preview.photo,previous)
        page.show_view("cover.stl")
        page.show_view(None)
        self.assertFalse(page.preview.running)
        page.run_btn.invoke()
        self.root.after(60,lambda:page.vars["wall"].set("2.0"))
        self.wait()
        self.assertIsNone(page.result)
        self.assertFalse(page.meshes)
        self.assertTrue(page.save_btn.instate(["disabled"]))

    def until(self,predicate):
        end=time.monotonic()+12
        while not predicate() and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(self.errors)
        self.assertTrue(predicate())

    def test_update_check_stays_responsive_and_can_retry_offline(self):
        from unittest.mock import patch
        from board_shell.windows_update import ValidationError
        with TemporaryDirectory() as isolated:
            with patch("board_shell.ui_updates.home_for",return_value=Path(isolated)), \
                 patch("board_shell.ui_updates.check",side_effect=[ValidationError("离线"),dict(state="current",version="0.10.2")]):
                self.app.update_btn.invoke()
                ui=self.app.updates
                ui.check_btn.invoke()
                self.until(lambda:not ui.busy)
                self.assertIn("离线",ui.status.get())
                ui.check_btn.invoke()
                self.until(lambda:not ui.busy)
                self.assertIn("当前",ui.status.get())
                ui.close()
                self.assertIsNone(ui.dialog)

    def test_f12_identifies_retrofit_views_without_model_paths(self):
        from board_shell.ui_trace import location
        self.app.home_retro.invoke()
        self.assertEqual(location(self.app),("旧壳换板 / 俯视",True))
        self.wait()
        page=self.app.retro_page
        page.show_view("cover.stl")
        self.assertEqual(location(self.app),("旧壳换板 / 立体",False))
        self.assertNotIn("stl",str(location(self.app)))

    def test_local_model_diameter_edit_rechecks_sources_and_blocks_late_save(self):
        from unittest.mock import patch
        from board_shell.retro_print import circle,solid
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        with TemporaryDirectory() as folder:
            root=Path(folder)
            path=root/"板样.stl"
            path.write_bytes(solid([[[0,0],[80,0],[80,60],[0,60]],
                                     *[circle(x,y,3.2) for x in (5,75) for y in (5,55)]],1.6))
            with patch.object(page,"_choose",return_value=path):
                page.choose_model()
            self.wait()
            self.assertFalse(page.result.board.holes)
            self.assertTrue(page.entries["mount"].instate(["!disabled"]))
            self.assertTrue(page.entries["thick"].instate(["disabled"]))
            page.vars["mount"].set("3.2")
            self.assertIsNone(page.result)
            page.compute()
            self.wait()
            self.assertEqual(len(page.result.board.holes),4,page.status.cget("text"))
            path.write_bytes(path.read_bytes()[:-3])
            page.save(root/"result")
            self.wait()
            self.assertFalse((root/"result").exists())
            self.assertIn("变化",page.status.cget("text"))
            page.example("rect")
            self.wait()
            self.assertTrue(page.entries["mount"].instate(["disabled"]))

    def test_heat_alert_and_selected_component_do_not_hide_in_preview(self):
        self.root.deiconify()
        self.root.geometry("960x640+0+0")
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        for key,value in (("power","8"),("rise","12"),("flow","1")):
            page.vars[key].set(value)
        page.compute()
        self.wait()
        self.assertIn("风量不足",page.head.cget("text"))
        page.table.selection_set("1")
        page.repaint()
        self.until(lambda:bool(page.canvas.find_withtag("callout")))
        text=" ".join(page.canvas.itemcget(n,"text") for n in page.canvas.find_withtag("callout"))
        self.assertIn(page.result.board.items[1]["ref"],text)
        self.assertIn("原壳",text)
        self.assertIn("方案",text)
        page.vars["flow"].set("3")
        self.assertFalse(page.canvas.find_withtag("callout"))

    def test_exit_while_solving_finishes_the_application_even_after_back(self):
        self.app.home_retro.invoke()
        page=self.app.retro_page
        self.assertTrue(page.busy)
        page.close()
        self.app.close()
        self.app.close()
        self.assertTrue(page.cancel.is_set())
        self.wait()
        self.assertTrue(self.app._closing)
        self.assertIsNone(self.app.retro_page)

    def test_busy_back_returns_to_home_without_exiting_application(self):
        self.app.home_retro.invoke()
        page=self.app.retro_page
        self.assertTrue(page.busy)
        page.close()
        self.wait()
        self.assertIsNone(self.app.retro_page)
        self.assertFalse(self.app._closing)
        self.assertTrue(self.root.winfo_exists())

    def test_pending_exit_finishes_a_save_but_surfaces_write_failure(self):
        self.app.home_retro.invoke()
        self.wait()
        page=self.app.retro_page
        with TemporaryDirectory() as folder:
            place=Path(folder)/"方案"
            place.mkdir()
            (place/"keep.txt").write_text("original",encoding="utf8")
            page.save(place)
            self.app.close()
            self.wait()
            self.assertFalse(self.app._closing)
            self.assertIs(self.app.retro_page,page)
            self.assertEqual((place/"keep.txt").read_text("utf8"),"original")
            self.assertTrue(page.status.cget("text"))
            place=Path(folder)/"另存"
            page.save(place)
            self.app.close()
            self.assertFalse(page.cancel.is_set())
            self.wait()
            self.assertTrue((place/"换板报告.html").is_file())
            self.assertTrue((place/"retrofit.json").is_file())
            self.assertTrue(self.app._closing)
