"""予定のリポジトリ。"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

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


_COLS = "id, title, event_date, start_time, memo, created_at, updated_at"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _to_event(row) -> Event:
    return Event(row[0], row[1], date.fromisoformat(row[2]), row[3], row[4], row[5], row[6])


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
                " WHERE id=?", (t, d.isoformat(), st, m, _now(), event_id))
        if cur.rowcount == 0:
            raise KeyError(event_id)

    def delete(self, event_id) -> None:
        with self._conn:
            self._conn.execute("DELETE FROM events WHERE id=?", (event_id,))

    def get(self, event_id) -> Event | None:
        row = self._conn.execute(
            f"SELECT {_COLS} FROM events WHERE id=?", (event_id,)).fetchone()
        return _to_event(row) if row else None

    def list_by_date(self, d: date) -> list[Event]:
        rows = self._conn.execute(
            f"SELECT {_COLS} FROM events WHERE event_date=?"
            " ORDER BY start_time IS NOT NULL, start_time, id", (d.isoformat(),)).fetchall()
        return [_to_event(r) for r in rows]

    def dates_with_events(self, start: date, end: date) -> set[date]:
        rows = self._conn.execute(
            "SELECT DISTINCT event_date FROM events WHERE event_date BETWEEN ? AND ?",
            (start.isoformat(), end.isoformat())).fetchall()
        return {date.fromisoformat(r[0]) for r in rows}
