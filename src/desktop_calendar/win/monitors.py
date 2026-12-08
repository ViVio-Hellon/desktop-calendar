"""モニター矩形と作業領域の取得。"""
from __future__ import annotations

import ctypes
import functools
import logging
import sys
import tkinter as tk

from ..core.geometry import Rect, fit_in_area

SPI_GETWORKAREA = 0x0030
MONITOR_DEFAULTTONEAREST = 0x2
DIALOG_OFFSET = 30

log = logging.getLogger(__name__)


def _screen_rect(root) -> Rect:
    return Rect(0, 0, root.winfo_screenwidth(), root.winfo_screenheight())


@functools.cache
def _api():
    from ctypes import wintypes

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC,
                                         ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                                      MONITORENUMPROC, wintypes.LPARAM]
    u.EnumDisplayMonitors.restype = wintypes.BOOL
    u.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
    u.GetMonitorInfoW.restype = wintypes.BOOL
    u.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                        wintypes.UINT]
    u.SystemParametersInfoW.restype = wintypes.BOOL
    u.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    u.MonitorFromPoint.restype = wintypes.HMONITOR
    return u, MONITORINFO, MONITORENUMPROC, wintypes.RECT


def _to_rect(r) -> Rect:
    return Rect(r.left, r.top, r.right, r.bottom)


def _win_monitors() -> tuple[list[Rect], Rect]:
    u, MONITORINFO, MONITORENUMPROC, RECT = _api()
    found: list[Rect] = []
    errors: list[BaseException] = []

    def callback(hmonitor, _hdc, _lprect, _lparam):
        try:
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if not u.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            found.append(_to_rect(info.rcMonitor))
        except BaseException as exc:  # コールバック外へ例外を出さない
            errors.append(exc)
            return False
        return True

    proc = MONITORENUMPROC(callback)  # 呼び出し中は参照を保持
    if not u.EnumDisplayMonitors(None, None, proc, 0) or errors or not found:
        raise OSError(f"EnumDisplayMonitors failed: {errors[:1]}")
    work = RECT()
    if not u.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(work), 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return found, _to_rect(work)


def get_monitors(root) -> tuple[list[Rect], Rect]:
    """(全モニターの矩形, 主モニターの作業領域)。取得できなければ画面サイズ1枚。"""
    if sys.platform == "win32":
        try:
            return _win_monitors()
        except Exception:
            log.warning("monitor enumeration failed; using screen size", exc_info=True)
    screen = _screen_rect(root)
    return [screen], screen


def _win_work_area_at(x: int, y: int) -> Rect:
    from ctypes import wintypes
    u, MONITORINFO, _proc, _rect = _api()
    hmonitor = u.MonitorFromPoint(wintypes.POINT(x, y), MONITOR_DEFAULTTONEAREST)
    if not hmonitor:
        raise OSError("MonitorFromPoint failed")
    info = MONITORINFO()
    info.cbSize = ctypes.sizeof(MONITORINFO)
    if not u.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return _to_rect(info.rcWork)


def work_area_at(root, x: int, y: int) -> Rect:
    """点 (x, y) があるモニター（無ければ最も近いもの）の作業領域。取れなければ画面サイズ。"""
    if sys.platform == "win32":
        try:
            return _win_work_area_at(x, y)
        except Exception:
            log.warning("could not get the monitor work area; using screen size", exc_info=True)
    return _screen_rect(root)


def dialog_origin(master, w: int, h: int) -> tuple[int, int]:
    """ダイアログ（幅 w・高さ h）の左上。本体の窓の少し右下で、本体のモニターの作業領域に収める。"""
    try:
        mx, my = master.winfo_rootx(), master.winfo_rooty()
        cx, cy = mx + master.winfo_width() // 2, my + master.winfo_height() // 2
        x, y = mx + DIALOG_OFFSET, my + DIALOG_OFFSET
    except tk.TclError:
        x = y = cx = cy = 50
    return fit_in_area(x, y, w, h, work_area_at(master, cx, cy))
