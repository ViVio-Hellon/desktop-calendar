"""スキーマ v1 → v2 の移行（設計書 §3）。"""
from __future__ import annotations

import logging
import os
import sqlite3
from datetime import datetime
from pathlib import Path

from desktop_calendar.core.backup import unique_backup_path
from desktop_calendar.core.database import DatabaseUnavailable

log = logging.getLogger(__name__)

# UNIQUE 制約は ADD COLUMN では付けられないので一意索引で（新規作成の v2 と同じ名前）
_V2_SQL = """
ALTER TABLE events ADD COLUMN origin TEXT NOT NULL DEFAULT 'local';
ALTER TABLE events ADD COLUMN source_key TEXT;
ALTER TABLE events ADD COLUMN source_hash TEXT;
ALTER TABLE events ADD COLUMN end_date TEXT;
ALTER TABLE events ADD COLUMN end_time TEXT;
CREATE INDEX idx_events_end ON events(end_date);
CREATE UNIQUE INDEX idx_events_source ON events(source_key);
CREATE TABLE sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
PRAGMA user_version = 2;
"""


class MigrationBackupFailed(DatabaseUnavailable):
    """移行前のバックアップを作れなかった（移行せず、データに触らない）。"""


def needs_migration(conn: sqlite3.Connection) -> bool:
    return conn.execute("PRAGMA user_version").fetchone()[0] == 1


def _backup_before(conn: sqlite3.Connection, backup_dir: Path, now: datetime) -> Path:
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = unique_backup_path(backup_dir, "before_migration_v2", now)
        part = target.with_name(target.name + ".part")
        dest = sqlite3.connect(part)
        try:
            try:
                conn.backup(dest)
            finally:
                dest.close()
            os.replace(part, target)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        return target
    except (OSError, sqlite3.Error) as exc:
        raise MigrationBackupFailed(f"backup before migration failed: {exc}") from exc


def migrate_to_v2(conn: sqlite3.Connection, backup_dir: Path, now: datetime) -> Path:
    """先にバックアップを作り、1つのトランザクションで v2 にする。戻り値はバックアップ。"""
    saved = _backup_before(conn, backup_dir, now)
    try:
        conn.executescript("BEGIN;" + _V2_SQL + "COMMIT;")
    except sqlite3.Error as exc:
        if conn.in_transaction:
            conn.rollback()
        raise DatabaseUnavailable(f"migration to v2 failed: {exc}") from exc
    log.info("migrated database to schema 2 (backup %s)", saved.name)
    return saved
