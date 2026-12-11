"""Read native icon metadata for an explicitly identified local tool window.

No launching, clicking, screenshots, raster extraction, WM_SETICON or HICON
destruction. PID and process executable path/hash must match before WM_GETICON.
GetIconInfo's temporary bitmap copies alone are released with DeleteObject.
"""
from __future__ import annotations
import argparse
import ctypes
from ctypes import wintypes as W
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
VERSION="0.3.1"


def require(condition,message):
    if not condition:raise ValueError(message)


def sha(path):
    digest=hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda:stream.read(1024*1024),b""):digest.update(block)
    return digest.hexdigest()


class IconInfo(ctypes.Structure):
    _fields_=[("fIcon",W.BOOL),("xHotspot",W.DWORD),("yHotspot",W.DWORD),
              ("hbmMask",W.HBITMAP),("hbmColor",W.HBITMAP)]


class Bitmap(ctypes.Structure):
    _fields_=[("bmType",W.LONG),("bmWidth",W.LONG),("bmHeight",W.LONG),("bmWidthBytes",W.LONG),
              ("bmPlanes",W.WORD),("bmBitsPixel",W.WORD),("bmBits",ctypes.c_void_p)]


def copied_bitmap_metadata(user32,gdi32,hicon):
    """The input HICON belongs to the inspected process and is never freed."""
    info=IconInfo()
    try:
        require(user32.GetIconInfo(hicon,ctypes.byref(info)),"GetIconInfo failed")
        require(info.fIcon and info.hbmColor,"Expected a color icon, not a cursor or monochrome fallback")
        bitmap=Bitmap()
        require(gdi32.GetObjectW(info.hbmColor,ctypes.sizeof(bitmap),ctypes.byref(bitmap)),"GetObjectW failed")
        require(bitmap.bmWidth>0 and bitmap.bmHeight!=0,"Native icon has invalid dimensions")
        return {"color_bitmap_px":[int(bitmap.bmWidth),abs(int(bitmap.bmHeight))],
                "bits_per_pixel":int(bitmap.bmBitsPixel),"planes":int(bitmap.bmPlanes)}
    finally:
        # GetIconInfo creates these copies. Never call DestroyIcon(hicon).
        for handle in {info.hbmMask,info.hbmColor}-{None,0}:
            gdi32.DeleteObject(handle)


class NativeReader:
    def __init__(self):
        require(sys.platform=="win32","Native icon metadata verification requires Windows")
        self.user32=ctypes.WinDLL("user32",use_last_error=True)
        self.gdi32=ctypes.WinDLL("gdi32",use_last_error=True)
        self.kernel32=ctypes.WinDLL("kernel32",use_last_error=True)
        declarations=(
            (self.user32,"GetWindowThreadProcessId",[W.HWND,ctypes.POINTER(W.DWORD)],W.DWORD),
            (self.user32,"GetAncestor",[W.HWND,W.UINT],W.HWND),
            (self.user32,"GetDpiForWindow",[W.HWND],W.UINT),
            (self.user32,"GetSystemMetricsForDpi",[ctypes.c_int,W.UINT],ctypes.c_int),
            (self.user32,"SendMessageTimeoutW",[W.HWND,W.UINT,ctypes.c_size_t,ctypes.c_ssize_t,W.UINT,W.UINT,ctypes.POINTER(ctypes.c_size_t)],ctypes.c_ssize_t),
            (self.user32,"GetIconInfo",[W.HICON,ctypes.POINTER(IconInfo)],W.BOOL),
            (self.gdi32,"GetObjectW",[W.HANDLE,ctypes.c_int,ctypes.c_void_p],ctypes.c_int),
            (self.gdi32,"DeleteObject",[W.HANDLE],W.BOOL),
            (self.kernel32,"OpenProcess",[W.DWORD,W.BOOL,W.DWORD],W.HANDLE),
            (self.kernel32,"QueryFullProcessImageNameW",[W.HANDLE,W.DWORD,W.LPWSTR,ctypes.POINTER(W.DWORD)],W.BOOL),
            (self.kernel32,"CloseHandle",[W.HANDLE],W.BOOL))
        for library,name,arguments,result in declarations:
            function=getattr(library,name);function.argtypes,function.restype=arguments,result

    def owner(self,hwnd):
        process=W.DWORD()
        thread=self.user32.GetWindowThreadProcessId(hwnd,ctypes.byref(process))
        require(thread and process.value,"Window is unavailable in this process/session")
        return int(process.value),int(thread)

    def image(self,pid):
        handle=self.kernel32.OpenProcess(0x1000,False,pid)  # QUERY_LIMITED_INFORMATION only.
        require(handle,"Cannot query the explicitly expected process image")
        try:
            size=W.DWORD(32768);buffer=ctypes.create_unicode_buffer(size.value)
            require(self.kernel32.QueryFullProcessImageNameW(handle,0,buffer,ctypes.byref(size)),"Process image query failed")
            return Path(buffer.value)
        finally:self.kernel32.CloseHandle(handle)

    def wrapper(self,hwnd):return int(self.user32.GetAncestor(hwnd,2) or hwnd)
    def dpi(self,hwnd):return int(self.user32.GetDpiForWindow(hwnd))
    def expected_sizes(self,dpi):
        values=[int(self.user32.GetSystemMetricsForDpi(metric,dpi)) for metric in (49,50,11,12)]
        require(all(value>0 for value in values),"Windows icon metrics unavailable")
        return (values[:2],values[2:])
    def icon(self,hwnd,kind):
        result=ctypes.c_size_t()
        require(self.user32.SendMessageTimeoutW(hwnd,0x007F,kind,0,0x0002,5000,ctypes.byref(result)),"WM_GETICON timed out or failed")
        handle=result.value  # WM_GETICON, read only, with a bounded wait.
        require(handle,"Expected native window icon is missing")
        return copied_bitmap_metadata(self.user32,self.gdi32,handle)


def verify(hwnd,pid,exe,expected_sha256,reader):
    require(hwnd>0 and pid>0,"An explicit positive HWND and PID are required")
    exe=Path(exe).resolve()
    require(exe.name in {"板壳校核.exe","BoardShellCLI.exe"},"Expected the independent tool executable")
    require(bool(re.fullmatch(r"[0-9a-fA-F]{64}",expected_sha256)),"Expected an explicit SHA256")
    actual_pid,thread=reader.owner(hwnd)
    require(actual_pid==pid,"Window PID differs from the explicitly expected PID; no icon was queried")
    image=reader.image(pid).resolve()
    require(os.path.normcase(str(image))==os.path.normcase(str(exe)),"Process image differs from the expected tool path; no icon was queried")
    digest=sha(image)
    require(digest==expected_sha256.lower(),"Process executable SHA256 differs; no icon was queried")
    wrapper=reader.wrapper(hwnd)
    require(reader.owner(wrapper)[0]==pid,"Wrapper PID differs; no icon was queried")
    dpi=reader.dpi(wrapper);require(dpi>0,"Window DPI unavailable")
    expected=reader.expected_sizes(dpi)
    rows=[]
    for kind,name,size in ((0,"small",expected[0]),(1,"large",expected[1])):
        require(reader.owner(wrapper)[0]==pid,"Window owner changed before icon query")
        metadata=reader.icon(wrapper,kind)
        rows.append({"kind":name,"expected_px":list(size),**metadata,"matches_dpi_metrics":metadata["color_bitmap_px"]==list(size)})
    require(reader.owner(wrapper)[0]==pid and sha(image)==digest,"Window/process input changed during metadata verification")
    require(all(row["matches_dpi_metrics"] for row in rows),"Actual icon color bitmap dimensions do not match window DPI metrics")
    return {"passed":True,"expected_pid":pid,"actual_pid":actual_pid,"thread_id":thread,
            "input_hwnd":hex(hwnd),"wrapper_hwnd":hex(wrapper),"executable_name":exe.name,
            "executable_sha256":digest,"process_path_matches_expected":True,"dpi":dpi,"icons":rows,
            "window_owner_and_executable_unchanged":True}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hwnd",type=lambda value:int(value,0),required=True,help="Known HWND, decimal or 0x hexadecimal")
    parser.add_argument("--pid",type=int,required=True)
    parser.add_argument("--exe",type=Path,required=True,help="Expected exact local executable path")
    parser.add_argument("--exe-sha256",required=True)
    parser.add_argument("--output",type=Path,default=ROOT/"evidence/v0.3-icon-window-verification.json")
    args=parser.parse_args()
    record={"schema":"board-shell-window-icon-metadata/1","version":VERSION,"passed":False,
            "checked_local":datetime.now().astimezone().isoformat(timespec="seconds"),
            "scope":"Read-only native window/process/icon metadata, not screenshot or visual clarity acceptance",
            "window_launched_or_clicked":False,"hicon_destroyed":False,"bitmap_pixel_data_extracted":False}
    try:
        record.update(verify(args.hwnd,args.pid,args.exe,args.exe_sha256,NativeReader()))
    except (ValueError,OSError,AttributeError) as error:
        record.update(error_type=type(error).__name__,error=str(error))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(record,ensure_ascii=False,indent=2))
    return 0 if record["passed"] else 1


if __name__=="__main__":raise SystemExit(main())
