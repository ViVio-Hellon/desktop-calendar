"""月の 6x7 格子計算。

all-tools presenters/calendar.py（clamp / grid_start / shift_month / _tone）と同じ規則。
週は日曜始まり、格子は常に 42 日（6 行 x 7 列）。
"""
from __future__ import annotations

import calendar
import datetime as _dt
from dataclasses import dataclass

from desktop_calendar.core.holiday import holiday_name

CELL_COUNT = 42
MIN_YEAR = 2000
MAX_YEAR = 2100


@dataclass(frozen=True)
class DayCell:
    date: _dt.date
    in_month: bool


def clamp(year: int, month: int) -> tuple[int, int]:
    """表示できる範囲へ収める。範囲外は端の月で止める。"""
    if month < 1:
        year, month = year - 1, 12
    elif month > 12:
        year, month = year + 1, 1
    if year > MAX_YEAR:
        return MAX_YEAR, 12
    if year < MIN_YEAR:
        return MIN_YEAR, 1
    return year, month


def grid_start(year: int, month: int) -> _dt.date:
    """格子の左上（その月の1日を含む週の日曜）。"""
    first = _dt.date(year, month, 1)
    return first - _dt.timedelta(days=(first.weekday() + 1) % 7)


def month_grid(year: int, month: int) -> list[list[DayCell]]:
    """grid_start から 42 日を 6 行 x 7 列にする。"""
    start = grid_start(year, month)
    cells = []
    for i in range(CELL_COUNT):
        d = start + _dt.timedelta(days=i)
        cells.append(DayCell(d, d.year == year and d.month == month))
    return [cells[r * 7:(r + 1) * 7] for r in range(6)]


def grid_range(year: int, month: int) -> tuple[_dt.date, _dt.date]:
    """格子の最初と最後の日。"""
    start = grid_start(year, month)
    return start, start + _dt.timedelta(days=CELL_COUNT - 1)


def month_holidays(year: int, month: int) -> dict[_dt.date, str]:
    """格子の 42 日のうち祝日だけを {日付: 名称} で返す。"""
    start, _ = grid_range(year, month)
    days = (start + _dt.timedelta(days=i) for i in range(CELL_COUNT))
    return {d: name for d in days if (name := holiday_name(d))}


def shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    """delta か月ずらす。範囲外へは出ない。"""
    index = year * 12 + (month - 1) + delta
    return clamp(index // 12, index % 12 + 1)


def can_shift(year: int, month: int, delta: int) -> bool:
    """◀▶ が有効か（実際に月が動くか）。"""
    return shift_month(year, month, delta) != (year, month)


def move_selection(selected: _dt.date, delta_months: int) -> _dt.date:
    """移動先の月の同じ日。無ければ月末。範囲外へは動かない。"""
    y, m = shift_month(selected.year, selected.month, delta_months)
    if (y, m) == (selected.year, selected.month):
        return selected
    last = calendar.monthrange(y, m)[1]
    return _dt.date(y, m, min(selected.day, last))


def day_tone(d: _dt.date, holiday: str) -> str:
    """日の色調。"holiday"（日曜・祝日）/ "sat" / "weekday"。

    前後月でも "out" にしない（薄くするのは in_month を見る theme 側）。
    """
    if holiday or d.weekday() == 6:
        return "holiday"
    if d.weekday() == 5:
        return "sat"
    return "weekday"
