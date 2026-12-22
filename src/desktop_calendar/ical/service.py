"""Googleカレンダー・iCloudカレンダー（iCal）の取得から反映までの手順。

prepare は別スレッドで動かす（DB・Tk に触れない）。apply は画面側のスレッドで動かす。
URL・予定名はログにも例外にも出さない。
"""
from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, replace
from datetime import date, datetime, tzinfo
from typing import Callable

from desktop_calendar.core.backup import create_fetch_backup
from desktop_calendar.core.repository import EventRepository
from desktop_calendar.ical import fetch as fetch_mod
from desktop_calendar.ical.expand import to_imported, window
from desktop_calendar.ical.tz import describe
from desktop_calendar.ical.parser import parse
from desktop_calendar.ical.planner import ImportPlan, plan
from desktop_calendar.ical.sources import GOOGLE, Source, url_path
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
    source: Source = GOOGLE


class IcalService:
    def __init__(self, paths: AppPaths, *, fetch: Callable[[str], str] | None = None,
                 local_tz: tzinfo | None = None,
                 today: Callable[[], date] = date.today,
                 now: Callable[[], datetime] = datetime.now):
        self.paths = paths
        self._fetch = fetch
        self._local_tz = local_tz
        self._today = today
        self._now = now

    def prepare(self, index, source: Source = GOOGLE) -> Prepared:
        """URL を読み、取得・解析・展開・突き合わせまで行う。ローカルは変えない。
        index は source.origin の行だけ（他の取り込み元の行は消す対象にならない）。"""
        url = load_url(url_path(self.paths, source))
        if url is None:
            raise NotConfigured()
        fetch = self._fetch or fetch_mod.fetch_text
        text = fetch(url)
        cal = parse(text)
        for line in describe(cal.timezones, [e.start for e in cal.events], self._local_tz):
            log.info("ical tz (%s): %s", source.key, line)
        win = window(self._today())
        # None: 各回の時点ごとに PC の時差（夏時間の切り替えも OS の規則で）を使う
        expanded = to_imported(cal, win, self._local_tz)
        events = expanded.events
        if source.key_prefix:  # 同じ UID が別の取り込み元にあっても重ならないように
            events = [replace(e, source_key=source.key_prefix + e.source_key) for e in events]
        result = plan(index, events, win)
        log.info("ical prepared (%s): %d events, %d unsupported, %d skipped", source.key,
                 len(events), expanded.unsupported, expanded.skipped)
        return Prepared(result, expanded.unsupported, expanded.skipped, source)

    def apply(self, repo: EventRepository, conn: sqlite3.Connection,
              prepared: Prepared) -> tuple[int, int, int]:
        """退避を作ってから1トランザクションで反映し、(追加, 変更, 削除) を返す。"""
        p = prepared.plan
        now = self._now()
        create_fetch_backup(conn, self.paths.backup_dir, now)
        source = prepared.source
        repo.apply_import(p.adds, p.updates, p.delete_ids, origin=source.origin)
        try:  # 反映は済んでいる。記録に失敗しても結果は返す
            repo.set_state(source.last_fetch_key, now.isoformat(timespec="minutes"))
            repo.set_state(source.last_result_key, "ok")
        except Exception as exc:
            log.warning("could not record the fetch time: %s", type(exc).__name__)
        counts = (len(p.adds), len(p.updates), len(p.delete_ids))
        log.info("ical applied (%s): %d added, %d updated, %d deleted", source.key, *counts)
        return counts
