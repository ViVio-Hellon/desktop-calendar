import unittest
from datetime import date

from desktop_calendar.core.validation import (
    ValidationError, check_memo, check_title, parse_date, parse_time, validate_event)

TIME_MSG = "時刻は 9:00 や 18:30 の形式で入力してください"


class ValidationTest(unittest.TestCase):
    def assertInvalid(self, field, message, fn, *args):
        with self.assertRaises(ValidationError) as cm:
            fn(*args)
        self.assertEqual(cm.exception.field, field)
        self.assertEqual(cm.exception.message, message)
        self.assertEqual(str(cm.exception), message)

    def test_title(self):
        self.assertInvalid("title", "予定名を入力してください",
                           validate_event, "  ", date(2026, 12, 7), None, "")
        self.assertInvalid("title", "予定名は100文字以内にしてください",
                           validate_event, "あ" * 101, date(2026, 12, 7), None, "")
        r = validate_event(" a " , date(2026, 12, 7), None, "")
        self.assertEqual(r[0], "a")
        validate_event("あ" * 100, date(2026, 12, 7), None, "")

    def test_date(self):
        self.assertEqual(parse_date("2026/12/7"), date(2026, 12, 7))
        self.assertEqual(parse_date("2026-12-07"), date(2026, 12, 7))
        self.assertEqual(parse_date("2026-1-5"), date(2026, 1, 5))
        self.assertInvalid("date", "存在しない日付です", parse_date, "2026-02-30")
        self.assertInvalid("date", "日付は 2026-12-07 の形式で入力してください",
                           parse_date, "12/7")

    def test_date_outside_displayable_range(self):
        """表示できる範囲（2000年1月の格子の左上〜2100年12月の格子の右下）だけ受け付ける。"""
        msg = "日付は 2000年から2100年までの範囲で入力してください"
        self.assertEqual(parse_date("1999-12-26"), date(1999, 12, 26))  # 2000年1月の格子の左上
        self.assertEqual(parse_date("2101-01-08"), date(2101, 1, 8))    # 2100年12月の格子の右下
        for bad in ("1999-12-25", "2101-01-09", "1026-12-07", "0001-01-01", "9999-12-31"):
            self.assertInvalid("date", msg, parse_date, bad)
        self.assertInvalid("date", msg, validate_event, "a", date(1026, 12, 7), None, "")
        self.assertInvalid("date", msg, validate_event, "a", "2101/1/9", None, "")
        self.assertEqual(validate_event("a", date(2101, 1, 8), None, "")[1], date(2101, 1, 8))

    def test_time(self):
        self.assertEqual(parse_time("9:00"), "09:00")
        self.assertIsNone(parse_time(""))
        self.assertEqual(parse_time("23:59"), "23:59")
        for bad in ("24:00", "9:5", "9時", "9:60"):
            self.assertInvalid("time", TIME_MSG, parse_time, bad)

    def test_memo(self):
        self.assertInvalid("memo", "メモは1000文字以内にしてください",
                           validate_event, "a", date(2026, 12, 7), None, "x" * 1001)
        r = validate_event("a", "2026/12/7", "9:00", " メモ ")
        self.assertEqual(r, ("a", date(2026, 12, 7), "09:00", " メモ "))

    def test_datetime_normalized_and_types(self):
        from datetime import datetime
        r = validate_event("a", datetime(2026, 12, 7, 10, 0), None, "")
        self.assertEqual(r[1], date(2026, 12, 7))
        self.assertIs(type(r[1]), date)
        self.assertInvalid("title", "予定名を入力してください",
                           validate_event, None, date(2026, 12, 7), None, "")
        self.assertInvalid("memo", "メモは1000文字以内にしてください",
                           validate_event, "a", date(2026, 12, 7), None, None)

    def test_check_title(self):
        self.assertEqual(check_title("  a "), "a")
        self.assertInvalid("title", "予定名を入力してください", check_title, " ")
        self.assertInvalid("title", "予定名は100文字以内にしてください", check_title, "x" * 101)

    def test_check_memo(self):
        self.assertEqual(check_memo("m"), "m")
        self.assertInvalid("memo", "メモは1000文字以内にしてください", check_memo, "x" * 1001)


if __name__ == "__main__":
    unittest.main()
