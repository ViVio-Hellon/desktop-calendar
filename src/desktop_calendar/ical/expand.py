"""解析した Calendar を、期間内の取り込み用の予定（ImportedEvent）に直す。"""

from __future__ import annotations

import calendar
import datetime as dt
import hashlib
from dataclasses import dataclass, field

from ..core.repository import ImportedEvent
from .parser import Calendar, Moment, VEvent
from .rrule import Unsupported, occurrences
from .tz import to_local

NO_TITLE = "（タイトルなし）"


@dataclass
class ExpandResult:
    events: list[ImportedEvent] = field(default_factory=list)
    unsupported: int = 0
    skipped: int = 0


def _clip(year: int, month: int, day: int) -> dt.date:
    return dt.date(year, month, min(day, calendar.monthrange(year, month)[1]))


def window(today: dt.date) -> tuple[dt.date, dt.date]:
    """今日の1か月前（無い日は月末）〜 1年後。"""
    y, m = (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)
    return _clip(y, m, today.day), _clip(today.year + 1, today.month, today.day)


def _key(m: Moment, zones, local_tz: dt.tzinfo) -> str:
    """元の回を表す文字列（終日 YYYYMMDD、時刻あり UTC YYYYMMDDTHHMMSSZ）。"""
    if not isinstance(m.value, dt.datetime):
        return m.value.strftime("%Y%m%d")
    local = to_local(m, zones, local_tz)  # 時差の分からない日時は PC の現地時刻
    utc = local.replace(tzinfo=local_tz).astimezone(dt.timezone.utc)
    return utc.strftime("%Y%m%dT%H%M%SZ")


def _end_wall(ev: VEvent, start: dt.date | dt.datetime) -> Moment:
    """回の開始（壁時計）から、同じ時差での終了を作る。"""
    s = ev.start
    if ev.end is not None and type(ev.end.value) is type(s.value):
        delta = ev.end.value - s.value
        if ev.end.tzid == s.tzid and ev.end.is_utc == s.is_utc:
            return Moment(start + delta, s.tzid, s.is_utc)
        return Moment(ev.end.value + (start - s.value), ev.end.tzid, ev.end.is_utc)
    if ev.duration is not None:
        return Moment(start + ev.duration, s.tzid, s.is_utc)
    return Moment(start, s.tzid, s.is_utc)


def _build(ev: VEvent, start_m: Moment, key: str, zones, local_tz) -> ImportedEvent:
    title = ev.summary.strip() or NO_TITLE
    end_m = _end_wall(ev, start_m.value)
    start = to_local(start_m, zones, local_tz)
    end = to_local(end_m, zones, local_tz)
    if isinstance(start, dt.datetime):
        if not isinstance(end, dt.datetime) or end < start:
            end = start
        event_date, start_time = start.date(), start.strftime("%H:%M")
        end_date = end.date() if end.date() != event_date else None
        end_time = end.strftime("%H:%M")
    else:
        event_date, start_time, end_time = start, None, None
        if ev.end is not None or ev.duration is not None:
            end = end - dt.timedelta(days=1)  # DTEND は翌日扱い
        end_date = end if end > event_date else None
    memo = ev.description
    raw = "\x1f".join([title, event_date.isoformat(), start_time or "",
                       end_date.isoformat() if end_date else "", end_time or "", memo])
    return ImportedEvent(
        source_key=f"{ev.uid}|{key}",
        source_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        title=title, event_date=event_date, start_time=start_time,
        end_date=end_date, end_time=end_time, memo=memo,
    )


def _overlaps(e: ImportedEvent, win: tuple[dt.date, dt.date]) -> bool:
    return e.event_date <= win[1] and (e.end_date or e.event_date) >= win[0]


def to_imported(cal: Calendar, window: tuple[dt.date, dt.date],
                local_tz: dt.tzinfo | None) -> ExpandResult:
    """期間に重なる回だけを ImportedEvent にする。1つの予定の失敗はその予定だけ飛ばす。

    local_tz が None なら PC の現地時刻（各回の時点の時差。tzinfo なしの astimezone）。"""
    zones = cal.timezones
    result = ExpandResult(skipped=cal.skipped)
    masters: list[VEvent] = []
    overrides: dict[str, list[VEvent]] = {}
    for ev in cal.events:
        if ev.recurrence_id is None:
            masters.append(ev)
        else:
            overrides.setdefault(ev.uid, []).append(ev)
    master_uids = {ev.uid for ev in masters}

    def add(e: ImportedEvent) -> None:
        if _overlaps(e, window):
            result.events.append(e)

    for ev in masters:
        try:
            out, unsupported = _expand_master(ev, overrides.get(ev.uid, []), window, zones, local_tz)
        except Exception:
            result.skipped += 1
            continue
        result.unsupported += unsupported
        for e in out:
            add(e)
    # 元の予定が無い置き換えは、単独の予定として扱う
    for uid, evs in overrides.items():
        if uid in master_uids:
            continue
        for ov in evs:
            if ov.cancelled:
                continue
            try:
                add(_build(ov, ov.start, _key(ov.recurrence_id, zones, local_tz), zones, local_tz))
            except Exception:
                result.skipped += 1
    return result


def _expand_master(ev: VEvent, ovs: list[VEvent], win, zones, local_tz):
    if ev.cancelled:
        return [], 0
    by_key = {_key(o.recurrence_id, zones, local_tz): o for o in ovs}
    excluded = {_key(m, zones, local_tz) for m in ev.exdates}
    excluded_days = {m.value for m in ev.exdates if not isinstance(m.value, dt.datetime)}

    def to_utc(value: dt.datetime) -> dt.datetime:
        local = to_local(Moment(value, ev.start.tzid, ev.start.is_utc), zones, local_tz)
        return local.replace(tzinfo=local_tz).astimezone(dt.timezone.utc).replace(tzinfo=None)

    unsupported = 0
    if ev.rrule is None:
        starts = [ev.start.value]
    else:
        try:
            starts = list(occurrences(ev.rrule, ev.start.value, win[1], to_utc))
        except Unsupported:
            starts, unsupported = [ev.start.value], 1
    out: list[ImportedEvent] = []
    used: set[str] = set()
    for value in starts:
        m = Moment(value, ev.start.tzid, ev.start.is_utc)
        key = _key(m, zones, local_tz)
        if key in excluded or (isinstance(value, dt.datetime) and value.date() in excluded_days):
            continue
        ov = by_key.get(key)
        if ov is not None:
            used.add(key)
            if not ov.cancelled:
                out.append(_build(ov, ov.start, key, zones, local_tz))
            continue
        out.append(_build(ev, m, key, zones, local_tz))
    # 期間の後ろから期間内へ移された回など、展開で出なかった置き換え
    for key, ov in by_key.items():
        if not unsupported and key not in used and key not in excluded and not ov.cancelled:
            out.append(_build(ov, ov.start, key, zones, local_tz))
    return out, unsupported
