"""表示用の文字列整形（純粋関数）。"""
from __future__ import annotations

from datetime import date

WEEKDAYS_JA = ("月", "火", "水", "木", "金", "土", "日")


def month_title(year: int, month: int) -> str:
    return f"{year}年{month}月"


def panel_heading(d: date, holiday: str) -> str:
    head = f"{d.month}月{d.day}日（{WEEKDAYS_JA[d.weekday()]}）"
    return head + (holiday if holiday else "の予定")


def time_label(start_time: str | None) -> str:
    return start_time if start_time else "—"
