"""Native icon selection/lifetime contract checks; no GUI or raster editing."""
from pathlib import Path
import struct
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from board_shell.window_icons import WindowIcons, requested_icon_sizes, WM_GETICON, WM_SETICON


class FakeRoot:
    def __init__(self): self.bindings={};self.cancelled=[]
    def winfo_id(self): return 101
    def after_idle(self,callback): self.idle=callback;return "test-idle"
    def after_cancel(self,value): self.cancelled.append(value)
    def bind(self,event,callback,add): self.bindings[event]=callback


class FakeWindows:
    def __init__(self,dpi=144,fail_second=False):
        self.dpi=dpi;self.fail_second=fail_second;self.loads=[];self.destroyed=[];self.icons={};self.messages=[]
    def GetAncestor(self,hwnd,flags):
        assert hwnd==101 and flags==2
        return 999
    def IsWindow(self,hwnd): return hwnd in (101,999)
    def GetDpiForWindow(self,hwnd):
        assert hwnd==999
        return self.dpi
    def GetSystemMetricsForDpi(self,index,dpi): return round((16 if index in (49,50) else 32)*dpi/96)
    def LoadImageW(self,instance,path,kind,width,height,flags):
        self.loads.append((instance,path,kind,width,height,flags))
        return 0 if self.fail_second and len(self.loads)==2 else 1000+len(self.loads)
    def SendMessageW(self,hwnd,message,kind,value):
        self.messages.append((hwnd,message,kind,value))
        if message==WM_SETICON:
            previous=self.icons.get((hwnd,kind),800+kind)
            self.icons[hwnd,kind]=value
            return previous  # Foreign/Tk-owned handles must never be freed.
        assert message==WM_GETICON
        return self.icons.get((hwnd,kind),0)
    def DestroyIcon(self,handle): self.destroyed.append(handle);return True


class WindowIconTests(unittest.TestCase):
    def test_original_brand_ico_contains_all_nine_frames(self):
        data=(ROOT/"assets/workbench.ico").read_bytes()
        reserved,kind,count=struct.unpack_from('<HHH',data)
        self.assertEqual((reserved,kind,count),(0,1,9))
        sizes=[]
        for index in range(count):
            w,h=struct.unpack_from('<BB',data,6+16*index)
            sizes.append((w or 256,h or 256))
        self.assertEqual(sizes,[(size,size) for size in (16,20,24,32,40,48,64,128,256)])

    def test_icon_pixels_follow_window_dpi_not_a_fixed_16_pixel_default(self):
        for dpi,small,big in ((96,16,32),(120,20,40),(144,24,48),(192,32,64)):
            with self.subTest(dpi=dpi):
                self.assertEqual(requested_icon_sizes(FakeWindows(dpi),999),(dpi,((small,small),(big,big))))

    def test_icons_are_associated_with_wrapper_and_retained_until_destroy(self):
        root,api=FakeRoot(),FakeWindows()
        binding=WindowIcons(root,ROOT/"assets/workbench.ico",api)
        binding.apply()
        self.assertEqual([load[3:5] for load in api.loads],[(24,24),(48,48)])
        self.assertTrue(all(load[0] is None and load[2]==1 and load[5]==0x10 for load in api.loads))
        self.assertEqual(binding.handles,(1001,1002))
        self.assertEqual(api.destroyed,[])
        self.assertTrue(binding.record["wm_geticon_matches_loaded_handles"])
        self.assertTrue(all(message[0]==999 for message in api.messages))
        binding.apply()
        self.assertEqual(len(api.loads),2)  # Map repeats cannot leak new handles.
        binding.close();binding.close()
        self.assertEqual(api.destroyed,[1001,1002])
        self.assertNotIn(800,api.destroyed)
        self.assertNotIn(801,api.destroyed)
        self.assertEqual(api.icons[(999,0)],0)
        self.assertEqual(api.icons[(999,1)],0)

    def test_partial_load_failure_releases_only_the_new_owned_handle(self):
        api=FakeWindows(fail_second=True)
        binding=WindowIcons(FakeRoot(),ROOT/"assets/workbench.ico",api)
        binding.apply()
        self.assertFalse(binding.record["applied"])
        self.assertEqual(api.destroyed,[1001])
        self.assertEqual(api.messages,[])

    def test_dpi_change_replaces_both_icons_before_releasing_old_owned_handles(self):
        api=FakeWindows();binding=WindowIcons(FakeRoot(),ROOT/"assets/workbench.ico",api)
        binding.apply();api.dpi=192;binding.apply()
        self.assertEqual(binding.handles,(1003,1004))
        self.assertEqual(api.destroyed,[1001,1002])
        self.assertEqual(api.icons[(999,0)],1003)
        self.assertEqual(api.icons[(999,1)],1004)
        binding.close()


if __name__=="__main__":unittest.main()
