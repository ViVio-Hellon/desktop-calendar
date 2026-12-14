import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.ui_support import make_root
from desktop_calendar.app import AppServices, CalendarApp
from desktop_calendar.core import database
from desktop_calendar.core.backup import BackupInfo, create_backup, list_backups
from desktop_calendar.core.geometry import Rect
from desktop_calendar.core.repository import EventRepository, ImportedEvent
from desktop_calendar.core.settings import Settings, load_settings
from desktop_calendar.ical.fetch import FetchError
from desktop_calendar.ical.service import IcalService
from desktop_calendar.ical.url_store import load_url, save_url
from desktop_calendar.ui.ical_dialogs import UrlEdit
from desktop_calendar.ui import theme
from desktop_calendar.ui.event_dialog import DialogResult
from desktop_calendar.win.paths import AppPaths

D = date
JST = timezone(timedelta(hours=9))
URL = "https://calendar.google.com/calendar/ical/secret-xyz/basic.ics"


def ics(*events):
    body = "".join(f"BEGIN:VEVENT\r\nUID:{u}\r\nSUMMARY:{t}\r\nDTSTART;VALUE=DATE:{d}\r\n"
                   "END:VEVENT\r\n" for u, t, d in events)
    return "BEGIN:VCALENDAR\r\n" + body + "END:VCALENDAR\r\n"


TWO = ics(("a", "G会議", "20261207"), ("b", "G出張", "20261215"))
DPI_100 = 96 / 72   # tk scaling（1pt あたりの画素数）: Windows の表示スケール 100%
DPI_150 = 144 / 72  # 150%


class FakeAutostart:
    def __init__(self, on=False, fail=False):
        self.on = on
        self.fail = fail
        self.calls = []

    def is_enabled(self):
        return self.on

    def set_enabled(self, on):
        self.calls.append(on)
        if self.fail:
            raise OSError("registry")
        self.on = on


def save(title, d, start=None, memo=""):
    return DialogResult("save", title, d, start, memo)


class AppTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.paths = AppPaths.for_dirs(base)
        self.paths.backup_dir.mkdir()
        self.paths.log_dir.mkdir()
        self.conn = database.connect(self.paths.db)
        self.repo = EventRepository(self.conn)
        self.root = make_root()
        # 既定・最小サイズの数値を確かめるテストのため、中身の大きさは文字の形に左右させない
        # （中身に合わせて広がることは ContentSizeTests で実物の大きさで確かめる）
        size = mock.patch("desktop_calendar.app._content_size", return_value=(0, 0))
        size.start()
        self.addCleanup(size.stop)
        self.today = D(2026, 12, 7)
        self.autostart = FakeAutostart()
        self.answers = []        # ask_event の戻り値（先頭から）
        self.asked = []          # (呼ばれた時の root.state(), kwargs)
        self.on_ask = None       # ask_event 内で実行する処理
        self.on_confirm = None   # confirm 内で実行する処理
        self.confirm_answer = True
        self.confirms = []
        self.notes = []
        self.checks = []
        self.chosen = None
        self.choose_calls = []
        self.choose_states = []
        self.details = []
        self.app = None
        self.fetch_calls = []
        self.fetch_text = None   # 取得で返す本文（例外なら送出）
        self.fetch_gate = None   # threading.Event: set されるまで取得を止める
        self.ical = IcalService(self.paths, fetch=self._fetch, local_tz=JST,
                                today=lambda: self.today,
                                now=lambda: datetime(2026, 12, 7, 10, 30))
        self.url_edits = []      # edit_url の戻り値（先頭から）
        self.url_asked = []      # edit_url に渡された registered
        self.results = []
        self.change_asks = 0
        self.change_answer = False
        self.location_actions = []  # 保存先の画面で押すボタン（"choose" / "default" / None）
        self.location_asked = []    # (現在の保存先, 既定か)
        self.dirs = []              # askdirectory の戻り値
        self.existing_answers = []  # 予定のある保存先での選択（"move" / "use" / None）
        self.existing_asked = 0

    def tearDown(self):
        if self.fetch_gate is not None:
            self.fetch_gate.set()
        thread = getattr(self.app, "_fetch_thread", None)
        if thread is not None:
            thread.join(5)  # 取得スレッドを終えてから Tk を壊す
        if self.app is not None:
            self.app.conn.close()
        self.conn.close()
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self._tmp.cleanup()

    # --- 注入する偽物 ---
    def _ask(self, master, **kw):
        self.asked.append((master.state(), kw))
        if self.on_ask:
            self.on_ask()
        return self.answers.pop(0)

    def _confirm(self, msg):
        self.confirms.append(msg)
        if self.on_confirm:
            self.on_confirm()
        return self.confirm_answer

    def _fetch(self, url):
        self.fetch_calls.append(url)
        if self.fetch_gate is not None:
            self.fetch_gate.wait(5)
        if isinstance(self.fetch_text, Exception):
            raise self.fetch_text
        return self.fetch_text

    def _ask_change(self):
        self.change_asks += 1
        return self.change_answer

    def _edit_url(self, master, registered_host, source=None):
        self.url_asked.append(registered_host)
        return self.url_edits.pop(0) if self.url_edits else None

    def _choose_location(self, master, current, is_default):
        self.location_asked.append((current, is_default))
        return self.location_actions.pop(0) if self.location_actions else None

    def _choose_existing(self, master):
        self.existing_asked += 1
        return self.existing_answers.pop(0) if self.existing_answers else None

    def _ask_directory(self, master):
        return self.dirs.pop(0) if self.dirs else ""

    def _choose(self, backups):
        self.choose_states.append(self.root.state())
        self.choose_calls.append(backups)
        return self.chosen

    def make_app(self, settings=None, *, tray=False, monitors=None):
        services = AppServices(paths=self.paths, autostart=self.autostart,
                               tray_available=tray, monitors=monitors,
                               tray_checks=lambda t, a: self.checks.append((t, a)))
        self.app = CalendarApp(self.root, self.conn, settings or Settings(), services,
                               today=lambda: self.today, ask_event=self._ask,
                               confirm=self._confirm, notify=self.notes.append,
                               choose_backup=self._choose,
                               show_detail=lambda m, ev: self.details.append(ev),
                               ical_service=self.ical, edit_url=self._edit_url,
                               show_result=self.results.append,
                               ask_change_url=self._ask_change,
                               choose_location=self._choose_location,
                               ask_directory=self._ask_directory,
                               choose_existing=self._choose_existing)
        self.root.update()
        return self.app

    # --- 観察 ---
    def has_dot(self, d):
        cv = self.app.view.canvas
        return bool(set(cv.find_withtag("dot")) & set(cv.find_withtag(f"cell_{d.isoformat()}")))

    def panel_titles(self):
        tree = self.app.panel.tree
        return [tree.item(i)["values"][1] for i in tree.get_children()]

    def wait_fetch(self, app, seconds=5):
        end = time.monotonic() + seconds
        while app.fetching and time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(app.fetching)

    def pump(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)


class StartupAndNavigationTests(AppTestBase):
    def test_startup_shows_today(self):
        self.repo.add("設備点検", D(2026, 12, 7), "09:00")
        self.repo.add("忘年会", D(2026, 12, 18))
        app = self.make_app()
        self.assertEqual((app.year, app.month), (2026, 12))
        self.assertEqual(app.selected, D(2026, 12, 7))
        self.assertEqual(app.today_date, D(2026, 12, 7))
        self.assertEqual(self.panel_titles(), ["設備点検"])
        self.assertEqual(app.panel.heading_text(), "12月7日（月）の予定")
        self.assertTrue(self.has_dot(D(2026, 12, 18)))
        self.assertEqual(self.root.title(), "カレンダー")

    def test_shift_month_keeps_day_or_month_end(self):
        app = self.make_app()
        app.select(D(2027, 1, 31))
        app.shift_month(-1)
        self.assertEqual((app.year, app.month, app.selected), (2026, 12, D(2026, 12, 31)))
        app.select(D(2027, 1, 31))
        app.shift_month(1)
        self.assertEqual((app.year, app.month, app.selected), (2027, 2, D(2027, 2, 28)))

    def test_shift_month_stops_at_range_edges(self):
        app = self.make_app()
        app.select(D(2000, 1, 15))
        app.shift_month(-1)
        self.assertEqual((app.year, app.month, app.selected), (2000, 1, D(2000, 1, 15)))
        app.select(D(2100, 12, 15))
        app.shift_month(1)
        self.assertEqual((app.year, app.month, app.selected), (2100, 12, D(2100, 12, 15)))

    def _key(self, keysym):
        self.root.focus_force()
        self.root.update()
        self.root.event_generate(f"<{keysym}>")
        self.root.update()

    def test_keys_page_up_down_home(self):
        app = self.make_app()
        app.select(D(2027, 1, 31))
        self._key("Prior")
        self.assertEqual(app.selected, D(2026, 12, 31))
        app.select(D(2027, 1, 31))
        self._key("Next")
        self.assertEqual((app.year, app.month, app.selected), (2027, 2, D(2027, 2, 28)))
        self._key("Home")
        self.assertEqual((app.year, app.month, app.selected), (2026, 12, D(2026, 12, 7)))

    def test_select_other_month_moves_month(self):
        app = self.make_app()
        app.select(D(2027, 1, 2))
        self.assertEqual((app.year, app.month), (2027, 1))

    def test_go_today(self):
        app = self.make_app()
        app.select(D(2027, 5, 5))
        app.go_today()
        self.assertEqual((app.year, app.month, app.selected), (2026, 12, D(2026, 12, 7)))

    def test_date_rollover_moves_today_only(self):
        self.today = D(2026, 12, 31)
        app = self.make_app()
        self.today = D(2027, 1, 1)
        app.check_date_rollover()
        self.assertEqual(app.today_date, D(2027, 1, 1))
        self.assertEqual((app.year, app.month, app.selected), (2026, 12, D(2026, 12, 31)))
        # 翌月の薄い日として表示中の 1/1 は今日の丸にしない（表示月外）
        self.assertEqual(app.view.canvas.find_withtag("today"), ())

    def test_date_rollover_reschedules(self):
        app = self.make_app()
        with mock.patch.object(self.root, "after", wraps=self.root.after) as after:
            app.check_date_rollover()
        self.assertEqual(after.call_args[0][0], 60000)


class GoogleEventTests(AppTestBase):
    def _add_google(self, start, end=None, end_time=None):
        self.repo.apply_import([ImportedEvent("k1", "h", "年末会議", D(2026, 12, 30), start,
                                              end, end_time, "メモ")], [], [])

    def _rows(self):
        tree = self.app.panel.tree
        return [tuple(tree.item(i)["values"]) for i in tree.get_children()]

    def test_period_rows_per_day(self):
        self.repo.add("ローカル", D(2026, 12, 31))
        self._add_google("09:00", D(2027, 1, 2), "17:00")
        self.today = D(2026, 12, 31)
        self.make_app()
        self.assertEqual(self._rows(), [("終日", "ローカル"), ("〜", "G  年末会議")])
        self.app.select(D(2026, 12, 30))
        self.assertEqual(self._rows(), [("09:00", "G  年末会議")])

    def test_all_day_label_for_untimed_local(self):
        self.repo.add("a", D(2026, 12, 7))
        self.make_app()
        self.assertEqual(self._rows(), [("終日", "a")])

    def test_edit_and_delete_on_google_row_open_detail_only(self):
        self._add_google(None)
        self.today = D(2026, 12, 30)
        app = self.make_app()
        gid = app.panel.row_ids()[0]
        app.edit_event(gid)
        app.delete_event(gid)
        app.show_event_detail(gid)
        self.assertEqual([e.title for e in self.details], ["年末会議"] * 2)
        self.assertEqual((self.asked, self.confirms), ([], []))
        self.assertEqual(len(self.repo.list_by_date(D(2026, 12, 30))), 1)


class EventFlowTests(AppTestBase):
    def test_add_event_saves_and_shows(self):
        app = self.make_app()
        self.answers = [save("棚卸準備", D(2026, 12, 7), "14:00")]
        app.add_event()
        self.assertEqual(self.asked[0][1]["event_date"], D(2026, 12, 7))
        self.assertEqual([e.title for e in self.repo.list_by_date(D(2026, 12, 7))], ["棚卸準備"])
        self.assertEqual(self.panel_titles(), ["棚卸準備"])
        self.assertTrue(self.has_dot(D(2026, 12, 7)))

    def test_add_event_on_other_date_selects_it(self):
        app = self.make_app()
        self.answers = [save("出張", D(2027, 1, 20))]
        app.add_event(D(2026, 12, 10))
        self.assertEqual(self.asked[0][1]["event_date"], D(2026, 12, 10))
        self.assertEqual((app.year, app.month, app.selected), (2027, 1, D(2027, 1, 20)))
        self.assertEqual(self.panel_titles(), ["出張"])
        self.assertTrue(self.has_dot(D(2027, 1, 20)))

    def test_add_event_cancelled(self):
        app = self.make_app()
        self.answers = [None]
        app.add_event()
        self.assertEqual(self.repo.list_by_date(D(2026, 12, 7)), [])

    def test_add_event_shows_window_before_dialog(self):
        app = self.make_app(tray=True)
        app.hide_window()
        self.root.update()
        self.assertEqual(self.root.state(), "withdrawn")
        self.answers = [None]
        app.add_event()
        self.assertEqual(self.asked[0][0], "normal")

    def test_edit_event_shows_window_before_dialog(self):
        eid = self.repo.add("会議", D(2026, 12, 7))
        app = self.make_app(tray=True)
        app.hide_window()
        self.answers = [None]
        app.edit_event(eid)
        self.assertEqual(self.asked[0][0], "normal")

    def test_edit_event_date_change_moves_mark(self):
        eid = self.repo.add("会議", D(2026, 12, 7), "10:00", "memo")
        app = self.make_app()
        self.assertTrue(self.has_dot(D(2026, 12, 7)))
        self.answers = [save("会議", D(2026, 12, 9), "10:00", "memo")]
        app.edit_event(eid)
        kw = self.asked[0][1]
        self.assertEqual((kw["title"], kw["event_date"], kw["start_time"], kw["memo"], kw["editing"]),
                         ("会議", D(2026, 12, 7), "10:00", "memo", True))
        self.assertFalse(self.has_dot(D(2026, 12, 7)))
        self.assertTrue(self.has_dot(D(2026, 12, 9)))
        self.assertEqual(app.selected, D(2026, 12, 9))
        self.assertEqual(self.panel_titles(), ["会議"])

    def test_edit_event_deleted_meanwhile(self):
        eid = self.repo.add("会議", D(2026, 12, 7))
        app = self.make_app()
        self.on_ask = lambda: self.repo.delete(eid)
        self.answers = [save("会議2", D(2026, 12, 7))]
        app.edit_event(eid)
        self.assertEqual(self.notes, ["この予定は削除されています。"])
        self.assertEqual(self.panel_titles(), [])

    def test_edit_missing_event_just_refreshes(self):
        app = self.make_app()
        app.edit_event(999)
        self.assertEqual(self.asked, [])

    def test_delete_event_needs_confirm(self):
        eid = self.repo.add("会議", D(2026, 12, 7))
        app = self.make_app()
        self.confirm_answer = False
        app.delete_event(eid)
        self.assertEqual(self.confirms, ["「会議」を削除しますか？"])
        self.assertIsNotNone(self.repo.get(eid))
        self.confirm_answer = True
        app.delete_event(eid)
        self.assertIsNone(self.repo.get(eid))
        self.assertEqual(self.panel_titles(), [])
        self.assertFalse(self.has_dot(D(2026, 12, 7)))

    def test_dialog_delete_goes_through_confirm(self):
        eid = self.repo.add("会議", D(2026, 12, 7))
        app = self.make_app()
        self.confirm_answer = False
        self.answers = [DialogResult("delete", "会議", D(2026, 12, 7), None, "")]
        app.edit_event(eid)
        self.assertEqual(self.confirms, ["「会議」を削除しますか？"])
        self.assertIsNotNone(self.repo.get(eid))
        self.confirm_answer = True
        self.answers = [DialogResult("delete", "会議", D(2026, 12, 7), None, "")]
        app.edit_event(eid)
        self.assertIsNone(self.repo.get(eid))

    def test_delete_missing_event_does_not_confirm(self):
        app = self.make_app()
        app.delete_event(999)
        self.assertEqual(self.confirms, [])


class WindowTests(AppTestBase):
    def test_close_without_tray_quits(self):
        app = self.make_app(tray=False)
        with mock.patch.object(app, "quit", wraps=app.quit) as q:
            app.on_close()
        q.assert_called_once_with()
        with self.assertRaises(tk.TclError):
            self.root.winfo_exists()

    def test_close_with_tray_quits(self):
        """✕ はトレイがあっても完全に終了する（トレイに残さない）。"""
        app = self.make_app(tray=True)
        with mock.patch.object(app, "quit", wraps=app.quit) as q:
            app.on_close()
        q.assert_called_once_with()
        with self.assertRaises(tk.TclError):
            self.root.winfo_exists()

    def test_wm_delete_window_quits(self):
        self.make_app(tray=True)
        self.root.tk.call(self.root.protocol("WM_DELETE_WINDOW"))
        with self.assertRaises(tk.TclError):
            self.root.winfo_exists()

    def test_start_brings_window_to_front(self):
        """起動したら窓を前面に出す（Windows で他の窓の後ろ・タスクバーだけに隠れない）。"""
        fronted = []
        services = AppServices(paths=self.paths, autostart=self.autostart, tray_available=True,
                               bring_to_front=lambda root: fronted.append(root.state()))
        self.app = CalendarApp(self.root, self.conn, Settings(), services,
                               today=lambda: self.today, ask_event=self._ask,
                               confirm=self._confirm, notify=self.notes.append,
                               choose_backup=self._choose, show_detail=lambda m, ev: self.details.append(ev))
        self.root.update()
        self.assertEqual(fronted, ["normal"])

    def test_start_shown_even_if_hidden_before(self):
        """前回トレイに隠したまま終わっても、起動したら必ず窓を出す。"""
        self.make_app(Settings(visible=False), tray=True)
        self.assertEqual(self.root.state(), "normal")

    def test_start_shown_without_tray_even_if_hidden_before(self):
        self.make_app(Settings(visible=False), tray=False)
        self.assertEqual(self.root.state(), "normal")

    def test_toggle_hides_maximized_window(self):
        app = self.make_app(tray=True)
        with mock.patch.object(self.root, "state", return_value="zoomed"):
            app.toggle_window()
        self.assertEqual(self.root.state(), "withdrawn")
        self.assertIs(app.settings.visible, False)

    def test_toggle_and_show(self):
        app = self.make_app(tray=True)
        app.toggle_window()
        self.assertEqual(self.root.state(), "withdrawn")
        app.toggle_window()
        self.assertEqual(self.root.state(), "normal")
        self.assertIs(app.settings.visible, True)
        app.handle_command("toggle")
        self.assertEqual(self.root.state(), "withdrawn")
        app.handle_command("show")
        self.assertEqual(self.root.state(), "normal")

    def test_set_topmost_saved(self):
        # Xvfb（WMなし）では表示中の窓の -topmost は読み返せないので、呼び出しを確認する
        app = self.make_app()
        with mock.patch.object(self.root, "attributes", wraps=self.root.attributes) as attrs:
            app.set_topmost(True)
            attrs.assert_called_with("-topmost", True)
            self.assertIs(load_settings(self.paths.settings).topmost, True)
            self.assertEqual(self.checks[-1], (True, False))
            app.handle_command("topmost")
            attrs.assert_called_with("-topmost", False)
        self.assertIs(load_settings(self.paths.settings).topmost, False)

    def test_topmost_restored_at_startup(self):
        self.make_app(Settings(topmost=True))
        self.assertTrue(int(self.root.attributes("-topmost")))

    def test_initial_geometry_uses_place_window(self):
        self.root.tk.call("tk", "scaling", DPI_100)  # Windows の 100%（96 dpi）
        mons = ([Rect(0, 0, 1280, 1024)], Rect(0, 0, 1280, 984))
        self.make_app(Settings(x=5000, y=5000), monitors=lambda: mons)
        self.assertEqual(self.root.geometry(), "260x430+1004+16")
        self.assertEqual(self.root.minsize(), (220, 360))

    def test_saved_geometry_restored(self):
        mons = ([Rect(0, 0, 1280, 1024)], Rect(0, 0, 1280, 984))
        self.make_app(Settings(x=100, y=120, width=300, height=500), monitors=lambda: mons)
        self.assertEqual(self.root.geometry(), "300x500+100+120")

    def test_move_saves_position_debounced(self):
        self.make_app()
        self.pump(0.7)  # 起動時の位置保存を済ませる
        before = load_settings(self.paths.settings)
        self.assertNotEqual((before.x, before.y), (50, 60))
        self.root.geometry("+50+60")
        self.root.update()
        self.pump(0.1)  # 500ms 未満ではまだ保存しない
        self.assertEqual(load_settings(self.paths.settings), before)
        self.pump(0.6)
        s = load_settings(self.paths.settings)
        self.assertEqual((s.x, s.y), (50, 60))

    def test_quit_saves_and_is_idempotent(self):
        app = self.make_app()
        self.root.geometry("280x400+70+80")
        self.root.update()
        app.quit()
        app.quit()
        s = load_settings(self.paths.settings)
        self.assertEqual((s.x, s.y, s.width, s.height, s.visible), (70, 80, 280, 400, True))

    def test_quit_while_hidden_remembers_hidden(self):
        app = self.make_app(tray=True)
        app.hide_window()
        app.handle_command("quit")
        self.assertIs(load_settings(self.paths.settings).visible, False)
        with self.assertRaises(tk.TclError):
            self.root.winfo_exists()

    def test_settings_save_error_is_logged(self):
        app = self.make_app()
        with mock.patch("desktop_calendar.app.save_settings", side_effect=OSError("disk")):
            with self.assertLogs("desktop_calendar.app", "WARNING"):
                app.set_topmost(True)
        self.assertIs(app.settings.topmost, True)

    def test_unknown_command_ignored(self):
        app = self.make_app()
        app.handle_command("bogus")
        self.assertEqual(self.notes, [])

    def test_show_window_brings_to_front_after_deiconify(self):
        app = self.make_app(tray=True)
        app.hide_window()
        fronted = []
        app.services.bring_to_front = lambda root: fronted.append((root, root.state()))
        app.handle_command("show")
        self.assertEqual(fronted, [(self.root, "normal")])
        app.handle_command("show")  # 表示中でも前面に出し直す
        self.assertEqual(len(fronted), 2)

    def test_bring_to_front_failure_is_logged_not_raised(self):
        app = self.make_app(tray=True)
        app.hide_window()

        def fail(root):
            raise OSError("SetForegroundWindow")

        app.services.bring_to_front = fail
        with self.assertLogs("desktop_calendar.app", "ERROR"):
            app.show_window()
        self.assertEqual(self.root.state(), "normal")
        self.assertIs(app.settings.visible, True)

    def test_bring_to_front_defaults_to_none(self):
        services = AppServices(paths=self.paths, autostart=self.autostart)
        self.assertIsNone(services.bring_to_front)


class HighDpiTests(AppTestBase):
    """高DPI: 既定・最小サイズと画素で決めた大きさを表示倍率に合わせる（100% は従来どおり）。"""

    MONS = ([Rect(0, 0, 3840, 2160)], Rect(0, 0, 3840, 2100))

    def make_scaled_app(self, scaling, settings=None):
        self.root.tk.call("tk", "scaling", scaling)
        return self.make_app(settings or Settings(), monitors=lambda: self.MONS)

    def size(self):
        w, h = self.root.geometry().split("+")[0].split("x")
        return int(w), int(h)

    def test_100_percent_is_unchanged(self):
        self.repo.add("会議", self.today)  # 今日の丸と予定の点を描かせる
        app = self.make_scaled_app(DPI_100)
        self.assertEqual(self.size(), (260, 430))
        self.assertEqual(self.root.minsize(), (220, 360))
        self.assertEqual(self.root.grid_rowconfigure(0)["minsize"], 200)
        self.assertEqual(self.root.grid_rowconfigure(1)["minsize"], 110)
        style = ttk.Style(self.root)
        self.assertEqual(int(style.lookup("Day.Treeview", "rowheight")), 22)
        self.assertEqual(app.panel.tree.column("time", "width"), 48)
        cv = app.view.canvas
        self.assertEqual(cv.coords(cv.find_withtag("rule")[0])[1], 20)
        self.assertEqual(self._oval_size(cv, "dot"), 5)
        self.assertLessEqual(self._oval_size(cv, "today"), 24)

    def test_150_percent_scales_default_and_minimum(self):
        self.repo.add("会議", self.today)
        app = self.make_scaled_app(DPI_150)
        w, h = self.size()
        self.assertAlmostEqual(w, 390, delta=1)
        self.assertAlmostEqual(h, 645, delta=1)
        mw, mh = self.root.minsize()
        self.assertAlmostEqual(mw, 330, delta=1)
        self.assertAlmostEqual(mh, 540, delta=1)
        self.assertAlmostEqual(self.root.grid_rowconfigure(0)["minsize"], 300, delta=1)
        self.assertAlmostEqual(self.root.grid_rowconfigure(1)["minsize"], 165, delta=1)
        self.assertAlmostEqual(app.panel.tree.column("time", "width"), 72, delta=1)
        cv = app.view.canvas
        self.assertAlmostEqual(cv.coords(cv.find_withtag("rule")[0])[1], 30, delta=1)
        self.assertAlmostEqual(self._oval_size(cv, "dot"), 7.5, delta=0.1)
        self.assertGreater(self._oval_size(cv, "today"), 24)
        self.assertLessEqual(self._oval_size(cv, "today"), 36.1)

    def test_saved_size_stays_in_saved_pixels(self):
        self.make_scaled_app(DPI_150, Settings(x=100, y=120, width=400, height=600))
        self.assertEqual(self.root.geometry(), "400x600+100+120")

    def test_header_fits_and_rows_not_clipped_at_100_percent(self):
        self._assert_fits(self.make_scaled_app(DPI_100))

    def test_header_fits_and_rows_not_clipped_at_150_percent(self):
        self._assert_fits(self.make_scaled_app(DPI_150))

    def _assert_fits(self, app):
        """既定サイズで見出しの部品が全部表示され、切れずに収まる。予定の行も文字が切れない。"""
        v = app.view
        head = v.title_label.master
        for w in (v.prev_btn, v.title_label, v.next_btn, v.today_btn):
            self.assertTrue(w.winfo_ismapped(), w)
            self.assertGreaterEqual(w.winfo_width(), w.winfo_reqwidth(), w)
            self.assertGreaterEqual(w.winfo_x(), 0, w)
            self.assertLessEqual(w.winfo_x() + w.winfo_width(), head.winfo_width(), w)
        font = theme.fonts(self.root)["day"]
        rowheight = int(ttk.Style(self.root).lookup("Day.Treeview", "rowheight"))
        self.assertGreaterEqual(rowheight, font.metrics("linespace") + 2)

    @staticmethod
    def _oval_size(cv, tag):
        x0, _y0, x1, _y1 = cv.coords(cv.find_withtag(tag)[0])
        return x1 - x0


class ContentSizeTests(AppTestBase):
    """最小サイズでも下の帯（Google・iCloud の2行とボタン・最終取得）が見切れない。"""

    def test_minimum_size_fits_content(self):
        size = mock.patch("desktop_calendar.app._content_size",
                          side_effect=lambda root: (root.update_idletasks(),
                                                    root.winfo_reqwidth(),
                                                    root.winfo_reqheight())[1:])
        with size:
            app = self.make_app()
        self.root.geometry("1x1")  # 最小サイズまで縮める
        self.root.update()
        min_w, min_h = self.root.minsize()
        self.assertGreaterEqual(self.root.winfo_width(), min_w)
        self.assertGreaterEqual(self.root.winfo_height(), min_h)
        for key in ("google", "icloud"):
            for w in (app.fetch_buttons[key], app.url_buttons[key], app.last_fetch_labels[key]):
                right = w.winfo_rootx() + w.winfo_reqwidth()
                bottom = w.winfo_rooty() + w.winfo_reqheight()
                self.assertLessEqual(right, self.root.winfo_rootx() + self.root.winfo_width(), w)
                self.assertLessEqual(bottom, self.root.winfo_rooty() + self.root.winfo_height(), w)

    def test_minimum_never_below_constants(self):
        self.root.tk.call("tk", "scaling", DPI_100)  # Windows の 100%（96 dpi）
        with mock.patch("desktop_calendar.app._content_size", return_value=(10, 10)):
            self.make_app()
        self.assertEqual(self.root.minsize(), (220, 360))


class TrayCommandTests(AppTestBase):
    def test_tray_checks_at_startup(self):
        self.autostart.on = True
        self.make_app(Settings(topmost=True))
        self.assertEqual(self.checks, [(True, True)])

    def test_autostart_toggle(self):
        app = self.make_app()
        app.handle_command("autostart")
        self.assertEqual(self.autostart.calls, [True])
        self.assertEqual(self.checks[-1], (False, True))
        app.handle_command("autostart")
        self.assertEqual(self.autostart.calls, [True, False])
        self.assertEqual(self.checks[-1], (False, False))

    def test_autostart_failure_notifies(self):
        self.autostart.fail = True
        app = self.make_app()
        with self.assertLogs("desktop_calendar.app", "WARNING"):
            app.handle_command("autostart")
        self.assertEqual(self.notes, ["自動起動の設定を変更できませんでした。"])
        self.assertEqual(self.checks[-1], (False, False))

    def test_backup_command_adds_file(self):
        app = self.make_app()
        before = len(list(self.paths.backup_dir.iterdir()))
        app.handle_command("backup")
        self.assertEqual(len(list(self.paths.backup_dir.iterdir())), before + 1)
        self.assertEqual(self.notes, ["バックアップを作成しました。"])

    def test_backup_command_failure(self):
        app = self.make_app()
        with mock.patch("desktop_calendar.app.create_backup", side_effect=OSError("disk")), \
                self.assertLogs("desktop_calendar.app", "WARNING"):
            app.handle_command("backup")
        self.assertEqual(self.notes, ["バックアップを作成できませんでした。"])


class BusyTests(AppTestBase):
    """モーダル表示中（入れ子の wait_window 中）に届いたトレイ命令は show 以外無視する。"""

    def test_commands_ignored_while_dialog_open(self):
        _, info = RestoreTests._backup_with(self, "古い予定")
        app = self.make_app()
        self.chosen = info
        states = []

        def inside():
            with self.assertLogs("desktop_calendar.app", "INFO"):
                app.handle_command("quit")
                app.handle_command("restore")
                app.handle_command("topmost")
            app.hide_window()
            app.handle_command("show")
            states.append(self.root.state())
        self.on_ask = inside
        self.answers = [save("追加", D(2026, 12, 7))]
        app.add_event()
        self.assertTrue(self.root.winfo_exists())
        self.assertEqual(self.choose_calls, [])
        self.assertIs(app.settings.topmost, False)
        self.assertEqual(states, ["normal"])
        self.assertEqual(self.panel_titles(), ["古い予定", "追加"])
        # 閉じた後は通常どおり受け付ける
        app.handle_command("topmost")
        self.assertIs(app.settings.topmost, True)

    def test_commands_ignored_while_confirm_open(self):
        eid = self.repo.add("会議", D(2026, 12, 7))
        app = self.make_app()

        def inside():
            with self.assertLogs("desktop_calendar.app", "INFO"):
                app.handle_command("quit")
        self.on_confirm = inside
        app.delete_event(eid)
        self.assertTrue(self.root.winfo_exists())
        self.assertIsNone(self.repo.get(eid))


class RestoreTests(AppTestBase):
    def _backup_with(self, title):
        eid = self.repo.add(title, D(2026, 12, 7))
        path = create_backup(self.conn, self.paths.backup_dir, datetime(2026, 12, 6, 21, 5, 9))
        return eid, BackupInfo(path, datetime(2026, 12, 6, 21, 5, 9))

    def test_restore_v1_backup_is_migrated(self):
        from tests.test_migration import make_v1
        old = self.paths.backup_dir / "calendar_20261206_210509.db"
        make_v1(old)
        info = BackupInfo(old, datetime(2026, 12, 6, 21, 5, 9))
        app = self.make_app()
        self.chosen = info
        app.handle_command("restore")
        self.assertEqual(self.notes, ["復元しました。"])
        self.assertEqual(app.conn.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(EventRepository(app.conn).google_index(), {})
        app.select(D(2026, 12, 7))
        self.assertEqual(self.panel_titles(), ["会議"])
        self.assertTrue(list_backups(self.paths.backup_dir, "before_migration_v2"))

    def test_restore_without_backups(self):
        app = self.make_app()
        app.handle_command("restore")
        self.assertEqual(self.notes, ["バックアップがありません。"])
        self.assertEqual(self.choose_calls, [])

    def test_restore_success(self):
        _, info = self._backup_with("古い予定")
        self.repo.add("新しい予定", D(2026, 12, 7))
        app = self.make_app(tray=True)
        app.hide_window()
        self.chosen = info
        app.handle_command("restore")
        self.assertEqual(self.choose_states, ["normal"])
        self.assertEqual([b.path for b in self.choose_calls[0]], [info.path])
        self.assertEqual(self.confirms,
                         ["2026/12/06 21:05 のバックアップから復元しますか？\n現在のデータは別に保存されます。"])
        self.assertIsNot(app.conn, self.conn)
        self.assertEqual(self.panel_titles(), ["古い予定"])
        titles = [e.title for e in EventRepository(app.conn).list_by_date(D(2026, 12, 7))]
        self.assertEqual(titles, ["古い予定"])
        self.assertEqual(len(list(self.paths.backup_dir.glob("before_restore_*.db"))), 1)
        self.assertEqual(self.notes, ["復元しました。"])
        # 新しい接続で追加もできる
        self.answers = [save("追加", D(2026, 12, 7))]
        app.add_event()
        self.assertEqual(self.panel_titles(), ["古い予定", "追加"])

    def test_restore_cancelled_in_picker(self):
        self._backup_with("古い予定")
        self.repo.add("新しい予定", D(2026, 12, 7))
        app = self.make_app()
        self.chosen = None
        app.handle_command("restore")
        self.assertEqual(self.confirms, [])
        self.assertIs(app.conn, self.conn)
        self.assertEqual(self.panel_titles(), ["古い予定", "新しい予定"])
        self.assertEqual(list(self.paths.backup_dir.glob("before_restore_*.db")), [])

    def test_restore_declined_at_confirm(self):
        _, info = self._backup_with("古い予定")
        self.repo.add("新しい予定", D(2026, 12, 7))
        app = self.make_app()
        self.chosen = info
        self.confirm_answer = False
        app.handle_command("restore")
        self.assertIs(app.conn, self.conn)
        self.assertEqual(len(self.repo.list_by_date(D(2026, 12, 7))), 2)
        self.assertEqual(self.notes, [])

    def test_restore_failure_keeps_data(self):
        self.repo.add("今の予定", D(2026, 12, 7))
        bad = self.paths.backup_dir / "calendar_20261201_000000.db"
        bad.write_bytes(b"not a database" * 100)
        app = self.make_app()
        self.chosen = BackupInfo(bad, datetime(2026, 12, 1))
        before = self.paths.db.read_bytes()
        with self.assertLogs("desktop_calendar.app", "WARNING"):
            app.handle_command("restore")
        self.assertEqual(self.notes, ["復元できませんでした。現在のデータはそのままです。"])
        self.assertEqual(self.paths.db.read_bytes(), before)
        titles = [e.title for e in EventRepository(app.conn).list_by_date(D(2026, 12, 7))]
        self.assertEqual(titles, ["今の予定"])
        self.assertEqual(self.panel_titles(), ["今の予定"])

    def _assert_reconnect_failure_quits(self, info):
        app = self.make_app()
        self.chosen = info
        with mock.patch("desktop_calendar.core.database.connect",
                        side_effect=database.DatabaseUnavailable("locked")), \
                mock.patch.object(app, "quit", wraps=app.quit) as q, \
                self.assertLogs("desktop_calendar.app", "WARNING"):
            app.handle_command("restore")
        self.assertEqual(self.notes[-1], "データを開けませんでした。終了します。")
        q.assert_called_once_with()
        with self.assertRaises(tk.TclError):
            self.root.winfo_exists()

    def test_reconnect_failure_after_restore_quits(self):
        _, info = self._backup_with("古い予定")
        self._assert_reconnect_failure_quits(info)

    def test_reconnect_failure_after_failed_restore_quits(self):
        bad = self.paths.backup_dir / "calendar_20261201_000000.db"
        bad.write_bytes(b"not a database" * 100)
        self._assert_reconnect_failure_quits(BackupInfo(bad, datetime(2026, 12, 1)))

    def test_restore_lists_backups_newest_first(self):
        create_backup(self.conn, self.paths.backup_dir, datetime(2026, 12, 1))
        create_backup(self.conn, self.paths.backup_dir, datetime(2026, 12, 3))
        app = self.make_app()
        app.handle_command("restore")
        self.assertEqual([b.created for b in self.choose_calls[0]],
                         [datetime(2026, 12, 3), datetime(2026, 12, 1)])
        self.assertEqual(list_backups(self.paths.backup_dir)[0].created, datetime(2026, 12, 3))



class IcalFetchTests(AppTestBase):
    def setUp(self):
        super().setUp()
        self.fetch_text = TWO

    def test_worker_thread_holds_no_tk_objects(self):
        save_url(self.paths.google_ical, URL)
        app = self.make_app()
        started = []
        real = threading.Thread

        def spy(*a, **kw):
            started.append(kw)
            return real(*a, **kw)

        with mock.patch("desktop_calendar.app.threading.Thread", spy):
            app.start_fetch()
        self.wait_fetch(app)
        kw = started[0]
        self.assertIsNone(getattr(kw["target"], "__closure__", None))
        self.assertNotIsInstance(getattr(kw["target"], "__self__", None), CalendarApp)
        for arg in kw["args"]:
            self.assertNotIsInstance(arg, (CalendarApp, tk.Misc, tk.Variable))

    def test_no_network_until_button(self):
        save_url(self.paths.google_ical, URL)
        app = self.make_app()
        app.shift_month(1)
        self.answers.append(save("自分", D(2026, 12, 8)))
        app.add_event()
        self.pump(0.2)
        self.assertEqual(self.fetch_calls, [])
        self.assertEqual(app.fetch_button.cget("text"), "Googleカレンダーから取得")
        self.assertEqual(app.last_fetch_label.cget("text"), "未取得")

    def test_fetch_applies_and_reports(self):
        save_url(self.paths.google_ical, URL)
        app = self.make_app()
        app.fetch_button.invoke()
        self.assertTrue(app.fetching)
        self.wait_fetch(app)
        self.assertEqual(self.fetch_calls, [URL])
        self.assertEqual(self.results, ["追加 2 件 / 変更 0 件 / 削除 0 件"])
        self.assertTrue(any("G会議" in t for t in self.panel_titles()))
        self.assertEqual(app.last_fetch_label.cget("text"), "最終取得 12/07 10:30")
        self.assertEqual(app.fetch_button.cget("text"), "Googleカレンダーから取得")
        self.assertEqual(str(app.fetch_button.cget("state")), "normal")

    def test_result_mentions_unsupported_and_skipped(self):
        save_url(self.paths.google_ical, URL)
        self.fetch_text = TWO.replace(
            "END:VCALENDAR", "BEGIN:VEVENT\r\nUID:r\r\nSUMMARY:x\r\n"
            "DTSTART;VALUE=DATE:20261208\r\nRRULE:FREQ=SECONDLY\r\nEND:VEVENT\r\n"
            "BEGIN:VEVENT\r\nSUMMARY:y\r\nEND:VEVENT\r\nEND:VCALENDAR")
        app = self.make_app()
        app.start_fetch()
        self.wait_fetch(app)
        self.assertEqual(self.results, ["追加 3 件 / 変更 0 件 / 削除 0 件\n"
                                        "未対応の繰り返し 1 件（最初の1回だけ表示）\n"
                                        "読み取れなかった予定 1 件"])

    def test_second_press_while_fetching_does_nothing(self):
        save_url(self.paths.google_ical, URL)
        self.fetch_gate = threading.Event()
        app = self.make_app()
        app.start_fetch()
        self.assertEqual(app.fetch_button.cget("text"), "取得中…")
        self.assertEqual(str(app.fetch_button.cget("state")), "disabled")
        app.start_fetch()
        self.fetch_gate.set()
        self.wait_fetch(app)
        self.assertEqual(len(self.fetch_calls), 1)
        self.assertEqual(len(self.results), 1)

    def test_operations_blocked_while_fetching(self):
        save_url(self.paths.google_ical, URL)
        ev = self.repo.add("自分", D(2026, 12, 7))
        self.fetch_gate = threading.Event()
        app = self.make_app()
        app.start_fetch()
        self.answers.append(save("新規", D(2026, 12, 7)))
        app.add_event()
        app.edit_event(ev)
        app.delete_event(ev)
        for cmd in ("backup", "restore", "ical_settings"):
            app.handle_command(cmd)
        self.assertEqual(self.notes, ["取得中です"] * 6)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.confirms, [])
        self.assertEqual(self.url_asked, [])
        self.assertEqual(self.choose_calls, [])
        self.assertEqual(list_backups(self.paths.backup_dir), [])
        self.fetch_gate.set()
        self.wait_fetch(app)
        self.assertIsNotNone(self.repo.get(ev))

    def test_quit_while_fetching_waits(self):
        save_url(self.paths.google_ical, URL)
        self.fetch_gate = threading.Event()
        app = self.make_app()
        app.start_fetch()
        app.handle_command("quit")
        self.assertTrue(self.root.winfo_exists())
        self.fetch_gate.set()
        end = time.monotonic() + 5
        while not app._closed and time.monotonic() < end:
            try:
                self.root.update()
            except tk.TclError:
                break
            time.sleep(0.01)
        self.assertTrue(app._closed)
        self.assertEqual(self.repo.google_index(), {})  # 反映前に終了: ローカルは無変更

    def test_close_button_while_fetching_tells_and_waits(self):
        save_url(self.paths.google_ical, URL)
        self.fetch_gate = threading.Event()
        app = self.make_app()
        app.start_fetch()
        app.on_close()
        self.assertEqual(self.notes, ["取得中です。終わったら終了します。"])
        self.assertFalse(app._closed)
        self.fetch_gate.set()
        end = time.monotonic() + 5
        while not app._closed and time.monotonic() < end:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(app._closed)

    def test_not_configured_opens_settings(self):
        app = self.make_app()
        self.url_edits.append(UrlEdit("save", URL, False))
        app.start_fetch()
        self.wait_fetch(app)
        self.assertEqual(self.url_asked, [None])
        self.assertEqual(load_url(self.paths.google_ical), URL)
        self.assertEqual(self.fetch_calls, [])

    def test_unreadable_url_asks_again(self):
        self.paths.google_ical.write_bytes(b"broken")
        app = self.make_app()
        app.start_fetch()
        self.wait_fetch(app)
        self.assertEqual(self.notes, ["URLを登録し直してください\n予定は変更していません。"])
        self.assertEqual(self.url_asked, [""])

    def test_error_messages(self):
        save_url(self.paths.google_ical, URL)
        tail = "\n予定は変更していません。"
        cases = [
            (FetchError("network"), "Googleカレンダーに接続できませんでした。"
             "インターネットとプロキシの設定を確かめてください。"),
            (FetchError("http", 404), "URLが正しくないか、無効になっています。"
             "Googleカレンダーで非公開アドレスを確かめてください。"),
            (FetchError("http", 403), "URLが正しくないか、無効になっています。"
             "Googleカレンダーで非公開アドレスを確かめてください。"),
            (FetchError("http", 500), "Googleカレンダーから取得できませんでした（エラー 500）。"),
            (FetchError("too_large"), "予定のデータが大きすぎます。"),
            (FetchError("decode"), "予定の形式ではありませんでした。URLを確かめてください。"),
            ("<html></html>", "予定の形式ではありませんでした。URLを確かめてください。"),
        ]
        app = self.make_app()
        with self.assertLogs("desktop_calendar.app", "WARNING") as cm:
            self._run_error_cases(app, cases, tail)
        self.assertNotIn("secret-xyz", "\n".join(cm.output))
        self.assertIsNone(self.repo.get_state("last_fetch"))
        self.assertEqual(self.results, [])

    def _run_error_cases(self, app, cases, tail):
        for err, msg in cases:
            with self.subTest(msg=msg):
                self.notes.clear()
                self.fetch_text = err
                app.start_fetch()
                self.wait_fetch(app)
                self.assertEqual(self.notes, [msg + tail])
                self.assertNotIn(URL, self.notes[0])

    def test_change_url_asked_after_url_errors(self):
        save_url(self.paths.google_ical, URL)
        app = self.make_app()
        asking = [FetchError("http", 404), FetchError("http", 403), FetchError("http", 500),
                  FetchError("decode"), "<html></html>"]
        not_asking = [FetchError("network"), FetchError("too_large")]
        for err in asking + not_asking:
            with self.subTest(err=str(err)), self.assertLogs("desktop_calendar.app", "WARNING"):
                self.change_asks = 0
                self.fetch_text = err
                app.start_fetch()
                self.wait_fetch(app)
                self.assertEqual(self.change_asks, 1 if err in asking else 0)
        self.assertEqual(self.url_asked, [])

    def test_change_url_yes_opens_settings(self):
        save_url(self.paths.google_ical, URL)
        self.fetch_text = FetchError("http", 404)
        self.change_answer = True
        self.url_edits.append(UrlEdit("save", URL + "x", False))
        app = self.make_app()
        with self.assertLogs("desktop_calendar.app", "WARNING"):
            app.start_fetch()
            self.wait_fetch(app)
        self.assertEqual(self.url_asked, ["calendar.google.com"])
        self.assertEqual(load_url(self.paths.google_ical), URL + "x")

    def test_settings_button_next_to_fetch_and_blocked(self):
        save_url(self.paths.google_ical, URL)
        app = self.make_app()
        self.assertEqual(app.url_button.cget("text"), "URLの設定…")
        self.assertEqual(app.fetch_button.grid_info()["row"], app.url_button.grid_info()["row"])
        self.assertEqual(app.url_button.grid_info()["column"],
                         app.fetch_button.grid_info()["column"] + 1)
        app.url_button.invoke()
        self.assertEqual(self.url_asked, ["calendar.google.com"])
        self.fetch_gate = threading.Event()
        app.start_fetch()
        app.url_button.invoke()
        self.assertEqual(self.notes, ["取得中です"])
        self.assertEqual(len(self.url_asked), 1)
        self.fetch_gate.set()
        self.wait_fetch(app)

    def test_apply_failure_reports_and_changes_nothing(self):
        save_url(self.paths.google_ical, URL)
        app = self.make_app()
        with mock.patch.object(EventRepository, "apply_import", side_effect=RuntimeError("x")), \
                self.assertLogs("desktop_calendar.app", "WARNING"):
            app.start_fetch()
            self.wait_fetch(app)
        self.assertEqual(self.notes, ["予定を反映できませんでした。\n予定は変更していません。"])
        self.assertEqual(self.repo.google_index(), {})

    def test_settings_delete_url_and_google_events(self):
        save_url(self.paths.google_ical, URL)
        mine = self.repo.add("自分", D(2026, 12, 7))
        app = self.make_app()
        app.start_fetch()
        self.wait_fetch(app)
        self.url_edits.append(UrlEdit("delete", None, True))
        app.handle_command("ical_settings")
        self.assertEqual(self.url_asked, ["calendar.google.com"])
        self.assertIsNone(load_url(self.paths.google_ical))
        self.assertEqual(self.repo.google_index(), {})
        self.assertEqual(self.panel_titles(), ["自分"])
        self.assertIsNotNone(self.repo.get(mine))

    def test_settings_delete_url_keeps_events(self):
        save_url(self.paths.google_ical, URL)
        app = self.make_app()
        app.start_fetch()
        self.wait_fetch(app)
        self.url_edits.append(UrlEdit("delete", None, False))
        app.handle_command("ical_settings")
        self.assertIsNone(load_url(self.paths.google_ical))
        self.assertEqual(len(self.repo.google_index()), 2)

    def test_last_fetch_label_from_state(self):
        self.repo.set_state("last_fetch", "2026-12-06T08:05")
        app = self.make_app()
        self.assertEqual(app.last_fetch_label.cget("text"), "最終取得 12/06 08:05")


MOVE_Q = "予定を {} へ移します（元の場所のファイルは消さずに残します）。よろしいですか？"
FAILED = "保存先を変更できませんでした。予定は元の場所のままです。"


class LocationTests(AppTestBase):
    def setUp(self):
        super().setUp()
        self.target = Path(self._tmp.name) / "移動先"
        self.target.mkdir()

    def other_db(self, folder, *titles):
        c = database.connect(folder / "calendar.db")
        try:
            for t in titles:
                EventRepository(c).add(t, D(2026, 12, 7))
        finally:
            c.close()

    def move(self, target, action="choose"):
        self.location_actions.append(action)
        if action == "choose":
            self.dirs.append(str(target))
        self.app.handle_command("location_settings")

    def test_move_copies_and_shows_events(self):
        self.repo.add("会議", D(2026, 12, 7))
        create_backup(self.conn, self.paths.backup_dir, datetime(2026, 12, 6, 9, 0, 0))
        self.paths.google_ical.write_bytes(b"blob")
        old_db = self.paths.db.read_bytes()
        app = self.make_app()
        self.move(self.target)
        self.assertEqual(self.location_asked, [(self.paths.data, True)])
        self.assertEqual(self.confirms, [MOVE_Q.format(self.target)])
        self.assertEqual(app.services.paths.data, self.target)
        self.assertEqual(app.services.paths.base, self.paths.base)
        self.assertEqual(self.ical.paths.data, self.target)
        self.assertEqual(self.notes, [f"保存先を変更しました。\n{self.target}"])
        self.assertEqual(self.panel_titles(), ["会議"])
        self.assertTrue((self.target / "google_ical.bin").exists())
        self.assertEqual(len(list_backups(self.target / "backup")), 1)
        # 移動後の追加は新しい場所へ。元のファイルは消さず、そのまま
        self.answers.append(save("追加", D(2026, 12, 7)))
        app.add_event()
        self.assertEqual(self.panel_titles(), ["会議", "追加"])
        self.assertEqual(self.paths.db.read_bytes(), old_db)
        self.assertTrue(self.paths.google_ical.exists())
        app.handle_command("backup")
        self.assertEqual(len(list_backups(self.target / "backup")), 2)
        self.assertEqual(len(list_backups(self.paths.backup_dir)), 1)

    def test_declined_move_changes_nothing(self):
        self.make_app()
        self.confirm_answer = False
        self.move(self.target)
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertFalse(self.paths.location.exists())
        self.assertEqual(self.app.services.paths, self.paths)

    def test_cancelled_folder_picker_changes_nothing(self):
        self.make_app()
        self.location_actions.append("choose")
        self.app.handle_command("location_settings")
        self.assertEqual(self.confirms, [])
        self.assertEqual(self.notes, [])

    def test_existing_db_yes_uses_it_without_copy(self):
        self.repo.add("自分", D(2026, 12, 7))
        self.other_db(self.target, "別の予定")
        app = self.make_app()
        self.existing_answers.append("use")
        self.move(self.target)
        self.assertEqual((self.existing_asked, self.confirms), (1, []))
        self.assertEqual(self.panel_titles(), ["別の予定"])
        self.assertEqual(app.services.paths.data, self.target)

    def test_existing_db_no_cancels(self):
        self.other_db(self.target, "別の予定")
        app = self.make_app()
        self.move(self.target)
        self.assertEqual((self.existing_asked, self.confirms), (1, []))
        self.assertEqual(app.services.paths, self.paths)
        self.assertFalse(self.paths.location.exists())

    def test_rejections(self):
        self.make_app()
        inner = self.paths.backup_dir / "x"
        inner.mkdir()
        unwritable = Path(self._tmp.name) / "ro"
        unwritable.mkdir()
        self.move(self.paths.data)
        self.move(inner)
        with mock.patch("desktop_calendar.core.relocate.tempfile.mkstemp",
                        side_effect=PermissionError):
            self.move(unwritable)
        self.assertEqual(self.notes, ["今の保存先と同じフォルダです。",
                                      "バックアップのフォルダの中は選べません。",
                                      "このフォルダには書き込めません。別のフォルダを選んでください。"])
        self.assertEqual(self.confirms, [])
        self.assertEqual(self.app.services.paths, self.paths)

    def test_failure_keeps_old_folder(self):
        self.repo.add("会議", D(2026, 12, 7))
        app = self.make_app()
        with mock.patch("desktop_calendar.core.relocate.shutil.copy2",
                        side_effect=OSError("disk full")):
            create_backup(self.conn, self.paths.backup_dir, datetime(2026, 12, 6))
            self.move(self.target)
        self.assertEqual(self.notes, [FAILED])
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertFalse(self.paths.location.exists())
        self.assertEqual(app.services.paths, self.paths)
        self.assertEqual(self.panel_titles(), ["会議"])
        self.answers.append(save("追加", D(2026, 12, 7)))
        app.add_event()
        self.assertEqual(self.panel_titles(), ["会議", "追加"])

    def test_back_to_default(self):
        self.repo.add("会議", D(2026, 12, 7))
        app = self.make_app()
        self.move(self.target)
        self.answers.append(save("移動後", D(2026, 12, 7)))
        app.add_event()
        # 既定の場所には元の予定が残っている。今の予定を移し、残っていたファイルは backup へ
        self.existing_answers.append("move")
        self.move(None, action="default")
        self.assertEqual(self.location_asked[1], (self.target, False))
        self.assertEqual(self.existing_asked, 1)
        self.assertEqual(app.services.paths.data, self.paths.base)
        self.assertEqual(self.panel_titles(), ["会議", "移動後"])
        self.assertEqual(len(list(self.paths.backup_dir.glob("calendar_replaced_*.db"))), 1)

    def test_existing_dialog(self):
        from desktop_calendar.ui.location_dialog import ExistingDialog
        for i, want in enumerate(("move", "use", None)):
            d = ExistingDialog(self.root)
            self.assertEqual(d.message.cget("text"),
                             "このフォルダには予定のファイルがあります。\n"
                             "今の予定を移す（あるファイルは backup に退避）／そのファイルを使う／やめる")
            self.assertEqual([b.cget("text") for b in d.buttons],
                             ["今の予定を移す", "そのファイルを使う", "やめる"])
            d.buttons[i].invoke()
            self.assertEqual(d.result, want)

    def test_reconnect_failure_after_move_quits_and_new_db_valid(self):
        self.repo.add("会議", D(2026, 12, 7))
        app = self.make_app()
        with mock.patch("desktop_calendar.app.database.connect",
                        side_effect=database.DatabaseUnavailable("locked")):
            self.move(self.target)
        self.assertEqual(self.notes, ["データを開けませんでした。終了します。"])
        self.assertTrue(app._closed)
        c = database.connect(self.target / "calendar.db")
        try:
            self.assertEqual([e.title for e in EventRepository(c).list_by_date(D(2026, 12, 7))],
                             ["会議"])
        finally:
            c.close()

    def test_dialog_shows_path_and_default_button_state(self):
        from desktop_calendar.ui.location_dialog import LocationDialog
        for is_default, state in ((True, "disabled"), (False, "normal")):
            d = LocationDialog(self.root, self.target, is_default)
            self.assertEqual(d.current_label.cget("text"), f"現在の保存先: {self.target}")
            self.assertEqual(str(d.default_button.cget("state")), state)
            self.assertEqual([d.choose_button.cget("text"), d.close_button.cget("text")],
                             ["別のフォルダを選ぶ…", "閉じる"])
            d.close_button.invoke()
            self.assertIsNone(d.result)

    def test_blocked_while_fetching(self):
        save_url(self.paths.google_ical, URL)
        self.fetch_text = TWO
        self.fetch_gate = threading.Event()
        app = self.make_app()
        app.start_fetch()
        self.location_actions.append("choose")
        app.handle_command("location_settings")
        self.assertEqual(self.notes, ["取得中です"])
        self.assertEqual(self.location_asked, [])
        self.fetch_gate.set()
        self.wait_fetch(app)


if __name__ == "__main__":
    unittest.main()
