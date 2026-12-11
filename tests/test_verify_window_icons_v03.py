"""PID/hash guards and temporary-bitmap ownership; no native window queries."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('window_metadata_verifier',ROOT/'scripts/verify_window_icons_v03.py')
verifier=importlib.util.module_from_spec(spec);spec.loader.exec_module(verifier)


class FakeReader:
    def __init__(self,image,pid=77,wrong_size=False):self.path=image;self.pid=pid;self.wrong_size=wrong_size;self.calls=[]
    def owner(self,hwnd):self.calls.append(('owner',hwnd));return self.pid,88
    def image(self,pid):self.calls.append(('image',pid));return self.path
    def wrapper(self,hwnd):return 222
    def dpi(self,hwnd):return 144
    def expected_sizes(self,dpi):return ([24,24],[48,48])
    def icon(self,hwnd,kind):
        self.calls.append(('icon',hwnd,kind))
        size=16 if self.wrong_size else (24 if kind==0 else 48)
        return {'color_bitmap_px':[size,size],'bits_per_pixel':32,'planes':1}


class VerificationGuards(unittest.TestCase):
    def setUp(self):
        temporary=ROOT/'work/window-icon-verifier-tests';temporary.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=temporary)
        self.image=Path(self.temp.name)/'板壳校核.exe';self.image.write_bytes(b'not-executable unit-test fixture')
        self.digest=verifier.sha(self.image)
    def tearDown(self):self.temp.cleanup()
    def test_pid_mismatch_stops_before_image_or_icon_queries(self):
        reader=FakeReader(self.image,pid=99)
        with self.assertRaises(ValueError):verifier.verify(111,77,self.image,self.digest,reader)
        self.assertEqual(reader.calls,[('owner',111)])
    def test_executable_hash_mismatch_stops_before_icon_queries(self):
        reader=FakeReader(self.image)
        with self.assertRaises(ValueError):verifier.verify(111,77,self.image,'0'*64,reader)
        self.assertFalse(any(call[0]=='icon' for call in reader.calls))
    def test_expected_window_executable_and_exact_icon_sizes_are_required(self):
        reader=FakeReader(self.image)
        result=verifier.verify(111,77,self.image,self.digest,reader)
        self.assertTrue(result['passed']);self.assertEqual(result['wrapper_hwnd'],hex(222))
        self.assertEqual([row['color_bitmap_px'] for row in result['icons']],[[24,24],[48,48]])
        with self.assertRaises(ValueError):verifier.verify(111,77,self.image,self.digest,FakeReader(self.image,wrong_size=True))
    def test_getobject_failure_deletes_only_geticoninfo_bitmap_copies(self):
        class User:
            def GetIconInfo(self,hicon,output):
                self.hicon=hicon;output._obj.fIcon=True;output._obj.hbmColor=200;output._obj.hbmMask=201;return True
            def DestroyIcon(self,*args):raise AssertionError('Target process owns its HICON')
        class Gdi:
            def __init__(self):self.deleted=[]
            def GetObjectW(self,*args):return 0
            def DeleteObject(self,handle):self.deleted.append(handle);return True
        user,gdi=User(),Gdi()
        with self.assertRaises(ValueError):verifier.copied_bitmap_metadata(user,gdi,900)
        self.assertEqual(set(gdi.deleted),{200,201});self.assertNotIn(900,gdi.deleted)


if __name__=='__main__':unittest.main()
