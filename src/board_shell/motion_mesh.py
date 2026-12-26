"""Decode only the selected, already validated trial STL on a preview worker."""
from __future__ import annotations


import math
import struct
import sys

from .ui_mesh import PreviewCancelled


class MotionMesh:
    def __init__(self,raw):
        self.raw=raw
        self._triangles=None
        self._display=None
        self._disabled=sys.platform!="win32" or not (84+50*800<=len(raw)<=84+50*240000)

    def full(self):
        if self._triangles is None:
            from .tray import _decoded
            self._triangles=_decoded(self.raw)
        return self._triangles

    def _prepare(self,cancelled):
        data=bytearray()
        pack=struct.Struct("<18f").pack
        lo=[math.inf]*3
        hi=[-math.inf]*3
        from .stl import _cross3
        for index,row in enumerate(struct.iter_unpack("<12fH",memoryview(self.raw)[84:])):
            if index%256==0 and cancelled.is_set():
                raise PreviewCancelled()
            a,b,d=row[3:6],row[6:9],row[9:12]
            for k in range(3):
                lo[k]=min(lo[k],a[k],b[k],d[k])
                hi[k]=max(hi[k],a[k],b[k],d[k])
            nx,ny,nz=_cross3(a,b,d)
            length=math.hypot(nx,ny,nz)
            if length:
                n=(nx/length,ny/length,nz/length)
                data.extend(pack(*n,*a,*n,*b,*n,*d))
        return bytes(data),(*lo,*hi)

    def fast(self,w,h,padding,yaw,pitch,zoom,cancelled,offset=(0.,0.)):
        """A missing bitmap capability never blocks the full software path."""
        if self._disabled:
            return None
        try:
            from .win_bitmap import render
            if self._display is None:
                self._display=self._prepare(cancelled)
            if cancelled.is_set():
                raise PreviewCancelled()
            return render(*self._display,w,h,padding,yaw,pitch,zoom,offset)
        except (ImportError,OSError,ValueError,AttributeError,OverflowError,struct.error):
            self._disabled=True
            return None
