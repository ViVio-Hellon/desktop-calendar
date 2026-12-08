"""RRULE を壁時計の時刻のまま展開する（対応する部分だけ）。"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from collections.abc import Callable, Iterator

_DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_BYDAY = re.compile(r"^([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)$")
_KEYS = {"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYMONTH", "WKST"}
_FREQS = {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}


class Unsupported(ValueError):
    """対応していない RRULE（最初の1回だけ取り込む）。"""


def _parse(rule: str) -> dict[str, str]:
    parts = {}
    for p in rule.strip().split(";"):
        if not p:
            continue
        key, sep, val = p.partition("=")
        key = key.strip().upper()
        if not sep or key not in _KEYS:
            raise Unsupported(key)
        parts[key] = val.strip().upper()
    if parts.get("FREQ") not in _FREQS:
        raise Unsupported(parts.get("FREQ", ""))
    return parts


def _until(value: str) -> dt.date | dt.datetime:
    if "T" in value:
        return dt.datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    return dt.datetime.strptime(value, "%Y%m%d").date()


def _bydays(value: str) -> list[tuple[int, int]]:
    out = []
    for item in value.split(","):
        m = _BYDAY.match(item.strip())
        if not m:
            raise Unsupported(item)
        out.append((int(m.group(1) or 0), _DAYS[m.group(2)]))
    return out


def _weekday_days(days: list[dt.date], bydays: list[tuple[int, int]]) -> set[dt.date]:
    """days（月や年の全日）のうち BYDAY に合う日。序数は days の中で数える。"""
    out: set[dt.date] = set()
    for n, wd in bydays:
        hits = [d for d in days if d.weekday() == wd]
        if n == 0:
            out.update(hits)
        elif abs(n) <= len(hits):
            out.add(hits[n - 1] if n > 0 else hits[n])
    return out


def _month_days(year: int, month: int) -> list[dt.date]:
    return [dt.date(year, month, d) for d in range(1, calendar.monthrange(year, month)[1] + 1)]


def _in_month(year: int, month: int, start: dt.date, bymonthday: list[int] | None,
              bydays: list[tuple[int, int]] | None) -> set[dt.date]:
    days = _month_days(year, month)
    if bymonthday is None and bydays is None:
        return {d for d in days if d.day == start.day}
    result = set(days)
    if bymonthday is not None:
        result &= {days[n - 1] if n > 0 else days[n] for n in bymonthday
                   if n != 0 and abs(n) <= len(days)}
    if bydays is not None:
        result &= _weekday_days(days, bydays)
    return result


def occurrences(rule: str, dtstart: dt.date | dt.datetime,
                until_limit: dt.date,
                to_utc: Callable[[dt.datetime], dt.datetime] | None = None,
                ) -> Iterator[dt.date | dt.datetime]:
    """dtstart（を含む）からの回を順に返す。until_limit より後の日は出さない。

    UNTIL が UTC（...Z）で to_utc があれば、各回を to_utc で UTC に直して比べる。
    """
    r = _parse(rule)
    interval = max(1, int(r.get("INTERVAL", "1")))
    count = int(r["COUNT"]) if "COUNT" in r else None
    until = _until(r["UNTIL"]) if "UNTIL" in r else None
    bydays = _bydays(r["BYDAY"]) if "BYDAY" in r else None
    bymonthday = [int(x) for x in r["BYMONTHDAY"].split(",")] if "BYMONTHDAY" in r else None
    bymonth = [int(x) for x in r["BYMONTH"].split(",")] if "BYMONTH" in r else None
    if bymonth is not None and any(not 1 <= mo <= 12 for mo in bymonth):
        raise Unsupported("BYMONTH")
    utc_until = to_utc if r.get("UNTIL", "").endswith("Z") and isinstance(dtstart, dt.datetime) else None
    wkst = _DAYS.get(r.get("WKST", "MO"), 0)
    return _generate(r["FREQ"], dtstart, until_limit, interval, count, until,
                     bydays, bymonthday, bymonth, wkst, utc_until)


def _generate(freq, dtstart, until_limit, interval, count, until,
              bydays, bymonthday, bymonth, wkst, utc_until=None) -> Iterator[dt.date | dt.datetime]:
    timed = isinstance(dtstart, dt.datetime)
    start = dtstart.date() if timed else dtstart
    if isinstance(until, dt.datetime) and not timed:
        until = until.date()
    elif isinstance(until, dt.date) and not isinstance(until, dt.datetime) and timed:
        until = dt.datetime.combine(until, dt.time(23, 59, 59))
    emitted = 0
    step = 0
    while True:
        if freq == "DAILY":
            day = start + dt.timedelta(days=step * interval)
            period_start, cands = day, {day}
            if bymonthday is not None or bydays is not None:
                cands = _in_month(day.year, day.month, start, bymonthday,
                                  [(0, wd) for _, wd in bydays] if bydays else None) & {day}
        elif freq == "WEEKLY":
            week0 = start - dt.timedelta(days=(start.weekday() - wkst) % 7)
            period_start = week0 + dt.timedelta(weeks=step * interval)
            wds = {wd for _, wd in bydays} if bydays else {start.weekday()}
            cands = {period_start + dt.timedelta(days=i) for i in range(7)
                     if (period_start + dt.timedelta(days=i)).weekday() in wds}
        elif freq == "MONTHLY":
            idx = start.year * 12 + start.month - 1 + step * interval
            y, m = divmod(idx, 12)
            period_start = dt.date(y, m + 1, 1)
            cands = _in_month(y, m + 1, start, bymonthday, bydays)
        else:  # YEARLY
            y = start.year + step * interval
            period_start = dt.date(y, 1, 1)
            months = bymonth or [start.month]
            cands = set()
            if bydays is not None and bymonth is None and bymonthday is None:
                year_days = [d for mo in range(1, 13) for d in _month_days(y, mo)]
                cands = _weekday_days(year_days, bydays)
            else:
                for mo in months:
                    cands |= _in_month(y, mo, start, bymonthday, bydays)
        if period_start > until_limit:
            return
        if until is not None and period_start > (until.date() + dt.timedelta(days=1) if timed else until):
            return
        for day in sorted(cands):
            if day < start or day > until_limit:
                continue
            if bymonth is not None and day.month not in bymonth:
                continue
            occ = dt.datetime.combine(day, dtstart.time()) if timed else day
            if until is not None and (utc_until(occ) if utc_until else occ) > until:
                return
            yield occ
            emitted += 1
            if count is not None and emitted >= count:
                return
        step += 1
