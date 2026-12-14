"""予定のリポジトリ。"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from desktop_calendar.core.validation import validate_event


@dataclass(frozen=True)
class Event:
    id: int
    title: str
    event_date: date
    start_time: str | None
    memo: str
    created_at: str
    updated_at: str
    origin: str = "local"
    end_date: date | None = None
    end_time: str | None = None

    @property
    def is_imported(self) -> bool:
        """Google・iCloud などから取り込んだ予定（見るだけ）。"""
        return self.origin != "local"

    @property
    def is_google(self) -> bool:
        return self.origin == "google"


class ReadOnlyEvent(Exception):
    """取り込んだ予定（Google・iCloud）は見るだけで、変更・削除できない。"""


@dataclass(frozen=True)
class ImportedEvent:
    source_key: str
    source_hash: str
    title: str
    event_date: date
    start_time: str | None
    end_date: date | None
    end_time: str | None
    memo: str


_COLS = ("id, title, event_date, start_time, memo, created_at, updated_at,"
         " origin, end_date, end_time")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _to_event(row) -> Event:
    end = date.fromisoformat(row[8]) if row[8] else None
    return Event(row[0], row[1], date.fromisoformat(row[2]), row[3], row[4], row[5], row[6],
                 row[7], end, row[9])


class EventRepository:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def add(self, title, event_date, start_time=None, memo="") -> int:
        t, d, st, m = validate_event(title, event_date, start_time, memo)
        now = _now()
        with self._conn:
            cur = self._conn.execute(
                "INSERT INTO events (title, event_date, start_time, memo, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?)", (t, d.isoformat(), st, m, now, now))
        return cur.lastrowid

    def update(self, event_id, title, event_date, start_time, memo) -> None:
        t, d, st, m = validate_event(title, event_date, start_time, memo)
        with self._conn:
            cur = self._conn.execute(
                "UPDATE events SET title=?, event_date=?, start_time=?, memo=?, updated_at=?"
                " WHERE id=? AND origin='local'", (t, d.isoformat(), st, m, _now(), event_id))
        if cur.rowcount == 0:
            self._raise_if_imported(event_id)
            raise KeyError(event_id)

    def _raise_if_imported(self, event_id) -> None:
        row = self._conn.execute(
            "SELECT origin FROM events WHERE id=?", (event_id,)).fetchone()
        if row and row[0] != "local":
            raise ReadOnlyEvent(event_id)

    def delete(self, event_id) -> None:
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM events WHERE id=? AND origin='local'", (event_id,))
        if cur.rowcount == 0:
            self._raise_if_imported(event_id)

    def get(self, event_id) -> Event | None:
        row = self._conn.execute(
            f"SELECT {_COLS} FROM events WHERE id=?", (event_id,)).fetchone()
        return _to_event(row) if row else None

    def list_by_date(self, d: date) -> list[Event]:
        rows = self._conn.execute(
            f"SELECT {_COLS} FROM events WHERE event_date<=? AND COALESCE(end_date, event_date)>=?"
            " ORDER BY start_time IS NOT NULL, start_time, id",
            (d.isoformat(), d.isoformat())).fetchall()
        return [_to_event(r) for r in rows]

    def dates_with_events(self, start: date, end: date) -> set[date]:
        rows = self._conn.execute(
            "SELECT event_date, COALESCE(end_date, event_date) FROM events"
            " WHERE event_date<=? AND COALESCE(end_date, event_date)>=?",
            (end.isoformat(), start.isoformat())).fetchall()
        days: set[date] = set()
        for s_iso, e_iso in rows:
            d = max(date.fromisoformat(s_iso), start)
            last = min(date.fromisoformat(e_iso), end)
            while d <= last:
                days.add(d)
                d += timedelta(days=1)
        return days

    def source_index(self, origin: str) -> dict[str, tuple[int, str, date, date | None]]:
        rows = self._conn.execute(
            "SELECT source_key, id, source_hash, event_date, end_date FROM events"
            " WHERE origin=?", (origin,)).fetchall()
        return {r[0]: (r[1], r[2], date.fromisoformat(r[3]),
                       date.fromisoformat(r[4]) if r[4] else None) for r in rows}

    def google_index(self) -> dict[str, tuple[int, str, date, date | None]]:
        return self.source_index("google")

    def apply_import(self, adds: list[ImportedEvent],
                     updates: list[tuple[int, ImportedEvent]],
                     delete_ids: list[int], origin: str = "google") -> None:
        """origin の予定だけを1トランザクションで反映する（途中で失敗したら全部戻る）。
        他の取り込み元・自分で入れた予定の行は変えない。"""
        if origin == "local":
            raise ValueError("local events are not imported")
        now = _now()
        with self._conn:
            for i in delete_ids:
                self._conn.execute("DELETE FROM events WHERE id=? AND origin=?", (i, origin))
            for i, e in updates:
                self._conn.execute(
                    "UPDATE events SET title=?, event_date=?, start_time=?, memo=?, end_date=?,"
                    " end_time=?, source_key=?, source_hash=?, updated_at=?"
                    " WHERE id=? AND origin=?",
                    (e.title, e.event_date.isoformat(), e.start_time, e.memo,
                     e.end_date.isoformat() if e.end_date else None, e.end_time,
                     e.source_key, e.source_hash, now, i, origin))
            for e in adds:
                self._conn.execute(
                    "INSERT INTO events (title, event_date, start_time, memo, created_at,"
                    " updated_at, origin, source_key, source_hash, end_date, end_time)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (e.title, e.event_date.isoformat(), e.start_time, e.memo, now, now,
                     origin, e.source_key, e.source_hash,
                     e.end_date.isoformat() if e.end_date else None, e.end_time))

    def delete_all_from(self, origin: str) -> int:
        if origin == "local":
            raise ValueError("local events are not imported")
        with self._conn:
            return self._conn.execute("DELETE FROM events WHERE origin=?", (origin,)).rowcount

    def delete_all_google(self) -> int:
        return self.delete_all_from("google")

    def get_state(self, key: str) -> str | None:
        row = self._conn.execute(
            "SELECT value FROM sync_state WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_state(self, key: str, value: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO sync_state (key, value) VALUES (?, ?)"
                " ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))
