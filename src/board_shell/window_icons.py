"""Load original ICO frames at Windows' requested pixel sizes; no raster edits."""
from __future__ import annotations

import ctypes
from pathlib import Path
import sys

APP_USER_MODEL_ID = "SheetmetalWorkbench.BoardShellCheck"
WM_SETICON, WM_GETICON = 0x0080, 0x007F
ICON_SMALL, ICON_BIG = 0, 1


def set_app_user_model_id():
    """Set this independent tool's stable taskbar identity before any Tk UI."""
    if sys.platform != "win32":
        return {"configured": False, "method": "not-windows"}
    try:
        function = ctypes.WinDLL("shell32", use_last_error=True).SetCurrentProcessExplicitAppUserModelID
        function.argtypes, function.restype = [ctypes.c_wchar_p], ctypes.c_long
        result = function(APP_USER_MODEL_ID)
        return {"configured": result == 0, "app_id": APP_USER_MODEL_ID, "hresult": int(result)}
    except (AttributeError, OSError) as error:
        return {"configured": False, "method": type(error).__name__}


def _user32():
    api = ctypes.WinDLL("user32", use_last_error=True)
    api.GetAncestor.argtypes, api.GetAncestor.restype = [ctypes.c_void_p, ctypes.c_uint], ctypes.c_void_p
    api.IsWindow.argtypes, api.IsWindow.restype = [ctypes.c_void_p], ctypes.c_bool
    api.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    api.LoadImageW.restype = ctypes.c_void_p
    api.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    api.SendMessageW.restype = ctypes.c_ssize_t
    api.DestroyIcon.argtypes, api.DestroyIcon.restype = [ctypes.c_void_p], ctypes.c_bool
    if hasattr(api, "GetDpiForWindow"):
        api.GetDpiForWindow.argtypes, api.GetDpiForWindow.restype = [ctypes.c_void_p], ctypes.c_uint
    if hasattr(api, "GetDpiForSystem"):
        api.GetDpiForSystem.argtypes, api.GetDpiForSystem.restype = [], ctypes.c_uint
    if hasattr(api, "GetSystemMetricsForDpi"):
        api.GetSystemMetricsForDpi.argtypes, api.GetSystemMetricsForDpi.restype = [ctypes.c_int, ctypes.c_uint], ctypes.c_int
    return api


def requested_icon_sizes(api, hwnd):
    """SM_CX/CYSMICON and SM_CX/CYICON, at the actual wrapper window's DPI."""
    dpi = api.GetDpiForWindow(hwnd) if hasattr(api, "GetDpiForWindow") else 0
    if not dpi:
        dpi = api.GetDpiForSystem() if hasattr(api, "GetDpiForSystem") else 96
    dpi = int(dpi or 96)
    sizes = []
    for x_metric, y_metric, base in ((49, 50, 16), (11, 12, 32)):
        width = api.GetSystemMetricsForDpi(x_metric, dpi) if hasattr(api, "GetSystemMetricsForDpi") else 0
        height = api.GetSystemMetricsForDpi(y_metric, dpi) if hasattr(api, "GetSystemMetricsForDpi") else 0
        sizes.append((int(width or round(base*dpi/96)), int(height or round(base*dpi/96))))
    return dpi, tuple(sizes)


class WindowIcons:
    """Own only these LoadImage handles, retaining them until root destruction.

    Tk's winfo_id is its client HWND. GA_ROOT follows parent windows to the
    decorated wrapper that owns the caption and taskbar icon. Never destroy a
    previous icon returned by WM_SETICON: it may still belong to Tcl/Tk.
    """
    def __init__(self, root, icon_path, api=None):
        self.root, self.icon_path = root, Path(icon_path).resolve()
        self.api = api if api is not None else _user32()
        self.hwnd, self.signature, self.handles, self.closed = 0, None, (), False
        self.record = {"applied": False, "scope": "native-window-icons-only", "source_name": self.icon_path.name}
        self._idle = root.after_idle(self.apply)
        root.bind("<Map>", self._mapped, add="+")
        root.bind("<Destroy>", self._destroyed, add="+")

    def _mapped(self, event):
        if event.widget is self.root:
            self.apply()

    def _destroyed(self, event):
        if event.widget is self.root:
            self.close()

    def apply(self):
        if self.closed:
            return
        api = self.api
        try:
            child = int(self.root.winfo_id())
            hwnd = int(api.GetAncestor(child, 2) or child)  # GA_ROOT, not owner.
            if not api.IsWindow(hwnd):
                raise OSError("Tk native wrapper is not ready")
            dpi, sizes = requested_icon_sizes(api, hwnd)
            signature = (hwnd, dpi, sizes)
            if signature == self.signature:
                handles = self.handles
            else:
                loaded = []
                try:
                    for width, height in sizes:
                        # IMAGE_ICON, LR_LOADFROMFILE; no shared/default-size cache.
                        handle = api.LoadImageW(None, str(self.icon_path), 1, width, height, 0x0010)
                        if not handle:
                            raise OSError("Cannot load the requested original ICO frame")
                        loaded.append(int(handle))
                except Exception:
                    for handle in loaded:
                        api.DestroyIcon(handle)
                    raise
                handles = tuple(loaded)
            old_handles, old_hwnd = self.handles, self.hwnd
            for kind, handle in enumerate(handles):
                api.SendMessageW(hwnd, WM_SETICON, kind, handle)
            observed = tuple(int(api.SendMessageW(hwnd, WM_GETICON, kind, 0) or 0) for kind in (ICON_SMALL, ICON_BIG))
            if observed != handles:
                # Do not free handles still associated with a native window.
                self.record = {"applied": False, "reason": "native-icon-readback-mismatch", "dpi": dpi}
            else:
                self.record = {"applied": True, "source_name": self.icon_path.name, "dpi": dpi,
                    "small_px": list(sizes[0]), "large_px": list(sizes[1]),
                    "client_hwnd": child, "wrapper_hwnd": hwnd, "wm_geticon_matches_loaded_handles": True}
            self.hwnd, self.signature, self.handles = hwnd, signature, handles
            if handles != old_handles:
                self._release(old_hwnd, old_handles)
        except (AttributeError, OSError, RuntimeError) as error:
            self.record = {"applied": False, "source_name": self.icon_path.name, "reason": type(error).__name__}

    def _release(self, hwnd, handles):
        for kind, handle in enumerate(handles):
            if hwnd and self.api.IsWindow(hwnd):
                if int(self.api.SendMessageW(hwnd, WM_GETICON, kind, 0) or 0) == handle:
                    self.api.SendMessageW(hwnd, WM_SETICON, kind, 0)
            self.api.DestroyIcon(handle)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self._idle is not None:
            try:
                self.root.after_cancel(self._idle)
            except Exception:
                pass
        self._release(self.hwnd, self.handles)
        self.handles = ()


def install_window_icons(root, icon_path):
    if sys.platform != "win32":
        return None
    try:
        binding = WindowIcons(root, icon_path)
        root._board_shell_native_icons = binding  # Keep HICONs alive with Tk.
        return binding
    except (AttributeError, OSError):
        return None  # The existing Tk iconbitmap remains a legacy fallback.
