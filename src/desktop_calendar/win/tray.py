"""タスクトレイ常駐（Shell_NotifyIconW を ctypes で呼ぶ）と、tkinter 側の命令受け取り。

トレイは専用スレッドで不可視のトップレベル窓を作り、GetMessageW ループを回す。
tkinter はトレイスレッドから一切触らない。命令は on_command（通常は queue.Queue.put）経由のみ。
"""
from __future__ import annotations

import ctypes
import functools
import logging
import queue as queue_mod
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace
from typing import Callable

from .single_instance import TRAY_CLASS, WM_APP_SHOW

log = logging.getLogger(__name__)

WM_TRAY_CALLBACK = 0x8002  # WM_APP + 2: アイコンからの通知
WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205

NIM_ADD = 0x0
NIM_DELETE = 0x2
NIF_MESSAGE = 0x1
NIF_ICON = 0x2
NIF_TIP = 0x4

MF_STRING = 0x0
MF_CHECKED = 0x8
MF_SEPARATOR = 0x800
TPM_RIGHTBUTTON = 0x2
TPM_NONOTIFY = 0x80
TPM_RETURNCMD = 0x100

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x10
SM_CXSMICON = 49
SM_CYSMICON = 50
SMALL_ICON_DEFAULT = 16
IDI_APPLICATION = 32512
ERROR_CLASS_ALREADY_EXISTS = 1410

START_TIMEOUT = 5.0
JOIN_TIMEOUT = 2.0
ADD_RETRIES = 4  # 起動直後でエクスプローラーの準備ができていない場合に備える
ADD_RETRY_WAIT = 0.5

# (id, 文言, 命令)。None は区切り線。順番・文言は固定。
_MENU: list[tuple[int, str, str] | None] = [
    (1, "表示する", "show"),
    None,
    (2, "常に手前に表示", "topmost"),
    (3, "Windows起動時に開く", "autostart"),
    None,
    (4, "バックアップを作成", "backup"),
    (5, "バックアップから復元…", "restore"),
    (7, "Googleカレンダーの設定…", "ical_settings"),
    (9, "iCloudカレンダーの設定…", "icloud_settings"),
    (8, "保存先の設定…", "location_settings"),
    None,
    (6, "終了", "quit"),
]


def menu_items(topmost: bool, autostart: bool) -> list[tuple[int, str | None, str | None, bool]]:
    """右クリックメニューの (id, 文言, 命令, ✓) 一覧。区切り線は (0, None, None, False)。"""
    checks = {"topmost": topmost, "autostart": autostart}
    items: list[tuple[int, str | None, str | None, bool]] = []
    for entry in _MENU:
        if entry is None:
            items.append((0, None, None, False))
        else:
            menu_id, label, cmd = entry
            items.append((menu_id, label, cmd, bool(checks.get(cmd, False))))
    return items


def command_for_menu_id(menu_id: int) -> str | None:
    for entry in _MENU:
        if entry is not None and entry[0] == menu_id:
            return entry[2]
    return None


@functools.cache
def _api() -> SimpleNamespace:
    """Win32 の構造体と関数の型定義（Windows でのみ呼ぶ）。"""
    from ctypes import wintypes as wt

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                    ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                    ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD),
                    ("Data4", wt.BYTE * 8)]

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [("cbSize", wt.DWORD), ("hWnd", wt.HWND), ("uID", wt.UINT),
                    ("uFlags", wt.UINT), ("uCallbackMessage", wt.UINT),
                    ("hIcon", wt.HICON), ("szTip", wt.WCHAR * 128),
                    ("dwState", wt.DWORD), ("dwStateMask", wt.DWORD),
                    ("szInfo", wt.WCHAR * 256),
                    ("uVersion", wt.UINT),  # uTimeout との共用体（どちらも UINT）
                    ("szInfoTitle", wt.WCHAR * 64), ("dwInfoFlags", wt.DWORD),
                    ("guidItem", GUID), ("hBalloonIcon", wt.HICON)]

    u = ctypes.WinDLL("user32", use_last_error=True)
    s = ctypes.WinDLL("shell32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)

    def proto(func, restype, *argtypes):
        func.argtypes = list(argtypes)
        func.restype = restype

    proto(k.GetModuleHandleW, wt.HMODULE, wt.LPCWSTR)
    proto(u.RegisterClassW, wt.ATOM, ctypes.POINTER(WNDCLASSW))
    proto(u.UnregisterClassW, wt.BOOL, wt.LPCWSTR, wt.HINSTANCE)
    proto(u.CreateWindowExW, wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
          ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
          wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID)
    proto(u.DestroyWindow, wt.BOOL, wt.HWND)
    proto(u.IsWindow, wt.BOOL, wt.HWND)
    proto(u.DefWindowProcW, LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    proto(u.GetMessageW, wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT)
    proto(u.TranslateMessage, wt.BOOL, ctypes.POINTER(wt.MSG))
    proto(u.DispatchMessageW, LRESULT, ctypes.POINTER(wt.MSG))
    proto(u.PostMessageW, wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
    proto(u.PostQuitMessage, None, ctypes.c_int)
    proto(u.RegisterWindowMessageW, wt.UINT, wt.LPCWSTR)
    proto(u.CreatePopupMenu, wt.HMENU)
    proto(u.AppendMenuW, wt.BOOL, wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR)
    proto(u.TrackPopupMenu, wt.BOOL, wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int,
          ctypes.c_int, wt.HWND, ctypes.c_void_p)
    proto(u.DestroyMenu, wt.BOOL, wt.HMENU)
    proto(u.GetCursorPos, wt.BOOL, ctypes.POINTER(wt.POINT))
    proto(u.SetForegroundWindow, wt.BOOL, wt.HWND)
    proto(u.LoadImageW, wt.HANDLE, wt.HINSTANCE, wt.LPCWSTR, wt.UINT,
          ctypes.c_int, ctypes.c_int, wt.UINT)
    proto(u.LoadIconW, wt.HICON, wt.HINSTANCE, ctypes.c_void_p)  # MAKEINTRESOURCE を渡す
    proto(u.DestroyIcon, wt.BOOL, wt.HICON)
    proto(u.GetSystemMetrics, ctypes.c_int, ctypes.c_int)
    proto(s.Shell_NotifyIconW, wt.BOOL, wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW))

    return SimpleNamespace(user32=u, shell32=s, kernel32=k, WNDPROC=WNDPROC,
                           WNDCLASSW=WNDCLASSW, NOTIFYICONDATAW=NOTIFYICONDATAW,
                           MSG=wt.MSG, POINT=wt.POINT)


def _small_icon_size(user32) -> tuple[int, int]:
    """トレイの小アイコンの大きさ（高DPIでは 20・24 など）。取れなければ 16。"""
    size = []
    for index in (SM_CXSMICON, SM_CYSMICON):
        try:
            v = user32.GetSystemMetrics(index)
        except Exception:
            v = 0
        size.append(v if isinstance(v, int) and v > 0 else SMALL_ICON_DEFAULT)
    return size[0], size[1]


class TrayIcon:
    """トレイアイコン。on_command はトレイスレッドから呼ばれる（スレッド安全であること）。"""

    def __init__(self, on_command: Callable[[str], None], *, tooltip: str = "カレンダー",
                 icon_path: Path | None = None, class_name: str = TRAY_CLASS):
        self._on_command = on_command
        # 窓クラス名はテストで実アプリと重ならないよう差し替えられる（既定は実アプリの名前）
        self.class_name = class_name
        self._tooltip = tooltip
        self._icon_path = icon_path
        self._lock = threading.Lock()
        self._topmost = False
        self._autostart = False
        self._thread: threading.Thread | None = None
        self._started = threading.Event()
        self._ok = False
        self._stop_requested = False
        self._stop_called = False
        self._hwnd: int | None = None
        self._nid = None
        self._icon_added = False
        self._hicon: int | None = None
        self._own_icon = False
        self._class_registered = False
        self._hinstance = None
        self._taskbar_created = 0
        self._wndproc = None  # WNDPROC の参照を保持（GC で消えると落ちる）

    @property
    def icon_visible(self) -> bool:
        """アイコンがトレイに登録されていれば True（どのスレッドから読んでもよい）。"""
        with self._lock:
            return self._icon_added

    # --- tkinter スレッドから呼ぶ ---
    def start(self) -> bool:
        """窓とメッセージループが動けば True（最大5秒待つ）。Windows 以外では False。

        アイコン登録（NIM_ADD）に失敗しても窓は残し、TaskbarCreated で登録し直す。
        """
        if sys.platform != "win32":
            return False
        if self._thread is not None:
            return self._ok
        try:
            _api()  # 型定義はスレッド開始前に一度だけ作る（stop() と共有するため）
        except Exception:
            log.exception("could not load Win32 API for tray")
            return False
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
        self._thread.start()
        if not self._started.wait(START_TIMEOUT):
            log.error("tray did not start within %.0f s", START_TIMEOUT)
            self.stop()
            return False
        return self._ok

    def stop(self) -> None:
        """アイコンを消してスレッドを終わらせる。何度呼んでもよい。"""
        with self._lock:
            if self._stop_called:
                return
            self._stop_called = True
            self._stop_requested = True
            self._ok = False
            hwnd = self._hwnd
            nid = self._nid if self._icon_added else None
            self._icon_added = False
        thread = self._thread
        if thread is None:
            return
        try:
            api = _api()
            if nid is not None:
                api.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            if hwnd:
                api.user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        except Exception:
            log.exception("tray stop failed")
        if thread is not threading.current_thread():
            thread.join(JOIN_TIMEOUT)
            if thread.is_alive():
                log.warning("tray thread did not exit within %.0f s", JOIN_TIMEOUT)

    def set_checks(self, topmost: bool, autostart: bool) -> None:
        with self._lock:
            self._topmost = bool(topmost)
            self._autostart = bool(autostart)

    # --- 以下はトレイスレッド ---
    def _run(self) -> None:
        try:
            try:
                self._setup()
            except Exception:
                log.exception("tray setup failed")
                return
            with self._lock:
                abort = self._stop_requested
                self._ok = not abort
            if abort:
                return
            self._started.set()
            self._loop()
        except Exception:
            log.exception("tray thread failed")
        finally:
            self._started.set()  # 失敗時も start() の待ちを解く（_ok は False のまま）
            try:
                self._cleanup()
            except Exception:
                log.exception("tray cleanup failed")

    def _setup(self) -> None:
        api = _api()
        u = api.user32
        self._hinstance = api.kernel32.GetModuleHandleW(None)
        self._wndproc = api.WNDPROC(self._window_proc)
        wc = api.WNDCLASSW()
        wc.lpfnWndProc = self._wndproc
        wc.hInstance = self._hinstance
        wc.lpszClassName = self.class_name
        if not u.RegisterClassW(ctypes.byref(wc)):
            err = ctypes.get_last_error()
            if err != ERROR_CLASS_ALREADY_EXISTS:
                raise ctypes.WinError(err)
            # 前回の登録が残っている（古い WNDPROC を指す）ので登録し直す
            u.UnregisterClassW(self.class_name, self._hinstance)
            if not u.RegisterClassW(ctypes.byref(wc)):
                raise ctypes.WinError(ctypes.get_last_error())
        self._class_registered = True
        # FindWindowW と TaskbarCreated を受けるため、メッセージ専用窓ではなく不可視のトップレベル窓
        hwnd = u.CreateWindowExW(0, self.class_name, self.class_name, 0, 0, 0, 0, 0,
                                 None, None, self._hinstance, None)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        with self._lock:
            self._hwnd = hwnd
        self._taskbar_created = u.RegisterWindowMessageW("TaskbarCreated")
        self._hicon, self._own_icon = self._load_icon()
        nid = api.NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(api.NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY_CALLBACK
        nid.hIcon = self._hicon
        nid.szTip = self._tooltip[:127]
        with self._lock:
            self._nid = nid
        for attempt in range(ADD_RETRIES):
            if self._add_icon():
                return
            if attempt + 1 < ADD_RETRIES:
                time.sleep(ADD_RETRY_WAIT)
        # ログオン直後などでタスクバーがまだ無い。窓とループは残し、TaskbarCreated を待つ
        log.warning("Shell_NotifyIconW(NIM_ADD) failed; waiting for TaskbarCreated")

    def _load_icon(self) -> tuple[int | None, bool]:
        u = _api().user32
        if self._icon_path is not None:
            cx, cy = _small_icon_size(u)
            h = u.LoadImageW(None, str(self._icon_path), IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            if h:
                return h, True
            log.warning("could not load tray icon file; using default icon")
        return u.LoadIconW(None, IDI_APPLICATION), False

    def _add_icon(self) -> bool:
        ok = bool(_api().shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid)))
        if ok:
            with self._lock:
                self._icon_added = True
        return ok

    def _delete_icon(self) -> None:
        with self._lock:
            added, self._icon_added = self._icon_added, False
        if added and self._nid is not None:
            _api().shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid))

    def _loop(self) -> None:
        api = _api()
        msg = api.MSG()
        while True:
            r = api.user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if r == 0:
                return
            if r == -1:
                raise ctypes.WinError(ctypes.get_last_error())
            api.user32.TranslateMessage(ctypes.byref(msg))
            api.user32.DispatchMessageW(ctypes.byref(msg))

    def _cleanup(self) -> None:
        api = _api()
        self._delete_icon()
        with self._lock:
            hwnd, self._hwnd = self._hwnd, None
        if hwnd and api.user32.IsWindow(hwnd):
            api.user32.DestroyWindow(hwnd)
        if self._hicon and self._own_icon:
            api.user32.DestroyIcon(self._hicon)
        self._hicon = None
        if self._class_registered:
            api.user32.UnregisterClassW(self.class_name, self._hinstance)
            self._class_registered = False

    def _window_proc(self, hwnd, msg, wparam, lparam):
        u = _api().user32
        try:
            if msg == WM_TRAY_CALLBACK:
                event = lparam & 0xFFFF
                if event == WM_LBUTTONUP:
                    self._emit("toggle")
                elif event == WM_RBUTTONUP:
                    self._show_menu(hwnd)
                return 0
            if msg == WM_APP_SHOW:
                self._emit("show")
                return 0
            if self._taskbar_created and msg == self._taskbar_created:
                # エクスプローラーが再起動したのでアイコンを登録し直す
                with self._lock:
                    self._icon_added = False
                if not self._add_icon():
                    log.warning("could not re-add tray icon after TaskbarCreated")
                return 0
            if msg == WM_CLOSE:
                self._delete_icon()
                u.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                u.PostQuitMessage(0)
                return 0
        except Exception:
            log.exception("tray window procedure failed")
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show_menu(self, hwnd) -> None:
        api = _api()
        u = api.user32
        with self._lock:
            topmost, autostart = self._topmost, self._autostart
        menu = u.CreatePopupMenu()
        if not menu:
            log.warning("CreatePopupMenu failed")
            return
        try:
            for menu_id, label, _cmd, checked in menu_items(topmost, autostart):
                if label is None:
                    u.AppendMenuW(menu, MF_SEPARATOR, 0, None)
                else:
                    u.AppendMenuW(menu, MF_STRING | (MF_CHECKED if checked else 0),
                                  menu_id, label)
            pt = api.POINT()
            u.GetCursorPos(ctypes.byref(pt))
            u.SetForegroundWindow(hwnd)  # これがないとメニュー外クリックで閉じない
            chosen = u.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY,
                                      pt.x, pt.y, 0, hwnd, None)
            u.PostMessageW(hwnd, WM_NULL, 0, 0)
        finally:
            u.DestroyMenu(menu)
        cmd = command_for_menu_id(chosen)
        if cmd is not None:
            self._emit(cmd)

    def _emit(self, cmd: str) -> None:
        try:
            self._on_command(cmd)
        except Exception:
            log.exception("tray command callback failed: %s", cmd)


class CommandPump:
    """tkinter スレッドで queue から命令を取り出し handler(cmd) を呼ぶ。"""

    def __init__(self, root: tk.Misc, queue: queue_mod.Queue, handler: Callable[[str], None],
                 interval_ms: int = 100):
        self._root = root
        self._queue = queue
        self._handler = handler
        self._interval = interval_ms
        self._after_id: str | None = None
        self._stopped = False
        self._schedule()

    def stop(self) -> None:
        self._stopped = True
        after_id, self._after_id = self._after_id, None
        if after_id is not None:
            try:
                self._root.after_cancel(after_id)
            except tk.TclError:
                pass

    def _schedule(self) -> None:
        try:
            self._after_id = self._root.after(self._interval, self._poll)
        except tk.TclError:
            self._stopped = True
            self._after_id = None

    def _poll(self) -> None:
        self._after_id = None
        if self._stopped:
            return
        try:
            alive = bool(self._root.winfo_exists())
        except tk.TclError:
            alive = False
        if not alive:
            self._stopped = True
            return
        # 先に次回を予約する。ハンドラーがモーダルを開いている（入れ子のイベントループ）間も
        # 命令を受け取り、その間の扱いはハンドラー側（表示中は「表示する」以外を無視）に任せる
        self._schedule()
        while not self._stopped:
            try:
                cmd = self._queue.get_nowait()
            except queue_mod.Empty:
                break
            try:
                self._handler(cmd)
            except Exception:
                log.exception("command handler failed: %s", cmd)
