"""アプリ本体: カレンダー画面・予定パネル・DB・設定・窓の振る舞いをつなぐ。"""
from __future__ import annotations

import logging
import queue
import re
import sqlite3
import threading
import tkinter as tk
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Callable, Protocol

from desktop_calendar.core import database
from desktop_calendar.core.backup import BackupInfo, create_backup, list_backups, restore_backup
from desktop_calendar.core.calendar_grid import clamp, grid_range, month_holidays, move_selection
from desktop_calendar.core.recovery import migrated
from desktop_calendar.core.relocate import RelocateFailed, has_calendar, rejection, relocate
from desktop_calendar.core.geometry import Rect, place_window
from desktop_calendar.core.formatting import time_label
from desktop_calendar.core.repository import EventRepository, ReadOnlyEvent
from desktop_calendar.ical.fetch import FetchError
from desktop_calendar.ical.parser import NotICalendar
from desktop_calendar.ical.service import IcalService, NotConfigured
from desktop_calendar.ical.sources import GOOGLE, SOURCES, Source, by_command, url_path
from desktop_calendar.ical.url_store import UrlUnavailable, delete_url, load_url, save_url
from desktop_calendar.core.settings import (
    DEFAULT_HEIGHT, DEFAULT_WIDTH, MIN_HEIGHT, MIN_WIDTH, Settings, save_settings)
from desktop_calendar.ui import theme
from desktop_calendar.ui.backup_picker import ask_backup
from desktop_calendar.ui.calendar_view import CalendarView
from desktop_calendar.ui.day_panel import DayPanel
from desktop_calendar.ui.event_detail import show_detail as _show_detail
from desktop_calendar.ui.event_dialog import ask_event as _ask_event
from desktop_calendar.ui import ical_dialogs
from desktop_calendar.ui.location_dialog import ask_existing, ask_location
from desktop_calendar.win.paths import AppPaths

log = logging.getLogger(__name__)

APP_TITLE = "カレンダー"
SAVE_DELAY_MS = 500
ROLLOVER_MS = 60_000
FETCH_POLL_MS = 100

FETCH_LABEL_FORMAT = "{}から取得"
FETCH_LABEL = FETCH_LABEL_FORMAT.format(GOOGLE.label)
FETCHING_LABEL = "取得中…"
FETCHING_NOTICE = "取得中です"
NOT_FETCHED = "未取得"
UNCHANGED = "予定は変更していません。"
REREGISTER = "URLを登録し直してください"
CHANGE_URL_QUESTION = "URLを変更しますか？"
URL_BUTTON_LABEL = "URLの設定…"
MOVE_QUESTION = "予定を {} へ移します（元の場所のファイルは消さずに残します）。よろしいですか？"
MOVE_FAILED = "保存先を変更できませんでした。予定は元の場所のままです。"
MOVED = "保存先を変更しました。\n{}"
NOT_ICAL_MESSAGE = "予定の形式ではありませんでした。URLを確かめてください。"

_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")


_URL_KIND = {"google": "非公開アドレス", "icloud": "公開カレンダーのリンク"}


def _fetch_error_text(exc: Exception, source: Source = GOOGLE) -> str:
    label = source.label
    if isinstance(exc, FetchError):
        if exc.kind == "network":
            return (f"{label}に接続できませんでした。"
                    "インターネットとプロキシの設定を確かめてください。")
        if exc.kind == "http" and exc.status in (403, 404):
            return ("URLが正しくないか、無効になっています。"
                    f"{label}で{_URL_KIND.get(source.key, 'アドレス')}を確かめてください。")
        if exc.kind == "http":
            return f"{label}から取得できませんでした（エラー {exc.status}）。"
        if exc.kind == "too_large":
            return "予定のデータが大きすぎます。"
        if exc.kind == "decode":
            return NOT_ICAL_MESSAGE
    if isinstance(exc, NotICalendar):
        return NOT_ICAL_MESSAGE
    return f"{label}から取得できませんでした。"


def _url_may_be_wrong(exc: Exception) -> bool:
    if isinstance(exc, FetchError):
        return exc.kind in ("http", "decode")
    return isinstance(exc, NotICalendar)


def _content_size(root: tk.Misc) -> tuple[int, int]:
    """中身（暦・予定・下の帯）が見切れずに収まる窓の大きさ（画素）。"""
    root.update_idletasks()
    return root.winfo_reqwidth(), root.winfo_reqheight()


def _fetch_worker(service, index, source, out: queue.Queue) -> None:
    """別スレッド: 取得・解析だけ。DB・Tk には触れず、結果はキューで返す。"""
    try:
        out.put(("ok", service.prepare(index, source)))
    except Exception as exc:  # 画面側で文言に直す
        exc.__traceback__ = None  # フレーム（と中の参照）を残さない
        out.put(("error", exc))


def _mark(event) -> str:
    """予定一覧の行の印。取り込んだ予定は取り込み元の印、自分の予定は ""。"""
    if not event.is_imported:
        return ""
    source = next((s for s in SOURCES if s.origin == event.origin), None)
    return source.prefix if source else "?"


class AutostartLike(Protocol):
    def is_enabled(self) -> bool: ...

    def set_enabled(self, on: bool) -> None: ...


@dataclass
class AppServices:
    paths: AppPaths
    autostart: AutostartLike
    tray_available: bool = False
    monitors: Callable[[], tuple[list[Rect], Rect]] | None = None
    tray_checks: Callable[[bool, bool], None] | None = None
    bring_to_front: Callable[[tk.Tk], None] | None = None


class CalendarApp:
    def __init__(self, root: tk.Tk, conn: sqlite3.Connection, settings: Settings,
                 services: AppServices, *, today: Callable[[], date] = date.today,
                 ask_event=_ask_event, show_detail=_show_detail,
                 confirm: Callable[[str], bool] | None = None,
                 notify: Callable[[str], None] | None = None,
                 choose_backup: Callable[[list[BackupInfo]], BackupInfo | None] | None = None,
                 ical_service: IcalService | None = None, edit_url=None,
                 show_result: Callable[[str], None] | None = None,
                 ask_change_url: Callable[[], bool] | None = None,
                 choose_location=None,
                 ask_directory: Callable[[tk.Misc], str] | None = None,
                 choose_existing: Callable[[tk.Misc], str | None] | None = None):
        self.root = root
        self.conn = conn
        self.repo = EventRepository(conn)
        self.settings = settings
        self.services = services
        self._today = today
        # モーダル（入れ子の wait_window）中は _busy > 0。トレイ命令の受付を制限する
        self._busy = 0
        self._ask_event = self._modal(ask_event)
        self._show_detail = self._modal(show_detail)
        self._confirm = self._modal(confirm or (
            lambda msg: messagebox.askyesno(APP_TITLE, msg, parent=root)))
        self._notify = self._modal(notify or (
            lambda msg: messagebox.showinfo(APP_TITLE, msg, parent=root)))
        self._choose_backup = self._modal(
            choose_backup or (lambda backups: ask_backup(root, backups)))
        self._ask_change_url = self._modal(ask_change_url or (
            lambda: messagebox.askyesno(APP_TITLE, CHANGE_URL_QUESTION, parent=root)))
        self._edit_url = self._modal(edit_url or ical_dialogs.edit_url)
        self._show_result = self._modal(show_result or (
            lambda text: ical_dialogs.show_result(root, text)))
        self._choose_location = self._modal(choose_location or ask_location)
        self._ask_directory = self._modal(ask_directory or (
            lambda master: filedialog.askdirectory(parent=master, mustexist=True)))
        self._choose_existing = self._modal(choose_existing or ask_existing)
        self.ical = ical_service or IcalService(services.paths)
        self.fetching = False
        self._fetching_source: Source | None = None
        self._quit_after_fetch = False
        self._fetch_queue: queue.Queue = queue.Queue()
        self._fetch_job: str | None = None
        self._fetch_thread: threading.Thread | None = None
        self._save_job: str | None = None
        self._rollover_job: str | None = None
        self._closed = False

        self.today_date = today()
        self.selected = self.today_date
        self.year, self.month = clamp(self.selected.year, self.selected.month)

        root.title(APP_TITLE)
        root.configure(bg=theme.BG)
        self._scale = theme.ui_scale(root)  # 高DPIで画素の大きさを揃える（100% は 1.0）
        px = self._px
        self.view = CalendarView(root, on_shift=self.shift_month, on_today=self.go_today,
                                 on_select=self.select, on_activate=self.add_event)
        self.panel = DayPanel(root, on_add=self.add_event, on_edit=self.edit_event,
                              on_delete=self.delete_event, on_detail=self.show_event_detail)
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(0, weight=6, minsize=px(200))
        root.grid_rowconfigure(1, weight=4, minsize=px(110))  # 予定3行＋見出し
        self.view.grid(row=0, column=0, sticky="nsew")
        self.panel.grid(row=1, column=0, sticky="nsew")
        fonts = theme.fonts(root)
        self._bar_fonts = fonts  # Font の参照を保持
        # 下の帯: 取り込み元ごとに［取得］［URLの設定…］、その下に最終取得（狭い幅でも見切れない）
        self.fetch_buttons: dict[str, tk.Button] = {}
        self.url_buttons: dict[str, tk.Button] = {}
        self.last_fetch_labels: dict[str, tk.Label] = {}
        for i, source in enumerate(SOURCES):
            bar = tk.Frame(root, bg=theme.BG, padx=px(6))
            bar.grid(row=2 + i, column=0, sticky="ew",
                     pady=(px(4) if i == 0 else 0, px(4)))
            self.fetch_buttons[source.key] = b = tk.Button(
                bar, text=FETCH_LABEL_FORMAT.format(source.label), font=fonts["small"],
                command=lambda s=source: self._fetch_clicked(s))
            b.grid(row=0, column=0, sticky="w")
            self.url_buttons[source.key] = b = tk.Button(
                bar, text=URL_BUTTON_LABEL, font=fonts["small"],
                command=lambda s=source: self._url_settings_clicked(s))
            b.grid(row=0, column=1, sticky="w", padx=(px(4), 0))
            self.last_fetch_labels[source.key] = lb = tk.Label(
                bar, text=NOT_FETCHED, bg=theme.BG, fg=theme.DOT, font=fonts["small"])
            lb.grid(row=1, column=0, columnspan=2, sticky="w")
        self.fetch_button = self.fetch_buttons[GOOGLE.key]
        self.url_button = self.url_buttons[GOOGLE.key]
        self.last_fetch_label = self.last_fetch_labels[GOOGLE.key]

        self._apply_geometry()
        root.attributes("-topmost", settings.topmost)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.bind("<Configure>", self._on_configure)
        root.bind("<Destroy>", self._on_destroy)
        root.bind("<Prior>", lambda e: self.shift_month(-1))
        root.bind("<Next>", lambda e: self.shift_month(1))
        root.bind("<Home>", lambda e: self.go_today())

        settings.visible = True  # 起動したら必ず窓を出す（前回トレイに隠したままでも）
        root.deiconify()
        root.lift()
        self._front_job: str | None = root.after_idle(self._front_once)  # Windows ではこれが無いと他の窓の後ろに出ることがある
        self.refresh()
        self._sync_tray_checks()
        self._rollover_job = root.after(ROLLOVER_MS, self.check_date_rollover)

    # --- 表示 ---
    def refresh(self) -> None:
        """表示月の予定マーク・祝日・選択日の予定を DB から取り直して描く。"""
        start, end = grid_range(self.year, self.month)
        holidays = month_holidays(self.year, self.month)
        self.view.show(self.year, self.month, selected=self.selected, today=self.today_date,
                       marked=self.repo.dates_with_events(start, end), holidays=holidays)
        rows = [(e.id, time_label(e, self.selected), e.title, _mark(e))
                for e in self.repo.list_by_date(self.selected)]
        self.panel.show(self.selected, holidays.get(self.selected, ""), rows)
        self._show_last_fetch()

    def _show_last_fetch(self) -> None:
        for source in SOURCES:
            text = NOT_FETCHED
            value = self.repo.get_state(source.last_fetch_key)
            if value:
                try:
                    text = f"最終取得 {datetime.fromisoformat(value):%m/%d %H:%M}"
                except ValueError:
                    pass
            self.last_fetch_labels[source.key].configure(text=text)

    def select(self, d: date) -> None:
        self.selected = d
        self.year, self.month = clamp(d.year, d.month)
        self.refresh()

    def shift_month(self, delta: int) -> None:
        moved = move_selection(self.selected, delta)
        if moved != self.selected:  # 2000/1・2100/12 の端では動かない
            self.select(moved)

    def go_today(self) -> None:
        self.today_date = self._today()
        self.select(self.today_date)

    def check_date_rollover(self) -> None:
        """日付が変わっていたら今日の強調だけ更新する（月・選択日は動かさない）。"""
        if self._rollover_job is not None:
            self.root.after_cancel(self._rollover_job)
        now = self._today()
        if now != self.today_date:
            self.today_date = now
            self.refresh()
        self._rollover_job = self.root.after(ROLLOVER_MS, self.check_date_rollover)

    # --- 予定の操作 ---
    def _blocked_by_fetch(self) -> bool:
        if self.fetching:
            self._notify(FETCHING_NOTICE)
            return True
        return False

    def add_event(self, d: date | None = None) -> None:
        if self._blocked_by_fetch():
            return
        self.show_window()  # 隠れたままだとダイアログが表示されない
        result = self._ask_event(self.root, event_date=d or self.selected)
        if result is None or result.action != "save":
            return
        self.repo.add(result.title, result.event_date, result.start_time, result.memo)
        self.select(result.event_date)

    def edit_event(self, event_id: int) -> None:
        if self._blocked_by_fetch():
            return
        event = self.repo.get(event_id)
        if event is None:
            self.refresh()
            return
        if event.is_imported:
            self.show_event_detail(event_id)
            return
        self.show_window()
        result = self._ask_event(self.root, title=event.title, event_date=event.event_date,
                                 start_time=event.start_time, memo=event.memo, editing=True)
        if result is None:
            return
        if result.action == "delete":
            self.delete_event(event_id)
            return
        try:
            self.repo.update(event_id, result.title, result.event_date,
                             result.start_time, result.memo)
        except ReadOnlyEvent:
            self.show_event_detail(event_id)
            return
        except KeyError:
            self._notify("この予定は削除されています。")
            self.refresh()
            return
        self.select(result.event_date)

    def show_event_detail(self, event_id: int) -> None:
        event = self.repo.get(event_id)
        if event is None:
            self.refresh()
            return
        self.show_window()
        self._show_detail(self.root, event)

    def delete_event(self, event_id: int) -> None:
        if self._blocked_by_fetch():
            return
        event = self.repo.get(event_id)
        if event is None:
            self.refresh()
            return
        if event.is_imported:  # 見るだけ。削除は取り込み元（Google・iCloud）側で
            return
        if self._confirm(f"「{event.title}」を削除しますか？"):
            self.repo.delete(event_id)
            self.refresh()

    # --- 窓 ---
    def show_window(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self._bring_to_front()
        if not self.settings.visible:
            self.settings.visible = True
            self.save_settings()

    def _bring_to_front(self) -> None:
        """Windows では lift だけでは他アプリの後ろに残るため、前面化を頼む（失敗はログのみ）。"""
        if self.services.bring_to_front is None:
            return
        try:
            self.services.bring_to_front(self.root)
        except Exception:
            log.exception("bring_to_front failed")

    def hide_window(self) -> None:
        self._capture_geometry()
        self.root.withdraw()
        self.settings.visible = False
        self.save_settings()

    def toggle_window(self) -> None:
        if self.root.state() in ("normal", "zoomed"):  # zoomed = 最大化（Windows）
            self.hide_window()
        else:
            self.show_window()

    def on_close(self) -> None:
        """✕ は完全に終了する（トレイに残さない）。隠すのはトレイのアイコンから。
        取得中なら終わってから終了し、そのことを知らせる。"""
        self.quit()
        if self._quit_after_fetch and not self._closed:
            try:
                self._notify("取得中です。終わったら終了します。")
            except tk.TclError:  # 知らせている間に取得が終わり窓が閉じた
                pass

    def set_topmost(self, on: bool) -> None:
        self.root.attributes("-topmost", on)
        self.settings.topmost = on
        self.save_settings()
        self._sync_tray_checks()

    def save_settings(self) -> None:
        try:
            save_settings(self.services.paths.settings, self.settings)
        except OSError as exc:
            log.warning("could not save settings: %s", exc)

    def quit(self, *, wait_fetch: bool = True) -> None:
        """終了する。取得中なら取得が終わってから（反映はしない）。"""
        if self._closed:
            return
        if self.fetching and wait_fetch:
            self._quit_after_fetch = True
            return
        self._closed = True
        self._cancel_jobs()
        self._capture_geometry()
        self.settings.visible = self.root.state() != "withdrawn"
        self.save_settings()
        self.root.destroy()

    def _front_once(self) -> None:
        self._front_job = None
        self._bring_to_front()

    def _cancel_jobs(self) -> None:
        for job in (self._save_job, self._rollover_job, getattr(self, "_front_job", None),
                    self._fetch_job):
            if job is not None:
                self.root.after_cancel(job)
        self._save_job = self._rollover_job = self._front_job = self._fetch_job = None

    def _on_destroy(self, event) -> None:
        # Tcl のタイマーはスレッド共有のため、破棄後に残った after が走らないようにする
        if event.widget is self.root:
            self._cancel_jobs()

    # --- トレイ ---
    def handle_command(self, cmd: str) -> None:
        if self._closed:
            return
        if self._busy and cmd != "show":
            log.info("command ignored while a dialog is open: %r", cmd)
            return
        if cmd == "toggle":
            self.toggle_window()
        elif cmd == "show":
            self.show_window()
        elif cmd == "topmost":
            self.set_topmost(not self.settings.topmost)
        elif cmd == "autostart":
            self._toggle_autostart()
        elif cmd in ("backup", "restore", "location_settings") or by_command(cmd):
            if self._blocked_by_fetch():
                return
            source = by_command(cmd)
            if source is not None:
                self.ical_settings(source)
                return
            {"backup": self._backup, "restore": self._restore,
             "location_settings": self.location_settings}[cmd]()
        elif cmd == "quit":
            self.quit()
        else:
            log.debug("unknown command: %r", cmd)

    # --- Googleカレンダー・iCloudカレンダー ---
    def _fetch_clicked(self, source: Source) -> None:
        if not self._blocked_by_fetch():  # 取得は同時に1つだけ
            self.start_fetch(source)

    def start_fetch(self, source: Source = GOOGLE) -> None:
        """取得を別スレッドで始める。結果はキューで受け取り、画面側のスレッドで反映する。"""
        if self.fetching or self._closed:
            return
        self.fetching = True
        self._fetching_source = source
        self.fetch_buttons[source.key].configure(text=FETCHING_LABEL, state="disabled")
        index = self.repo.source_index(source.origin)  # DB は画面側のスレッドでだけ読む
        # スレッドには画面の部品を渡さない（最後の参照が別スレッドで消えると Tcl が落ちる）
        self._fetch_thread = threading.Thread(
            target=_fetch_worker, args=(self.ical, index, source, self._fetch_queue),
            name="ical-fetch", daemon=True)
        self._fetch_thread.start()
        self._fetch_job = self.root.after(FETCH_POLL_MS, self._poll_fetch)

    def _poll_fetch(self) -> None:
        self._fetch_job = None
        try:
            kind, payload = self._fetch_queue.get_nowait()
        except queue.Empty:
            self._fetch_job = self.root.after(FETCH_POLL_MS, self._poll_fetch)
            return
        source = self._fetching_source or GOOGLE
        self.fetching = False
        self._fetching_source = None
        self.fetch_buttons[source.key].configure(
            text=FETCH_LABEL_FORMAT.format(source.label), state="normal")
        if self._quit_after_fetch:
            self.quit()  # 反映前ならローカルは変わっていない
            return
        if kind == "ok":
            self._apply_fetch(payload)
        else:
            self._fetch_failed(payload, source)

    def _apply_fetch(self, prepared) -> None:
        try:
            added, updated, deleted = self.ical.apply(self.repo, self.conn, prepared)
        except Exception as exc:
            log.warning("could not apply fetched events: %s", type(exc).__name__)
            self.refresh()
            self._notify(f"予定を反映できませんでした。\n{UNCHANGED}")
            return
        self.refresh()
        lines = [f"追加 {added} 件 / 変更 {updated} 件 / 削除 {deleted} 件"]
        if prepared.unsupported:
            lines.append(f"未対応の繰り返し {prepared.unsupported} 件（最初の1回だけ表示）")
        if prepared.skipped:
            lines.append(f"読み取れなかった予定 {prepared.skipped} 件")
        self._show_result("\n".join(lines))

    def _fetch_failed(self, exc: Exception, source: Source = GOOGLE) -> None:
        if isinstance(exc, NotConfigured):
            self.ical_settings(source)
            return
        if isinstance(exc, UrlUnavailable):
            self._notify(f"{REREGISTER}\n{UNCHANGED}")
            self.ical_settings(source)
            return
        log.warning("fetch failed (%s): %s", source.key, exc if isinstance(exc, FetchError)
                    else type(exc).__name__)
        self._notify(f"{_fetch_error_text(exc, source)}\n{UNCHANGED}")
        if _url_may_be_wrong(exc) and self._ask_change_url():
            self.ical_settings(source)

    def _url_settings_clicked(self, source: Source = GOOGLE) -> None:
        if not self._blocked_by_fetch():
            self.ical_settings(source)

    def ical_settings(self, source: Source = GOOGLE) -> None:
        """URL の登録・削除。URL のパス・クエリは表示しない（ホスト名のみ）。"""
        self.show_window()
        path = url_path(self.services.paths, source)
        try:
            url = load_url(path)
            host = None if url is None else ical_dialogs.host_of_registered(url)
        except UrlUnavailable:
            host = ""  # 読めなくても削除・登録し直しはできる
        edit = self._edit_url(self.root, host, source=source)
        if edit is None:
            return
        try:
            if edit.action == "save":
                save_url(path, edit.url or "")
            else:
                delete_url(path)
        except (OSError, ValueError) as exc:
            log.warning("could not change the iCal URL (%s): %s", source.key,
                        type(exc).__name__)
            self._notify("URLを保存できませんでした。")
            return
        if edit.action == "delete" and edit.delete_events:
            removed = self.repo.delete_all_from(source.origin)
            log.info("deleted %d imported events (%s)", removed, source.key)
            self.refresh()

    # --- 保存先 ---
    def location_settings(self) -> None:
        """保存先の表示と変更。元の場所のファイルは消さない。"""
        self.show_window()
        paths = self.services.paths
        action = self._choose_location(self.root, paths.data, paths.is_default)
        if action == "choose":
            picked = self._ask_directory(self.root)
            if not picked:
                return
            target = Path(picked)
        elif action == "default":
            target = paths.base
        else:
            return
        reason = rejection(paths, target)
        if reason is not None:
            log.info("data folder rejected: %s", target)
            self._notify(reason)
            return
        replace = False
        if has_calendar(target):
            choice = self._choose_existing(self.root)
            if choice not in ("move", "use"):
                return
            copy = replace = choice == "move"
        else:
            copy = True
            if not self._confirm(MOVE_QUESTION.format(target)):
                return
        try:
            new = relocate(self.conn, paths, target, copy=copy, replace_existing=replace)
        except RelocateFailed:
            self._notify(MOVE_FAILED)
            return
        self.services.paths = new
        self.ical.paths = new
        self.conn.close()
        if self._reconnect():
            self.refresh()
            self._notify(MOVED.format(new.data))

    def _autostart_enabled(self) -> bool:
        try:
            return self.services.autostart.is_enabled()
        except OSError as exc:
            log.warning("could not read autostart: %s", exc)
            return False

    def _sync_tray_checks(self) -> None:
        if self.services.tray_checks is not None:
            self.services.tray_checks(self.settings.topmost, self._autostart_enabled())

    def _toggle_autostart(self) -> None:
        try:
            self.services.autostart.set_enabled(not self._autostart_enabled())
        except OSError as exc:
            log.warning("could not change autostart: %s", exc)
            self._notify("自動起動の設定を変更できませんでした。")
        self._sync_tray_checks()

    def _backup(self) -> None:
        try:
            create_backup(self.conn, self.services.paths.backup_dir, datetime.now())
        except (OSError, sqlite3.Error, database.DatabaseError) as exc:
            log.warning("manual backup failed: %s", exc)
            self._notify("バックアップを作成できませんでした。")
            return
        self._notify("バックアップを作成しました。")

    def _restore(self) -> None:
        paths = self.services.paths
        backups = list_backups(paths.backup_dir)
        self.show_window()  # 隠れたままだと選択窓が表示されない
        if not backups:
            self._notify("バックアップがありません。")
            return
        info = self._choose_backup(backups)
        if info is None:
            return
        if not self._confirm(f"{info.created:%Y/%m/%d %H:%M} のバックアップから復元しますか？\n"
                             "現在のデータは別に保存されます。"):
            return
        self.conn.close()
        try:
            restore_backup(info.path, paths.db, paths.backup_dir, datetime.now())
        except (OSError, sqlite3.Error, database.DatabaseError) as exc:
            log.warning("restore failed: %s", exc)
            if self._reconnect():
                self.refresh()
                self._notify("復元できませんでした。現在のデータはそのままです。")
            return
        if self._reconnect():
            self.refresh()
            self._notify("復元しました。")

    def _reconnect(self) -> bool:
        """DB を開き直す。開けなければ閉じた接続のまま動かさず、知らせて終了する。"""
        try:
            # 古い版のバックアップ（v1）なら起動時と同じく移行する（移行前バックアップあり）
            self.conn = migrated(database.connect(self.services.paths.db),
                                 self.services.paths, datetime.now)
        except (OSError, sqlite3.Error, database.DatabaseError) as exc:
            log.warning("could not reopen database: %s", exc)
            self._notify("データを開けませんでした。終了します。")
            self.quit()
            return False
        self.repo = EventRepository(self.conn)
        return True

    def _modal(self, fn: Callable) -> Callable:
        def call(*args, **kwargs):
            self._busy += 1
            try:
                return fn(*args, **kwargs)
            finally:
                self._busy -= 1
        return call

    # --- 窓の位置・サイズ ---
    def _apply_geometry(self) -> None:
        if self.services.monitors is not None:
            monitors, work = self.services.monitors()
        else:
            screen = Rect(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())
            monitors, work = [screen], screen
        s = self.settings
        px = self._px
        # 既定・最小サイズは表示倍率に合わせる。保存したサイズは保存した画素数のまま
        # 最小サイズは中身（下の帯の2行・ボタンの文字）が見切れない大きさ以上にする
        req_w, req_h = _content_size(self.root)
        min_w = max(px(MIN_WIDTH), req_w)
        min_h = max(px(MIN_HEIGHT), req_h)
        width = s.width if s.width is not None else max(px(DEFAULT_WIDTH), min_w)
        height = s.height if s.height is not None else max(px(DEFAULT_HEIGHT), min_h)
        x, y, w, h = place_window(s.x, s.y, width, height, monitors, work,
                                  min_w=min_w, min_h=min_h)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.minsize(min_w, min_h)

    def _px(self, pixels: float) -> int:
        return theme.scaled(pixels, self._scale)

    def _capture_geometry(self) -> bool:
        """通常表示のときだけ現在の位置・サイズを設定へ写す（最小化中の座標は保存しない）。"""
        if self.root.state() != "normal":
            return False
        m = _GEOMETRY_RE.match(self.root.geometry())
        if not m:
            return False
        w, h, x, y = (int(g) for g in m.groups())
        self.settings.width, self.settings.height = w, h
        self.settings.x, self.settings.y = x, y
        return True

    def _on_configure(self, event) -> None:
        if event.widget is not self.root:
            return
        if self._save_job is not None:
            self.root.after_cancel(self._save_job)
        self._save_job = self.root.after(SAVE_DELAY_MS, self._save_geometry)

    def _save_geometry(self) -> None:
        self._save_job = None
        if self._capture_geometry():
            self.save_settings()
