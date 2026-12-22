"""iCalendar テキストを VEVENT・VTIMEZONE に分ける。"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from .tz import Observance, VTimezone


class NotICalendar(ValueError):
    """BEGIN:VCALENDAR の無いテキスト。"""


@dataclass(frozen=True)
class Moment:
    value: dt.date | dt.datetime  # date なら終日
    tzid: str | None
    is_utc: bool


@dataclass
class VEvent:
    uid: str
    summary: str
    description: str
    start: Moment
    end: Moment | None
    duration: dt.timedelta | None
    rrule: str | None
    exdates: list[Moment]
    recurrence_id: Moment | None
    cancelled: bool


@dataclass
class Calendar:
    events: list[VEvent] = field(default_factory=list)
    timezones: dict[str, VTimezone] = field(default_factory=dict)
    skipped: int = 0


@dataclass
class _Prop:
    name: str
    params: dict[str, str]
    value: str


class _Broken(ValueError):
    pass


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in re.split(r"\r\n|\n|\r", text):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _split_prop(line: str) -> _Prop:
    """NAME;P=V;P="a:b":VALUE を分ける（引用符内の : ; は区切りにしない）。"""
    parts: list[str] = []
    buf = ""
    quoted = False
    for i, ch in enumerate(line):
        if ch == '"':
            quoted = not quoted
            buf += ch
        elif ch == ";" and not quoted:
            parts.append(buf)
            buf = ""
        elif ch == ":" and not quoted:
            parts.append(buf)
            value = line[i + 1:]
            break
        else:
            buf += ch
    else:
        raise _Broken(line)
    params = {}
    for p in parts[1:]:
        key, _, val = p.partition("=")
        params[key.upper()] = val.strip('"')
    return _Prop(parts[0].upper(), params, value)


_ESCAPES = {"n": "\n", "N": "\n", ",": ",", ";": ";", "\\": "\\"}


def _unescape(value: str) -> str:
    return re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), m.group(0)), value)


def _parse_value(text: str, params: dict[str, str]) -> Moment:
    tzid = params.get("TZID") or None
    text = text.strip()
    try:
        if params.get("VALUE") == "DATE" or len(text) == 8:
            return Moment(dt.datetime.strptime(text, "%Y%m%d").date(), None, False)
        if text.endswith("Z"):
            return Moment(dt.datetime.strptime(text[:-1], "%Y%m%dT%H%M%S"), None, True)
        return Moment(dt.datetime.strptime(text, "%Y%m%dT%H%M%S"), tzid, False)
    except ValueError as exc:
        raise _Broken(text) from exc


def _moment(prop: _Prop) -> Moment:
    return _parse_value(prop.value, prop.params)


_DURATION = re.compile(
    r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$"
)


def _duration(text: str) -> dt.timedelta:
    m = _DURATION.match(text.strip())
    if not m or text.strip() in ("P", "PT", "+P", "-P"):
        raise _Broken(text)
    sign, w, d, h, mi, s = m.groups()
    delta = dt.timedelta(
        weeks=int(w or 0), days=int(d or 0), hours=int(h or 0),
        minutes=int(mi or 0), seconds=int(s or 0),
    )
    return -delta if sign == "-" else delta


def _offset(text: str) -> dt.timedelta:
    m = re.match(r"^([+-])(\d\d)(\d\d)(\d\d)?$", text.strip())
    if not m:
        raise _Broken(text)
    delta = dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3)),
                         seconds=int(m.group(4) or 0))
    return -delta if m.group(1) == "-" else delta


def _build_event(props: list[_Prop]) -> VEvent:
    first: dict[str, _Prop] = {}
    exdates: list[Moment] = []
    for p in props:
        if p.name == "EXDATE":
            exdates.extend(_parse_value(v, p.params) for v in p.value.split(",") if v.strip())
        else:
            first.setdefault(p.name, p)
    if "DTSTART" not in first or "UID" not in first:
        raise _Broken("DTSTART/UID")

    def text(name: str) -> str:
        return _unescape(first[name].value) if name in first else ""

    return VEvent(
        uid=first["UID"].value.strip(),
        summary=text("SUMMARY"),
        description=text("DESCRIPTION"),
        start=_moment(first["DTSTART"]),
        end=_moment(first["DTEND"]) if "DTEND" in first else None,
        duration=_duration(first["DURATION"].value) if "DURATION" in first else None,
        rrule=first["RRULE"].value.strip() if "RRULE" in first else None,
        exdates=exdates,
        recurrence_id=_moment(first["RECURRENCE-ID"]) if "RECURRENCE-ID" in first else None,
        cancelled=first["STATUS"].value.strip().upper() == "CANCELLED" if "STATUS" in first else False,
    )


_LOCAL_STAMP = re.compile(r"^(\d{8})T(\d\d)(\d\d)(\d\d)$")


def _wall_time(text: str) -> dt.datetime:
    """VTIMEZONE の切り替え時刻。「25:00」（翌日 1:00）のような 24 時以降も読む。"""
    text = text.strip()
    m = _LOCAL_STAMP.match(text)
    if m:
        day, h, mi, sec = m.groups()
        try:
            base = dt.datetime.strptime(day, "%Y%m%d")
        except ValueError:
            raise _Broken(text) from None
        if int(mi) > 59 or int(sec) > 60:
            raise _Broken(text)
        return base + dt.timedelta(hours=int(h), minutes=int(mi), seconds=min(int(sec), 59))
    try:
        return dt.datetime.combine(dt.datetime.strptime(text, "%Y%m%d").date(), dt.time())
    except ValueError:
        raise _Broken(text) from None


def _build_observance(props: list[_Prop]) -> Observance:
    first = {p.name: p for p in reversed(props)}
    start = _wall_time(first["DTSTART"].value)
    rdates = [_wall_time(v) for p in props if p.name == "RDATE"
              for v in p.value.split(",") if v.strip()]
    return Observance(
        start=start,
        offset_from=_offset(first["TZOFFSETFROM"].value),
        offset_to=_offset(first["TZOFFSETTO"].value),
        rrule=first["RRULE"].value.strip() if "RRULE" in first else None,
        rdates=rdates,
    )


def parse(text: str) -> Calendar:
    """iCalendar テキストを読む。壊れた VEVENT は飛ばして skipped に数える。"""
    lines = _unfold(text.lstrip("﻿"))
    if not any(line.strip().upper() == "BEGIN:VCALENDAR" for line in lines):
        raise NotICalendar("BEGIN:VCALENDAR がありません")
    cal = Calendar()
    stack: list[tuple[str, list[_Prop]]] = []
    tz: VTimezone | None = None
    for line in lines:
        try:
            prop = _split_prop(line)
        except _Broken:
            if any(name == "VEVENT" for name, _ in stack):
                stack[-1][1].append(_Prop("X-BROKEN", {}, line))
            continue
        if prop.name == "BEGIN":
            name = prop.value.strip().upper()
            stack.append((name, []))
            if name == "VTIMEZONE":
                tz = VTimezone("")
            continue
        if prop.name == "END":
            if not stack:
                continue
            name, props = stack.pop()
            if name == "VEVENT":
                try:
                    if any(p.name == "X-BROKEN" for p in props):
                        raise _Broken("line")
                    cal.events.append(_build_event(props))
                except (_Broken, KeyError):
                    cal.skipped += 1
            elif name in ("STANDARD", "DAYLIGHT") and tz is not None:
                try:
                    tz.observances.append(_build_observance(props))
                except (_Broken, KeyError):
                    tz.broken = True  # 一部だけで時差を決めると時刻がずれるので、この時差は使わない
            elif name == "VTIMEZONE" and tz is not None:
                tzid = next((p.value.strip() for p in props if p.name == "TZID"), "")
                if tzid and not tz.broken:
                    tz.tzid = tzid
                    cal.timezones[tzid] = tz
                tz = None
            continue
        if stack:
            stack[-1][1].append(prop)
    return cal
