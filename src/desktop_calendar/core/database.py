"""SQLite 接続とスキーマ。"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA_VERSION = 2

_SCHEMA = """
CREATE TABLE events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT    NOT NULL CHECK (length(trim(title)) > 0),
    event_date  TEXT    NOT NULL,
    start_time  TEXT,
    memo        TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL,
    origin      TEXT    NOT NULL DEFAULT 'local',
    source_key  TEXT,
    source_hash TEXT,
    end_date    TEXT,
    end_time    TEXT
);
CREATE INDEX idx_events_date ON events(event_date);
CREATE INDEX idx_events_end ON events(end_date);
CREATE UNIQUE INDEX idx_events_source ON events(source_key);
CREATE TABLE sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class DatabaseError(Exception):
    """DB が開けない・壊れている・新しい版である。"""


class DatabaseCorrupt(DatabaseError):
    """壊れている・SQLite DB でない・想定外の構造（隔離の対象）。"""


class DatabaseUnavailable(DatabaseError):
    """ロック・開けない・権限・新しい版のデータ（隔離してはいけない）。"""


V1_COLUMNS = ["id", "title", "event_date", "start_time", "memo", "created_at", "updated_at"]
_COLUMNS = V1_COLUMNS + ["origin", "source_key", "source_hash", "end_date", "end_time"]
_COLUMNS_BY_VERSION = {1: V1_COLUMNS, SCHEMA_VERSION: _COLUMNS}


def connect(db_path: Path) -> sqlite3.Connection:
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        result = conn.execute("PRAGMA quick_check").fetchone()
        if not result or result[0] != "ok":
            raise DatabaseCorrupt(f"quick_check failed: {result}")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise DatabaseUnavailable(
                f"database schema {version} is newer than {SCHEMA_VERSION}")
        empty = conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0] == 0
        if empty and version == 0:
            try:
                conn.executescript(
                    "BEGIN;" + _SCHEMA + f"PRAGMA user_version = {SCHEMA_VERSION};COMMIT;")
            except sqlite3.Error:
                if conn.in_transaction:
                    conn.rollback()
                raise
        else:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(events)")]
            # v1 は受け付ける（移行は recovery.open_with_recovery が行う）
            if cols != _COLUMNS_BY_VERSION.get(version):
                raise DatabaseCorrupt("unexpected database structure")
        return conn
    except DatabaseError:
        if conn is not None:
            conn.close()
        raise
    except sqlite3.OperationalError as exc:
        if conn is not None:
            conn.close()
        raise DatabaseUnavailable(str(exc)) from exc
    except sqlite3.DatabaseError as exc:
        if conn is not None:
            conn.close()
        raise DatabaseCorrupt(str(exc)) from exc


def quarantine(db_path: Path, now: datetime) -> Path:
    base = f"{db_path.name}.broken_{now:%Y%m%d_%H%M%S}"
    target = db_path.with_name(base)
    n = 0
    while target.exists():
        n += 1
        target = db_path.with_name(f"{base}_{n}")
    db_path.rename(target)
    return target
