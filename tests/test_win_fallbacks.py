"""win/ 配下の Windows 以外での振る舞いと、OS 非依存の純粋部分のテスト。"""
import ctypes
import queue
import sys
import threading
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
                                  "バックアップを作成", "バックアップから復元…", None, "終了"])
        by_label = {label: (cmd, checked) for _id, label, cmd, checked in items if label}
        self.assertEqual(by_label["表示する"], ("show", False))
        self.assertEqual(by_label["常に手前に表示"], ("topmost", True))
        self.assertEqual(by_label["Windows起動時に開く"], ("autostart", False))
        self.assertEqual(by_label["バックアップを作成"], ("backup", False))
        self.assertEqual(by_label["バックアップから復元…"], ("restore", False))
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

    def test_start_false_when_icon_cannot_be_added(self):
        self.api.shell32.Shell_NotifyIconW.return_value = 0
        self.api.user32.IsWindow.return_value = 1
        icon = TrayIcon(self.cmds.append)
        with self.assertLogs("desktop_calendar.win.tray", level="ERROR"):
            self.assertIs(icon.start(), False)
        icon._thread.join(2)
        self.assertEqual(len(self._notify_calls(tray.NIM_ADD)), tray.ADD_RETRIES)
        self.api.user32.DestroyWindow.assert_called_once_with(HWND)
        self.api.user32.UnregisterClassW.assert_called_once()
        icon.stop()
        icon.stop()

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


if __name__ == "__main__":
    unittest.main()
