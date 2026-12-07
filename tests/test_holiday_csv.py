"""core/holiday.py を内閣府の祝日CSVと照合する。"""
import csv
import unittest
from datetime import date, timedelta
from pathlib import Path

from desktop_calendar.core.holiday import holiday_name

CSV_PATH = Path(__file__).parent / "data" / "syukujitsu.csv"

NAME_ALIASES = {"休日": {"振替休日", "国民の休日"},
                "休日（祝日扱い）": {"即位の日", "即位礼正殿の儀"},
                "体育の日（スポーツの日）": {"体育の日"}}


def load_csv() -> dict[date, str]:
    result = {}
    with open(CSV_PATH, encoding="utf-8", newline="") as f:
        rows = csv.reader(f)
        next(rows)  # 見出し行
        for row in rows:
            if len(row) < 2 or not row[0].strip():
                continue
            y, m, d = (int(x) for x in row[0].split("/"))
            result[date(y, m, d)] = row[1].strip()
    return result


def daterange(first: date, last: date):
    d = first
    while d <= last:
        yield d
        d += timedelta(days=1)


class HolidayCsvTest(unittest.TestCase):
    def test_dates_match_cabinet_office_csv(self):
        expected = load_csv()
        first, last = min(expected), date(max(expected).year, 12, 31)
        actual = {d: n for d in daterange(first, last) if (n := holiday_name(d))}
        self.assertEqual(sorted(set(actual) - set(expected)), [])  # 余分な祝日
        self.assertEqual(sorted(set(expected) - set(actual)), [])  # 抜けた祝日

    def test_names_match_since_2000(self):
        for d, name in load_csv().items():
            if d.year >= 2000:
                self.assertIn(holiday_name(d), NAME_ALIASES.get(name, {name}), d)


if __name__ == "__main__":
    unittest.main()
