import os
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

from desktop_calendar.core.backup import (
    BACKUP_KEEP, create_backup, daily_backup, list_backups, restore_backup)
from unittest import mock

from desktop_calendar.core import backup as backup_mod
from desktop_calendar.core.database import DatabaseCorrupt, DatabaseError, connect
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

    def test_restore_from_folder_with_uri_special_characters(self):
        """データの場所に # や % があっても読み取り専用の確認で開ける。"""
        for name in ("a#b", "c%20d", "e%f"):
            with self.subTest(name=name):
                home = self.root / name
                home.mkdir()
                db, bdir = home / "calendar.db", home / "backup"
                conn = connect(db)
                EventRepository(conn).add("A", D)
                bk = create_backup(conn, bdir, self.t0)
                EventRepository(conn).add("B", D)
                conn.close()
                restore_backup(bk, db, bdir, self.t0)
                conn = connect(db)
                self.addCleanup(conn.close)
                self.assertEqual([e.title for e in EventRepository(conn).list_by_date(D)],
                                 ["A"])

    def test_restore_succeeds_even_if_temp_cleanup_fails(self):
        """置き換えの後で一時フォルダを消せなくても（ウイルス対策の掴みなど）復元は成功。"""
        repo = EventRepository(self.conn)
        repo.add("A", D)
        bk = create_backup(self.conn, self.bdir, self.t0)
        repo.add("B", D)
        self.conn.close()
        # tempfile は shutil.rmtree を使う（_rmtree の置き場所は 3.12 の小版で変わるため直接は触らない）
        real_rmtree = shutil.rmtree

        def busy_rmtree(path, *args, onexc=None, **kwargs):
            if onexc is None:
                return real_rmtree(path, *args, **kwargs)
            try:
                raise OSError("busy")
            except OSError as exc:  # rmtree と同じく except の中で呼ぶ（中で raise し直す）
                onexc(os.rmdir, path, exc)

        with mock.patch.object(shutil, "rmtree", busy_rmtree):
            saved = restore_backup(bk, self.db, self.bdir, self.t0 + timedelta(hours=1))
        self.assertTrue(saved.name.startswith("before_restore_"))
        conn = connect(self.db)
        self.addCleanup(conn.close)
        self.assertEqual([e.title for e in EventRepository(conn).list_by_date(D)], ["A"])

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

    def test_restore_rejects_empty_backup(self):
        self.bdir.mkdir()
        bad = self.bdir / "calendar_20260101_000000.db"
        bad.write_bytes(b"")
        self.conn.close()
        before = self.db.read_bytes()
        with self.assertRaises(DatabaseCorrupt):
            restore_backup(bad, self.db, self.bdir, self.t0)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(bad.read_bytes(), b"")

    def test_restore_rejects_empty_schema_backup(self):
        import sqlite3
        self.bdir.mkdir()
        bad = self.bdir / "calendar_20260101_000000.db"
        sqlite3.connect(bad).close()
        self.conn.close()
        with self.assertRaises(DatabaseCorrupt):
            restore_backup(bad, self.db, self.bdir, self.t0)

    def test_failed_backup_leaves_no_calendar_file(self):
        class Boom:
            def backup(self, dest):
                raise RuntimeError("boom")
        with self.assertRaises(RuntimeError):
            create_backup(Boom(), self.bdir, self.t0)
        self.assertEqual(list(self.bdir.glob("calendar_*.db")), [])
        self.assertEqual(list(self.bdir.iterdir()), [])

    def test_partial_before_restore_removed_on_copy_failure(self):
        bk = create_backup(self.conn, self.bdir, self.t0)
        self.conn.close()

        def bad_copy(src, dst, *a, **k):
            Path(dst).write_bytes(b"part")
            raise OSError("disk full")
        real = backup_mod.shutil.copy2
        calls = []

        def fake(src, dst, *a, **k):
            calls.append(dst)
            if Path(dst).name.startswith("before_restore"):
                return bad_copy(src, dst)
            return real(src, dst, *a, **k)
        with mock.patch.object(backup_mod.shutil, "copy2", fake):
            with self.assertRaises(OSError):
                restore_backup(bk, self.db, self.bdir, self.t0)
        self.assertEqual(list(self.bdir.glob("before_restore_*")), [])

    def test_rotate_unlink_failure_does_not_fail_backup(self):
        for i in range(7):
            create_backup(self.conn, self.bdir, self.t0 + timedelta(days=i))
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("x")):
            with self.assertLogs(backup_mod.__name__, "WARNING"):
                p = create_backup(self.conn, self.bdir, self.t0 + timedelta(days=9))
        self.assertTrue(p.exists())

    def test_rotate_never_deletes_just_created(self):
        for i in range(7):
            create_backup(self.conn, self.bdir, self.t0 + timedelta(days=i))
        old = self.t0 - timedelta(days=30)  # 最古の日時で作成
        p = create_backup(self.conn, self.bdir, old)
        self.assertTrue(p.exists())


class FetchBackupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.bdir = Path(tmp.name) / "backup"
        self.conn = connect(Path(tmp.name) / "calendar.db")
        self.addCleanup(self.conn.close)
        self.t0 = datetime(2026, 12, 1, 9, 0, 0)

    def test_keeps_newest_three_and_leaves_daily_alone(self):
        for i in range(5):
            create_backup(self.conn, self.bdir, self.t0 + timedelta(days=i))
        for i in range(5):
            p = backup_mod.create_fetch_backup(self.conn, self.bdir, self.t0 + timedelta(minutes=i))
        names = sorted(x.name for x in self.bdir.glob("before_fetch_*.db"))
        self.assertEqual(names, ["before_fetch_20261201_090200.db",
                                 "before_fetch_20261201_090300.db",
                                 "before_fetch_20261201_090400.db"])
        self.assertTrue(p.exists())
        self.assertEqual(len(list_backups(self.bdir)), 5)

    def test_daily_rotation_leaves_fetch_alone(self):
        backup_mod.create_fetch_backup(self.conn, self.bdir, self.t0)
        for i in range(9):
            create_backup(self.conn, self.bdir, self.t0 + timedelta(days=i))
        self.assertEqual(len(list(self.bdir.glob("before_fetch_*.db"))), 1)
        self.assertEqual(len(list_backups(self.bdir)), BACKUP_KEEP)
