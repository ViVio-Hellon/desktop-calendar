"""繰り返しの展開 (ical/rrule.py)。"""

import datetime as dt
import unittest
from itertools import islice

from desktop_calendar.ical.rrule import Unsupported, occurrences

D = dt.date
T = dt.datetime
LIMIT = D(2030, 12, 31)


def take(rule, start, n=100, limit=LIMIT, to_utc=None):
    return list(islice(occurrences(rule, start, limit, to_utc), n))


class RruleTest(unittest.TestCase):
    def test_daily_count(self) -> None:
        self.assertEqual(take("FREQ=DAILY;COUNT=5", D(2027, 1, 30)),
                         [D(2027, 1, 30), D(2027, 1, 31), D(2027, 2, 1), D(2027, 2, 2), D(2027, 2, 3)])

    def test_weekly_byday_interval(self) -> None:
        # 2027-01-04 は月曜
        got = take("FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE,FR", T(2027, 1, 4, 9), 6)
        self.assertEqual(got, [T(2027, 1, 4, 9), T(2027, 1, 6, 9), T(2027, 1, 8, 9),
                               T(2027, 1, 18, 9), T(2027, 1, 20, 9), T(2027, 1, 22, 9)])

    def test_weekly_default_weekday(self) -> None:
        self.assertEqual(take("FREQ=WEEKLY;COUNT=3", D(2027, 1, 6)),
                         [D(2027, 1, 6), D(2027, 1, 13), D(2027, 1, 20)])

    def test_monthly_31st_skips_short_months(self) -> None:
        got = take("FREQ=MONTHLY;BYMONTHDAY=31;COUNT=4", D(2027, 1, 31))
        self.assertEqual(got, [D(2027, 1, 31), D(2027, 3, 31), D(2027, 5, 31), D(2027, 7, 31)])

    def test_monthly_second_monday(self) -> None:
        got = take("FREQ=MONTHLY;BYDAY=2MO;COUNT=3", D(2027, 1, 11))
        self.assertEqual(got, [D(2027, 1, 11), D(2027, 2, 8), D(2027, 3, 8)])

    def test_monthly_last_friday(self) -> None:
        got = take("FREQ=MONTHLY;BYDAY=-1FR;COUNT=3", D(2027, 1, 29))
        self.assertEqual(got, [D(2027, 1, 29), D(2027, 2, 26), D(2027, 3, 26)])

    def test_monthly_last_day(self) -> None:
        got = take("FREQ=MONTHLY;BYMONTHDAY=-1;COUNT=3", D(2027, 1, 31))
        self.assertEqual(got, [D(2027, 1, 31), D(2027, 2, 28), D(2027, 3, 31)])

    def test_yearly_feb_29(self) -> None:
        got = take("FREQ=YEARLY", D(2024, 2, 29), 3, D(2036, 12, 31))
        self.assertEqual(got, [D(2024, 2, 29), D(2028, 2, 29), D(2032, 2, 29)])

    def test_yearly_bymonth_byday(self) -> None:
        got = take("FREQ=YEARLY;BYMONTH=11;BYDAY=4TH;COUNT=2", D(2027, 11, 25))
        self.assertEqual(got, [D(2027, 11, 25), D(2028, 11, 23)])

    def test_until_utc(self) -> None:
        got = take("FREQ=DAILY;UNTIL=20270103T090000Z", T(2027, 1, 1, 9))
        self.assertEqual(got, [T(2027, 1, 1, 9), T(2027, 1, 2, 9), T(2027, 1, 3, 9)])

    def test_until_utc_with_converter(self) -> None:
        to_utc = lambda v: v - dt.timedelta(hours=9)  # noqa: E731
        got = take("FREQ=DAILY;UNTIL=20270102T100000Z", T(2027, 1, 1, 19), to_utc=to_utc)
        self.assertEqual(got, [T(2027, 1, 1, 19), T(2027, 1, 2, 19)])

    def test_until_date(self) -> None:
        got = take("FREQ=DAILY;UNTIL=20270102", D(2027, 1, 1))
        self.assertEqual(got, [D(2027, 1, 1), D(2027, 1, 2)])

    def test_until_limit_stops(self) -> None:
        got = take("FREQ=DAILY", D(2027, 1, 1), limit=D(2027, 1, 3))
        self.assertEqual(got, [D(2027, 1, 1), D(2027, 1, 2), D(2027, 1, 3)])

    def test_wkst_changes_weeks(self) -> None:
        # 2027-01-03 日曜。WKST=SU だと日曜と火曜が同じ週
        got = take("FREQ=WEEKLY;INTERVAL=2;BYDAY=SU,TU;WKST=SU;COUNT=4", D(2027, 1, 3))
        self.assertEqual(got, [D(2027, 1, 3), D(2027, 1, 5), D(2027, 1, 17), D(2027, 1, 19)])
        got = take("FREQ=WEEKLY;INTERVAL=2;BYDAY=SU,TU;WKST=MO;COUNT=4", D(2027, 1, 3))
        self.assertEqual(got, [D(2027, 1, 3), D(2027, 1, 12), D(2027, 1, 17), D(2027, 1, 26)])

    def test_unsupported(self) -> None:
        for rule in ("FREQ=MONTHLY;BYDAY=MO;BYSETPOS=1", "FREQ=HOURLY", "FREQ=YEARLY;BYWEEKNO=1",
                     "FREQ=YEARLY;BYMONTH=13"):
            with self.assertRaises(Unsupported, msg=rule):
                occurrences(rule, D(2027, 1, 1), LIMIT)


if __name__ == "__main__":
    unittest.main()
