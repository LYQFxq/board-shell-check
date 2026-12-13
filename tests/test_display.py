"""DPI/display sizing checks; no native apps, visible windows or EDA."""
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))
from board_shell.display import calculate_display_layout


class DisplayLayoutTests(unittest.TestCase):
    def test_standard_scaling_keeps_fonts_and_content_at_the_same_scale(self):
        for percentage in (100, 125, 150, 200):
            with self.subTest(percentage=percentage):
                scale=percentage/100
                layout=calculate_display_layout(4096, 2160, 96*scale)
                self.assertAlmostEqual(layout["scale"],scale)
                self.assertEqual(layout["width"],round(1360*scale))
                self.assertEqual(layout["height"],round(860*scale))
                # A 10-point text and a 34-design-pixel row share the scale.
                self.assertAlmostEqual(10*layout["tk_scaling"]/(34*layout["scale"]),10*96/72/34)

    def test_small_screens_never_force_an_offscreen_minimum(self):
        for width,height,dpi in ((1920,1040,144),(1366,728,144),(1280,680,192),(800,560,120)):
            with self.subTest(screen=(width,height,dpi)):
                layout=calculate_display_layout(width,height,dpi,left=120,top=30)
                self.assertLessEqual(layout["width"],layout["available_width"])
                self.assertLessEqual(layout["height"],layout["available_height"])
                self.assertLessEqual(layout["min_width"],layout["width"])
                self.assertLessEqual(layout["min_height"],layout["height"])
                self.assertLessEqual(layout["left"]+layout["width"],120+width)
                self.assertLessEqual(layout["top"]+layout["height"],30+height)
                self.assertLessEqual(layout["scale"],dpi/96)
                self.assertGreater(layout["scale"],0)

    def test_negative_monitor_origin_is_retained(self):
        layout=calculate_display_layout(1920,1040,96,left=-1920,top=-1080)
        self.assertIn("-",layout["geometry"])
        self.assertGreaterEqual(layout["left"],-1920)
        self.assertGreaterEqual(layout["top"],-1080)

    def test_invalid_display_values_are_rejected(self):
        for values in ((0,900,96),(1000,-1,96),(1000,900,0),(True,900,96),(1000,900,float('nan'))):
            with self.subTest(values=values),self.assertRaises(ValueError):
                calculate_display_layout(*values)

    def test_restore_offscreen_size_keeps_footer_and_title_in_work_area(self):
        from board_shell.display import fit_geometry
        area = dict(left=0,top=0,width=1920,height=1040,dpi=96)
        self.assertEqual(fit_geometry('1360x860+264+688',area,(1120,760)), '1360x860+264+116')
        self.assertEqual(fit_geometry('1360x860+240+60',area,(1120,760)), '1360x860+240+60')
        self.assertEqual(fit_geometry('1360x860+-160+-500',area,(1120,760)), '1360x860+0+0')

    def test_restore_clamps_oversize_and_respects_taskbar_offset(self):
        from board_shell.display import fit_geometry
        area = dict(left=72,top=35,width=1366,height=780,dpi=120)
        self.assertEqual(fit_geometry('1900x1010+108+762',area,(900,600)), '1326x700+72+35')
        self.assertEqual(fit_geometry('1x1+0+0',area,(900,600)), '900x600+72+35')

    def test_restore_respects_second_monitor_absolute_origin(self):
        from board_shell.display import fit_geometry
        area = dict(left=-1600,top=-300,width=1600,height=1000,dpi=96)
        self.assertEqual(fit_geometry('1360x860+-1500+-245',area,(1120,760)), '1360x860+-1500+-245')
        self.assertEqual(fit_geometry('1360x860+50+200',area,(1120,760)), '1360x860+-1392+-224')

    def test_windows_manifest_declares_system_awareness(self):
        root=ET.parse(ROOT/"assets/BoardShell.manifest").getroot()
        self.assertEqual(root.find('.//{http://schemas.microsoft.com/SMI/2005/WindowsSettings}dpiAware').text,'true')
        self.assertEqual(root.find('.//{http://schemas.microsoft.com/SMI/2016/WindowsSettings}dpiAwareness').text,'system')


if __name__ == "__main__": unittest.main()
