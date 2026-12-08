import json
import logging
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from desktop_calendar.core import relocate as relocate_mod
from desktop_calendar.core.backup import create_backup, list_backups
from desktop_calendar.core.database import connect
from desktop_calendar.core.relocate import (
    REJECT_BACKUP, REJECT_SAME, REJECT_UNWRITABLE, RelocateFailed, has_calendar,
    is_usable_dir, rejection, relocate)
from desktop_calendar.core.repository import EventRepository
from desktop_calendar.win.paths import (
    AppPaths, LocationUnreadable, app_paths, load_data_dir, save_data_dir)


class LocationFileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "base"
        self.other = Path(tmp.name) / "other"
        self.other.mkdir()

    def test_default_unchanged(self):
        with mock.patch.dict(os.environ, {"DESKTOP_CALENDAR_HOME": str(self.base)}):
            p = app_paths()
        self.assertEqual(p.base, self.base)
        self.assertEqual(p.data, self.base)
        self.assertEqual(p.db, self.base / "calendar.db")
        self.assertEqual(p.backup_dir, self.base / "backup")
        self.assertEqual(p.google_ical, self.base / "google_ical.bin")
        self.assertEqual(p.settings, self.base / "settings.json")
        self.assertEqual(p.log_dir, self.base / "logs")
        self.assertEqual(p.location, self.base / "location.json")
        self.assertEqual(load_data_dir(self.base), self.base)

    def test_data_dir_splits_files(self):
        p = AppPaths.for_dirs(self.base, self.other)
        self.assertEqual(p.db, self.other / "calendar.db")
        self.assertEqual(p.backup_dir, self.other / "backup")
        self.assertEqual(p.google_ical, self.other / "google_ical.bin")
        self.assertEqual(p.settings, self.base / "settings.json")
        self.assertEqual(p.log_dir, self.base / "logs")
        self.assertEqual(p.location, self.base / "location.json")

    def test_save_and_load_roundtrip_atomic(self):
        self.base.mkdir()
        save_data_dir(self.base, self.other)
        data = json.loads((self.base / "location.json").read_text(encoding="utf-8"))
        self.assertEqual(data, {"data_dir": str(self.other.absolute())})
        self.assertEqual(load_data_dir(self.base), self.other.absolute())
        self.assertEqual(sorted(x.name for x in self.base.iterdir()), ["location.json"])

    def test_broken_location_raises_and_logs(self):
        self.base.mkdir()
        for text in ("{not json", '{"data_dir": 5}', "[]", '{"data_dir": "relative"}'):
            (self.base / "location.json").write_text(text, encoding="utf-8")
            with self.assertLogs("desktop_calendar.win.paths", logging.WARNING) as cm:
                with self.assertRaises(LocationUnreadable):
                    load_data_dir(self.base)
            self.assertIn("location.json", cm.output[0])

    def test_unreadable_location_raises(self):
        (self.base / "location.json").mkdir(parents=True)  # 読めない（フォルダ）
        with self.assertLogs("desktop_calendar.win.paths", logging.WARNING):
            with self.assertRaises(LocationUnreadable):
                load_data_dir(self.base)


class RelocateTest(unittest.TestCase):
    URL_BLOB = b"dpapi-blob"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        base = self.tmp / "base"
        base.mkdir()
        self.paths = AppPaths.for_dirs(base)
        self.paths.backup_dir.mkdir()
        self.conn = connect(self.paths.db)
        self.addCleanup(self.conn.close)
        EventRepository(self.conn).add("会議", date(2026, 12, 7))
        create_backup(self.conn, self.paths.backup_dir, datetime(2026, 12, 6, 9, 0, 0))
        self.paths.google_ical.write_bytes(self.URL_BLOB)
        self.target = self.tmp / "new"
        self.target.mkdir()

    def titles(self, db):
        c = connect(db)
        try:
            return [e.title for e in EventRepository(c).list_by_date(date(2026, 12, 7))]
        finally:
            c.close()

    def test_move_copies_db_backups_url_and_keeps_old(self):
        old_db = self.paths.db.read_bytes()
        new = relocate(self.conn, self.paths, self.target, copy=True)
        self.assertEqual(new.data, self.target)
        self.assertEqual(new.base, self.paths.base)
        self.assertEqual(self.titles(self.target / "calendar.db"), ["会議"])
        self.assertEqual([b.path.name for b in list_backups(self.target / "backup")],
                         [b.path.name for b in list_backups(self.paths.backup_dir)])
        self.assertEqual((self.target / "google_ical.bin").read_bytes(), self.URL_BLOB)
        self.assertFalse((self.target / "calendar.db.tmp").exists())
        self.assertEqual(load_data_dir(self.paths.base), self.target.absolute())
        # 元のファイルは残す
        self.assertEqual(self.paths.db.read_bytes(), old_db)
        self.assertTrue(self.paths.google_ical.exists())
        self.assertEqual(len(list_backups(self.paths.backup_dir)), 1)

    def test_move_without_url_or_backups(self):
        self.paths.google_ical.unlink()
        for f in self.paths.backup_dir.iterdir():
            f.unlink()
        relocate(self.conn, self.paths, self.target, copy=True)
        self.assertEqual(self.titles(self.target / "calendar.db"), ["会議"])
        self.assertFalse((self.target / "google_ical.bin").exists())

    def test_existing_db_used_without_copy(self):
        c = connect(self.target / "calendar.db")
        EventRepository(c).add("別PC", date(2026, 12, 7))
        c.close()
        self.assertTrue(has_calendar(self.target))
        relocate(self.conn, self.paths, self.target, copy=False)
        self.assertEqual(self.titles(self.target / "calendar.db"), ["別PC"])
        self.assertEqual(load_data_dir(self.paths.base), self.target.absolute())

    def test_replace_existing_moves_old_file_to_backup(self):
        c = connect(self.target / "calendar.db")
        EventRepository(c).add("古い", date(2026, 12, 7))
        c.close()
        old_target = (self.target / "calendar.db").read_bytes()
        relocate(self.conn, self.paths, self.target, copy=True, replace_existing=True,
                 now=datetime(2026, 12, 9, 10, 0, 0))
        self.assertEqual(self.titles(self.target / "calendar.db"), ["会議"])
        kept = self.target / "backup" / "calendar_replaced_20261209_100000.db"
        self.assertEqual(kept.read_bytes(), old_target)

    def test_replace_existing_failure_puts_file_back(self):
        (self.target / "calendar.db").write_bytes(b"old")
        with mock.patch.object(relocate_mod.shutil, "copy2", side_effect=OSError("disk full")):
            with self.assertRaises(RelocateFailed):
                relocate(self.conn, self.paths, self.target, copy=True, replace_existing=True,
                         now=datetime(2026, 12, 9, 10, 0, 0))
        self.assertEqual(list(self.target.iterdir()), [self.target / "calendar.db"])
        self.assertEqual((self.target / "calendar.db").read_bytes(), b"old")
        self.assertFalse(self.paths.location.exists())

    def test_existing_url_moved_aside_and_restored_on_failure(self):
        (self.target / "google_ical.bin").write_bytes(b"theirs")
        relocate(self.conn, self.paths, self.target, copy=True,
                 now=datetime(2026, 12, 9, 10, 0, 0))
        self.assertEqual((self.target / "google_ical.bin").read_bytes(), self.URL_BLOB)
        self.assertEqual(
            (self.target / "backup" / "google_ical_replaced_20261209_100000.bin").read_bytes(),
            b"theirs")

    def test_existing_url_and_db_put_back_on_failure(self):
        (self.target / "google_ical.bin").write_bytes(b"theirs")
        (self.target / "calendar.db").write_bytes(b"old")
        with mock.patch.object(relocate_mod, "save_data_dir", side_effect=OSError("denied")):
            with self.assertRaises(RelocateFailed):
                relocate(self.conn, self.paths, self.target, copy=True, replace_existing=True,
                         now=datetime(2026, 12, 9, 10, 0, 0))
        self.assertEqual(sorted(p.name for p in self.target.iterdir()),
                         ["calendar.db", "google_ical.bin"])
        self.assertEqual((self.target / "google_ical.bin").read_bytes(), b"theirs")
        self.assertEqual((self.target / "calendar.db").read_bytes(), b"old")

    def test_use_existing_copies_url_and_missing_backups(self):
        c = connect(self.target / "calendar.db")
        c.close()
        (self.target / "backup").mkdir()
        name = list_backups(self.paths.backup_dir)[0].path.name
        (self.target / "backup" / name).write_bytes(b"keep")
        create_backup(self.conn, self.paths.backup_dir, datetime(2026, 12, 7, 9, 0, 0))
        relocate(self.conn, self.paths, self.target, copy=False)
        self.assertEqual((self.target / "google_ical.bin").read_bytes(), self.URL_BLOB)
        self.assertEqual((self.target / "backup" / name).read_bytes(), b"keep")
        self.assertEqual(len(list((self.target / "backup").glob("calendar_*.db"))), 2)

    def test_use_existing_keeps_their_url(self):
        connect(self.target / "calendar.db").close()
        (self.target / "google_ical.bin").write_bytes(b"theirs")
        relocate(self.conn, self.paths, self.target, copy=False)
        self.assertEqual((self.target / "google_ical.bin").read_bytes(), b"theirs")

    def test_leftover_tmp_fails_without_touching_it(self):
        (self.target / "calendar.db.tmp").write_bytes(b"someone's")
        with self.assertRaises(RelocateFailed):
            relocate(self.conn, self.paths, self.target, copy=True)
        self.assertEqual(list(self.target.iterdir()), [self.target / "calendar.db.tmp"])
        self.assertEqual((self.target / "calendar.db.tmp").read_bytes(), b"someone's")
        self.assertFalse(self.paths.location.exists())

    def test_existing_db_broken_fails_and_keeps_location(self):
        (self.target / "calendar.db").write_bytes(b"not a database" * 200)
        with self.assertRaises(RelocateFailed):
            relocate(self.conn, self.paths, self.target, copy=False)
        self.assertFalse(self.paths.location.exists())
        self.assertEqual((self.target / "calendar.db").read_bytes(), b"not a database" * 200)

    def test_failure_mid_copy_cleans_up_and_keeps_location(self):
        with mock.patch.object(relocate_mod.shutil, "copy2", side_effect=OSError("disk full")):
            with self.assertRaises(RelocateFailed):
                relocate(self.conn, self.paths, self.target, copy=True)
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertFalse(self.paths.location.exists())
        self.assertEqual(self.titles(self.paths.db), ["会議"])

    def test_failure_writing_location_cleans_up(self):
        with mock.patch.object(relocate_mod, "save_data_dir", side_effect=OSError("denied")):
            with self.assertRaises(RelocateFailed):
                relocate(self.conn, self.paths, self.target, copy=True)
        self.assertEqual(list(self.target.iterdir()), [])
        self.assertFalse(self.paths.location.exists())

    def test_failure_keeps_files_that_were_already_there(self):
        (self.target / "backup").mkdir()
        mine = self.target / "backup" / "keep.txt"
        mine.write_text("x")
        with mock.patch.object(relocate_mod.shutil, "copy2", side_effect=OSError("disk full")):
            with self.assertRaises(RelocateFailed):
                relocate(self.conn, self.paths, self.target, copy=True)
        self.assertEqual(list(self.target.rglob("*")), [self.target / "backup", mine])

    def test_integrity_failure_cleans_up(self):
        with mock.patch.object(relocate_mod, "_integrity_ok", return_value=False):
            with self.assertRaises(RelocateFailed):
                relocate(self.conn, self.paths, self.target, copy=True)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_log_has_paths_but_not_url(self):
        with self.assertLogs("desktop_calendar.core.relocate", logging.INFO) as cm:
            relocate(self.conn, self.paths, self.target, copy=True)
        text = "\n".join(cm.output)
        self.assertIn(str(self.target), text)
        self.assertNotIn("dpapi", text)


class RejectionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.paths = AppPaths.for_dirs(self.tmp / "base")
        self.paths.backup_dir.mkdir(parents=True)

    def test_same_folder(self):
        self.assertEqual(rejection(self.paths, self.tmp / "base"), REJECT_SAME)
        self.assertEqual(rejection(self.paths, self.tmp / "base" / ".." / "base"), REJECT_SAME)

    def test_inside_backup(self):
        inner = self.paths.backup_dir / "sub"
        inner.mkdir()
        self.assertEqual(rejection(self.paths, self.paths.backup_dir), REJECT_BACKUP)
        self.assertEqual(rejection(self.paths, inner), REJECT_BACKUP)

    def test_unwritable(self):
        d = self.tmp / "ro"
        d.mkdir()
        with mock.patch.object(relocate_mod.tempfile, "mkstemp", side_effect=PermissionError):
            self.assertEqual(rejection(self.paths, d), REJECT_UNWRITABLE)
        self.assertEqual(rejection(self.paths, self.tmp / "missing"), REJECT_UNWRITABLE)

    def test_ok_and_probe_leaves_nothing(self):
        d = self.tmp / "ok"
        d.mkdir()
        self.assertIsNone(rejection(self.paths, d))
        self.assertTrue(is_usable_dir(d))
        self.assertEqual(list(d.iterdir()), [])
        self.assertFalse(is_usable_dir(self.tmp / "missing"))
        self.assertFalse((self.tmp / "missing").exists())


if __name__ == "__main__":
    unittest.main()
