"""Tk を使わないエラー表示（Windows 標準の MessageBoxW）。

Tk の部品が欠けているなど、Tk で画面を出せないときの最後の知らせ方。
"""
from __future__ import annotations

import ctypes
import functools
import sys

MB_OK = 0x00000000
MB_ICONERROR = 0x00000010
MB_SETFOREGROUND = 0x00010000


@functools.cache
def _user32():
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    u.MessageBoxW.restype = ctypes.c_int
    return u


def native_error_box(title: str, message: str) -> bool:
    """エラーの画面を出して、閉じられるまで待つ。出せたら True。Windows 以外では何もせず False。"""
    if sys.platform != "win32":
        return False
    return _user32().MessageBoxW(None, message, title,
                                 MB_OK | MB_ICONERROR | MB_SETFOREGROUND) != 0
