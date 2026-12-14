"""win/ 配下の Windows 以外での振る舞いと、OS 非依存の純粋部分のテスト。"""
import ctypes
import queue
import sys
import threading
import tkinter as tk
import types
import unittest
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from desktop_calendar.core.geometry import Rect
from desktop_calendar.win import autostart, dpi, foreground, monitors, single_instance, tray
from desktop_calendar.win.autostart import Autostart, build_command
from desktop_calendar.win.single_instance import SingleInstance
from desktop_calendar.win.tray import CommandPump, TrayIcon
from tests.ui_support import make_root

NOT_WINDOWS = sys.platform != "win32"


class BuildCommandTest(unittest.TestCase):
    def test_frozen_exe_is_quoted(self):
        self.assertEqual(build_command(True, r"C:\Apps\DesktopCalendar.exe", None),
                         '"C:\\Apps\\DesktopCalendar.exe"')

    def test_source_uses_pythonw(self):
        self.assertEqual(build_command(False, r"C:\Py\python.exe", r"C:\src\run.pyw"),
                         '"C:\\Py\\pythonw.exe" "C:\\src\\run.pyw"')

    def test_source_pythonw_kept_and_case_insensitive(self):
        self.assertEqual(build_command(False, r"C:\Py\pythonw.exe", r"C:\src\run.pyw"),
                         '"C:\\Py\\pythonw.exe" "C:\\src\\run.pyw"')
        self.assertEqual(build_command(False, r"C:\Py\Python.EXE", r"C:\s p\run.pyw"),
                         '"C:\\Py\\pythonw.exe" "C:\\s p\\run.pyw"')

    def test_source_without_script_is_error(self):
        with self.assertRaises(ValueError):
            build_command(False, r"C:\Py\python.exe", None)

    def test_constants(self):
        self.assertEqual(autostart.RUN_KEY, r"Software\Microsoft\Windows\CurrentVersion\Run")
        self.assertEqual(autostart.VALUE_NAME, "DesktopCalendar")


class ConstantsTest(unittest.TestCase):
    def test_single_instance_constants(self):
        self.assertEqual(single_instance.MUTEX_NAME, "Local\\DesktopCalendar_SingleInstance")
        self.assertEqual(single_instance.TRAY_CLASS, "DesktopCalendarTrayWnd")
        self.assertEqual(single_instance.WM_APP_SHOW, 0x8001)
        self.assertEqual(tray.WM_TRAY_CALLBACK, 0x8002)


class MenuItemsTest(unittest.TestCase):
    def test_order_labels_commands_and_checks(self):
        items = tray.menu_items(topmost=True, autostart=False)
        labels = [label for _id, label, _cmd, _checked in items]
        self.assertEqual(labels, ["表示する", None, "常に手前に表示", "Windows起動時に開く", None,
                                  "バックアップを作成", "バックアップから復元…",
                                  "Googleカレンダーの設定…", "iCloudカレンダーの設定…",
                                  "保存先の設定…", None, "終了"])
        by_label = {label: (cmd, checked) for _id, label, cmd, checked in items if label}
        self.assertEqual(by_label["表示する"], ("show", False))
        self.assertEqual(by_label["常に手前に表示"], ("topmost", True))
        self.assertEqual(by_label["Windows起動時に開く"], ("autostart", False))
        self.assertEqual(by_label["バックアップを作成"], ("backup", False))
        self.assertEqual(by_label["バックアップから復元…"], ("restore", False))
        self.assertEqual(by_label["Googleカレンダーの設定…"], ("ical_settings", False))
        self.assertEqual(by_label["iCloudカレンダーの設定…"], ("icloud_settings", False))
        self.assertEqual(by_label["保存先の設定…"], ("location_settings", False))
        self.assertEqual(by_label["終了"], ("quit", False))
        flipped = {label: checked for _id, label, _c, checked in
                   tray.menu_items(topmost=False, autostart=True) if label}
        self.assertFalse(flipped["常に手前に表示"])
        self.assertTrue(flipped["Windows起動時に開く"])

    def test_ids_unique_nonzero_and_map_back(self):
        items = [i for i in tray.menu_items(False, False) if i[1] is not None]
        ids = [i[0] for i in items]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(i > 0 for i in ids))
        for menu_id, _label, cmd, _checked in items:
            self.assertEqual(tray.command_for_menu_id(menu_id), cmd)
        self.assertIsNone(tray.command_for_menu_id(0))


@unittest.skipUnless(NOT_WINDOWS, "Windows 以外での代替動作")
class NonWindowsFallbackTest(unittest.TestCase):
    def test_single_instance(self):
        si = SingleInstance()
        self.assertIs(si.acquire(), True)
        self.assertIs(si.notify_existing(), False)
        si.release()
        si.release()

    def test_autostart(self):
        a = Autostart()
        self.assertIs(a.is_enabled(), False)
        a.set_enabled(True)
        self.assertIs(a.is_enabled(), False)
        a.refresh_path_if_enabled()

    def test_dpi_does_not_raise(self):
        self.assertIsNone(dpi.enable_dpi_awareness())

    def test_tray_start_false_and_stop_idempotent(self):
        calls = []
        icon = TrayIcon(calls.append)
        icon.set_checks(True, False)
        self.assertIs(icon.start(), False)
        icon.stop()
        icon.stop()
        self.assertEqual(calls, [])


@unittest.skipUnless(NOT_WINDOWS, "Win32 API が無い環境で Windows 分岐の失敗処理を確かめる")
class WindowsBranchFailureTest(unittest.TestCase):
    """sys.platform を win32 に見せかけ、Win32 API 読み込み失敗が例外にならないこと。"""

    def setUp(self):
        patcher = mock.patch.object(sys, "platform", "win32")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dpi_logs_and_continues(self):
        with self.assertLogs("desktop_calendar.win.dpi", level="WARNING"):
            self.assertIsNone(dpi.enable_dpi_awareness())

    def test_tray_start_fails_cleanly(self):
        icon = TrayIcon(lambda c: None)
        with self.assertLogs("desktop_calendar.win.tray", level="ERROR"):
            self.assertIs(icon.start(), False)
        icon.stop()
        icon.stop()

    def test_notify_existing_false(self):
        with self.assertLogs("desktop_calendar.win.single_instance", level="ERROR"):
            self.assertIs(SingleInstance().notify_existing(), False)

    def test_monitors_fall_back_to_screen(self):
        root = make_root()
        self.addCleanup(root.destroy)
        with self.assertLogs("desktop_calendar.win.monitors", level="WARNING"):
            mons, work = monitors.get_monitors(root)
        screen = Rect(0, 0, root.winfo_screenwidth(), root.winfo_screenheight())
        self.assertEqual((mons, work), ([screen], screen))

    def test_bring_to_front_swallows(self):
        root = make_root()
        self.addCleanup(root.destroy)
        with self.assertLogs("desktop_calendar.win.foreground", level="ERROR"):
            self.assertIsNone(foreground.bring_to_front(root))


@unittest.skipUnless(NOT_WINDOWS, "Windows 以外での代替動作")
class TkFallbackTest(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def test_monitors_single_screen(self):
        mons, work = monitors.get_monitors(self.root)
        screen = Rect(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
        self.assertEqual(mons, [screen])
        self.assertEqual(work, screen)

    def test_bring_to_front_noop(self):
        self.assertIsNone(foreground.bring_to_front(self.root))


class _FakeMonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


class WorkAreaAtTest(unittest.TestCase):
    """点を含むモニターの作業領域（ダイアログの配置に使う）。"""

    def setUp(self):
        self.root = make_root()
        self.addCleanup(self.root.destroy)
        self.screen = Rect(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())

    def _fake_api(self, hmonitor=0x10, info_ok=True):
        u = mock.MagicMock(name="user32")
        u.MonitorFromPoint.return_value = hmonitor

        def get_info(hmon, ref):
            info = ref._obj
            info.rcMonitor = wintypes.RECT(1920, 0, 3840, 1080)
            info.rcWork = wintypes.RECT(1920, 0, 3840, 1040)
            return info_ok

        u.GetMonitorInfoW.side_effect = get_info
        return (u, _FakeMonitorInfo, None, wintypes.RECT)

    def test_work_area_of_monitor_at_point(self):
        api = self._fake_api()
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.object(monitors, "_api", return_value=api):
            self.assertEqual(monitors.work_area_at(self.root, 2500, 300),
                             Rect(1920, 0, 3840, 1040))
        u = api[0]
        point, flags = u.MonitorFromPoint.call_args.args
        self.assertEqual((point.x, point.y, flags), (2500, 300, monitors.MONITOR_DEFAULTTONEAREST))

    def test_failure_falls_back_to_screen(self):
        for api in (self._fake_api(hmonitor=None), self._fake_api(info_ok=False)):
            with mock.patch.object(sys, "platform", "win32"), \
                    mock.patch.object(monitors, "_api", return_value=api), \
                    self.assertLogs("desktop_calendar.win.monitors", level="WARNING"):
                self.assertEqual(monitors.work_area_at(self.root, 2500, 300), self.screen)

    @unittest.skipUnless(NOT_WINDOWS, "Windows 以外での代替動作")
    def test_screen_outside_windows(self):
        self.assertEqual(monitors.work_area_at(self.root, 10, 10), self.screen)


class CommandPumpTest(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def _pump_until(self, cond, limit=200):
        for _ in range(limit):
            self.root.update()
            if cond():
                return
            self.root.after(5)
        self.fail("条件を満たさなかった")

    def test_dispatches_queued_commands_in_order(self):
        q = queue.Queue()
        got = []
        pump = CommandPump(self.root, q, got.append, interval_ms=10)
        q.put("show")
        q.put("quit")
        self._pump_until(lambda: len(got) == 2)
        self.assertEqual(got, ["show", "quit"])
        pump.stop()

    def test_stop_prevents_further_dispatch(self):
        q = queue.Queue()
        got = []
        pump = CommandPump(self.root, q, got.append, interval_ms=10)
        pump.stop()
        pump.stop()
        q.put("show")
        for _ in range(10):
            self.root.update()
            self.root.after(15)
        self.assertEqual(got, [])

    def test_handler_exception_does_not_stop_pump(self):
        q = queue.Queue()
        got = []

        def handler(cmd):
            got.append(cmd)
            if cmd == "boom":
                raise RuntimeError("x")

        pump = CommandPump(self.root, q, handler, interval_ms=10)
        q.put("boom")
        q.put("show")
        with self.assertLogs("desktop_calendar.win.tray", level="ERROR"):
            self._pump_until(lambda: got == ["boom", "show"])
        pump.stop()

    def test_commands_during_modal_handler_are_dispatched(self):
        """ハンドラーがモーダル（入れ子のイベントループ）の間に来た命令も、その間に渡す。"""
        q = queue.Queue()
        got = []

        def handler(cmd):
            got.append(cmd)
            if cmd == "restore":
                q.put("quit")  # ダイアログ表示中にトレイで「終了」
                dialog = tk.Toplevel(self.root)
                self.root.after(300, dialog.destroy)
                self.root.wait_window(dialog)
                got.append("restore closed")

        pump = CommandPump(self.root, q, handler, interval_ms=10)
        q.put("restore")
        self._pump_until(lambda: "restore closed" in got and "quit" in got)
        self.assertEqual(got, ["restore", "quit", "restore closed"])
        pump.stop()

    def test_root_destroyed_stops_without_dispatch(self):
        q = queue.Queue()
        got = []
        pump = CommandPump(self.root, q, got.append, interval_ms=10)
        self.root.update()
        self.root.destroy()
        q.put("show")
        pump._poll()  # 破棄後に after の予約が走った場合を再現
        self.assertEqual(got, [])
        pump._poll()
        pump.stop()
        self.assertEqual(got, [])


class _FakeWndClass(ctypes.Structure):
    """WNDCLASSW の代わり（使う欄のみ）。"""
    _fields_ = [("lpfnWndProc", ctypes.py_object), ("hInstance", ctypes.c_void_p),
                ("lpszClassName", ctypes.c_wchar_p)]


class _FakeNid(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("hWnd", ctypes.c_void_p),
                ("uID", ctypes.c_uint32), ("uFlags", ctypes.c_uint32),
                ("uCallbackMessage", ctypes.c_uint32), ("hIcon", ctypes.c_void_p),
                ("szTip", ctypes.c_wchar * 128)]


HWND = 0x1234
HINSTANCE = 0x400000
MENU = 0x55
TASKBAR_CREATED = 0xC0DE


def _fake_api():
    """Win32 関数を MagicMock で置き換えた _api()。GetMessageW は WM_CLOSE が送られるまで待つ。"""
    closed = threading.Event()
    u = mock.MagicMock(name="user32")
    u.RegisterClassW.return_value = 0xC001
    u.CreateWindowExW.return_value = HWND
    u.RegisterWindowMessageW.return_value = TASKBAR_CREATED
    u.LoadIconW.return_value = 0x77
    u.IsWindow.return_value = 0
    u.DefWindowProcW.return_value = 42
    u.CreatePopupMenu.return_value = MENU
    u.TrackPopupMenu.return_value = 0
    u.GetSystemMetrics.return_value = 16

    def post(hwnd, msg, wparam, lparam):
        if msg == tray.WM_CLOSE:
            closed.set()
        return 1

    u.PostMessageW.side_effect = post
    u.GetMessageW.side_effect = lambda *a: (closed.wait(5), 0)[1]
    s = mock.MagicMock(name="shell32")
    s.Shell_NotifyIconW.return_value = 1
    k = mock.MagicMock(name="kernel32")
    k.GetModuleHandleW.return_value = HINSTANCE
    return SimpleNamespace(user32=u, shell32=s, kernel32=k, WNDPROC=lambda f: f,
                           WNDCLASSW=_FakeWndClass, NOTIFYICONDATAW=_FakeNid,
                           MSG=wintypes.MSG, POINT=wintypes.POINT)


class TrayWithFakeApiTest(unittest.TestCase):
    """Win32 を模擬して、トレイの手順（登録・メニュー・終了処理）を確かめる。"""

    def setUp(self):
        self.api = _fake_api()
        for patcher in (mock.patch.object(sys, "platform", "win32"),
                        mock.patch.object(tray, "_api", return_value=self.api),
                        mock.patch.object(tray, "ADD_RETRY_WAIT", 0)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.cmds = []

    def _notify_calls(self, op):
        return [c for c in self.api.shell32.Shell_NotifyIconW.call_args_list if c.args[0] == op]

    def test_start_registers_icon_and_stop_cleans_up(self):
        icon = TrayIcon(self.cmds.append)
        self.addCleanup(icon.stop)
        self.assertIs(icon.start(), True)
        self.assertIs(icon.start(), True)  # 二度目は同じ結果を返すだけ
        u = self.api.user32
        create_args = u.CreateWindowExW.call_args.args
        self.assertEqual(create_args[1], single_instance.TRAY_CLASS)
        self.assertIsNone(create_args[8])  # 親なし（メッセージ専用窓ではない）
        u.RegisterWindowMessageW.assert_called_once_with("TaskbarCreated")
        u.LoadIconW.assert_called_once_with(None, tray.IDI_APPLICATION)
        self.assertEqual(len(self._notify_calls(tray.NIM_ADD)), 1)
        nid = icon._nid
        self.assertEqual(nid.uFlags, tray.NIF_MESSAGE | tray.NIF_ICON | tray.NIF_TIP)
        self.assertEqual(nid.uCallbackMessage, 0x8002)
        self.assertEqual(nid.hWnd, HWND)
        self.assertEqual(nid.hIcon, 0x77)
        self.assertEqual(nid.szTip, "カレンダー")
        self.assertEqual(nid.cbSize, ctypes.sizeof(_FakeNid))
        self.assertIs(self.api.user32.RegisterClassW.call_args.args[0]._obj.lpfnWndProc,
                      icon._wndproc)  # WNDPROC の参照を保持している
        thread = icon._thread
        icon.stop()
        icon.stop()
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(self._notify_calls(tray.NIM_DELETE)), 1)
        u.PostMessageW.assert_any_call(HWND, tray.WM_CLOSE, 0, 0)
        u.UnregisterClassW.assert_called_with(single_instance.TRAY_CLASS, HINSTANCE)
        u.DestroyIcon.assert_not_called()  # 既定アイコンは共有なので破棄しない
        self.assertEqual(self.cmds, [])

    def test_icon_file_is_loaded_and_destroyed(self):
        self.api.user32.LoadImageW.return_value = 0x99
        icon = TrayIcon(self.cmds.append, icon_path=Path("C:/x/app.ico"), tooltip="T")
        self.addCleanup(icon.stop)
        self.assertIs(icon.start(), True)
        self.api.user32.LoadImageW.assert_called_once_with(
            None, str(Path("C:/x/app.ico")), tray.IMAGE_ICON, 16, 16, tray.LR_LOADFROMFILE)
        self.assertEqual(icon._nid.hIcon, 0x99)
        self.assertEqual(icon._nid.szTip, "T")
        icon.stop()
        self.api.user32.DestroyIcon.assert_called_once_with(0x99)

    def test_icon_file_is_loaded_at_small_icon_size(self):
        """高DPI（125%・150%）では小アイコンの大きさで読み込む。取れなければ 16。"""
        u = self.api.user32
        u.LoadImageW.return_value = 0x99
        for metrics, expected in (({tray.SM_CXSMICON: 24, tray.SM_CYSMICON: 24}, 24),
                                  ({tray.SM_CXSMICON: 0, tray.SM_CYSMICON: 0}, 16)):
            with self.subTest(metrics=metrics):
                u.LoadImageW.reset_mock()
                u.GetSystemMetrics.side_effect = metrics.get
                icon = TrayIcon(self.cmds.append, icon_path=Path("C:/x/app.ico"))
                self.addCleanup(icon.stop)
                self.assertIs(icon.start(), True)
                u.LoadImageW.assert_called_once_with(
                    None, str(Path("C:/x/app.ico")), tray.IMAGE_ICON, expected, expected,
                    tray.LR_LOADFROMFILE)
                icon.stop()

    def test_add_failure_keeps_loop_and_taskbar_created_readds(self):
        """NIM_ADD が全部失敗しても窓とループは残り、TaskbarCreated で登録し直す。"""
        s = self.api.shell32
        s.Shell_NotifyIconW.return_value = 0
        icon = TrayIcon(self.cmds.append)
        self.addCleanup(icon.stop)
        self.assertIs(icon.icon_visible, False)  # 登録前
        with self.assertLogs("desktop_calendar.win.tray", level="WARNING"):
            self.assertIs(icon.start(), True)
        self.assertEqual(len(self._notify_calls(tray.NIM_ADD)), tray.ADD_RETRIES)
        self.assertIs(icon.icon_visible, False)
        thread = icon._thread
        self.assertTrue(thread.is_alive())  # メッセージループは動いたまま
        self.api.user32.DestroyWindow.assert_not_called()
        self.api.user32.UnregisterClassW.assert_not_called()
        s.Shell_NotifyIconW.return_value = 1
        self.assertEqual(self._proc(icon, TASKBAR_CREATED), 0)
        self.assertIs(icon.icon_visible, True)
        self.assertEqual(len(self._notify_calls(tray.NIM_ADD)), tray.ADD_RETRIES + 1)
        icon.stop()
        self.assertFalse(thread.is_alive())
        self.assertIs(icon.icon_visible, False)
        self.assertEqual(len(self._notify_calls(tray.NIM_DELETE)), 1)

    def test_stop_without_added_icon_skips_nim_delete(self):
        self.api.shell32.Shell_NotifyIconW.return_value = 0
        icon = TrayIcon(self.cmds.append)
        self.addCleanup(icon.stop)
        with self.assertLogs("desktop_calendar.win.tray", level="WARNING"):
            self.assertIs(icon.start(), True)
        thread = icon._thread
        icon.stop()
        icon.stop()
        self.assertFalse(thread.is_alive())
        self.assertEqual(self._notify_calls(tray.NIM_DELETE), [])
        self.api.user32.PostMessageW.assert_any_call(HWND, tray.WM_CLOSE, 0, 0)
        self.api.user32.UnregisterClassW.assert_called_once()
        self.assertIs(icon.icon_visible, False)

    def test_icon_visible_after_start_and_stop(self):
        icon = TrayIcon(self.cmds.append)
        self.addCleanup(icon.stop)
        self.assertIs(icon.icon_visible, False)
        self.assertIs(icon.start(), True)
        self.assertIs(icon.icon_visible, True)
        icon.stop()
        self.assertIs(icon.icon_visible, False)

    def _proc(self, icon, msg, lparam=0):
        return icon._window_proc(HWND, msg, 1, lparam)

    def test_left_click_toggles_and_show_message(self):
        icon = TrayIcon(self.cmds.append)
        self.assertEqual(self._proc(icon, tray.WM_TRAY_CALLBACK, tray.WM_LBUTTONUP), 0)
        self.assertEqual(self._proc(icon, single_instance.WM_APP_SHOW), 0)
        self.assertEqual(self.cmds, ["toggle", "show"])

    def test_right_click_menu(self):
        u = self.api.user32
        u.TrackPopupMenu.return_value = 3
        icon = TrayIcon(self.cmds.append)
        icon.set_checks(True, False)
        self.assertEqual(self._proc(icon, tray.WM_TRAY_CALLBACK, tray.WM_RBUTTONUP), 0)
        self.assertEqual(self.cmds, ["autostart"])
        appended = [c.args for c in u.AppendMenuW.call_args_list]
        S, C, SEP = tray.MF_STRING, tray.MF_CHECKED, tray.MF_SEPARATOR
        self.assertEqual(appended, [
            (MENU, S, 1, "表示する"), (MENU, SEP, 0, None),
            (MENU, S | C, 2, "常に手前に表示"), (MENU, S, 3, "Windows起動時に開く"),
            (MENU, SEP, 0, None),
            (MENU, S, 4, "バックアップを作成"), (MENU, S, 5, "バックアップから復元…"),
            (MENU, S, 7, "Googleカレンダーの設定…"), (MENU, S, 9, "iCloudカレンダーの設定…"),
            (MENU, S, 8, "保存先の設定…"),
            (MENU, SEP, 0, None), (MENU, S, 6, "終了")])
        flags = u.TrackPopupMenu.call_args.args[1]
        self.assertTrue(flags & tray.TPM_RETURNCMD)
        order = [name for name, _a, _k in u.mock_calls
                 if name in ("SetForegroundWindow", "TrackPopupMenu", "PostMessageW",
                             "DestroyMenu")]
        self.assertEqual(order, ["SetForegroundWindow", "TrackPopupMenu", "PostMessageW",
                                 "DestroyMenu"])
        u.PostMessageW.assert_called_once_with(HWND, tray.WM_NULL, 0, 0)
        u.DestroyMenu.assert_called_once_with(MENU)

    def test_menu_dismissed_sends_nothing(self):
        icon = TrayIcon(self.cmds.append)
        self._proc(icon, tray.WM_TRAY_CALLBACK, tray.WM_RBUTTONUP)
        self.assertEqual(self.cmds, [])

    def test_taskbar_created_readds_icon(self):
        icon = TrayIcon(self.cmds.append)
        icon._taskbar_created = TASKBAR_CREATED
        icon._nid = _FakeNid()
        self.assertEqual(self._proc(icon, TASKBAR_CREATED), 0)
        self.assertEqual(len(self._notify_calls(tray.NIM_ADD)), 1)

    def test_close_destroy_and_default(self):
        u = self.api.user32
        icon = TrayIcon(self.cmds.append)
        self.assertEqual(self._proc(icon, tray.WM_CLOSE), 0)
        u.DestroyWindow.assert_called_once_with(HWND)
        self.assertEqual(self._proc(icon, tray.WM_DESTROY), 0)
        u.PostQuitMessage.assert_called_once_with(0)
        self.assertEqual(self._proc(icon, 0x0400), 42)
        u.DefWindowProcW.assert_called_once_with(HWND, 0x0400, 1, 0)

    def test_callback_error_does_not_escape(self):
        def boom(cmd):
            raise RuntimeError("x")

        icon = TrayIcon(boom)
        with self.assertLogs("desktop_calendar.win.tray", level="ERROR"):
            self.assertEqual(self._proc(icon, tray.WM_TRAY_CALLBACK, tray.WM_LBUTTONUP), 0)


ERROR_ACCESS_DENIED = 5
MUTEX_HANDLE = 0x88


class SingleInstanceWithFakeApiTest(unittest.TestCase):
    """kernel32 / user32 を模擬して、Windows 分岐の判定を確かめる。"""

    def setUp(self):
        self.k = mock.MagicMock(name="kernel32")
        self.u = mock.MagicMock(name="user32")
        self.last_error = 0
        for patcher in (mock.patch.object(sys, "platform", "win32"),
                        mock.patch.object(single_instance, "_kernel32", return_value=self.k),
                        mock.patch.object(single_instance, "_user32", return_value=self.u),
                        mock.patch.object(ctypes, "get_last_error",
                                          side_effect=lambda: self.last_error, create=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_acquire_success_keeps_handle(self):
        self.k.CreateMutexW.return_value = MUTEX_HANDLE
        si = SingleInstance()
        self.assertIs(si.acquire(), True)
        self.k.CreateMutexW.assert_called_once_with(None, False, single_instance.MUTEX_NAME)
        self.k.CloseHandle.assert_not_called()
        si.release()
        self.k.CloseHandle.assert_called_once_with(MUTEX_HANDLE)

    def test_acquire_already_exists_closes_handle(self):
        self.k.CreateMutexW.return_value = MUTEX_HANDLE
        self.last_error = single_instance.ERROR_ALREADY_EXISTS
        si = SingleInstance()
        self.assertIs(si.acquire(), False)
        self.k.CloseHandle.assert_called_once_with(MUTEX_HANDLE)
        si.release()
        self.k.CloseHandle.assert_called_once()  # 二重に閉じない

    def test_acquire_access_denied_means_running(self):
        """管理者権限で動く既存インスタンスのミューテックスは開けない → 既に起動中。"""
        self.k.CreateMutexW.return_value = None
        self.last_error = ERROR_ACCESS_DENIED
        self.assertIs(SingleInstance().acquire(), False)
        self.k.CloseHandle.assert_not_called()

    def test_acquire_other_error_fails_open(self):
        self.k.CreateMutexW.return_value = None
        self.last_error = 87  # ERROR_INVALID_PARAMETER
        with self.assertLogs("desktop_calendar.win.single_instance", level="WARNING"):
            self.assertIs(SingleInstance().acquire(), True)
        self.k.CloseHandle.assert_not_called()

    def test_notify_existing_allows_foreground_then_posts(self):
        self.u.FindWindowW.return_value = HWND
        self.u.AllowSetForegroundWindow.return_value = 1
        self.u.PostMessageW.return_value = 1
        self.assertIs(SingleInstance().notify_existing(), True)
        self.u.FindWindowW.assert_called_once_with(single_instance.TRAY_CLASS, None)
        calls = [(name, args) for name, args, _k in self.u.mock_calls
                 if name in ("AllowSetForegroundWindow", "PostMessageW")]
        self.assertEqual(calls, [
            ("AllowSetForegroundWindow", (single_instance.ASFW_ANY,)),
            ("PostMessageW", (HWND, single_instance.WM_APP_SHOW, 0, 0))])
        self.assertEqual(single_instance.ASFW_ANY, 0xFFFFFFFF)

    def test_notify_existing_ignores_allow_foreground_failure(self):
        self.u.FindWindowW.return_value = HWND
        self.u.AllowSetForegroundWindow.return_value = 0
        self.u.PostMessageW.return_value = 1
        with self.assertLogs("desktop_calendar.win.single_instance", level="DEBUG") as cm:
            self.assertIs(SingleInstance().notify_existing(), True)
        self.assertTrue(all(r.levelname == "DEBUG" for r in cm.records))
        self.u.PostMessageW.assert_called_once_with(HWND, single_instance.WM_APP_SHOW, 0, 0)

    def test_notify_existing_without_window(self):
        self.u.FindWindowW.return_value = None
        self.assertIs(SingleInstance().notify_existing(), False)
        self.u.PostMessageW.assert_not_called()


class _FakeKey:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _fake_winreg(store: dict):
    """store = {キーのパス: {値の名前: (値, 型)}} を読み書きする winreg の代わり。"""
    w = types.ModuleType("winreg")
    w.HKEY_CURRENT_USER = 0x80000001
    w.KEY_SET_VALUE = 0x0002
    w.KEY_QUERY_VALUE = 0x0001
    w.REG_SZ = 1
    w.calls = []

    def create_key_ex(hkey, sub, reserved=0, access=0):
        w.calls.append(("CreateKeyEx", hkey, sub, access))
        store.setdefault(sub, {})
        return _FakeKey(sub)

    def open_key(hkey, sub, reserved=0, access=0):
        w.calls.append(("OpenKey", hkey, sub, access))
        if sub not in store:
            raise FileNotFoundError(sub)
        return _FakeKey(sub)

    def set_value_ex(key, name, reserved, typ, value):
        w.calls.append(("SetValueEx", key.path, name, typ, value))
        store[key.path][name] = (value, typ)

    def query_value_ex(key, name):
        try:
            value, typ = store[key.path][name]
        except KeyError:
            raise FileNotFoundError(name) from None
        return value, typ

    def delete_value(key, name):
        w.calls.append(("DeleteValue", key.path, name))
        if name not in store[key.path]:
            raise FileNotFoundError(name)
        del store[key.path][name]

    w.CreateKeyEx = create_key_ex
    w.OpenKey = open_key
    w.SetValueEx = set_value_ex
    w.QueryValueEx = query_value_ex
    w.DeleteValue = delete_value
    return w


EXE = r"C:\Apps\DesktopCalendar.exe"


class AutostartWithFakeWinregTest(unittest.TestCase):
    """winreg を模擬して、Run キーの読み書きを確かめる。"""

    def setUp(self):
        self.store: dict = {}
        self.winreg = _fake_winreg(self.store)
        for patcher in (mock.patch.object(sys, "platform", "win32"),
                        mock.patch.dict(sys.modules, {"winreg": self.winreg}),
                        mock.patch.object(sys, "frozen", True, create=True),
                        mock.patch.object(sys, "executable", EXE)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.expected = build_command(True, EXE, None)

    def _value(self):
        return self.store.get(autostart.RUN_KEY, {}).get(autostart.VALUE_NAME)

    def _writes(self):
        return [c for c in self.winreg.calls if c[0] == "SetValueEx"]

    def test_set_enabled_true_writes_reg_sz_command(self):
        a = Autostart()
        self.assertIs(a.is_enabled(), False)
        a.set_enabled(True)
        self.assertEqual(self._value(), (self.expected, self.winreg.REG_SZ))
        self.assertEqual(self._writes(), [("SetValueEx", autostart.RUN_KEY,
                                           autostart.VALUE_NAME, self.winreg.REG_SZ,
                                           self.expected)])
        self.assertIs(a.is_enabled(), True)

    def test_set_enabled_false_deletes_value(self):
        a = Autostart()
        a.set_enabled(True)
        a.set_enabled(False)
        self.assertIsNone(self._value())
        self.assertIs(a.is_enabled(), False)

    def test_set_enabled_false_when_value_missing_does_not_raise(self):
        self.store[autostart.RUN_KEY] = {}
        Autostart().set_enabled(False)
        self.assertIn(("DeleteValue", autostart.RUN_KEY, autostart.VALUE_NAME),
                      self.winreg.calls)
        self.assertIsNone(self._value())

    def test_set_enabled_false_when_key_missing_does_not_raise(self):
        Autostart().set_enabled(False)
        self.assertEqual(self.store, {})

    def test_refresh_rewrites_when_stored_value_differs(self):
        self.store[autostart.RUN_KEY] = {
            autostart.VALUE_NAME: ('"D:\\Old\\DesktopCalendar.exe"', self.winreg.REG_SZ)}
        with self.assertLogs("desktop_calendar.win.autostart", level="INFO"):
            Autostart().refresh_path_if_enabled()
        self.assertEqual(self._value(), (self.expected, self.winreg.REG_SZ))
        self.assertEqual(len(self._writes()), 1)

    def test_refresh_does_nothing_when_value_matches(self):
        self.store[autostart.RUN_KEY] = {
            autostart.VALUE_NAME: (self.expected, self.winreg.REG_SZ)}
        Autostart().refresh_path_if_enabled()
        self.assertEqual(self._writes(), [])

    def test_refresh_does_nothing_when_disabled(self):
        self.store[autostart.RUN_KEY] = {}
        Autostart().refresh_path_if_enabled()
        self.assertEqual(self._writes(), [])
        self.assertEqual(self.store, {autostart.RUN_KEY: {}})
        self.store.clear()  # キー自体が無い場合も
        Autostart().refresh_path_if_enabled()
        self.assertEqual(self._writes(), [])
        self.assertEqual(self.store, {})


class NameArgumentsTest(unittest.TestCase):
    """テスト用の名前引数。既定値は実アプリの名前のまま、指定すればその名前だけを使う。"""

    APP_MUTEX = "Local\\DesktopCalendar_SingleInstance"
    APP_TRAY_CLASS = "DesktopCalendarTrayWnd"
    APP_VALUE = "DesktopCalendar"

    def setUp(self):
        self.k = mock.MagicMock(name="kernel32")
        self.k.CreateMutexW.return_value = MUTEX_HANDLE
        self.u = mock.MagicMock(name="user32")
        self.u.FindWindowW.return_value = None
        self.api = _fake_api()
        self.store: dict = {}
        self.winreg = _fake_winreg(self.store)
        for patcher in (mock.patch.object(sys, "platform", "win32"),
                        mock.patch.object(single_instance, "_kernel32", return_value=self.k),
                        mock.patch.object(single_instance, "_user32", return_value=self.u),
                        mock.patch.object(ctypes, "get_last_error", return_value=0, create=True),
                        mock.patch.object(tray, "_api", return_value=self.api),
                        mock.patch.object(tray, "ADD_RETRY_WAIT", 0),
                        mock.patch.dict(sys.modules, {"winreg": self.winreg}),
                        mock.patch.object(sys, "frozen", True, create=True),
                        mock.patch.object(sys, "executable", EXE)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _exercise(self, si, auto, icon):
        si.acquire()
        si.release()
        si.notify_existing()
        auto.set_enabled(True)
        enabled = auto.is_enabled()
        self.store[autostart.RUN_KEY][auto.value_name] = ('"D:\\Old.exe"', self.winreg.REG_SZ)
        with self.assertLogs("desktop_calendar.win.autostart", level="INFO"):
            auto.refresh_path_if_enabled()
        self.addCleanup(icon.stop)
        self.assertIs(icon.start(), True)
        icon.stop()
        return enabled

    def _assert_win32_names(self, mutex, tray_class):
        self.k.CreateMutexW.assert_called_once_with(None, False, mutex)
        self.u.FindWindowW.assert_called_once_with(tray_class, None)
        u = self.api.user32
        self.assertEqual(u.RegisterClassW.call_args.args[0]._obj.lpszClassName, tray_class)
        self.assertEqual(u.CreateWindowExW.call_args.args[1], tray_class)
        u.UnregisterClassW.assert_called_once_with(tray_class, HINSTANCE)

    def _reg_names(self, *ops):
        return {c[2] for c in self.winreg.calls if c[0] in ops}

    def test_default_names_unchanged(self):
        si, auto, icon = SingleInstance(), Autostart(), TrayIcon(lambda c: None)
        self.assertEqual((si.mutex_name, si.tray_class, auto.value_name, icon.class_name),
                         (self.APP_MUTEX, self.APP_TRAY_CLASS, self.APP_VALUE,
                          self.APP_TRAY_CLASS))
        self.assertIs(self._exercise(si, auto, icon), True)
        self._assert_win32_names(self.APP_MUTEX, self.APP_TRAY_CLASS)
        self.assertEqual(list(self.store[autostart.RUN_KEY]), [self.APP_VALUE])
        auto.set_enabled(False)
        self.assertEqual(self.store[autostart.RUN_KEY], {})
        self.assertEqual(self._reg_names("SetValueEx", "DeleteValue"), {self.APP_VALUE})

    def test_custom_names_are_used(self):
        si = SingleInstance(mutex_name="Local\\T_Mutex", tray_class="T_Tray")
        auto = Autostart(value_name="T_Value")
        icon = TrayIcon(lambda c: None, class_name="T_Tray")
        app_value = {self.APP_VALUE: ("app", self.winreg.REG_SZ)}
        self.store[autostart.RUN_KEY] = dict(app_value)
        self.assertIs(self._exercise(si, auto, icon), True)
        self._assert_win32_names("Local\\T_Mutex", "T_Tray")
        auto.set_enabled(False)
        self.assertIs(auto.is_enabled(), False)
        self.assertEqual(self.store[autostart.RUN_KEY], app_value)  # 実アプリの値には触れない
        self.assertEqual(self._reg_names("SetValueEx", "DeleteValue"), {"T_Value"})

    def test_tray_reregisters_existing_class_by_its_name(self):
        u = self.api.user32
        u.RegisterClassW.side_effect = [0, 0xC001]
        with mock.patch.object(ctypes, "get_last_error",
                               return_value=tray.ERROR_CLASS_ALREADY_EXISTS, create=True):
            icon = TrayIcon(lambda c: None, class_name="T_Tray")
            self.addCleanup(icon.stop)
            self.assertIs(icon.start(), True)
        self.assertEqual(u.UnregisterClassW.call_args_list[0].args, ("T_Tray", HINSTANCE))
        icon.stop()
        self.assertEqual([c.args[0] for c in u.UnregisterClassW.call_args_list],
                         ["T_Tray", "T_Tray"])


if __name__ == "__main__":
    unittest.main()
