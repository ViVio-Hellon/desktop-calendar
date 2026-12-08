import logging
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from desktop_calendar.core import migration
from desktop_calendar.core.backup import create_backup, list_backups, restore_backup
from desktop_calendar.core.database import DatabaseUnavailable, connect
from desktop_calendar.core.migration import MigrationBackupFailed, migrate_to_v2, needs_migration
from desktop_calendar.core.recovery import open_with_recovery
from desktop_calendar.win.paths import AppPaths
from tests.test_main import MainTestBase

NOW = datetime(2026, 12, 9, 10, 0, 0)

V1_SCHEMA = """
CREATE TABLE events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL CHECK (length(trim(title)) > 0),
    event_date  TEXT    NOT NULL,
    start_time  TEXT,
    memo        TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);
CREATE INDEX idx_events_date ON events(event_date);
PRAGMA user_version = 1;
"""

V1_ROWS = [
    (1, "会議", "2026-12-07", "09:30", "", "2026-12-01T10:00:00", "2026-12-01T10:00:00"),
    (2, "休み", "2026-12-08", None, "", "2026-12-01T10:00:00", "2026-12-02T10:00:00"),
    (3, "買い物", "2026-12-09", None, "牛乳\n卵", "2026-12-01T10:00:00", "2026-12-01T10:00:00"),
]

V2_COLUMNS = ["id", "title", "event_date", "start_time", "memo", "created_at", "updated_at",
              "origin", "source_key", "source_hash", "end_date", "end_time"]


def make_v1(path: Path) -> None:
    c = sqlite3.connect(path)
    c.executescript(V1_SCHEMA)
    c.executemany("INSERT INTO events VALUES (?,?,?,?,?,?,?)", V1_ROWS)
    c.commit()
    c.close()


def version(path: Path) -> int:
    c = sqlite3.connect(path)
    try:
        return c.execute("PRAGMA user_version").fetchone()[0]
    finally:
        c.close()


def columns(conn) -> list[str]:
    return [r[1] for r in conn.execute("PRAGMA table_info(events)")]


class MigrationTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r = Path(tmp.name)
        self.paths = AppPaths(root=r, db=r / "calendar.db", settings=r / "s.json", google_ical=r / "g.bin",
                              backup_dir=r / "backup", log_dir=r / "logs")

    def _open(self):
        conn = open_with_recovery(self.paths, ask_restore=lambda info: True,
                                  inform=lambda m: None, now=lambda: NOW)
        self.addCleanup(conn.close)
        return conn

    def test_v1_db_is_migrated_not_quarantined(self):
        make_v1(self.paths.db)
        conn = self._open()
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(columns(conn), V2_COLUMNS)
        rows = conn.execute(
            "SELECT id, title, event_date, start_time, memo, created_at, updated_at,"
            " origin, source_key, source_hash, end_date, end_time FROM events ORDER BY id"
        ).fetchall()
        self.assertEqual([r[:7] for r in rows], V1_ROWS)
        for r in rows:
            self.assertEqual(r[7:], ("local", None, None, None, None))
        self.assertEqual(list(self.paths.root.glob("calendar.db.broken_*")), [])
        self.assertFalse(needs_migration(conn))
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        self.assertTrue({"sync_state", "idx_events_end", "idx_events_source"} <= names)
        conn.execute("UPDATE events SET source_key='k' WHERE id=1")
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute("UPDATE events SET source_key='k' WHERE id=2")

    def test_backup_made_before_migration(self):
        make_v1(self.paths.db)
        self._open()
        made = list(self.paths.backup_dir.glob("before_migration_v2_*.db"))
        self.assertEqual([p.name for p in made], ["before_migration_v2_20261209_100000.db"])
        self.assertEqual(version(made[0]), 1)
        c = sqlite3.connect(made[0])
        try:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM events").fetchone()[0], 3)
        finally:
            c.close()

    def test_migrate_returns_backup_path(self):
        make_v1(self.paths.db)
        conn = connect(self.paths.db)
        self.addCleanup(conn.close)
        self.assertTrue(needs_migration(conn))
        path = migrate_to_v2(conn, self.paths.backup_dir, NOW)
        self.assertEqual(path, self.paths.backup_dir / "before_migration_v2_20261209_100000.db")
        self.assertTrue(path.exists())

    def test_backup_failure_leaves_v1_untouched(self):
        make_v1(self.paths.db)
        self.paths.backup_dir.write_bytes(b"file, not a folder")
        data = self.paths.db.read_bytes()
        with self.assertRaises(MigrationBackupFailed):
            self._open()
        self.assertTrue(issubclass(MigrationBackupFailed, DatabaseUnavailable))
        self.assertEqual(self.paths.db.read_bytes(), data)
        self.assertEqual(list(self.paths.root.glob("calendar.db.broken_*")), [])

    def test_migration_failure_rolls_back(self):
        make_v1(self.paths.db)
        bad = ("ALTER TABLE events ADD COLUMN origin TEXT NOT NULL DEFAULT 'local';"
               "CREATE TABLE sync_state(key TEXT PRIMARY KEY, value TEXT NOT NULL);"
               "THIS IS NOT SQL;")
        with mock.patch.object(migration, "_V2_SQL", bad):
            with self.assertRaises(DatabaseUnavailable):
                self._open()
        self.assertEqual(version(self.paths.db), 1)
        c = sqlite3.connect(self.paths.db)
        try:
            self.assertEqual(len(columns(c)), 7)
            self.assertIsNone(c.execute(
                "SELECT 1 FROM sqlite_master WHERE name='sync_state'").fetchone())
        finally:
            c.close()
        self.assertEqual(list(self.paths.root.glob("calendar.db.broken_*")), [])

    def test_new_db_is_v2(self):
        conn = self._open()
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(columns(conn), V2_COLUMNS)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
        self.assertTrue({"sync_state", "idx_events_end", "idx_events_source",
                         "idx_events_date"} <= names)
        self.assertEqual(list(self.paths.backup_dir.glob("before_migration_v2_*")), [])

    def test_v3_is_unavailable(self):
        c = sqlite3.connect(self.paths.db)
        c.execute("PRAGMA user_version = 3")
        c.commit()
        c.close()
        data = self.paths.db.read_bytes()
        with self.assertRaises(DatabaseUnavailable):
            self._open()
        self.assertEqual(self.paths.db.read_bytes(), data)

    def test_restore_v1_backup_then_open_migrates(self):
        old = self.paths.root / "old_v1.db"
        make_v1(old)
        self.paths.backup_dir.mkdir()
        c = sqlite3.connect(old)
        create_backup(c, self.paths.backup_dir, datetime(2026, 12, 1, 9, 0, 0))
        c.close()
        self.paths.db.write_bytes(b"not a database" * 200)
        conn = self._open()
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 2)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], 3)
        self.assertEqual(len(list(self.paths.backup_dir.glob("before_migration_v2_*.db"))), 1)

    def test_restore_backup_accepts_v1(self):
        old = self.paths.root / "old_v1.db"
        make_v1(old)
        restore_backup(old, self.paths.db, self.paths.backup_dir, NOW)
        self.assertEqual(version(self.paths.db), 1)

    def test_special_backups_not_offered_for_restore(self):
        d = self.paths.backup_dir
        d.mkdir()
        for name in ("before_migration_v2_20261209_100000.db", "before_fetch_20261209_100000.db",
                     "before_restore_20261209_100000.db"):
            make_v1(d / name)
        make_v1(d / "calendar_20261201_090000.db")
        self.assertEqual([b.path.name for b in list_backups(d)],
                         ["calendar_20261201_090000.db"])


class MainMigrationTest(MainTestBase):
    def test_main_shows_unavailable_on_migration_backup_failure(self):
        self.home.mkdir(parents=True, exist_ok=True)
        make_v1(self.db)
        data = self.db.read_bytes()
        # app_paths() が backup フォルダを作るので、バックアップの置き換えを失敗させる
        with mock.patch.object(migration.os, "replace", side_effect=OSError("disk full")):
            self.assertEqual(self.run_main(), 1)
        self.assertEqual(self.db.read_bytes(), data)
        self.assertEqual(list(self.home.glob("calendar.db.*")), [])
        self.messagebox.showerror.assert_called_once()
        title, message = self.messagebox.showerror.call_args.args
        self.assertEqual(title, "カレンダー")
        self.assertIn("変更していません", message)
        self.assertEqual(self.mainloop_calls, 0)
        self.assertEqual(self.instance.released, 1)
        self.assertIn("database unavailable", self.log_text())
        self.assertEqual(list((self.home / "backup").iterdir()), [])
        self.assertNotIn("会議", self.log_text())


if __name__ == "__main__":
    unittest.main()
