"""多重起動防止（名前付きミューテックス）。Windows 以外では常に起動を許可する。"""
from __future__ import annotations

import ctypes
import functools
import logging
import sys

MUTEX_NAME = "Local\\DesktopCalendar_SingleInstance"
TRAY_CLASS = "DesktopCalendarTrayWnd"
WM_APP_SHOW = 0x8001  # WM_APP + 1: 既存インスタンスに「表示して」と頼む
ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED = 5
ASFW_ANY = 0xFFFFFFFF  # (DWORD)-1: どのプロセスにも前面化を許す

log = logging.getLogger(__name__)


@functools.cache
def _kernel32():
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    return k


@functools.cache
def _user32():
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.FindWindowW.restype = wintypes.HWND
    u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    u.PostMessageW.restype = wintypes.BOOL
    u.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
    u.AllowSetForegroundWindow.restype = wintypes.BOOL
    return u


class SingleInstance:
    def __init__(self, *, mutex_name: str = MUTEX_NAME, tray_class: str = TRAY_CLASS) -> None:
        # 名前はテストで実アプリと重ならないよう差し替えられる（既定は実アプリの名前）
        self.mutex_name = mutex_name
        self.tray_class = tray_class
        self._handle: int | None = None

    def acquire(self) -> bool:
        """最初のインスタンスなら True。既に起動中なら False。"""
        if sys.platform != "win32":
            return True
        if self._handle:
            return True
        k = _kernel32()
        handle = k.CreateMutexW(None, False, self.mutex_name)
        err = ctypes.get_last_error()
        if not handle:
            if err == ERROR_ACCESS_DENIED:
                # 別の権限（管理者など）で動く既存インスタンスが持っている
                return False
            # 判定できないときは起動を妨げない
            log.warning("CreateMutexW failed: error %d", err)
            return True
        if err == ERROR_ALREADY_EXISTS:
            k.CloseHandle(handle)
            return False
        self._handle = handle
        return True

    def release(self) -> None:
        if self._handle:
            try:
                _kernel32().CloseHandle(self._handle)
            except Exception:
                log.exception("CloseHandle failed")
            self._handle = None

    def notify_existing(self) -> bool:
        """既存インスタンスのトレイ窓に WM_APP_SHOW を送る。送れたら True。"""
        if sys.platform != "win32":
            return False
        try:
            u = _user32()
            hwnd = u.FindWindowW(self.tray_class, None)
            if not hwnd:
                return False
            # 既存インスタンスが自分の窓を前面に出せるよう、前面化の権利を譲る
            if not u.AllowSetForegroundWindow(ASFW_ANY):
                log.debug("AllowSetForegroundWindow failed: error %d", ctypes.get_last_error())
            return bool(u.PostMessageW(hwnd, WM_APP_SHOW, 0, 0))
        except Exception:
            log.exception("notify_existing failed")
            return False
