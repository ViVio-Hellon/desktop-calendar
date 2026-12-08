"""Googleカレンダー（iCal）の取得から反映までの手順。

prepare は別スレッドで動かす（DB・Tk に触れない）。apply は画面側のスレッドで動かす。
URL・予定名はログにも例外にも出さない。
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from typing import Callable

from desktop_calendar.core.backup import create_fetch_backup
from desktop_calendar.core.repository import EventRepository
from desktop_calendar.ical import fetch as fetch_mod
from desktop_calendar.ical.expand import to_imported, window
from desktop_calendar.ical.parser import parse
from desktop_calendar.ical.planner import ImportPlan, plan
from desktop_calendar.ical.url_store import load_url
from desktop_calendar.win.paths import AppPaths

log = logging.getLogger(__name__)


class NotConfigured(Exception):
    """URL が登録されていない。"""


@dataclass
class Prepared:
    plan: ImportPlan
    unsupported: int
    skipped: int


class IcalService:
    def __init__(self, paths: AppPaths, *, fetch: Callable[[str], str] | None = None,
                 local_tz: tzinfo | None = None,
                 today: Callable[[], date] = date.today,
                 now: Callable[[], datetime] = datetime.now):
        self._paths = paths
        self._fetch = fetch
        self._local_tz = local_tz
        self._today = today
        self._now = now

    def prepare(self, index) -> Prepared:
        """URL を読み、取得・解析・展開・突き合わせまで行う。ローカルは変えない。"""
        url = load_url(self._paths.google_ical)
        if url is None:
            raise NotConfigured()
        fetch = self._fetch or fetch_mod.fetch_text
        text = fetch(url)
        cal = parse(text)
        win = window(self._today())
        local_tz = self._local_tz or self._now().astimezone().tzinfo
        expanded = to_imported(cal, win, local_tz)
        result = plan(index, expanded.events, win)
        log.info("ical prepared: %d events, %d unsupported, %d skipped",
                 len(expanded.events), expanded.unsupported, expanded.skipped)
        return Prepared(result, expanded.unsupported, expanded.skipped)

    def apply(self, repo: EventRepository, conn: sqlite3.Connection,
              prepared: Prepared) -> tuple[int, int, int]:
        """退避を作ってから1トランザクションで反映し、(追加, 変更, 削除) を返す。"""
        p = prepared.plan
        now = self._now()
        create_fetch_backup(conn, self._paths.backup_dir, now)
        repo.apply_import(p.adds, p.updates, p.delete_ids)
        try:  # 反映は済んでいる。記録に失敗しても結果は返す
            repo.set_state("last_fetch", now.isoformat(timespec="minutes"))
            repo.set_state("last_result", "ok")
        except Exception as exc:
            log.warning("could not record the fetch time: %s", type(exc).__name__)
        counts = (len(p.adds), len(p.updates), len(p.delete_ids))
        log.info("ical applied: %d added, %d updated, %d deleted", *counts)
        return counts
