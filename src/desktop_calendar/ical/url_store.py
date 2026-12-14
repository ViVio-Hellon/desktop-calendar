"""iCal の秘密のURLを暗号化して保存する（Windows は DPAPI）。

URL は画面にもログにも出さない。例外メッセージにも含めない。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from desktop_calendar.ical.sources import normalize_url

_TEST_PREFIX = b"TEST:"  # Windows 以外（テスト・開発用）。暗号化ではない


class UrlUnavailable(Exception):
    """保存されたURLを読み出せない（壊れている・別のユーザー／PCで作られた等）。"""


def _protect(data: bytes) -> bytes:
    if sys.platform != "win32":
        return _TEST_PREFIX + data
    return _dpapi(data, protect=True)


def _unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        if not data.startswith(_TEST_PREFIX):
            raise UrlUnavailable("unreadable")
        return data[len(_TEST_PREFIX):]
    return _dpapi(data, protect=False)


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    CRYPTPROTECT_UI_FORBIDDEN = 0x1
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(DATA_BLOB),
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                   ctypes.POINTER(DATA_BLOB)] if protect else [
        ctypes.POINTER(DATA_BLOB), ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
        ctypes.POINTER(DATA_BLOB)]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    ok = fn(ctypes.byref(blob_in), None, None, None, None,
            CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        if protect:
            raise OSError("CryptProtectData failed")
        raise UrlUnavailable("unreadable")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)
        if protect:
            ctypes.memset(buf, 0, len(data))


def save_url(path: Path, url: str) -> None:
    """webcal:// は https:// に直して保存する。それ以外は https:// だけ。"""
    url = normalize_url(url)
    if url[:8].lower() != "https://":
        raise ValueError("https:// のURLだけ保存できます")
    path = Path(path)
    blob = _protect(url.encode("utf-8"))
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def load_url(path: Path) -> str | None:
    try:
        blob = Path(path).read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        raise UrlUnavailable("unreadable") from None
    try:
        return _unprotect(blob).decode("utf-8")
    except UnicodeDecodeError:
        raise UrlUnavailable("unreadable") from None


def delete_url(path: Path) -> None:
    Path(path).unlink(missing_ok=True)
