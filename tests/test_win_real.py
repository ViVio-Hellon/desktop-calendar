"""Windows 実機でだけ動かすテスト（GitHub Actions の windows-latest で実行する）。

実アプリの名前（ミューテックス・トレイ窓クラス・Run キーの値 DesktopCalendar）には触れず、
テストごとに一意な名前を使い、後始末を必ず行う。Linux では import だけでき、全件 skip になる。
"""
import ctypes
import queue
import sys
import unittest
from pathlib import Path
from uuid import uuid4

from desktop_calendar.win import autostart, monitors, single_instance, tray
from desktop_calendar.win.autostart import Autostart, build_command
from desktop_calendar.win.single_instance import SingleInstance
from desktop_calendar.win.tray import TrayIcon
from tests.ui_support import make_root

APP_VALUE = "DesktopCalendar"  # 実アプリの Run キーの値（前後で変わらないことを確かめるだけ）
WAIT = 2.0


def _test_mutex() -> str:
    return f"Local\\DesktopCalendar_Test_{uuid4().hex}"


def _test_class() -> str:
    return f"DesktopCalendarTestWnd_{uuid4().hex}"


def _test_value() -> str:
    return f"DesktopCalendar_Test_{uuid4().hex}"


def _read_run_value(name: str):
    """Run キーの値 (データ, 型)。無ければ None。"""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY, 0,
                            winreg.KEY_QUERY_VALUE) as key:
            return winreg.QueryValueEx(key, name)
    except FileNotFoundError:
        return None


def _delete_run_value(name: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY, 0,
                            winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
    except FileNotFoundError:
        pass


def _find_window(class_name: str) -> bool:
    return bool(single_instance._user32().FindWindowW(class_name, None))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class WindowsRealTest(unittest.TestCase):
    def test_struct_sizes(self):
        self.assertEqual(ctypes.sizeof(ctypes.c_void_p), 8, "64 ビット版 Python で実行すること")
        api = tray._api()
        self.assertEqual(ctypes.sizeof(api.NOTIFYICONDATAW), 976)
        self.assertEqual(ctypes.sizeof(api.WNDCLASSW), 72)
        _user32, monitorinfo, _enumproc, _rect = monitors._api()
        self.assertEqual(ctypes.sizeof(monitorinfo), 40)

    def test_second_instance_refused(self):
        name = _test_mutex()
        a, b, c = (SingleInstance(mutex_name=name, tray_class=_test_class()) for _ in range(3))
        for si in (a, b, c):
            self.addCleanup(si.release)
        self.assertIs(a.acquire(), True)
        self.assertIs(b.acquire(), False)
        a.release()
        self.assertIs(c.acquire(), True)

    def test_autostart_roundtrip(self):
        import winreg
        name = _test_value()
        app_before = _read_run_value(APP_VALUE)
        self.addCleanup(_delete_run_value, name)
        a = Autostart(value_name=name)
        self.assertIs(a.is_enabled(), False)
        a.set_enabled(True)
        self.assertIs(a.is_enabled(), True)
        frozen = bool(getattr(sys, "frozen", False))
        script = None if frozen else str(Path(autostart.__file__).resolve().parents[3] / "run.pyw")
        self.assertEqual(_read_run_value(name),
                         (build_command(frozen, sys.executable, script), winreg.REG_SZ))
        a.set_enabled(False)
        self.assertIs(a.is_enabled(), False)
        self.assertIsNone(_read_run_value(name))
        self.assertEqual(_read_run_value(APP_VALUE), app_before)  # 実アプリの値は変わらない

    def test_monitors_real(self):
        root = make_root()
        self.addCleanup(root.destroy)
        # 画面サイズへの代替（WARNING を出す）ではなく、実際に列挙できたこと
        with self.assertNoLogs("desktop_calendar.win.monitors", level="WARNING"):
            mons, work = monitors.get_monitors(root)
        self.assertGreaterEqual(len(mons), 1)
        for rect in [*mons, work]:
            with self.subTest(rect=rect):
                self.assertGreater(rect.right, rect.left)
                self.assertGreater(rect.bottom, rect.top)

    def test_tray_start_stop(self):
        class_name = _test_class()
        icon = TrayIcon(lambda cmd: None, class_name=class_name)
        self.addCleanup(icon.stop)
        # 対話デスクトップが無い環境ではアイコンが出ないこともあるので icon_visible は問わない
        self.assertIs(icon.start(), True)
        thread = icon._thread
        self.assertTrue(thread.is_alive())
        self.assertTrue(_find_window(class_name))
        icon.stop()
        self.assertFalse(thread.is_alive())
        self.assertFalse(_find_window(class_name))

    def test_notify_existing_finds_tray(self):
        class_name = _test_class()
        received: queue.Queue = queue.Queue()  # on_command はトレイスレッドから呼ばれる
        icon = TrayIcon(received.put, class_name=class_name)
        self.addCleanup(icon.stop)
        self.assertIs(icon.start(), True)
        si = SingleInstance(mutex_name=_test_mutex(), tray_class=class_name)
        self.assertIs(si.notify_existing(), True)
        try:
            cmd = received.get(timeout=WAIT)
        except queue.Empty:
            self.fail(f"トレイに命令が {WAIT:.0f} 秒以内に届かなかった")
        self.assertEqual(cmd, "show")


if __name__ == "__main__":
    unittest.main()
