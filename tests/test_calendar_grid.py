import calendar
import unittest
from datetime import date, timedelta

from desktop_calendar.core.calendar_grid import (
    MAX_YEAR, MIN_YEAR, can_shift, day_tone, grid_range, grid_start,
    month_grid, month_holidays, move_selection, shift_month,
)


class CalendarGridTest(unittest.TestCase):
    def test_grid_is_6x7_and_starts_sunday(self):
        for y in range(MIN_YEAR, MAX_YEAR + 1):
            for m in range(1, 13):
                g = month_grid(y, m)
                self.assertEqual(len(g), 6)
                self.assertTrue(all(len(r) == 7 for r in g))
                for row in g:
                    self.assertEqual(row[0].date.weekday(), 6)  # 日曜
                    for i, c in enumerate(row[1:], 1):
                        self.assertEqual(c.date - row[i - 1].date, timedelta(days=1))
                in_month = [c.date for r in g for c in r if c.in_month]
                self.assertEqual(in_month[0], date(y, m, 1))
                self.assertEqual(len(in_month), calendar.monthrange(y, m)[1])

    def test_december_2026(self):
        g = month_grid(2026, 12)
        self.assertEqual(g[0][0].date, date(2026, 11, 29))
        self.assertFalse(g[0][0].in_month)
        self.assertEqual(g[0][2].date, date(2026, 12, 1))
        self.assertEqual(g[5][6].date, date(2027, 1, 9))

    def test_month_starting_on_sunday(self):
        self.assertEqual(grid_start(2026, 2), date(2026, 2, 1))

    def test_leap_february(self):
        for y, days in [(2000, 29), (2024, 29), (2028, 29), (2100, 28), (2026, 28)]:
            self.assertEqual(sum(c.in_month for r in month_grid(y, 2) for c in r), days)

    def test_shift_month_across_years_and_edges(self):
        self.assertEqual(shift_month(2026, 12, 1), (2027, 1))
        self.assertEqual(shift_month(2027, 1, -1), (2026, 12))
        self.assertEqual(shift_month(2026, 5, -17), (2024, 12))
        self.assertEqual(shift_month(2100, 12, 1), (2100, 12))
        self.assertEqual(shift_month(2000, 1, -1), (2000, 1))
        self.assertFalse(can_shift(2100, 12, 1))
        self.assertFalse(can_shift(2000, 1, -1))
        self.assertTrue(can_shift(2026, 12, 1))

    def test_move_selection_clamps_to_month_end(self):
        self.assertEqual(move_selection(date(2026, 3, 31), -1), date(2026, 2, 28))
        self.assertEqual(move_selection(date(2028, 3, 31), -1), date(2028, 2, 29))
        self.assertEqual(move_selection(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(move_selection(date(2026, 12, 15), 1), date(2027, 1, 15))
        self.assertEqual(move_selection(date(2100, 12, 15), 1), date(2100, 12, 15))

    def test_grid_range(self):
        self.assertEqual(grid_range(2026, 12), (date(2026, 11, 29), date(2027, 1, 9)))

    def test_day_tone(self):
        self.assertEqual(day_tone(date(2026, 12, 6), ""), "holiday")     # 日曜
        self.assertEqual(day_tone(date(2026, 12, 5), ""), "sat")
        self.assertEqual(day_tone(date(2026, 12, 7), ""), "weekday")
        self.assertEqual(day_tone(date(2027, 1, 1), "元日"), "holiday")
        self.assertEqual(day_tone(date(2026, 11, 3), "文化の日"), "holiday")

    def test_month_holidays(self):
        h = month_holidays(2026, 12)
        self.assertEqual(h, {date(2027, 1, 1): "元日"})  # 格子に見える翌月分も含む


if __name__ == "__main__":
    unittest.main()
