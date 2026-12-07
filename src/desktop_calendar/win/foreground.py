"""Tk の窓を前面に出す（Windows のみ）。"""
from __future__ import annotations

import ctypes
import functools
import logging
import sys

SW_RESTORE = 9

log = logging.getLogger(__name__)


@functools.cache
def _user32():
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetParent.argtypes = [wintypes.HWND]
    u.GetParent.restype = wintypes.HWND
    u.IsIconic.argtypes = [wintypes.HWND]
    u.IsIconic.restype = wintypes.BOOL
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.ShowWindow.restype = wintypes.BOOL
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.SetForegroundWindow.restype = wintypes.BOOL
    return u


def bring_to_front(root) -> None:
    """最小化されていれば戻し、前面に出す。失敗はログのみ。Windows 以外では何もしない。"""
    if sys.platform != "win32":
        return
    try:
        u = _user32()
        wid = root.winfo_id()
        hwnd = u.GetParent(wid) or wid  # Tk のトップレベルは wrapper 窓の子
        if u.IsIconic(hwnd):
            u.ShowWindow(hwnd, SW_RESTORE)
        u.SetForegroundWindow(hwnd)
    except Exception:
        log.exception("bring_to_front failed")
