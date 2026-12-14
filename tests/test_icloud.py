"""iCloudカレンダーからの取得（Google と同じ流れ・別の取り込み元）。"""
import tempfile
import threading
import tkinter as tk
import unittest
from datetime import date, datetime
from pathlib import Path

from tests.test_app import AppTestBase, D, ics, TWO, URL
from tests.ui_support import make_root
from desktop_calendar.core import database
from desktop_calendar.core.relocate import relocate
from desktop_calendar.core.repository import EventRepository, ImportedEvent, ReadOnlyEvent
from desktop_calendar.ical import sources
from desktop_calendar.ical.fetch import FetchError
from desktop_calendar.ical.service import IcalService
from desktop_calendar.ical.url_store import load_url, save_url
from desktop_calendar.ui import ical_dialogs
from desktop_calendar.ui.day_panel import DayPanel
from desktop_calendar.ui.ical_dialogs import UrlDialog, UrlEdit
from desktop_calendar.win import tray
from desktop_calendar.win.paths import AppPaths

ICLOUD = sources.ICLOUD
GOOGLE = sources.GOOGLE
IURL = "https://p123-caldav.icloud.com/published/2/secret-icloud-token"
WEBCAL = "webcal://p123-caldav.icloud.com/published/2/secret-icloud-token"
# Google と同じ UID "a"（衝突しないこと）
ITWO = ics(("a", "i誕生日", "20261207"), ("z", "i旅行", "20261220"))


class SourcesTest(unittest.TestCase):
    def test_registry(self):
        self.assertEqual([s.key for s in sources.SOURCES], ["google", "icloud"])
        self.assertEqual((ICLOUD.label, ICLOUD.origin, ICLOUD.url_file, ICLOUD.prefix),
                         ("iCloudカレンダー", "icloud", "icloud_ical.bin", "i"))
        self.assertEqual((GOOGLE.label, GOOGLE.origin, GOOGLE.url_file, GOOGLE.prefix),
                         ("Googleカレンダー", "google", "google_ical.bin", "G"))
        self.assertIs(sources.by_origin("icloud"), ICLOUD)
        self.assertIsNone(sources.by_origin("local"))

    def test_webcal_converted(self):
        self.assertEqual(sources.normalize_url(WEBCAL), IURL)
        self.assertEqual(sources.normalize_url("  WEBCAL://x.icloud.com/a "),
                         "https://x.icloud.com/a")
        self.assertEqual(sources.normalize_url(IURL), IURL)

    def test_host_check(self):
        self.assertTrue(ICLOUD.host_ok("p123-caldav.icloud.com"))
        self.assertFalse(ICLOUD.host_ok("icloud.com.evil.example"))
        self.assertFalse(ICLOUD.host_ok("calendar.google.com"))
        self.assertTrue(GOOGLE.host_ok("calendar.google.com"))
        self.assertFalse(GOOGLE.host_ok("p1.icloud.com"))

    def test_save_url_converts_webcal(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "icloud_ical.bin"
            save_url(p, WEBCAL)
            self.assertEqual(load_url(p), IURL)
            with self.assertRaises(ValueError):
                save_url(p, "http://p1.icloud.com/x")

    def test_paths(self):
        p = AppPaths.for_dirs(Path("/b"), Path("/d"))
        self.assertEqual(p.icloud_ical, Path("/d") / "icloud_ical.bin")
        self.assertEqual(sources.url_path(p, ICLOUD), p.icloud_ical)
        self.assertEqual(sources.url_path(p, GOOGLE), p.google_ical)


def imported(key, title="t", d=date(2026, 12, 7)):
    return ImportedEvent(key, "h", title, d, None, None, None, "")


class RepositoryOriginTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.conn = database.connect(Path(tmp.name) / "c.db")
        self.addCleanup(self.conn.close)
        self.repo = EventRepository(self.conn)

    def test_per_origin_index_apply_delete(self):
        mine = self.repo.add("自分", date(2026, 12, 7))
        self.repo.apply_import([imported("a|x")], [], [])
        self.repo.apply_import([imported("icloud:a|x")], [], [], origin="icloud")
        g = self.repo.source_index("google")
        i = self.repo.source_index("icloud")
        self.assertEqual(list(g), ["a|x"])
        self.assertEqual(list(i), ["icloud:a|x"])
        # 他の取り込み元の行は消せない・変えられない
        self.repo.apply_import([], [(i["icloud:a|x"][0], imported("a|y"))], [g["a|x"][0]],
                               origin="icloud")
        self.assertEqual(list(self.repo.source_index("google")), ["a|x"])
        self.assertEqual(self.repo.delete_all_from("icloud"), 1)
        self.assertEqual(list(self.repo.source_index("google")), ["a|x"])
        self.assertIsNotNone(self.repo.get(mine))

    def test_icloud_rows_read_only(self):
        self.repo.apply_import([imported("icloud:a|x")], [], [], origin="icloud")
        (eid, *_), = self.repo.source_index("icloud").values()
        ev = self.repo.get(eid)
        self.assertEqual(ev.origin, "icloud")
        self.assertTrue(ev.is_imported)
        with self.assertRaises(ReadOnlyEvent):
            self.repo.update(eid, "x", date(2026, 12, 7), None, "")
        with self.assertRaises(ReadOnlyEvent):
            self.repo.delete(eid)
        self.assertIsNotNone(self.repo.get(eid))


class DayPanelMarkTest(unittest.TestCase):
    def setUp(self):
        self.root = make_root()
        self.details, self.edits, self.deletes = [], [], []
        self.p = DayPanel(self.root, on_add=lambda: None, on_edit=self.edits.append,
                          on_delete=self.deletes.append, on_detail=self.details.append)
        self.p.pack()

    def tearDown(self):
        self.root.destroy()

    def test_i_prefix_and_read_only(self):
        self.p.show(date(2026, 12, 7), "", [(1, "終日", "a", "G"), (2, "終日", "b", "i"),
                                            (3, "終日", "c", "")])
        titles = [self.p.tree.item(i)["values"][1] for i in self.p.tree.get_children()]
        self.assertEqual(titles, ["G  a", "i  b", "c"])
        self.p.tree.selection_set("2")
        self.p._edit()
        self.p._delete()
        self.assertEqual((self.details, self.edits, self.deletes), ([2], [], []))


class DetailNoticeTest(unittest.TestCase):
    def test_notice_per_source(self):
        from desktop_calendar.core.repository import Event
        from desktop_calendar.ui import event_detail
        root = make_root()
        try:
            for origin, notice in (("google", "この予定は Google カレンダーで編集してください"),
                                   ("icloud", "この予定は iCloud カレンダーで編集してください")):
                ev = Event(1, "t", date(2026, 12, 7), None, "", "", "", origin)
                dlg = event_detail.DetailDialog(root, ev)
                texts = []
                stack = [dlg]
                while stack:
                    w = stack.pop()
                    stack.extend(w.winfo_children())
                    if isinstance(w, tk.Label):
                        texts.append(w.cget("text"))
                self.assertIn(notice, texts)
                dlg.destroy()
        finally:
            root.destroy()


class UrlDialogIcloudTest(unittest.TestCase):
    def setUp(self):
        self.root = make_root()

    def tearDown(self):
        self.root.destroy()

    def test_help_title_and_webcal(self):
        asked = []
        dlg = UrlDialog(self.root, registered_host=None, source=ICLOUD,
                        confirm=lambda m: asked.append(m) or True)
        self.assertEqual(dlg.title(), "iCloudカレンダーの設定")
        self.assertIn("［公開カレンダー］", ICLOUD.help_text)
        dlg.entry.insert(0, WEBCAL)
        dlg.save()
        self.assertEqual(asked, [])
        self.assertEqual(dlg.result, UrlEdit("save", IURL, False))

    def test_host_warning(self):
        asked = []
        dlg = UrlDialog(self.root, registered_host=None, source=ICLOUD,
                        confirm=lambda m: asked.append(m) or False)
        dlg.entry.insert(0, URL)
        dlg.save()
        self.assertEqual(asked, ["iCloudカレンダーのアドレスではないようです"
                                 "（calendar.google.com）。このまま保存しますか？"])
        self.assertIsNone(dlg.result)
        dlg.destroy()

    def test_google_default_unchanged(self):
        dlg = UrlDialog(self.root, registered_host=None)
        self.assertEqual(dlg.title(), "Googleカレンダーの設定")
        self.assertEqual(ical_dialogs.HELP, GOOGLE.help_text)
        dlg.destroy()


class TrayOrderTest(unittest.TestCase):
    def test_icloud_after_google(self):
        labels = [i[1] for i in tray.menu_items(False, False)]
        g = labels.index("Googleカレンダーの設定…")
        self.assertEqual(labels[g + 1], "iCloudカレンダーの設定…")
        cmds = {i[1]: i[2] for i in tray.menu_items(False, False)}
        self.assertEqual(cmds["iCloudカレンダーの設定…"], "icloud_settings")


class RelocateIcloudTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        (self.tmp / "base").mkdir()
        self.paths = AppPaths.for_dirs(self.tmp / "base")
        self.paths.backup_dir.mkdir()
        self.conn = database.connect(self.paths.db)
        self.addCleanup(self.conn.close)
        self.paths.icloud_ical.write_bytes(b"icloud-blob")
        self.target = self.tmp / "new"
        self.target.mkdir()

    def test_copy_carries_icloud_url(self):
        relocate(self.conn, self.paths, self.target, copy=True)
        self.assertEqual((self.target / "icloud_ical.bin").read_bytes(), b"icloud-blob")

    def test_replace_moves_theirs_aside(self):
        (self.target / "icloud_ical.bin").write_bytes(b"theirs")
        relocate(self.conn, self.paths, self.target, copy=True,
                 now=datetime(2026, 12, 9, 10, 0, 0))
        self.assertEqual((self.target / "icloud_ical.bin").read_bytes(), b"icloud-blob")
        self.assertEqual((self.target / "backup" / "icloud_ical_replaced_20261209_100000.bin")
                         .read_bytes(), b"theirs")

    def test_use_existing_copies_missing_url(self):
        database.connect(self.target / "calendar.db").close()
        relocate(self.conn, self.paths, self.target, copy=False)
        self.assertEqual((self.target / "icloud_ical.bin").read_bytes(), b"icloud-blob")


class IcloudAppTest(AppTestBase):
    def setUp(self):
        super().setUp()
        self.by_url = {URL: TWO, IURL: ITWO}

    def _fetch(self, url):
        self.fetch_calls.append(url)
        if self.fetch_gate is not None:
            self.fetch_gate.wait(5)
        if isinstance(self.fetch_text, Exception):
            raise self.fetch_text
        return self.by_url[url]

    def _edit_url(self, master, registered_host, source=None):
        self.url_asked.append((registered_host, source.key if source else None))
        return self.url_edits.pop(0) if self.url_edits else None

    def test_second_row_and_independent_fetch(self):
        save_url(self.paths.google_ical, URL)
        save_url(self.paths.icloud_ical, IURL)
        mine = self.repo.add("自分", D(2026, 12, 7))
        app = self.make_app()
        b = app.fetch_buttons["icloud"]
        self.assertEqual(b.cget("text"), "iCloudカレンダーから取得")
        self.assertEqual(app.url_buttons["icloud"].cget("text"), "URLの設定…")
        self.assertEqual(app.last_fetch_labels["icloud"].cget("text"), "未取得")
        self.assertIsNot(b.master, app.fetch_button.master)  # 別の行
        b.invoke()
        self.wait_fetch(app)
        self.assertEqual(self.fetch_calls, [IURL])
        self.assertEqual(app.last_fetch_labels["icloud"].cget("text"), "最終取得 12/07 10:30")
        self.assertEqual(app.last_fetch_label.cget("text"), "未取得")
        self.assertEqual(self.repo.get_state("last_fetch_icloud"), "2026-12-07T10:30")
        self.assertIsNone(self.repo.get_state("last_fetch"))
        self.assertEqual(len(self.repo.source_index("icloud")), 2)
        self.assertTrue(all(k.startswith("icloud:") for k in self.repo.source_index("icloud")))
        self.assertIn("i  i誕生日", self.panel_titles())
        # 同じ UID でも Google の取得は iCloud の行を消さない（逆も）
        app.start_fetch()
        self.wait_fetch(app)
        self.assertEqual(len(self.repo.source_index("google")), 2)
        self.assertEqual(len(self.repo.source_index("icloud")), 2)
        self.by_url[IURL] = ics()
        app.start_fetch(ICLOUD)
        self.wait_fetch(app)
        self.assertEqual(self.repo.source_index("icloud"), {})
        self.assertEqual(len(self.repo.source_index("google")), 2)
        self.by_url[URL] = ics()
        self.by_url[IURL] = ITWO
        app.start_fetch(ICLOUD)
        self.wait_fetch(app)
        app.start_fetch(GOOGLE)
        self.wait_fetch(app)
        self.assertEqual(self.repo.source_index("google"), {})
        self.assertEqual(len(self.repo.source_index("icloud")), 2)
        self.assertIsNotNone(self.repo.get(mine))

    def test_icloud_rows_open_detail_only(self):
        save_url(self.paths.icloud_ical, IURL)
        app = self.make_app()
        app.start_fetch(ICLOUD)
        self.wait_fetch(app)
        (eid, *_), = [v for k, v in self.repo.source_index("icloud").items()
                      if v[2] == D(2026, 12, 7)]
        app.edit_event(eid)
        app.delete_event(eid)
        self.assertEqual([e.id for e in self.details], [eid])
        self.assertEqual(self.asked, [])
        self.assertEqual(self.confirms, [])

    def test_blocked_while_other_source_fetching(self):
        save_url(self.paths.google_ical, URL)
        save_url(self.paths.icloud_ical, IURL)
        self.fetch_gate = threading.Event()
        app = self.make_app()
        app.start_fetch(GOOGLE)
        self.assertEqual(app.fetch_buttons["google"].cget("text"), "取得中…")
        app.fetch_buttons["icloud"].invoke()
        app.url_buttons["icloud"].invoke()
        app.handle_command("icloud_settings")
        self.assertEqual(self.notes, ["取得中です"] * 3)
        self.assertEqual(self.url_asked, [])
        self.fetch_gate.set()
        self.wait_fetch(app)
        self.assertEqual(self.fetch_calls, [URL])

    def test_settings_per_source(self):
        save_url(self.paths.icloud_ical, IURL)
        app = self.make_app()
        app.start_fetch(ICLOUD)
        self.wait_fetch(app)
        self.url_edits.append(UrlEdit("save", WEBCAL.replace("secret", "new"), False))
        app.handle_command("icloud_settings")
        self.assertEqual(self.url_asked, [("p123-caldav.icloud.com", "icloud")])
        self.assertEqual(load_url(self.paths.icloud_ical), IURL.replace("secret", "new"))
        self.assertIsNone(load_url(self.paths.google_ical))
        self.url_edits.append(UrlEdit("delete", None, True))
        app.url_buttons["icloud"].invoke()
        self.assertIsNone(load_url(self.paths.icloud_ical))
        self.assertEqual(self.repo.source_index("icloud"), {})

    def test_errors_use_label_and_change_url_per_source(self):
        save_url(self.paths.icloud_ical, IURL)
        app = self.make_app()
        self.fetch_text = FetchError("network")
        with self.assertLogs("desktop_calendar", "INFO") as cm:
            app.start_fetch(ICLOUD)
            self.wait_fetch(app)
            self.fetch_text = FetchError("http", 404)
            self.change_answer = True
            app.start_fetch(ICLOUD)
            self.wait_fetch(app)
        self.assertEqual(self.notes[0], "iCloudカレンダーに接続できませんでした。"
                         "インターネットとプロキシの設定を確かめてください。\n予定は変更していません。")
        self.assertIn("iCloudカレンダー", self.notes[1])
        self.assertEqual(self.url_asked, [("p123-caldav.icloud.com", "icloud")])
        log = "\n".join(cm.output)
        self.assertNotIn("secret-icloud-token", log)
        self.assertNotIn("caldav", log)

    def test_not_configured_opens_icloud_settings(self):
        app = self.make_app()
        app.start_fetch(ICLOUD)
        self.wait_fetch(app)
        self.assertEqual(self.url_asked, [(None, "icloud")])
        self.assertEqual(self.fetch_calls, [])


class ServiceIcloudLogTest(unittest.TestCase):
    def test_no_url_in_logs(self):
        with tempfile.TemporaryDirectory() as d:
            paths = AppPaths.for_dirs(Path(d))
            conn = database.connect(paths.db)
            try:
                repo = EventRepository(conn)
                save_url(paths.icloud_ical, WEBCAL)
                svc = IcalService(paths, fetch=lambda u: ITWO, today=lambda: date(2026, 12, 7),
                                  now=lambda: datetime(2026, 12, 7, 10, 30))
                with self.assertLogs("desktop_calendar", "DEBUG") as cm:
                    p = svc.prepare(repo.source_index("icloud"), ICLOUD)
                    self.assertEqual(svc.apply(repo, conn, p), (2, 0, 0))
                self.assertNotIn("secret-icloud-token", "\n".join(cm.output))
                self.assertEqual(repo.get_state("last_result_icloud"), "ok")
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
