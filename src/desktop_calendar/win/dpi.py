"""高DPI対応（システムDPI）。失敗しても例外を出さない。"""
from __future__ import annotations

import ctypes
import logging
import sys

PROCESS_SYSTEM_DPI_AWARE = 1
E_ACCESSDENIED = -2147024891  # 0x80070005: 既に設定済み（マニフェスト等）

log = logging.getLogger(__name__)


def enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        try:
            shcore = ctypes.WinDLL("shcore")
            func = shcore.SetProcessDpiAwareness
        except (OSError, AttributeError):
            func = None
        if func is not None:
            func.argtypes = [ctypes.c_int]
            func.restype = ctypes.c_long  # HRESULT（ctypes.HRESULT だと失敗時に例外になる）
            hr = func(PROCESS_SYSTEM_DPI_AWARE)
            if hr in (0, E_ACCESSDENIED):
                return
            log.info("SetProcessDpiAwareness returned 0x%08X", hr & 0xFFFFFFFF)
        # Windows 8 より前、または失敗時の代替
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32")
        user32.SetProcessDPIAware.argtypes = []
        user32.SetProcessDPIAware.restype = wintypes.BOOL
        user32.SetProcessDPIAware()
    except Exception:
        log.warning("could not enable DPI awareness", exc_info=True)
