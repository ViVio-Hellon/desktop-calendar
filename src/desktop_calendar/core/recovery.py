"""起動時の DB オープンと破損時の復旧（設計書 §7.6）。"""
from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime

from desktop_calendar.core import backup as backup_mod
from desktop_calendar.core.backup import BackupInfo
from desktop_calendar.core.database import DatabaseCorrupt, DatabaseError, connect, quarantine
from desktop_calendar.core.migration import migrate_to_v2, needs_migration
from desktop_calendar.win.paths import AppPaths

log = logging.getLogger(__name__)


def open_with_recovery(paths: AppPaths, *, ask_restore: Callable[[BackupInfo], bool],
                       inform: Callable[[str], None],
                       now: Callable[[], datetime] = datetime.now) -> sqlite3.Connection:
    try:
        return _migrated(connect(paths.db), paths, now)
    except DatabaseCorrupt as exc:
        log.error("database corrupt: %s", exc)
    # DatabaseUnavailable はここに来ない（隔離せず呼び出し側へ伝播）
    broken = quarantine(paths.db, now())
    log.error("quarantined corrupt database as %s", broken.name)
    backups = backup_mod.list_backups(paths.backup_dir)
    if not backups:
        inform("予定データを読み込めませんでした。元のファイルは "
               f"{broken.name} として保存しました。バックアップが無いため、"
               "空の状態で起動します。")
    elif ask_restore(backups[0]):
        try:
            backup_mod.restore_backup(backups[0].path, paths.db, paths.backup_dir, now())
            log.info("restored from %s", backups[0].path.name)
        except (DatabaseError, OSError) as exc:
            log.error("restore failed: %s", exc)
            inform("バックアップから復元できませんでした。空の状態で起動します。")
    else:
        log.info("user declined restore; starting empty")
    return _migrated(connect(paths.db), paths, now)


def _migrated(conn: sqlite3.Connection, paths: AppPaths,
              now: Callable[[], datetime]) -> sqlite3.Connection:
    """v1 なら v2 へ移行する。失敗は DatabaseUnavailable（隔離しない）。"""
    try:
        if needs_migration(conn):
            migrate_to_v2(conn, paths.backup_dir, now())
    except BaseException:
        conn.close()
        raise
    return conn
