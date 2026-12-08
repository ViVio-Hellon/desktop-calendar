import unittest
from datetime import date

from desktop_calendar.core.repository import Event

from desktop_calendar.core.formatting import month_title, panel_heading, time_label


class FormattingTest(unittest.TestCase):
    def test_panel_heading_no_holiday(self):
        self.assertEqual(panel_heading(date(2026, 12, 7), ""), "12月7日（月）の予定")

    def test_panel_heading_holiday(self):
        self.assertEqual(panel_heading(date(2027, 1, 1), "元日"), "1月1日（金）元日")

    def test_month_title(self):
        self.assertEqual(month_title(2026, 12), "2026年12月")

    def test_time_label(self):
        def ev(start, end_date=None):
            return Event(1, "x", date(2026, 12, 30), start, "", "", "", "google", end_date, None)
        self.assertEqual(time_label(ev(None), date(2026, 12, 30)), "終日")
        self.assertEqual(time_label(ev("09:00"), date(2026, 12, 30)), "09:00")
        multi = date(2027, 1, 2)
        self.assertEqual(time_label(ev("09:00", multi), date(2026, 12, 30)), "09:00")
        self.assertEqual(time_label(ev("09:00", multi), date(2026, 12, 31)), "〜")
        self.assertEqual(time_label(ev(None, multi), date(2026, 12, 31)), "終日")
