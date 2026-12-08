"""取り込み用の形への変換 (ical/expand.py)。"""

import datetime as dt
import unittest

from desktop_calendar.ical.expand import to_imported, window
from desktop_calendar.ical.parser import parse

JST = dt.timezone(dt.timedelta(hours=9))
WIN = (dt.date(2027, 1, 1), dt.date(2027, 12, 31))

NY = (
    "BEGIN:VTIMEZONE\r\nTZID:America/New_York\r\n"
    "BEGIN:DAYLIGHT\r\nTZOFFSETFROM:-0500\r\nTZOFFSETTO:-0400\r\nDTSTART:19700308T020000\r\n"
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU\r\nEND:DAYLIGHT\r\n"
    "BEGIN:STANDARD\r\nTZOFFSETFROM:-0400\r\nTZOFFSETTO:-0500\r\nDTSTART:19701101T020000\r\n"
    "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU\r\nEND:STANDARD\r\nEND:VTIMEZONE\r\n"
)


def cal(*events: str, extra: str = "") -> str:
    body = "".join("BEGIN:VEVENT\r\n" + e.strip().replace("\n", "\r\n") + "\r\nEND:VEVENT\r\n"
                   for e in events)
    return "BEGIN:VCALENDAR\r\n" + extra + body + "END:VCALENDAR\r\n"


WEEKLY = """UID:w1
SUMMARY:定例
DTSTART:20270104T010000Z
DTEND:20270104T020000Z
RRULE:FREQ=WEEKLY;COUNT=4"""


def run(text: str, win=WIN):
    return to_imported(parse(text), win, JST)


class ExpandTest(unittest.TestCase):
    def test_weekly_basic(self) -> None:
        r = run(cal(WEEKLY))
        self.assertEqual([(e.event_date, e.start_time, e.end_time) for e in r.events],
                         [(dt.date(2027, 1, d), "10:00", "11:00") for d in (4, 11, 18, 25)])
        self.assertEqual(r.events[1].source_key, "w1|20270111T010000Z")
        self.assertEqual(r.events[0].title, "定例")
        self.assertIsNone(r.events[0].end_date)

    def test_override_moves_one_occurrence(self) -> None:
        r = run(cal(WEEKLY, """UID:w1
SUMMARY:定例（変更）
RECURRENCE-ID:20270111T010000Z
DTSTART:20270111T050000Z
DTEND:20270111T060000Z"""))
        self.assertEqual(len(r.events), 4)
        moved = [e for e in r.events if e.event_date == dt.date(2027, 1, 11)]
        self.assertEqual(len(moved), 1)
        self.assertEqual((moved[0].start_time, moved[0].title), ("14:00", "定例（変更）"))
        self.assertEqual(moved[0].source_key, "w1|20270111T010000Z")

    def test_cancelled_override(self) -> None:
        r = run(cal(WEEKLY, """UID:w1
RECURRENCE-ID:20270111T010000Z
DTSTART:20270111T010000Z
STATUS:CANCELLED"""))
        self.assertEqual([e.event_date.day for e in r.events], [4, 18, 25])

    def test_exdate(self) -> None:
        r = run(cal(WEEKLY + "\nEXDATE:20270118T010000Z"))
        self.assertEqual([e.event_date.day for e in r.events], [4, 11, 25])

    def test_outside_window(self) -> None:
        r = run(cal(WEEKLY), (dt.date(2027, 1, 10), dt.date(2027, 1, 20)))
        self.assertEqual([e.event_date.day for e in r.events], [11, 18])

    def test_cancelled_event_excluded(self) -> None:
        r = run(cal("UID:c\nDTSTART;VALUE=DATE:20270105\nSTATUS:CANCELLED"))
        self.assertEqual(r.events, [])

    def test_dst_new_york_weekly(self) -> None:
        r = run(cal("""UID:ny
SUMMARY:NY
DTSTART;TZID=America/New_York:20270301T090000
DTEND;TZID=America/New_York:20270301T100000
RRULE:FREQ=WEEKLY;COUNT=3""", extra=NY))
        self.assertEqual([(e.event_date, e.start_time) for e in r.events],
                         [(dt.date(2027, 3, 1), "23:00"), (dt.date(2027, 3, 8), "23:00"),
                          (dt.date(2027, 3, 15), "22:00")])
        self.assertEqual(r.events[2].source_key, "ny|20270315T130000Z")

    def test_all_day_and_defaults(self) -> None:
        r = run(cal("UID:a\nDTSTART;VALUE=DATE:20270105\nDTEND;VALUE=DATE:20270108",
                    "UID:b\nSUMMARY:一日\nDTSTART;VALUE=DATE:20270110\nDTEND;VALUE=DATE:20270111",
                    "UID:c\nSUMMARY:点\nDTSTART:20270201T000000Z"))
        a, b, c = r.events
        self.assertEqual((a.title, a.event_date, a.end_date, a.start_time, a.end_time),
                         ("（タイトルなし）", dt.date(2027, 1, 5), dt.date(2027, 1, 7), None, None))
        self.assertEqual(a.source_key, "a|20270105")
        self.assertIsNone(b.end_date)
        self.assertEqual((c.start_time, c.end_time, c.end_date), ("09:00", "09:00", None))

    def test_duration_crossing_midnight(self) -> None:
        r = run(cal("UID:d\nDTSTART:20270201T140000Z\nDURATION:PT3H"))
        e = r.events[0]
        self.assertEqual((e.event_date, e.start_time, e.end_date, e.end_time),
                         (dt.date(2027, 2, 1), "23:00", dt.date(2027, 2, 2), "02:00"))

    def test_unsupported_first_only(self) -> None:
        r = run(cal("UID:u\nDTSTART;VALUE=DATE:20270105\nRRULE:FREQ=MONTHLY;BYDAY=MO;BYSETPOS=1"))
        self.assertEqual(len(r.events), 1)
        self.assertEqual(r.unsupported, 1)

    def test_broken_timezone_skips_only_that_event(self) -> None:
        bad = ("BEGIN:VTIMEZONE\r\nTZID:Bad/Zone\r\nBEGIN:STANDARD\r\nTZOFFSETFROM:+0100\r\n"
               "TZOFFSETTO:+0100\r\nDTSTART:19700101T000000\r\nRRULE:FREQ=YEARLY;BYMONTH=13\r\n"
               "END:STANDARD\r\nEND:VTIMEZONE\r\n")
        r = run(cal("UID:x\nDTSTART;TZID=Bad/Zone:20270105T090000", WEEKLY, extra=bad))
        self.assertEqual(r.skipped, 1)
        self.assertEqual(len(r.events), 4)

    def test_stable_key_and_hash(self) -> None:
        a = run(cal(WEEKLY)).events
        b = run(cal(WEEKLY)).events
        self.assertEqual([(e.source_key, e.source_hash) for e in a],
                         [(e.source_key, e.source_hash) for e in b])
        self.assertEqual(len({e.source_hash for e in a}), 4)

    def test_until_utc_tokyo_keeps_last(self) -> None:
        r = run(cal("UID:t\nDTSTART;TZID=Asia/Tokyo:20261126T190000\n"
                    "RRULE:FREQ=WEEKLY;UNTIL=20261210T145959Z"), (dt.date(2026, 11, 1), dt.date(2026, 12, 31)))
        self.assertEqual([e.event_date.day for e in r.events], [26, 3, 10])

    def test_until_utc_new_york_no_extra(self) -> None:
        r = run(cal("UID:n\nDTSTART;TZID=America/New_York:20261209T020000\n"
                    "RRULE:FREQ=DAILY;UNTIL=20261211T045959Z", extra=NY),
                (dt.date(2026, 12, 1), dt.date(2026, 12, 31)))
        self.assertEqual([e.source_key for e in r.events], ["n|20261209T070000Z", "n|20261210T070000Z"])

    def test_exdate_date_on_timed_series(self) -> None:
        r = run(cal(WEEKLY + "\nEXDATE;VALUE=DATE:20270111"))
        self.assertEqual([e.event_date.day for e in r.events], [4, 18, 25])

    def test_window(self) -> None:
        self.assertEqual(window(dt.date(2026, 3, 31)), (dt.date(2026, 2, 28), dt.date(2027, 3, 31)))
        self.assertEqual(window(dt.date(2028, 2, 29)), (dt.date(2028, 1, 29), dt.date(2029, 2, 28)))
        self.assertEqual(window(dt.date(2027, 1, 15)), (dt.date(2026, 12, 15), dt.date(2028, 1, 15)))



class _Eastern(dt.tzinfo):
    """2027-03-14 02:00（壁時計）から夏時間（-4）、それまで -5 の簡易な時差。"""
    SWITCH = dt.datetime(2027, 3, 14, 7, 0)  # UTC

    def utcoffset(self, d):
        if d is None:
            return dt.timedelta(hours=-5)
        naive = d.replace(tzinfo=None)
        if d.tzinfo is self:
            return dt.timedelta(hours=-4 if naive >= dt.datetime(2027, 3, 14, 3) else -5)
        return dt.timedelta(hours=-5)

    def dst(self, d):
        return dt.timedelta(0)

    def fromutc(self, d):
        naive = d.replace(tzinfo=None)
        off = dt.timedelta(hours=-4 if naive >= self.SWITCH else -5)
        return (naive + off).replace(tzinfo=self)


class DstLocalTzTests(unittest.TestCase):
    def test_each_occurrence_uses_its_own_offset(self):
        text = cal("""UID:d1
SUMMARY:週次
DTSTART:20270301T150000Z
DTEND:20270301T160000Z
RRULE:FREQ=WEEKLY;COUNT=3""")
        res = to_imported(parse(text), WIN, _Eastern())
        starts = [(e.event_date, e.start_time) for e in res.events]
        self.assertEqual(starts, [(dt.date(2027, 3, 1), "10:00"), (dt.date(2027, 3, 8), "10:00"),
                                  (dt.date(2027, 3, 15), "11:00")])
        self.assertEqual(sorted(e.source_key for e in res.events),
                         ["d1|20270301T150000Z", "d1|20270308T150000Z", "d1|20270315T150000Z"])

    def test_floating_key_uses_offset_of_its_own_date(self):
        text = cal("""UID:f1
SUMMARY:浮動
DTSTART:20270315T090000""")
        res = to_imported(parse(text), WIN, _Eastern())
        self.assertEqual(res.events[0].start_time, "09:00")
        self.assertTrue(res.events[0].source_key.endswith("20270315T130000Z"))

    def test_none_means_system_local_per_instant(self):
        text = cal("""UID:s1
SUMMARY:x
DTSTART:20270301T150000Z""")
        res = to_imported(parse(text), WIN, None)
        local = dt.datetime(2027, 3, 1, 15, tzinfo=dt.timezone.utc).astimezone()
        self.assertEqual(res.events[0].start_time, local.strftime("%H:%M"))


if __name__ == "__main__":
    unittest.main()
