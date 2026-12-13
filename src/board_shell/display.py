"""Windows DPI setup and screen-bound desktop sizing; no geometry-engine code.

The frozen manifest chooses system awareness. Source launches use the same
awareness before Tk creates an HWND. All font and fixed-pixel sizing then share
one scale, so Windows need not enlarge a low-resolution bitmap of the window.
This version does not promise live per-monitor DPI changes while dragging.
"""
from __future__ import annotations

import ctypes
import math
import re
import sys


def enable_system_dpi_awareness():
    """Call before tk.Tk(); preserve an awareness already set by a manifest."""
    if sys.platform != "win32":
        return {"configured": False, "method": "not-windows"}
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        context = user32.GetThreadDpiAwarenessContext
        context.argtypes, context.restype = [], ctypes.c_void_p
        awareness = user32.GetAwarenessFromDpiAwarenessContext
        awareness.argtypes, awareness.restype = [ctypes.c_void_p], ctypes.c_int
        current = awareness(context())
        if current in (1, 2):
            return {"configured": True, "method": "manifest-or-existing", "awareness": current}
    except AttributeError:
        pass
    try:
        set_context = user32.SetProcessDpiAwarenessContext
        set_context.argtypes, set_context.restype = [ctypes.c_void_p], ctypes.c_bool
        if set_context(ctypes.c_void_p(-2)):  # DPI_AWARENESS_CONTEXT_SYSTEM_AWARE
            return {"configured": True, "method": "SetProcessDpiAwarenessContext", "awareness": 1}
        if ctypes.get_last_error() == 5:  # Default already fixed by the host.
            return {"configured": False, "method": "existing-context-locked"}
    except AttributeError:
        pass
    legacy = user32.SetProcessDPIAware
    legacy.argtypes, legacy.restype = [], ctypes.c_bool
    configured = bool(legacy())
    return {"configured": configured, "method": "SetProcessDPIAware", "awareness": 1 if configured else None}


def display_metrics(fallback_screen=(1360, 900)):
    """Read the primary work area in aware-process pixels, without creating UI."""
    result = {"left": 0, "top": 0, "width": int(fallback_screen[0]),
              "height": int(fallback_screen[1]), "dpi": 96.0}
    if sys.platform != "win32":
        return result
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    class Rect(ctypes.Structure):
        _fields_ = [(name, ctypes.c_long) for name in ("left", "top", "right", "bottom")]
    rect = Rect()
    area = user32.SystemParametersInfoW
    area.argtypes, area.restype = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint], ctypes.c_bool
    if area(0x0030, 0, ctypes.byref(rect), 0):  # SPI_GETWORKAREA
        result.update(left=rect.left, top=rect.top, width=rect.right-rect.left, height=rect.bottom-rect.top)
    try:
        get_dpi = user32.GetDpiForSystem
        get_dpi.argtypes, get_dpi.restype = [], ctypes.c_uint
        dpi = get_dpi()
        if dpi > 0:
            result["dpi"] = float(dpi)
    except AttributeError:
        get_dc, release = user32.GetDC, user32.ReleaseDC
        get_dc.argtypes, get_dc.restype = [ctypes.c_void_p], ctypes.c_void_p
        release.argtypes, release.restype = [ctypes.c_void_p, ctypes.c_void_p], ctypes.c_int
        dc = get_dc(None)
        if dc:
            try:
                caps = ctypes.WinDLL("gdi32").GetDeviceCaps
                caps.argtypes, caps.restype = [ctypes.c_void_p, ctypes.c_int], ctypes.c_int
                result["dpi"] = float(caps(dc, 88) or 96)
            finally:
                release(None, dc)
    return result


def calculate_display_layout(work_width, work_height, dpi=96, left=0, top=0):
    """Fit the original content proportions inside a physical desktop work area.

    On a smaller screen, cap font/pixel scaling together instead of leaving
    150%-sized fonts in a 100%-sized fixed sidebar. Reserve room for native frame
    and title bar; never impose a minimum window larger than the work area.
    """
    values = (work_width, work_height, dpi, left, top)
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) for value in values):
        raise ValueError("Display dimensions and DPI must be finite numbers")
    if work_width < 240 or work_height < 240 or dpi <= 0:
        raise ValueError("Display work area or DPI is invalid")
    system_scale = dpi / 96
    reserve_x, reserve_y = min(work_width/4, 32*system_scale), min(work_height/4, 64*system_scale)
    available_w, available_h = int(work_width-reserve_x), int(work_height-reserve_y)
    scale = min(system_scale, available_w/1120, available_h/760)
    px = lambda value: max(1, round(value*scale))
    width, height = min(px(1360), available_w), min(px(860), available_h)
    min_width, min_height = min(px(1120), width), min(px(760), height)
    x = round(left+(work_width-width)/2)
    y = round(top+max(0, (work_height-height-reserve_y)/2))
    return {"scale": scale, "system_scale": system_scale, "tk_scaling": 96*scale/72,
            "width": width, "height": height, "min_width": min_width, "min_height": min_height,
            "left": x, "top": y, "available_width": available_w, "available_height": available_h,
            "geometry": f"{width}x{height}{x:+d}{y:+d}"}


def monitor_area(root):
    """Use the work area of the current app window when switching layouts."""
    area = display_metrics((root.winfo_screenwidth(), root.winfo_screenheight()))
    if sys.platform != "win32" or not root.winfo_ismapped():
        return area
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    which = user32.MonitorFromWindow
    which.argtypes, which.restype = [wintypes.HWND, wintypes.DWORD], ctypes.c_void_p
    info = user32.GetMonitorInfoW
    info.argtypes, info.restype = [ctypes.c_void_p, ctypes.POINTER(MonitorInfo)], wintypes.BOOL
    handle = which(root.winfo_id(), 2)  # MONITOR_DEFAULTTONEAREST
    m = MonitorInfo()
    m.cbSize = ctypes.sizeof(m)
    if handle and info(handle, ctypes.byref(m)):
        r = m.rcWork
        if r.right-r.left >= 240 and r.bottom-r.top >= 240:
            area.update(left=r.left, top=r.top, width=r.right-r.left, height=r.bottom-r.top)
    return area


def fit_geometry(saved, area, minimum):
    """Restore an in-bounds size and location, including negative desktop origins.

    Tk's '+-N' is an absolute coordinate to the left of the primary screen.
    Plain '-N' is a distance from the far edge. Keep title and footer visible.
    """
    d = calculate_display_layout(area["width"], area["height"], area["dpi"], area["left"], area["top"])
    match = re.fullmatch(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)", saved)
    if not match:
        return d["geometry"]
    def axis(index, start, room, size, origin):
        extent = min(room, max(minimum[index], int(size)))
        value = int(origin[1:])
        if origin.startswith("-"):
            value = start + room - extent - value
        return extent, min(max(value,start), start + room - extent)
    w,h,x,y = match.groups()
    w,x = axis(0,area["left"],d["available_width"],w,x)
    h,y = axis(1,area["top"],d["available_height"],h,y)
    return f"{w}x{h}+{x}+{y}"


def configure_tk_display(root):
    metrics = display_metrics((root.winfo_screenwidth(), root.winfo_screenheight()))
    layout = calculate_display_layout(metrics["width"], metrics["height"], metrics["dpi"], metrics["left"], metrics["top"])
    root.tk.call("tk", "scaling", layout["tk_scaling"])
    root.geometry(layout["geometry"])
    root.minsize(layout["min_width"], layout["min_height"])
    return {**metrics, **layout}


def scale_widget_spacing(root, scale):
    """Scale pixel spacing once after initial construction; never character widths.

    Tk scales point fonts but treats pack/grid/frame padding as literal pixels.
    Applying the same scale keeps the compact layout usable on smaller screens.
    """
    def spacing(widget, value):
        items = value if isinstance(value, (tuple, list)) else widget.tk.splitlist(str(value))
        return tuple(round(float(str(item))*scale) for item in items)
    for widget in root.winfo_children():
        if widget.winfo_class() == "TFrame":
            value = widget.cget("padding")
            if value:
                widget.configure(padding=tuple(round(float(str(item))*scale) for item in value))
        manager = widget.winfo_manager()
        if manager in ("pack", "grid"):
            info = widget.pack_info() if manager == "pack" else widget.grid_info()
            updates = {key:spacing(widget, info[key]) for key in ("padx", "pady", "ipadx", "ipady") if key in info}
            if updates:
                (widget.pack_configure if manager == "pack" else widget.grid_configure)(**updates)
        scale_widget_spacing(widget, scale)
