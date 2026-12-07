"""SQLite 接続とスキーマ。"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA_VERSION = 1

_SCHEMA = """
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
"""


class DatabaseError(Exception):
    """DB が開けない・壊れている・新しい版である。"""


class DatabaseCorrupt(DatabaseError):
    """壊れている・SQLite DB でない・想定外の構造（隔離の対象）。"""


class DatabaseUnavailable(DatabaseError):
    """ロック・開けない・権限・新しい版のデータ（隔離してはいけない）。"""


_COLUMNS = ["id", "title", "event_date", "start_time", "memo", "created_at", "updated_at"]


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
            if version != SCHEMA_VERSION or cols != _COLUMNS:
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
