"""Consistent left navigation, stable controls and focus on real Tk pages."""
from pathlib import Path
import tkinter as tk
import time
import unittest

from board_shell.ui import App
from board_shell.ui_cohousing import open_study
from board_shell.ui_print import open_print
from board_shell.ui_layout import open_layout

ROOT=Path(__file__).resolve().parents[1]


class NavigationTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        self.root.withdraw()
        self.app=App(self.root,ROOT)
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.update_idletasks)
        self.dimensions=None

    def wait(self,w):
        end=time.monotonic()+70
        while w.busy and time.monotonic()<end:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(w.busy)
        self.root.update()

    def nav(self,w):
        link=w.back_button
        self.assertEqual(link.master.pack_slaves()[0],link)
        self.assertEqual(link.pack_info()["side"],"left")
        self.assertEqual(link.cget("text"),"返回")
        self.assertTrue(link.cget("image"))
        measure=(link.winfo_reqwidth(),link.winfo_reqheight(),str(link.master.cget("padding")))
        self.dimensions=self.dimensions or measure
        self.assertEqual(measure,self.dimensions)
        link.invoke()
        self.root.update()

    def test_navigation_is_always_the_first_control_in_the_same_slot(self):
        joint=open_study(self.app,visible=True)
        self.nav(joint)
        p=open_print(self.app)
        self.wait(p)
        self.nav(p)
        w=open_layout(self.app)
        self.wait(w)
        self.nav(w)

    def test_icons_are_antialiased_at_native_size_and_menu_keeps_commands(self):
        from board_shell.ui_icons import PATHS,icon,mask
        from board_shell.ui_theme import INK
        for name in PATHS:
            for size in (16,24,32):
                data=mask(name,size)
                self.assertEqual(len(data),size*size)
                self.assertTrue(any(0<a<255 for a in data),name)
                self.assertTrue(any(a>150 for a in data),name)
        img=icon(self.root,"open",INK,24)
        self.assertIs(img,icon(self.root,"open",INK,24))
        self.assertEqual((img.width(),img.height()),(24,24))
        w=open_layout(self.app,sample="empty")
        self.wait(w)
        self.assertEqual(str(w.example_menu.cget("menu")),str(w.examples))
        self.assertEqual([w.examples.entrycget(i,"label") for i in range(w.examples.index("end")+1)],
                         ["共壳风扇","三面共壳","散热案例","七件示例"])
        self.assertEqual(str(w.inputs["u"].cget("justify")),"right")
        self.assertTrue(w.project_open.cget("image"))
        self.assertEqual(str(w.table.column("id","anchor")),"w")
        self.assertEqual(str(w.results.column("gap","anchor")),"e")
        w.close()

    def test_selected_mode_has_the_same_size_and_rapid_switches_keep_last_choice(self):
        p=open_print(self.app)
        self.wait(p)
        buttons=[x for x in p.controls if x.winfo_class()=="TButton"]
        dims=lambda:{b:(b.winfo_reqwidth(),b.winfo_reqheight()) for b in buttons if b.cget("text") in ("框选原件","选孔骨架","XY","XZ","YZ","双图","试件","原件")}
        before=dims()
        self.assertTrue(before)
        p.change_mode("crop")
        p.change_view("YZ")
        p.change_view("XZ")
        self.root.update()
        self.assertEqual(before,dims())
        self.assertEqual(p.view,"XZ")
        p.close()
