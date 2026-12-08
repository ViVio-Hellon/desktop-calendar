import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date, datetime
from pathlib import Path

from desktop_calendar.core.database import (
    SCHEMA_VERSION, DatabaseCorrupt, DatabaseError, DatabaseUnavailable, connect, quarantine)
from desktop_calendar.core.repository import EventRepository
from desktop_calendar.core.validation import ValidationError

SRC = str(Path(__file__).resolve().parents[1] / "src")


class RepoTest(unittest.TestCase):
    def setUp(self):
        # Windows では別プロセスが書いた直後のファイルをウイルス対策が開いていることがあり、
        # 一時フォルダの削除だけが失敗する。予定の検証には関係しないので削除失敗は無視する
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "calendar.db"
        self.conn = connect(self.db)
        self.addCleanup(self.conn.close)
        self.repo = EventRepository(self.conn)

    def test_add_get(self):
        i = self.repo.add("会議", date(2026, 12, 7), "9:00", "メモ")
        e = self.repo.get(i)
        self.assertEqual((e.title, e.event_date, e.start_time, e.memo),
                         ("会議", date(2026, 12, 7), "09:00", "メモ"))
        self.assertIsNone(self.repo.get(999))

    def test_add_validates(self):
        with self.assertRaises(ValidationError):
            self.repo.add("", date(2026, 12, 7))

    def test_order(self):
        d = date(2026, 12, 7)
        for t, s in [("14:00", "A"), ("09:00", "C"), (None, "B"), ("09:00", "D")]:
            self.repo.add(s, d, t)
        got = [(e.start_time, e.title) for e in self.repo.list_by_date(d)]
        self.assertEqual(got, [(None, "B"), ("09:00", "C"), ("09:00", "D"), ("14:00", "A")])

    def test_update_moves_date(self):
        d1, d2 = date(2026, 12, 7), date(2026, 12, 8)
        i = self.repo.add("a", d1)
        self.conn.execute("UPDATE events SET updated_at='2000-01-01T00:00:00'")
        self.repo.update(i, "b", d2, "10:00", "m")
        self.assertEqual(self.repo.list_by_date(d1), [])
        e = self.repo.list_by_date(d2)[0]
        self.assertEqual((e.title, e.start_time), ("b", "10:00"))
        self.assertNotEqual(e.updated_at, "2000-01-01T00:00:00")

    def test_update_missing(self):
        with self.assertRaises(KeyError):
            self.repo.update(5, "a", date(2026, 12, 7), None, "")

    def test_delete(self):
        i = self.repo.add("a", date(2026, 12, 7))
        self.repo.delete(i)
        self.repo.delete(i)
        self.assertIsNone(self.repo.get(i))

    def test_dates_with_events(self):
        for d in (date(2026, 11, 28), date(2026, 11, 29), date(2026, 12, 7),
                  date(2027, 1, 9), date(2027, 1, 10)):
            self.repo.add("x", d)
        self.assertEqual(self.repo.dates_with_events(date(2026, 11, 29), date(2027, 1, 9)),
                         {date(2026, 11, 29), date(2026, 12, 7), date(2027, 1, 9)})

    def test_persistence(self):
        self.conn.close()
        code = ("from pathlib import Path\n"
                "from datetime import date\n"
                "from desktop_calendar.core.database import connect\n"
                "from desktop_calendar.core.repository import EventRepository\n"
                f"c = connect(Path({str(self.db)!r}))\n"
                "EventRepository(c).add('子', date(2026, 12, 7), '8:30', 'm')\n"
                "c.close()\n")
        env = dict(os.environ, PYTHONPATH=SRC, DESKTOP_CALENDAR_HOME=self.tmp.name)
        subprocess.run([sys.executable, "-c", code], env=env, check=True)
        conn = connect(self.db)
        try:
            evs = EventRepository(conn).list_by_date(date(2026, 12, 7))
        finally:
            conn.close()
        self.assertEqual([(e.title, e.start_time) for e in evs], [("子", "08:30")])
        self.conn = connect(self.db)  # for cleanup


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "calendar.db"

    def test_zero_byte_file(self):
        self.db.write_bytes(b"")
        conn = connect(self.db)
        try:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
            EventRepository(conn).add("a", date(2026, 12, 7))
        finally:
            conn.close()

    def test_garbage_file(self):
        data = os.urandom(4096)
        self.db.write_bytes(data)
        with self.assertRaises(DatabaseCorrupt):
            connect(self.db)
        self.assertEqual(self.db.read_bytes(), data)

    def test_newer_schema_is_rejected(self):
        c = sqlite3.connect(self.db)
        c.execute("PRAGMA user_version = 99")
        c.commit()
        c.close()
        with self.assertRaises(DatabaseUnavailable):
            connect(self.db)

    def test_foreign_db_untouched(self):
        c = sqlite3.connect(self.db)
        c.execute("CREATE TABLE other (a)")
        c.commit()
        c.close()
        data = self.db.read_bytes()
        with self.assertRaises(DatabaseCorrupt):
            connect(self.db)
        self.assertEqual(self.db.read_bytes(), data)

    def test_version1_without_events(self):
        c = sqlite3.connect(self.db)
        c.execute("PRAGMA user_version = 1")
        c.commit()
        c.close()
        with self.assertRaises(DatabaseCorrupt):
            connect(self.db)

    def test_wrong_columns(self):
        c = sqlite3.connect(self.db)
        c.execute("CREATE TABLE events (id, title)")
        c.execute("PRAGMA user_version = 1")
        c.commit()
        c.close()
        with self.assertRaises(DatabaseCorrupt):
            connect(self.db)

    def test_error_classes(self):
        self.assertTrue(issubclass(DatabaseCorrupt, DatabaseError))
        self.assertTrue(issubclass(DatabaseUnavailable, DatabaseError))

    def test_quarantine(self):
        self.db.write_bytes(b"x")
        p = quarantine(self.db, datetime(2026, 12, 7, 9, 5, 3))
        self.assertEqual(p.name, "calendar.db.broken_20261207_090503")
        self.assertTrue(p.exists())
        self.assertFalse(self.db.exists())


class QuarantineUniqueTest(unittest.TestCase):
    def test_existing_broken_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            db = Path(d) / "calendar.db"
            now = datetime(2026, 12, 7, 10, 0, 0)
            db.write_bytes(b"one")
            a = quarantine(db, now)
            db.write_bytes(b"two")
            b = quarantine(db, now)
            self.assertNotEqual(a, b)
            self.assertEqual(a.read_bytes(), b"one")
            self.assertEqual(b.read_bytes(), b"two")


if __name__ == "__main__":
    unittest.main()
