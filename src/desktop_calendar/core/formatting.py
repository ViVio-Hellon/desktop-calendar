"""表示用の文字列整形（純粋関数）。"""
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from desktop_calendar.core.repository import Event

WEEKDAYS_JA = ("月", "火", "水", "木", "金", "土", "日")


def month_title(year: int, month: int) -> str:
    return f"{year}年{month}月"


def panel_heading(d: date, holiday: str) -> str:
    head = f"{d.month}月{d.day}日（{WEEKDAYS_JA[d.weekday()]}）"
    return head + (holiday if holiday else "の予定")


def time_label(ev: Event, d: date) -> str:
    """予定一覧の時刻欄。時刻なしは「終日」、複数日の2日目以降で時刻ありは「〜」。"""
    if not ev.start_time:
        return "終日"
    if d > ev.event_date:
        return "〜"
    return ev.start_time
