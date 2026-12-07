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


def connect(db_path: Path) -> sqlite3.Connection:
    conn = None
    try:
        conn = sqlite3.connect(db_path)
        result = conn.execute("PRAGMA quick_check").fetchone()
        if not result or result[0] != "ok":
            raise DatabaseError(f"quick_check failed: {result}")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise DatabaseError(f"database schema {version} is newer than {SCHEMA_VERSION}")
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'").fetchone()
        if version == 0 and not has_table:
            conn.executescript(_SCHEMA + f"PRAGMA user_version = {SCHEMA_VERSION};")
            conn.commit()
        return conn
    except DatabaseError:
        if conn is not None:
            conn.close()
        raise
    except sqlite3.DatabaseError as exc:
        if conn is not None:
            conn.close()
        raise DatabaseError(str(exc)) from exc


def quarantine(db_path: Path, now: datetime) -> Path:
    target = db_path.with_name(f"{db_path.name}.broken_{now:%Y%m%d_%H%M%S}")
    db_path.rename(target)
    return target
