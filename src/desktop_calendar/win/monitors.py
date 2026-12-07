"""モニター矩形と主モニターの作業領域の取得。"""
from __future__ import annotations

import ctypes
import functools
import logging
import sys

from ..core.geometry import Rect

SPI_GETWORKAREA = 0x0030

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
