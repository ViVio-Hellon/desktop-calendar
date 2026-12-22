"""VTIMEZONE からの時差と現地時刻への変換 (ical/tz.py)。"""

import datetime as dt
import unittest
from pathlib import Path

from desktop_calendar.ical.parser import Moment, parse
from desktop_calendar.ical.tz import to_local

DATA = Path(__file__).parent / "data" / "ical"
JST = dt.timezone(dt.timedelta(hours=9))
H = dt.timedelta(hours=1)


class TzTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cal = parse((DATA / "google_sample.ics").read_bytes().decode("utf-8"))
        cls.zones = cls.cal.timezones

    def test_new_york_offsets(self) -> None:
        ny = self.zones["America/New_York"]
        self.assertEqual(ny.utcoffset(dt.datetime(2027, 1, 15, 9)), -5 * H)
        self.assertEqual(ny.utcoffset(dt.datetime(2027, 7, 15, 9)), -4 * H)
        # 2027年の切り替え: 3月第2日曜(14日) 2:00、11月第1日曜(7日) 2:00
        self.assertEqual(ny.utcoffset(dt.datetime(2027, 3, 14, 1, 59)), -5 * H)
        self.assertEqual(ny.utcoffset(dt.datetime(2027, 3, 14, 3, 0)), -4 * H)
        self.assertEqual(ny.utcoffset(dt.datetime(2027, 11, 7, 0, 30)), -4 * H)
        self.assertEqual(ny.utcoffset(dt.datetime(2027, 11, 7, 2, 0)), -5 * H)

    def test_tokyo_offset(self) -> None:
        self.assertEqual(self.zones["Asia/Tokyo"].utcoffset(dt.datetime(2026, 7, 1)), 9 * H)

    def test_last_sunday_rule(self) -> None:
        text = (
            "BEGIN:VCALENDAR\r\nBEGIN:VTIMEZONE\r\nTZID:Europe/Berlin\r\n"
            "BEGIN:DAYLIGHT\r\nTZOFFSETFROM:+0100\r\nTZOFFSETTO:+0200\r\n"
            "DTSTART:19700329T020000\r\nRRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU\r\nEND:DAYLIGHT\r\n"
            "BEGIN:STANDARD\r\nTZOFFSETFROM:+0200\r\nTZOFFSETTO:+0100\r\n"
            "DTSTART:19701025T030000\r\nRRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\r\nEND:STANDARD\r\n"
            "END:VTIMEZONE\r\nEND:VCALENDAR\r\n"
        )
        berlin = parse(text).timezones["Europe/Berlin"]
        # 2027年3月最終日曜は28日
        self.assertEqual(berlin.utcoffset(dt.datetime(2027, 3, 27, 12)), H)
        self.assertEqual(berlin.utcoffset(dt.datetime(2027, 3, 28, 12)), 2 * H)
        self.assertEqual(berlin.utcoffset(dt.datetime(2027, 10, 31, 12)), H)

    def test_utc_to_local_next_day(self) -> None:
        m = Moment(dt.datetime(2026, 12, 10, 17, 0), None, True)
        self.assertEqual(to_local(m, self.zones, JST), dt.datetime(2026, 12, 11, 2, 0))

    def test_new_york_to_local(self) -> None:
        jan = Moment(dt.datetime(2027, 1, 15, 9), "America/New_York", False)
        jul = Moment(dt.datetime(2027, 7, 15, 9), "America/New_York", False)
        self.assertEqual(to_local(jan, self.zones, JST), dt.datetime(2027, 1, 15, 23))
        self.assertEqual(to_local(jul, self.zones, JST), dt.datetime(2027, 7, 15, 22))

    def test_all_day_stays_date(self) -> None:
        m = Moment(dt.date(2026, 12, 24), None, False)
        self.assertEqual(to_local(m, self.zones, JST), dt.date(2026, 12, 24))

    def test_floating_is_pc_local(self) -> None:
        m = Moment(dt.datetime(2026, 12, 15, 12), None, False)
        utc = dt.timezone.utc
        self.assertEqual(to_local(m, self.zones, utc), dt.datetime(2026, 12, 15, 12))

    def test_unknown_tzid(self) -> None:
        tokyo = Moment(dt.datetime(2026, 12, 10, 10), "Asia/Tokyo", False)
        # VTIMEZONE 無しの Asia/Tokyo は +09:00 として UTC の現地時刻へ
        self.assertEqual(to_local(tokyo, {}, dt.timezone.utc), dt.datetime(2026, 12, 10, 1))
        other = Moment(dt.datetime(2026, 12, 10, 10), "Europe/Paris", False)
        # それ以外の未知 TZID は PC の時差（そのまま）
        self.assertEqual(to_local(other, {}, JST), dt.datetime(2026, 12, 10, 10))

    def test_result_is_naive(self) -> None:
        m = Moment(dt.datetime(2026, 12, 10, 17, 0), None, True)
        self.assertIsNone(to_local(m, self.zones, JST).tzinfo)




class AppleTokyoTest(unittest.TestCase):
    """iCloud の Asia/Tokyo（1948〜51年の夏時間を RDATE・25:00 で書く）で時刻がずれない。"""

    def setUp(self):
        from desktop_calendar.ical.parser import parse
        text = (Path(__file__).parent / "data" / "ical" / "icloud_tokyo.ics").read_text(
            encoding="utf-8")
        self.cal = parse(text)

    def test_event_stays_at_16(self):
        e = self.cal.events[0]
        jst = dt.timezone(dt.timedelta(hours=9))
        self.assertEqual(to_local(e.start, self.cal.timezones, jst),
                         dt.datetime(2026, 12, 24, 16, 0))

    def test_rdate_and_25_oclock_are_read(self):
        zone = self.cal.timezones["Asia/Tokyo"]
        self.assertEqual(len(zone.observances), 3)
        self.assertEqual(zone.utcoffset(dt.datetime(1950, 6, 1)), dt.timedelta(hours=10))
        self.assertEqual(zone.utcoffset(dt.datetime(1950, 9, 10, 2)), dt.timedelta(hours=9))
        self.assertEqual(zone.utcoffset(dt.datetime(2026, 12, 24, 16)), dt.timedelta(hours=9))

    def test_unreadable_observance_drops_the_whole_zone(self):
        from desktop_calendar.ical.parser import parse
        text = (Path(__file__).parent / "data" / "ical" / "icloud_tokyo.ics").read_text(
            encoding="utf-8").replace("DTSTART:19480911T250000", "DTSTART:1948XX11T250000")
        cal = parse(text)
        self.assertNotIn("Asia/Tokyo", cal.timezones)  # 一部だけの時差は使わない
        jst = dt.timezone(dt.timedelta(hours=9))
        self.assertEqual(to_local(cal.events[0].start, cal.timezones, jst),
                         dt.datetime(2026, 12, 24, 16, 0))


    def test_tokyo_ignores_a_wrong_vtimezone(self):
        """配信元の VTIMEZONE が +10:00 と言っても、1952 年以降の Asia/Tokyo は +9:00。"""
        from desktop_calendar.ical.parser import parse
        text = (Path(__file__).parent / "data" / "ical" / "icloud_tokyo.ics").read_text(
            encoding="utf-8").replace("TZOFFSETTO:+0900\nTZNAME:JST\nEND:STANDARD\nEND:VTIMEZONE",
                                      "TZOFFSETTO:+1000\nTZNAME:JST\nEND:STANDARD\nEND:VTIMEZONE")
        cal = parse(text)
        jst = dt.timezone(dt.timedelta(hours=9))
        self.assertEqual(to_local(cal.events[0].start, cal.timezones, jst),
                         dt.datetime(2026, 12, 24, 16, 0))

    def test_describe_has_no_titles(self):
        from desktop_calendar.ical.tz import describe
        jst = dt.timezone(dt.timedelta(hours=9))
        lines = describe(self.cal.timezones, [e.start for e in self.cal.events], jst)
        text = "\n".join(lines)
        self.assertIn("zone Asia/Tokyo", text)
        self.assertIn("20261224T160000 (Asia/Tokyo) -> 2026-12-24 16:00", text)
        self.assertNotIn("産業医", text)


if __name__ == "__main__":
    unittest.main()
