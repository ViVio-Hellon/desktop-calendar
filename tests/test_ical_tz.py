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


if __name__ == "__main__":
    unittest.main()
