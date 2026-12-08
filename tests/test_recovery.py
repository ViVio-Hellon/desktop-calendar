import logging
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from desktop_calendar.core.backup import create_backup
from desktop_calendar.core.database import DatabaseUnavailable, connect
from desktop_calendar.core.recovery import open_with_recovery
from desktop_calendar.core.repository import EventRepository
from desktop_calendar.win.paths import AppPaths

D = date(2026, 12, 7)
NOW = datetime(2026, 12, 7, 10, 0, 0)


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r = Path(tmp.name)
        self.paths = AppPaths(root=r, db=r / "calendar.db", settings=r / "s.json", google_ical=r / "g.bin",
                              backup_dir=r / "backup", log_dir=r / "logs")
        self.asked = []
        self.informed = []

    def _open(self, answer):
        def ask(info):
            self.asked.append(info)
            return answer
        conn = open_with_recovery(self.paths, ask_restore=ask, inform=self.informed.append,
                                  now=lambda: NOW)
        self.addCleanup(conn.close)
        return conn

    def _make_backup(self):
        c = connect(self.paths.db)
        EventRepository(c).add("A", D)
        create_backup(c, self.paths.backup_dir, datetime(2026, 12, 6, 9, 0, 0))
        c.close()

    def _corrupt(self):
        self.paths.db.write_bytes(b"not a database" * 200)

    def _broken(self):
        return list(self.paths.root.glob("calendar.db.broken_*"))

    def test_restore_accepted(self):
        self._make_backup()
        self._corrupt()
        conn = self._open(True)
        self.assertEqual([e.title for e in EventRepository(conn).list_by_date(D)], ["A"])
        self.assertEqual(len(self._broken()), 1)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.informed, [])

    def test_restore_declined(self):
        self._make_backup()
        self._corrupt()
        conn = self._open(False)
        self.assertEqual(EventRepository(conn).list_by_date(D), [])
        self.assertEqual(len(self._broken()), 1)

    def test_no_backup(self):
        self._corrupt()
        conn = self._open(True)
        self.assertEqual(EventRepository(conn).list_by_date(D), [])
        self.assertEqual(len(self.informed), 1)
        self.assertIn(self._broken()[0].name, self.informed[0])
        self.assertEqual(self.asked, [])

    def test_restore_failure_informs_and_starts_empty(self):
        self.paths.backup_dir.mkdir()
        (self.paths.backup_dir / "calendar_20260101_000000.db").write_bytes(b"junk" * 100)
        self._corrupt()
        conn = self._open(True)
        self.assertEqual(self.informed,
                         ["バックアップから復元できませんでした。空の状態で起動します。"])
        self.assertEqual(EventRepository(conn).list_by_date(D), [])
        self.assertEqual(len(self._broken()), 1)

    def test_healthy(self):
        connect(self.paths.db).close()
        self._open(True)
        self.assertEqual((self.asked, self.informed), ([], []))

    def test_newer_schema_not_quarantined(self):
        c = sqlite3.connect(self.paths.db)
        c.execute("PRAGMA user_version = 99")
        c.commit()
        c.close()
        before = self.paths.db.read_bytes()
        with self.assertRaises(DatabaseUnavailable):
            open_with_recovery(self.paths, ask_restore=self.asked.append,
                               inform=self.informed.append, now=lambda: NOW)
        self.assertEqual((self.asked, self.informed), ([], []))
        self.assertEqual(self.paths.db.read_bytes(), before)
        self.assertEqual(self._broken(), [])

    def test_operational_error_is_unavailable_and_not_quarantined(self):
        """ロック・開けない（sqlite3.OperationalError）は隔離しない。"""
        connect(self.paths.db).close()
        before = self.paths.db.read_bytes()
        busy = mock.MagicMock(name="conn")
        busy.execute.side_effect = sqlite3.OperationalError("database is locked")
        for effect in (sqlite3.OperationalError("unable to open database file"), [busy]):
            with self.subTest(effect=effect):
                with mock.patch("desktop_calendar.core.database.sqlite3.connect",
                                side_effect=effect):
                    with self.assertRaises(DatabaseUnavailable):
                        open_with_recovery(self.paths, ask_restore=self.asked.append,
                                           inform=self.informed.append, now=lambda: NOW)
                self.assertEqual((self.asked, self.informed), ([], []))
                self.assertEqual(self.paths.db.read_bytes(), before)
                self.assertEqual(self._broken(), [])
        busy.close.assert_called_once_with()

    def test_empty_backup_is_restore_failure(self):
        self.paths.backup_dir.mkdir()
        (self.paths.backup_dir / "calendar_20260101_000000.db").write_bytes(b"")
        self._corrupt()
        conn = self._open(True)
        self.assertEqual(self.informed,
                         ["バックアップから復元できませんでした。空の状態で起動します。"])
        self.assertEqual(EventRepository(conn).list_by_date(D), [])
        self.assertEqual(len(self._broken()), 1)
