"""iCalendar の解析 (ical/parser.py)。"""

import datetime as dt
import unittest
from pathlib import Path

from desktop_calendar.ical.parser import Moment, NotICalendar, parse

DATA = Path(__file__).parent / "data" / "ical"


def load(name: str) -> str:
    return (DATA / name).read_bytes().decode("utf-8")


class ParseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cal = parse(load("google_sample.ics"))
        cls.by_uid = {}
        for e in cls.cal.events:
            cls.by_uid.setdefault(e.uid, []).append(e)

    def one(self, uid: str):
        events = self.by_uid[uid]
        self.assertEqual(len(events), 1)
        return events[0]

    def test_broken_event_skipped_rest_read(self) -> None:
        self.assertEqual(self.cal.skipped, 1)
        self.assertNotIn("broken@google.com", self.by_uid)
        self.assertEqual(len(self.cal.events), 10)

    def test_timezones_read(self) -> None:
        self.assertEqual(set(self.cal.timezones), {"America/New_York", "Asia/Tokyo"})

    def test_all_day_one_day(self) -> None:
        e = self.one("allday1@google.com")
        self.assertEqual(e.summary, "終日1日")
        self.assertEqual(e.start, Moment(dt.date(2026, 12, 24), None, False))
        self.assertEqual(e.end, Moment(dt.date(2026, 12, 25), None, False))
        self.assertEqual(e.description, "")
        self.assertIsNone(e.duration)
        self.assertIsNone(e.rrule)
        self.assertFalse(e.cancelled)

    def test_all_day_three_days(self) -> None:
        e = self.one("allday3@google.com")
        self.assertEqual(e.start.value, dt.date(2026, 12, 28))
        self.assertEqual(e.end.value, dt.date(2026, 12, 31))

    def test_timed_with_tzid(self) -> None:
        e = self.one("timed@google.com")
        self.assertEqual(e.start, Moment(dt.datetime(2026, 12, 10, 10, 0), "Asia/Tokyo", False))
        self.assertEqual(e.end.value, dt.datetime(2026, 12, 10, 11, 30))

    def test_utc(self) -> None:
        e = self.one("utc@google.com")
        self.assertEqual(e.start, Moment(dt.datetime(2026, 12, 10, 17, 0), None, True))

    def test_floating_and_empty_summary(self) -> None:
        e = self.one("floating@google.com")
        self.assertEqual(e.summary, "")
        self.assertEqual(e.start, Moment(dt.datetime(2026, 12, 15, 12, 0), None, False))

    def test_escapes(self) -> None:
        e = self.one("timed@google.com")
        self.assertEqual(
            e.description, "1行目\n2行目\n3行目, カンマ; セミコロン\\ バックスラッシュ"
        )

    def test_folded_line(self) -> None:
        e = self.one("folded@google.com")
        self.assertEqual(
            e.description,
            "これはとても長い説明文です。Google カレンダーは75オクテットで行を折り返します。"
            "折り返しを戻せるか確認します。",
        )

    def test_duration(self) -> None:
        e = self.one("ny-jul@google.com")
        self.assertIsNone(e.end)
        self.assertEqual(e.duration, dt.timedelta(hours=1, minutes=30))

    def test_rrule_and_multiple_exdates(self) -> None:
        series = [e for e in self.by_uid["weekly@google.com"] if e.recurrence_id is None][0]
        self.assertEqual(series.rrule, "FREQ=WEEKLY;BYDAY=MO")
        self.assertEqual(
            [m.value for m in series.exdates],
            [dt.datetime(2026, 12, 21, 9), dt.datetime(2026, 12, 28, 9), dt.datetime(2027, 1, 4, 9)],
        )
        self.assertTrue(all(m.tzid == "Asia/Tokyo" for m in series.exdates))

    def test_cancelled_override(self) -> None:
        override = [e for e in self.by_uid["weekly@google.com"] if e.recurrence_id][0]
        self.assertTrue(override.cancelled)
        self.assertEqual(
            override.recurrence_id, Moment(dt.datetime(2027, 1, 11, 9), "Asia/Tokyo", False)
        )

    def test_lf_and_tab_folding(self) -> None:
        cal = parse(load("lf_only.ics"))
        self.assertEqual(cal.events[0].summary, "LFだけ")
        self.assertEqual(cal.skipped, 0)

    def test_html_is_not_icalendar(self) -> None:
        with self.assertRaises(NotICalendar):
            parse(load("not_ical.html"))
        with self.assertRaises(NotICalendar):
            parse("")


if __name__ == "__main__":
    unittest.main()
