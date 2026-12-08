"""取得→反映のまとめ役 (ical/service.py)。"""
import datetime as dt
import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from desktop_calendar.core import database
from desktop_calendar.core.backup import list_backups
from desktop_calendar.core.repository import EventRepository
from desktop_calendar.ical import service as service_mod
from desktop_calendar.ical.fetch import FetchError
from desktop_calendar.ical.parser import NotICalendar
from desktop_calendar.ical.service import IcalService, NotConfigured
from desktop_calendar.ical.url_store import UrlUnavailable, save_url
from desktop_calendar.win.paths import AppPaths

JST = dt.timezone(dt.timedelta(hours=9))
TODAY = dt.date(2026, 12, 7)
NOW = dt.datetime(2026, 12, 7, 10, 30)
SECRET = "https://calendar.google.com/calendar/ical/secret-token-xyz/basic.ics"


def ics(*events):
    body = ""
    for uid, summary, day in events:
        body += (f"BEGIN:VEVENT\r\nUID:{uid}\r\nSUMMARY:{summary}\r\n"
                 f"DTSTART;VALUE=DATE:{day}\r\nEND:VEVENT\r\n")
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + body + "END:VCALENDAR\r\n"


THREE = ics(("a", "秘密の会議", "20261210"), ("b", "出張", "20261215"),
            ("c", "健康診断", "20270105"))


class ServiceTestBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.paths = AppPaths(root=base, db=base / "calendar.db",
                              settings=base / "settings.json",
                              google_ical=base / "google_ical.bin",
                              backup_dir=base / "backup", log_dir=base / "logs")
        self.conn = database.connect(self.paths.db)
        self.addCleanup(self.conn.close)
        self.repo = EventRepository(self.conn)
        self.text = THREE
        self.fetched = []
        self.svc = IcalService(self.paths, fetch=self._fetch, local_tz=JST,
                               today=lambda: TODAY, now=lambda: NOW)

    def _fetch(self, url):
        self.fetched.append(url)
        if isinstance(self.text, Exception):
            raise self.text
        return self.text

    def run_once(self):
        prepared = self.svc.prepare(self.repo.google_index())
        return self.svc.apply(self.repo, self.conn, prepared)

    def db_bytes(self):
        self.conn.commit()
        return self.paths.db.read_bytes()


class FlowTests(ServiceTestBase):
    def test_add_then_same_then_update_then_delete(self):
        save_url(self.paths.google_ical, SECRET)
        self.repo.add("自分の予定", dt.date(2026, 12, 10))
        self.assertEqual(self.run_once(), (3, 0, 0))
        self.assertEqual(self.fetched, [SECRET])
        self.assertEqual(self.run_once(), (0, 0, 0))
        self.text = ics(("a", "秘密の会議（変更）", "20261210"), ("b", "出張", "20261215"),
                        ("c", "健康診断", "20270105"))
        self.assertEqual(self.run_once(), (0, 1, 0))
        self.text = ics(("a", "秘密の会議（変更）", "20261210"), ("b", "出張", "20261215"))
        self.assertEqual(self.run_once(), (0, 0, 1))
        titles = sorted(e.title for e in self.repo.list_by_date(dt.date(2026, 12, 10)))
        self.assertEqual(titles, ["秘密の会議（変更）", "自分の予定"])
        self.assertTrue(list_backups(self.paths.backup_dir, "before_fetch"))

    def test_last_fetch_only_on_success(self):
        save_url(self.paths.google_ical, SECRET)
        self.text = FetchError("network")
        with self.assertRaises(FetchError):
            self.run_once()
        self.assertIsNone(self.repo.get_state("last_fetch"))
        self.text = THREE
        self.run_once()
        self.assertEqual(self.repo.get_state("last_fetch"), "2026-12-07T10:30")
        self.assertEqual(self.repo.get_state("last_result"), "ok")

    def test_prepared_counts_unsupported_and_skipped(self):
        save_url(self.paths.google_ical, SECRET)
        self.text = THREE.replace("END:VCALENDAR", "BEGIN:VEVENT\r\nSUMMARY:x\r\n"
                                  "END:VEVENT\r\nEND:VCALENDAR")
        prepared = self.svc.prepare({})
        self.assertEqual(len(prepared.plan.adds), 3)
        self.assertEqual(prepared.skipped, 1)
        self.assertEqual(prepared.unsupported, 0)


class ErrorTests(ServiceTestBase):
    def test_not_configured_does_not_fetch(self):
        with self.assertRaises(NotConfigured):
            self.svc.prepare({})
        self.assertEqual(self.fetched, [])

    def test_unreadable_url(self):
        self.paths.google_ical.write_bytes(b"garbage")
        with self.assertRaises(UrlUnavailable):
            self.svc.prepare({})

    def test_failures_leave_db_bytes_identical(self):
        save_url(self.paths.google_ical, SECRET)
        self.repo.add("自分の予定", dt.date(2026, 12, 10))
        self.run_once()
        before = self.db_bytes()
        for err, exc in ((FetchError("http", 404), FetchError),
                         (FetchError("network"), FetchError),
                         (FetchError("too_large"), FetchError),
                         ("<html>not ical</html>", NotICalendar)):
            self.text = err
            with self.subTest(err=err), self.assertRaises(exc):
                self.run_once()
            self.assertEqual(self.db_bytes(), before)

    def test_apply_import_failure_changes_nothing(self):
        save_url(self.paths.google_ical, SECRET)
        self.run_once()
        self.text = ics(("a", "別名", "20261210"))
        prepared = self.svc.prepare(self.repo.google_index())
        with mock.patch.object(EventRepository, "apply_import", side_effect=RuntimeError("x")):
            with self.assertRaises(RuntimeError):
                self.svc.apply(self.repo, self.conn, prepared)
        titles = [e.title for e in self.repo.list_by_date(dt.date(2026, 12, 10))]
        self.assertEqual(titles, ["秘密の会議"])
        self.assertEqual(len(self.repo.google_index()), 3)

    def test_apply_import_rollback_is_real(self):
        save_url(self.paths.google_ical, SECRET)
        self.run_once()
        last = self.repo.get_state("last_fetch")
        prepared = self.svc.prepare({})  # 全部追加 → source_key 重複で途中失敗
        with self.assertRaises(Exception):
            self.svc.apply(self.repo, self.conn, prepared)
        self.assertEqual(len(self.repo.google_index()), 3)
        self.assertEqual(self.repo.get_state("last_fetch"), last)


class LocalTzDefaultTests(ServiceTestBase):
    def test_default_local_tz_is_per_instant_system_local(self):
        save_url(self.paths.google_ical, SECRET)
        svc = IcalService(self.paths, fetch=self._fetch, today=lambda: TODAY, now=lambda: NOW)
        with mock.patch.object(service_mod, "to_imported", wraps=service_mod.to_imported) as ti:
            svc.prepare({})
        self.assertIsNone(ti.call_args.args[2])


class StateFailureTests(ServiceTestBase):
    def test_set_state_failure_after_import_still_reports(self):
        save_url(self.paths.google_ical, SECRET)
        prepared = self.svc.prepare({})
        with mock.patch.object(EventRepository, "set_state", side_effect=RuntimeError("x")), \
                self.assertLogs(service_mod.log.name, "WARNING"):
            self.assertEqual(self.svc.apply(self.repo, self.conn, prepared), (3, 0, 0))
        self.assertEqual(len(self.repo.google_index()), 3)


class LoggingTests(ServiceTestBase):
    def test_logs_have_no_url_or_titles(self):
        save_url(self.paths.google_ical, SECRET)
        with self.assertLogs(service_mod.log.name, level="DEBUG") as cm:
            self.run_once()
            self.text = FetchError("http", 403)
            with self.assertRaises(FetchError):
                self.run_once()
        text = "\n".join(cm.output)
        for secret in ("secret-token-xyz", "calendar.google.com", "秘密の会議", "出張"):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
