"""入力検証（画面と保存処理の両方から使う）。"""
from __future__ import annotations

import re
from datetime import date, datetime

TITLE_MAX = 100
MEMO_MAX = 1000

_DATE_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$")
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


class ValidationError(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(message)
        self.field = field
        self.message = message


def parse_date(text: str) -> date:
    m = _DATE_RE.match(text.strip())
    if not m:
        raise ValidationError("date", "日付は 2026-12-07 の形式で入力してください")
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        raise ValidationError("date", "存在しない日付です") from None


def parse_time(text: str) -> str | None:
    text = text.strip()
    if not text:
        return None
    m = _TIME_RE.match(text)
    if not m or len(m[2]) != 2 or int(m[1]) > 23 or int(m[2]) > 59:
        raise ValidationError("time", "時刻は 9:00 や 18:30 の形式で入力してください")
    return f"{int(m[1]):02d}:{m[2]}"


def check_title(title: str) -> str:
    """前後空白を除いた予定名を返す。不正なら ValidationError。"""
    if not isinstance(title, str):
        raise ValidationError("title", "予定名を入力してください")
    title = title.strip()
    if not title:
        raise ValidationError("title", "予定名を入力してください")
    if len(title) > TITLE_MAX:
        raise ValidationError("title", "予定名は100文字以内にしてください")
    return title


def check_memo(memo: str) -> str:
    if not isinstance(memo, str) or len(memo) > MEMO_MAX:
        raise ValidationError("memo", "メモは1000文字以内にしてください")
    return memo


def validate_event(title: str, event_date: str | date, start_time: str | None,
                   memo: str) -> tuple[str, date, str | None, str]:
    title = check_title(title)
    if isinstance(event_date, datetime):
        d = event_date.date()
    elif isinstance(event_date, date):
        d = event_date
    elif isinstance(event_date, str):
        d = parse_date(event_date)
    else:
        raise ValidationError("date", "日付は 2026-12-07 の形式で入力してください")
    t = parse_time(start_time) if start_time else None
    memo = check_memo(memo)
    return title, d, t, memo
