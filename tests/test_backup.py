import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from desktop_calendar.core.backup import (
    BACKUP_KEEP, create_backup, daily_backup, list_backups, restore_backup)
from desktop_calendar.core.database import DatabaseError, connect
from desktop_calendar.core.repository import EventRepository

D = date(2026, 12, 7)


class BackupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "calendar.db"
        self.bdir = self.root / "backup"
        self.conn = connect(self.db)
        self.addCleanup(self.conn.close)
        self.t0 = datetime(2026, 12, 1, 9, 0, 0)

    def test_rotate_keeps_seven(self):
        (self.bdir).mkdir()
        keep = self.bdir / "before_restore_20260101_000000.db"
        keep.write_bytes(b"x")
        for i in range(8):
            create_backup(self.conn, self.bdir, self.t0 + timedelta(days=i))
        infos = list_backups(self.bdir)
        self.assertEqual(len(infos), BACKUP_KEEP)
        self.assertEqual(infos[0].created, self.t0 + timedelta(days=7))
        self.assertEqual(infos[-1].created, self.t0 + timedelta(days=1))
        self.assertTrue(keep.exists())

    def test_same_second_not_overwritten(self):
        a = create_backup(self.conn, self.bdir, self.t0)
        b = create_backup(self.conn, self.bdir, self.t0)
        self.assertNotEqual(a, b)
        self.assertEqual(len(list_backups(self.bdir)), 2)

    def test_list_ignores_unparseable(self):
        self.bdir.mkdir()
        (self.bdir / "calendar_foo.db").write_bytes(b"x")
        self.assertEqual(list_backups(self.bdir), [])

    def test_daily_backup_once(self):
        self.assertIsNotNone(daily_backup(self.conn, self.bdir, self.t0))
        self.assertIsNone(daily_backup(self.conn, self.bdir, self.t0 + timedelta(hours=5)))

    def test_restore(self):
        repo = EventRepository(self.conn)
        repo.add("A", D)
        bk = create_backup(self.conn, self.bdir, self.t0)
        repo.add("B", D)
        self.conn.close()
        saved = restore_backup(bk, self.db, self.bdir, self.t0 + timedelta(hours=1))
        self.assertTrue(saved.name.startswith("before_restore_"))
        conn = connect(self.db)
        self.addCleanup(conn.close)
        self.assertEqual([e.title for e in EventRepository(conn).list_by_date(D)], ["A"])
        old = connect(saved)
        self.addCleanup(old.close)
        self.assertEqual(sorted(e.title for e in EventRepository(old).list_by_date(D)),
                         ["A", "B"])

    def test_restore_rejects_corrupt_backup(self):
        self.bdir.mkdir()
        bad = self.bdir / "calendar_20260101_000000.db"
        bad.write_bytes(b"garbage" * 100)
        self.conn.close()
        before = self.db.read_bytes()
        with self.assertRaises(DatabaseError):
            restore_backup(bad, self.db, self.bdir, self.t0)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(bad.read_bytes(), b"garbage" * 100)
        self.assertEqual(list(self.bdir.glob("before_restore_*")), [])
