"""取得した予定と保存済みの Google 予定の突き合わせ（変更はしない）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from desktop_calendar.core.repository import ImportedEvent


@dataclass
class ImportPlan:
    adds: list[ImportedEvent] = field(default_factory=list)
    updates: list[tuple[int, ImportedEvent]] = field(default_factory=list)
    delete_ids: list[int] = field(default_factory=list)


def plan(index: dict[str, tuple[int, str, date, date | None]],
         incoming: list[ImportedEvent], window: tuple[date, date]) -> ImportPlan:
    result = ImportPlan()
    seen: set[str] = set()
    for ev in incoming:
        if ev.source_key in seen:
            continue
        seen.add(ev.source_key)
        known = index.get(ev.source_key)
        if known is None:
            result.adds.append(ev)
        elif known[1] != ev.source_hash:
            result.updates.append((known[0], ev))
    start, end = window
    for key, (id_, _hash, event_date, end_date) in index.items():
        if key in seen:
            continue
        if (end_date or event_date) >= start and event_date <= end:
            result.delete_ids.append(id_)
    return result
