"""VTIMEZONE からの時差と、PC の現地時刻への変換（zoneinfo は使わない）。"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .parser import Moment

TOKYO = dt.timezone(dt.timedelta(hours=9))
_FIXED_ZONES = {"Asia/Tokyo": TOKYO, "Japan": TOKYO, "Tokyo Standard Time": TOKYO}
_DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_BYDAY = re.compile(r"^([+-]?\d{1,2})(MO|TU|WE|TH|FR|SA|SU)$")


@dataclass
class Observance:
    """STANDARD / DAYLIGHT の1つ。start は切り替え時点の（切り替え前の）壁時計時刻。"""

    start: dt.datetime
    offset_from: dt.timedelta
    offset_to: dt.timedelta
    rrule: str | None = None
    rdates: list[dt.datetime] = field(default_factory=list)

    def onsets(self, year: int) -> list[dt.datetime]:
        """その年に始まる切り替え時点（start 以降のみ。RDATE も含む）。"""
        extra = [d for d in self.rdates if d.year == year]
        if self.rrule is None:
            return ([self.start] if self.start.year == year else []) + extra
        return self._rule_onsets(year) + extra

    def _rule_onsets(self, year: int) -> list[dt.datetime]:
        rule = dict(p.split("=", 1) for p in self.rrule.split(";") if "=" in p)
        if rule.get("FREQ") != "YEARLY":
            return []
        until = _parse_until(rule.get("UNTIL"))
        months = [int(m) for m in rule.get("BYMONTH", str(self.start.month)).split(",")]
        out = []
        for month in months:
            if "BYDAY" in rule:
                days = [_nth_weekday(year, month, d) for d in rule["BYDAY"].split(",")]
            else:
                days = [self.start.day]
            for day in days:
                if day is None:
                    continue
                onset = dt.datetime.combine(dt.date(year, month, day), self.start.time())
                if onset >= self.start and (until is None or onset <= until):
                    out.append(onset)
        return out

    def last_onset(self, local: dt.datetime) -> dt.datetime | None:
        """local 以前で最後の切り替え時点。"""
        first = min([self.start, *self.rdates])
        if first > local:
            return None
        if self.rrule is None:
            return max(d for d in [self.start, *self.rdates] if d <= local)
        for year in range(local.year, first.year - 1, -1):
            past = [o for o in self.onsets(year) if o <= local]
            if past:
                return max(past)
        return None


def _parse_until(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    value = value.rstrip("Z")
    if "T" in value:
        return dt.datetime.strptime(value, "%Y%m%dT%H%M%S")
    return dt.datetime.strptime(value, "%Y%m%d").replace(hour=23, minute=59, second=59)


def _nth_weekday(year: int, month: int, byday: str) -> int | None:
    """"2SU"（第2日曜）や "-1SU"（最終日曜）の日。無ければ None。"""
    m = _BYDAY.match(byday.strip())
    if not m:
        return None
    n, weekday = int(m.group(1)), _DAYS[m.group(2)]
    last = calendar.monthrange(year, month)[1]
    days = [d for d in range(1, last + 1) if dt.date(year, month, d).weekday() == weekday]
    if n == 0 or abs(n) > len(days):
        return None
    return days[n - 1] if n > 0 else days[n]


@dataclass
class VTimezone:
    tzid: str
    observances: list[Observance] = field(default_factory=list)
    broken: bool = False  # 読めない STANDARD/DAYLIGHT があった

    def utcoffset(self, local: dt.datetime) -> dt.timedelta:
        """壁時計時刻 local で有効な時差（最後に始まった STANDARD/DAYLIGHT の TZOFFSETTO）。"""
        local = local.replace(tzinfo=None)
        best: tuple[dt.datetime, Observance] | None = None
        for obs in self.observances:
            onset = obs.last_onset(local)
            if onset is not None and (best is None or onset > best[0]):
                best = (onset, obs)
        if best is not None:
            return best[1].offset_to
        if not self.observances:
            return dt.timedelta(0)
        return min(self.observances, key=lambda o: o.start).offset_from


def to_local(
    m: Moment, zones: dict[str, VTimezone], local_tz: dt.tzinfo | None
) -> dt.datetime | dt.date:
    """Moment を PC の現地時刻（tzinfo なし）に直す。終日は date のまま。"""
    value = m.value
    if not isinstance(value, dt.datetime):
        return value
    if m.is_utc:
        aware = value.replace(tzinfo=dt.timezone.utc)
    elif m.tzid is None:
        return value
    elif m.tzid in _FIXED_ZONES and value.year >= 1952:
        # 日本は 1952 年以降ずっと +9:00。配信元の VTIMEZONE の書き方に左右されないよう固定で使う
        aware = value.replace(tzinfo=_FIXED_ZONES[m.tzid])
    elif m.tzid in zones:
        aware = value.replace(tzinfo=dt.timezone(zones[m.tzid].utcoffset(value)))
    elif m.tzid in _FIXED_ZONES:
        aware = value.replace(tzinfo=_FIXED_ZONES[m.tzid])
    else:
        return value
    return aware.astimezone(local_tz).replace(tzinfo=None)


def describe(cal_zones: dict[str, VTimezone], moments: list[Moment],
             local_tz: dt.tzinfo | None, limit: int = 5) -> list[str]:
    """診断用（ログ）: 時差の定義と、時刻つきの予定の時刻がどう直されたか。予定名・URL は含めない。"""
    lines = []
    for tzid, zone in cal_zones.items():
        obs = "; ".join(
            f"{o.start:%Y%m%dT%H%M%S} {_fmt(o.offset_from)}->{_fmt(o.offset_to)}"
            f"{' RRULE' if o.rrule else ''}{f' RDATE x{len(o.rdates)}' if o.rdates else ''}"
            for o in zone.observances)
        lines.append(f"zone {tzid}: {obs}")
    for m in [m for m in moments if isinstance(m.value, dt.datetime)][:limit]:
        kind = "UTC" if m.is_utc else (m.tzid or "floating")
        lines.append(f"time {m.value:%Y%m%dT%H%M%S} ({kind}) -> "
                     f"{to_local(m, cal_zones, local_tz):%Y-%m-%d %H:%M}")
    return lines


def _fmt(delta: dt.timedelta) -> str:
    minutes = int(delta.total_seconds() // 60)
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60:02d}{abs(minutes) % 60:02d}"
