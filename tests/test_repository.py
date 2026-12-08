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
from desktop_calendar.core.repository import EventRepository, ImportedEvent, ReadOnlyEvent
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


def _imp(key, title="予定", d=date(2026, 12, 7), st=None, ed=None, et=None, h="h1", memo=""):
    return ImportedEvent(key, h, title, d, st, ed, et, memo)


class GoogleRepoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.conn = connect(Path(self.tmp.name) / "calendar.db")
        self.addCleanup(self.conn.close)
        self.repo = EventRepository(self.conn)

    def _google_ids(self):
        return {r[0]: r[1] for r in self.conn.execute(
            "SELECT id, source_key FROM events WHERE origin='google'")}

    def test_multi_day_listed_each_day(self):
        self.repo.apply_import([_imp("a", d=date(2026, 12, 30), ed=date(2027, 1, 2))], [], [])
        for d in (date(2026, 12, 30), date(2026, 12, 31), date(2027, 1, 1), date(2027, 1, 2)):
            es = self.repo.list_by_date(d)
            self.assertEqual(len(es), 1)
            self.assertTrue(es[0].is_google)
            self.assertEqual(es[0].end_date, date(2027, 1, 2))
        self.assertEqual(self.repo.list_by_date(date(2026, 12, 29)), [])
        self.assertEqual(self.repo.list_by_date(date(2027, 1, 3)), [])

    def test_dates_with_events_overlap(self):
        self.repo.apply_import([_imp("a", d=date(2026, 12, 30), ed=date(2027, 1, 2))], [], [])
        self.repo.add("x", date(2026, 12, 10))
        got = self.repo.dates_with_events(date(2026, 12, 31), date(2027, 1, 1))
        self.assertEqual(got, {date(2026, 12, 31), date(2027, 1, 1)})
        got = self.repo.dates_with_events(date(2026, 12, 1), date(2026, 12, 31))
        self.assertEqual(got, {date(2026, 12, 10), date(2026, 12, 30), date(2026, 12, 31)})
        self.assertEqual(self.repo.dates_with_events(date(2027, 1, 3), date(2027, 1, 9)), set())

    def test_mixed_order(self):
        d = date(2026, 12, 7)
        self.repo.add("遅い", d, "15:00")
        self.repo.add("終日", d)
        self.repo.apply_import([_imp("g1", "G朝", d, "08:00"), _imp("g2", "G終日", d)], [], [])
        titles = [e.title for e in self.repo.list_by_date(d)]
        self.assertEqual(titles, ["終日", "G終日", "G朝", "遅い"])

    def test_google_read_only(self):
        self.repo.apply_import([_imp("g")], [], [])
        (gid,) = self._google_ids()
        with self.assertRaises(ReadOnlyEvent):
            self.repo.update(gid, "変更", date(2026, 12, 8), None, "")
        with self.assertRaises(ReadOnlyEvent):
            self.repo.delete(gid)
        e = self.repo.get(gid)
        self.assertEqual((e.title, e.event_date), ("予定", date(2026, 12, 7)))

    def test_local_still_editable_and_deletable(self):
        i = self.repo.add("a", date(2026, 12, 7))
        self.repo.update(i, "b", date(2026, 12, 7), None, "")
        self.assertEqual(self.repo.get(i).title, "b")
        self.assertFalse(self.repo.get(i).is_google)
        self.repo.delete(i)
        self.assertIsNone(self.repo.get(i))

    def test_apply_import_atomic(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.apply_import([_imp("k"), _imp("k")], [], [])
        self.assertEqual(self._google_ids(), {})

    def test_update_and_delete_via_import(self):
        self.repo.apply_import([_imp("a", "旧"), _imp("b", "消す")], [], [])
        idx = self.repo.google_index()
        self.assertEqual(idx["a"][1:], ("h1", date(2026, 12, 7), None))
        self.repo.apply_import(
            [_imp("c")],
            [(idx["a"][0], _imp("a", "新", date(2026, 12, 8), "10:00", date(2026, 12, 9),
                                "11:00", "h2", "メモ"))],
            [idx["b"][0]])
        idx = self.repo.google_index()
        self.assertEqual(set(idx), {"a", "c"})
        e = self.repo.get(idx["a"][0])
        self.assertEqual((e.title, e.event_date, e.start_time, e.end_date, e.end_time, e.memo),
                         ("新", date(2026, 12, 8), "10:00", date(2026, 12, 9), "11:00", "メモ"))
        self.assertEqual(idx["a"][1:], ("h2", date(2026, 12, 8), date(2026, 12, 9)))

    def test_import_never_touches_local(self):
        i = self.repo.add("ローカル", date(2026, 12, 7))
        self.repo.apply_import([], [(i, _imp("z", "乗っ取り"))], [i])
        e = self.repo.get(i)
        self.assertEqual((e.title, e.origin), ("ローカル", "local"))

    def test_delete_all_google(self):
        i = self.repo.add("ローカル", date(2026, 12, 7))
        self.repo.apply_import([_imp("a"), _imp("b")], [], [])
        self.assertEqual(self.repo.delete_all_google(), 2)
        self.assertEqual(self._google_ids(), {})
        self.assertIsNotNone(self.repo.get(i))

    def test_state(self):
        self.assertIsNone(self.repo.get_state("k"))
        self.repo.set_state("k", "v1")
        self.repo.set_state("k", "v2")
        self.assertEqual(self.repo.get_state("k"), "v2")
