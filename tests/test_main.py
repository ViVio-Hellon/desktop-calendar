import json
import logging
import logging.handlers
import os
import sqlite3
import tempfile
import time
import tkinter as tk
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from tests.ui_support import make_root
from desktop_calendar import __main__ as main_mod
from desktop_calendar.core import logsetup
from desktop_calendar.core.backup import create_backup, list_backups
from desktop_calendar.core.database import connect
from desktop_calendar.core.repository import EventRepository
from desktop_calendar.win.foreground import bring_to_front

ERROR_TEXT = "エラーが発生しました。詳しくはログを確認してください。\n{}"


def close_app_logging():
    logger = logging.getLogger(logsetup.LOGGER_NAME)
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()


class FakeInstance:
    def __init__(self, ok=True):
        self.ok = ok
        self.acquired = 0
        self.notified = 0
        self.released = 0

    def acquire(self):
        self.acquired += 1
        return self.ok

    def notify_existing(self):
        self.notified += 1
        return True

    def release(self):
        self.released += 1


class FakeAutostart:
    """実アプリの Run キーの値（DesktopCalendar）に触れないための偽物。"""

    def __init__(self):
        self.refreshed = 0
        self.set_calls = []

    def is_enabled(self):
        return False

    def set_enabled(self, on):
        self.set_calls.append(on)

    def refresh_path_if_enabled(self):
        self.refreshed += 1


class FakeTray:
    def __init__(self, test, on_command, **kwargs):
        self.test = test
        self.on_command = on_command
        self.kwargs = kwargs
        self.started = 0
        self.stopped = 0
        self.checks = []
        test.trays.append(self)

    def start(self):
        self.started += 1
        return self.test.tray_ok

    def stop(self):
        self.stopped += 1

    def set_checks(self, topmost, autostart):
        self.checks.append((topmost, autostart))


class TestSetupLogging(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(close_app_logging)
        self.base = Path(tmp.name)

    def _file_handlers(self, logger):
        return [h for h in logger.handlers
                if isinstance(h, logging.handlers.RotatingFileHandler)]

    def test_rotating_file_handler(self):
        logger = logsetup.setup_logging(self.base)
        handlers = self._file_handlers(logger)
        self.assertEqual(len(handlers), 1)
        h = handlers[0]
        # Windows の一時フォルダは短い名前（RUNNER~1 など）のことがあるので、同じファイルかで比べる
        self.assertTrue(os.path.samefile(h.baseFilename, self.base / "app.log"))
        self.assertEqual(h.maxBytes, 1_000_000)
        self.assertEqual(h.backupCount, 3)
        self.assertEqual(h.encoding, "utf-8")
        logger.info("起動テスト")
        h.flush()
        self.assertIn("起動テスト", (self.base / "app.log").read_text(encoding="utf-8"))

    def test_idempotent(self):
        a = logsetup.setup_logging(self.base)
        b = logsetup.setup_logging(self.base)
        self.assertIs(a, b)
        self.assertEqual(len(self._file_handlers(a)), 1)

    def test_new_dir_replaces_handler(self):
        logsetup.setup_logging(self.base / "one")
        logger = logsetup.setup_logging(self.base / "two")
        handlers = self._file_handlers(logger)
        self.assertEqual(len(handlers), 1)
        self.assertTrue(os.path.samefile(handlers[0].baseFilename,
                                         self.base / "two" / "app.log"))


class MainTestBase(unittest.TestCase):
    def setUp(self):
        make_root().destroy()  # Tk が使えなければスキップ
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(close_app_logging)
        self.home = Path(tmp.name) / "home"
        self.db = self.home / "calendar.db"
        self.log_path = self.home / "logs" / "app.log"
        self.instance = FakeInstance()
        self.autostart = FakeAutostart()
        self.trays = []
        self.tray_ok = False
        self.during_mainloop = None
        self.mainloop_calls = 0
        self.messagebox = mock.Mock()
        self.messagebox.askyesno.return_value = True
        self.native_errors = []
        test = self

        def fake_mainloop(root, n=0):
            test.mainloop_calls += 1
            if test.during_mainloop is not None:
                test.during_mainloop(root)

        for p in (mock.patch.dict(os.environ, {"DESKTOP_CALENDAR_HOME": str(self.home)}),
                  mock.patch.object(main_mod, "SingleInstance", lambda: self.instance),
                  mock.patch.object(main_mod, "Autostart", lambda: self.autostart),
                  mock.patch.object(main_mod, "TrayIcon",
                                    lambda on_command, **kw: FakeTray(self, on_command, **kw)),
                  mock.patch.object(main_mod, "messagebox", self.messagebox),
                  mock.patch.object(main_mod, "native_error_box",
                                    lambda title, msg: self.native_errors.append((title, msg)) or True),
                  mock.patch.object(tk.Tk, "mainloop", fake_mainloop)):
            p.start()
            self.addCleanup(p.stop)

    def run_main(self):
        code = main_mod.main([])
        for h in logging.getLogger(logsetup.LOGGER_NAME).handlers:
            h.flush()
        return code

    def log_text(self):
        return self.log_path.read_text(encoding="utf-8")

    def prepare_db(self, *events):
        self.home.mkdir(parents=True, exist_ok=True)
        conn = connect(self.db)
        try:
            repo = EventRepository(conn)
            for title, d, memo in events:
                repo.add(title, d, None, memo)
        finally:
            conn.close()


class TestMainStartup(MainTestBase):
    def test_second_instance_exits_without_opening_db(self):
        self.instance.ok = False
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.instance.notified, 1)
        self.assertFalse(self.db.exists())
        self.assertEqual(self.trays, [])
        self.assertEqual(self.mainloop_calls, 0)

    def test_normal_startup_creates_files(self):
        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.mainloop_calls, 1)
        self.assertTrue(self.db.exists())
        self.assertTrue((self.home / "settings.json").exists())
        self.assertTrue(self.log_path.exists())
        backups = list_backups(self.home / "backup")
        self.assertEqual([b.created.date() for b in backups], [date.today()])
        # 後片付け
        self.assertEqual(len(self.trays), 1)
        self.assertEqual(self.trays[0].started, 1)
        self.assertEqual(self.trays[0].stopped, 1)
        self.assertEqual(self.instance.released, 1)
        self.messagebox.showerror.assert_not_called()

    def test_log_does_not_contain_event_titles(self):
        self.prepare_db(("秘密の予定", date.today(), "秘密のメモ"))
        self.assertEqual(self.run_main(), 0)
        text = self.log_text()
        self.assertTrue(text.strip())  # 起動・終了は記録される
        self.assertNotIn("秘密の予定", text)
        self.assertNotIn("秘密のメモ", text)

    def test_services_wired_and_tray_quit_ends_mainloop(self):
        self.tray_ok = True
        built = []
        real_app = main_mod.CalendarApp

        def capture(*args, **kwargs):
            app = real_app(*args, **kwargs)
            built.append(app)
            return app

        def run_until_closed(root):
            self.trays[0].on_command("quit")  # トレイスレッドからの命令
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    root.update()
                    root.winfo_exists()  # 破棄後は TclError（update だけでは出ない）
                except tk.TclError:
                    return
                time.sleep(0.01)
            self.fail("quit command did not reach the app")

        monitor_roots = []
        real_get_monitors = main_mod.get_monitors

        def get_monitors(root):
            monitor_roots.append(root)
            return real_get_monitors(root)

        self.during_mainloop = run_until_closed
        with mock.patch.object(main_mod, "CalendarApp", capture), \
                mock.patch.object(main_mod, "get_monitors", get_monitors):
            self.assertEqual(self.run_main(), 0)
        services = built[0].services
        tray = self.trays[0]
        self.assertIs(services.tray_available, True)
        self.assertEqual(services.tray_checks, tray.set_checks)
        self.assertIs(services.bring_to_front, bring_to_front)
        self.assertEqual(monitor_roots, [built[0].root])  # 窓の配置にモニター情報を使った
        self.assertEqual(services.paths.db, self.db)
        self.assertTrue(tray.checks)  # 起動時に ✓ を同期した
        self.assertEqual(tray.stopped, 1)
        self.assertEqual(self.instance.released, 1)
        self.assertTrue((self.home / "settings.json").exists())

    def test_tray_unavailable_passed_to_app(self):
        self.tray_ok = False
        built = []
        real_app = main_mod.CalendarApp

        def capture(*args, **kwargs):
            built.append(real_app(*args, **kwargs))
            return built[-1]

        with mock.patch.object(main_mod, "CalendarApp", capture):
            self.assertEqual(self.run_main(), 0)
        self.assertIs(built[0].services.tray_available, False)

    def test_daily_backup_failure_is_only_logged(self):
        with mock.patch.object(main_mod, "daily_backup", side_effect=OSError("disk full")):
            self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.mainloop_calls, 1)
        self.assertIn("disk full", self.log_text())
        self.messagebox.showerror.assert_not_called()

    def test_autostart_path_refreshed(self):
        built = []
        real_app = main_mod.CalendarApp

        def capture(*args, **kwargs):
            built.append(real_app(*args, **kwargs))
            return built[-1]

        with mock.patch.object(main_mod, "CalendarApp", capture):
            self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.autostart.refreshed, 1)
        self.assertIs(built[0].services.autostart, self.autostart)  # 本物のレジストリは使わない


class TestMainIcal(MainTestBase):
    def _fetch_patch(self, fetch):
        from desktop_calendar.ical import fetch as fetch_mod
        return mock.patch.object(fetch_mod, "fetch_text", fetch)

    def test_startup_never_fetches(self):
        from desktop_calendar.ical.url_store import save_url
        self.home.mkdir(parents=True, exist_ok=True)
        save_url(self.home / "google_ical.bin", "https://example.invalid/secret.ics")
        calls = []
        with self._fetch_patch(lambda url, **kw: calls.append(url) or ""):
            self.assertEqual(self.run_main(), 0)
        self.assertEqual(calls, [])
        self.assertNotIn("example.invalid", self.log_text())

    def test_tray_ical_settings_reaches_app(self):
        self.tray_ok = True
        built = []
        real_app = main_mod.CalendarApp

        def capture(*args, **kwargs):
            built.append(real_app(*args, **kwargs))
            return built[-1]

        def run(root):
            with mock.patch.object(built[0], "ical_settings") as opened:
                self.trays[0].on_command("ical_settings")
                deadline = time.monotonic() + 5
                while not opened.called and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
            self.assertTrue(opened.called)

        self.during_mainloop = run
        with mock.patch.object(main_mod, "CalendarApp", capture):
            self.assertEqual(self.run_main(), 0)

    def test_cleanup_during_fetch_still_closes(self):
        import threading
        from desktop_calendar.ical.url_store import save_url
        self.home.mkdir(parents=True, exist_ok=True)
        save_url(self.home / "google_ical.bin", "https://example.invalid/secret.ics")
        gate = threading.Event()
        self.addCleanup(gate.set)
        built = []
        real_app = main_mod.CalendarApp

        def capture(*args, **kwargs):
            built.append(real_app(*args, **kwargs))
            return built[-1]

        self.during_mainloop = lambda root: built[0].start_fetch()
        with mock.patch.object(main_mod, "CalendarApp", capture), \
                self._fetch_patch(lambda url, **kw: gate.wait(5) and ""):
            self.assertEqual(self.run_main(), 0)
            gate.set()
            built[0]._fetch_thread.join(5)
        self.assertTrue(built[0]._closed)
        self.assertEqual(self.instance.released, 1)
        self.assertTrue((self.home / "settings.json").exists())


class TestMainRecovery(MainTestBase):
    def test_corrupt_db_asks_restore_with_exact_text(self):
        self.prepare_db(("会議", date(2026, 12, 6), ""))
        conn = connect(self.db)
        create_backup(conn, self.home / "backup", datetime(2026, 12, 6, 9, 5, 0))
        conn.close()
        self.db.write_bytes(b"not a database" * 200)
        self.assertEqual(self.run_main(), 0)
        self.messagebox.askyesno.assert_called_once_with(
            "カレンダー",
            "予定データを読み込めませんでした。\n2026/12/06 09:05 のバックアップから復元しますか？\n"
            "（元のファイルは保存してあります）")
        conn = connect(self.db)
        try:
            titles = [e.title for e in EventRepository(conn).list_by_date(date(2026, 12, 6))]
        finally:
            conn.close()
        self.assertEqual(titles, ["会議"])
        self.assertEqual(len(list(self.home.glob("calendar.db.broken_*"))), 1)

    def test_database_unavailable_returns_1_and_keeps_file(self):
        self.prepare_db(("会議", date(2026, 12, 6), ""))
        raw = sqlite3.connect(self.db)
        raw.execute("PRAGMA user_version = 99")  # 新しい版のデータ
        raw.commit()
        raw.close()
        os.utime(self.db, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
        before = (self.db.read_bytes(), self.db.stat().st_mtime_ns)
        self.assertEqual(self.run_main(), 1)
        self.assertEqual((self.db.read_bytes(), self.db.stat().st_mtime_ns), before)
        self.assertEqual(list(self.home.glob("calendar.db.*")), [])
        self.assertEqual(list_backups(self.home / "backup"), [])
        self.assertFalse((self.home / "settings.json").exists())
        self.assertEqual(self.trays, [])
        self.assertEqual(self.mainloop_calls, 0)
        self.messagebox.showerror.assert_called_once()
        title, message = self.messagebox.showerror.call_args.args
        self.assertEqual(title, "カレンダー")
        self.assertIn("変更していません", message)
        self.assertIn(str(self.log_path), message)
        self.assertEqual(self.instance.released, 1)
        self.assertIn("database unavailable", self.log_text())


class TestMainDataFolder(MainTestBase):
    def write_location(self, folder):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "location.json").write_text(
            json.dumps({"data_dir": str(folder)}), encoding="utf-8")

    def test_configured_folder_is_used(self):
        data = self.home.parent / "data"
        data.mkdir()
        connect(data / "calendar.db").close()
        self.write_location(data)
        self.assertEqual(self.run_main(), 0)
        self.assertTrue((data / "calendar.db").exists())
        self.assertTrue((data / "backup").is_dir())
        self.assertFalse(self.db.exists())
        self.assertTrue((self.home / "settings.json").exists())
        self.assertTrue(self.log_path.exists())
        self.messagebox.askyesno.assert_not_called()

    def test_missing_folder_yes_opens_default(self):
        data = self.home.parent / "外付け" / "data"
        self.write_location(data)
        self.messagebox.askyesno.return_value = True
        self.assertEqual(self.run_main(), 0)
        self.messagebox.askyesno.assert_called_once_with(
            "カレンダー", f"保存先 {data} を開けません。\n"
                         f"［はい］既定の場所 {self.home} で開く／［いいえ］終了")
        self.assertFalse(data.exists())
        self.assertFalse(data.parent.exists())
        self.assertTrue(self.db.exists())
        saved = json.loads((self.home / "location.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(saved["data_dir"]), self.home.absolute())
        self.assertEqual(self.mainloop_calls, 1)

    def test_missing_folder_no_exits(self):
        data = self.home.parent / "外付け"
        self.write_location(data)
        self.messagebox.askyesno.return_value = False
        self.assertEqual(self.run_main(), 0)
        self.assertFalse(data.exists())
        self.assertFalse(self.db.exists())
        self.assertEqual(self.mainloop_calls, 0)
        self.assertEqual(self.trays, [])
        saved = json.loads((self.home / "location.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(saved["data_dir"]), data)
        self.assertEqual(self.instance.released, 1)

    BROKEN_Q = "保存先の記録（location.json）を読めません。\n［はい］既定の場所 {} で開く／［いいえ］終了"

    def test_broken_location_yes_opens_default(self):
        self.home.mkdir(parents=True)
        (self.home / "location.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.run_main(), 0)
        self.messagebox.askyesno.assert_called_once_with(
            "カレンダー", self.BROKEN_Q.format(self.home))
        self.assertTrue(self.db.exists())
        saved = json.loads((self.home / "location.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(saved["data_dir"]), self.home.absolute())
        self.assertIn("broken location.json", self.log_text())

    def test_broken_location_no_exits(self):
        self.home.mkdir(parents=True)
        (self.home / "location.json").write_text("{broken", encoding="utf-8")
        self.messagebox.askyesno.return_value = False
        self.assertEqual(self.run_main(), 0)
        self.assertFalse(self.db.exists())
        self.assertEqual(self.mainloop_calls, 0)
        self.assertEqual((self.home / "location.json").read_text(encoding="utf-8"), "{broken")

    def test_missing_location_asks_nothing(self):
        self.assertEqual(self.run_main(), 0)
        self.messagebox.askyesno.assert_not_called()
        self.assertFalse((self.home / "location.json").exists())

    def test_folder_without_db_is_unavailable(self):
        data = self.home.parent / "empty"
        data.mkdir()
        self.write_location(data)
        self.messagebox.askyesno.return_value = False
        self.assertEqual(self.run_main(), 0)
        self.messagebox.askyesno.assert_called_once_with(
            "カレンダー", f"保存先 {data} を開けません。\n"
                         f"［はい］既定の場所 {self.home} で開く／［いいえ］終了")
        self.assertEqual(list(data.iterdir()), [])

    def test_rewrite_failure_continues_in_default(self):
        data = self.home.parent / "gone"
        self.write_location(data)
        with mock.patch.object(main_mod, "save_data_dir", side_effect=OSError("denied")):
            self.assertEqual(self.run_main(), 0)
        self.messagebox.showinfo.assert_called_once_with(
            "カレンダー", "保存先の記録を書き換えられませんでした（今回は既定の場所で開きます）")
        self.assertTrue(self.db.exists())
        self.assertEqual(self.mainloop_calls, 1)
        self.assertIn("could not rewrite location.json", self.log_text())


class TestMainErrors(MainTestBase):
    def test_cleanup_runs_when_app_construction_fails(self):
        with mock.patch.object(main_mod, "CalendarApp", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_main(), 1)
        self.messagebox.showerror.assert_called_once_with(
            "カレンダー", ERROR_TEXT.format(self.log_path))
        self.assertEqual(self.trays[0].stopped, 1)
        self.assertEqual(self.instance.released, 1)
        self.assertEqual(self.mainloop_calls, 0)
        text = self.log_text()
        self.assertIn("RuntimeError: boom", text)
        self.assertIn("Traceback", text)

    def test_error_dialog_failure_falls_back_to_native_box(self):
        """Tk でエラー画面を出せないとき（Tk の部品が無いなど）も、Windows 標準の画面で知らせる。"""
        self.messagebox.showerror.side_effect = tk.TclError("no display")
        with mock.patch.object(main_mod, "CalendarApp", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_main(), 1)
        self.assertIn("RuntimeError: boom", self.log_text())
        self.assertIn("could not show the error dialog", self.log_text())
        self.assertEqual(self.instance.released, 1)
        self.assertEqual(len(self.native_errors), 1)
        title, message = self.native_errors[0]
        self.assertEqual(title, main_mod.APP_TITLE)
        self.assertIn(str(self.log_path), message)

    def test_tk_unusable_at_start_shows_native_box(self):
        """tk.Tk() 自体が失敗しても（実機で起きた Tk の部品欠け）、黙って終わらない。"""
        with mock.patch.object(main_mod.tk, "Tk", side_effect=tk.TclError("Can't find a usable tk.tcl")):
            self.assertEqual(self.run_main(), 1)
        self.assertIn("usable tk.tcl", self.log_text())
        self.assertEqual(len(self.native_errors), 1)
        self.assertEqual(self.instance.released, 1)

    def test_native_box_failure_is_only_logged(self):
        self.messagebox.showerror.side_effect = tk.TclError("no display")

        def broken(title, msg):
            raise OSError("no user32")

        with mock.patch.object(main_mod, "native_error_box", broken), \
             mock.patch.object(main_mod, "CalendarApp", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_main(), 1)
        self.assertIn("could not show the native error box", self.log_text())

    def test_tk_callback_exception_logged_and_shown(self):
        def raise_in_callback(root):
            def bad():
                raise ValueError("callback failed")
            root.after(0, bad)
            root.update()

        self.during_mainloop = raise_in_callback
        self.assertEqual(self.run_main(), 0)
        self.messagebox.showerror.assert_called_once_with(
            "カレンダー", ERROR_TEXT.format(self.log_path))
        self.assertIn("ValueError: callback failed", self.log_text())

    def test_mainloop_exception_returns_1_and_cleans_up(self):
        def explode(root):
            raise RuntimeError("loop died")

        self.during_mainloop = explode
        self.assertEqual(self.run_main(), 1)
        self.messagebox.showerror.assert_called_once_with(
            "カレンダー", ERROR_TEXT.format(self.log_path))
        self.assertEqual(self.trays[0].stopped, 1)
        self.assertEqual(self.instance.released, 1)
        self.assertTrue((self.home / "settings.json").exists())


if __name__ == "__main__":
    unittest.main()
