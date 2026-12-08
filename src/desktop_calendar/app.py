"""アプリ本体: カレンダー画面・予定パネル・DB・設定・窓の振る舞いをつなぐ。"""
from __future__ import annotations

import logging
import re
import sqlite3
import tkinter as tk
from dataclasses import dataclass
from datetime import date, datetime
from tkinter import messagebox
from typing import Callable, Protocol

from desktop_calendar.core import database
from desktop_calendar.core.backup import BackupInfo, create_backup, list_backups, restore_backup
from desktop_calendar.core.calendar_grid import clamp, grid_range, month_holidays, move_selection
from desktop_calendar.core.geometry import Rect, place_window
from desktop_calendar.core.formatting import time_label
from desktop_calendar.core.repository import EventRepository, ReadOnlyEvent
from desktop_calendar.core.settings import (
    DEFAULT_HEIGHT, DEFAULT_WIDTH, MIN_HEIGHT, MIN_WIDTH, Settings, save_settings)
from desktop_calendar.ui import theme
from desktop_calendar.ui.backup_picker import ask_backup
from desktop_calendar.ui.calendar_view import CalendarView
from desktop_calendar.ui.day_panel import DayPanel
from desktop_calendar.ui.event_detail import show_detail as _show_detail
from desktop_calendar.ui.event_dialog import ask_event as _ask_event
from desktop_calendar.win.paths import AppPaths

log = logging.getLogger(__name__)

APP_TITLE = "カレンダー"
SAVE_DELAY_MS = 500
ROLLOVER_MS = 60_000

_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")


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
                 choose_backup: Callable[[list[BackupInfo]], BackupInfo | None] | None = None):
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
        rows = [(e.id, time_label(e, self.selected), e.title, e.is_google)
                for e in self.repo.list_by_date(self.selected)]
        self.panel.show(self.selected, holidays.get(self.selected, ""), rows)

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
    def add_event(self, d: date | None = None) -> None:
        self.show_window()  # 隠れたままだとダイアログが表示されない
        result = self._ask_event(self.root, event_date=d or self.selected)
        if result is None or result.action != "save":
            return
        self.repo.add(result.title, result.event_date, result.start_time, result.memo)
        self.select(result.event_date)

    def edit_event(self, event_id: int) -> None:
        event = self.repo.get(event_id)
        if event is None:
            self.refresh()
            return
        if event.is_google:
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
        event = self.repo.get(event_id)
        if event is None:
            self.refresh()
            return
        if event.is_google:  # 見るだけ。削除は Google カレンダー側で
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
        """✕ は完全に終了する（トレイに残さない）。隠すのはトレイのアイコンから。"""
        self.quit()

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

    def quit(self) -> None:
        if self._closed:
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
        for job in (self._save_job, self._rollover_job, getattr(self, "_front_job", None)):
            if job is not None:
                self.root.after_cancel(job)
        self._save_job = self._rollover_job = self._front_job = None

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
        elif cmd == "backup":
            self._backup()
        elif cmd == "restore":
            self._restore()
        elif cmd == "quit":
            self.quit()
        else:
            log.debug("unknown command: %r", cmd)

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
            self.conn = database.connect(self.services.paths.db)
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
        width = s.width if s.width is not None else px(DEFAULT_WIDTH)
        height = s.height if s.height is not None else px(DEFAULT_HEIGHT)
        min_w, min_h = px(MIN_WIDTH), px(MIN_HEIGHT)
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
