"""起動手順: DPI → 保存先 → ログ → 多重起動 → DB → 設定 → トレイ → 画面。"""
from __future__ import annotations

import logging
import os
import queue
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import messagebox

from desktop_calendar import __version__
from desktop_calendar.app import APP_TITLE, AppServices, CalendarApp
from desktop_calendar.core.backup import BackupInfo, daily_backup
from desktop_calendar.core.database import DatabaseUnavailable
from desktop_calendar.core.logsetup import LOG_FILE, LOGGER_NAME, setup_logging
from desktop_calendar.core.recovery import open_with_recovery
from desktop_calendar.core.settings import load_settings
from desktop_calendar.win.autostart import Autostart
from desktop_calendar.win.dpi import enable_dpi_awareness
from desktop_calendar.win.foreground import bring_to_front
from desktop_calendar.win.monitors import get_monitors
from desktop_calendar.win.msgbox import native_error_box
from desktop_calendar.core.relocate import is_usable_dir
from desktop_calendar.win.paths import (
    LocationUnreadable, app_paths, load_data_dir, resource_path, same_dir, save_data_dir)
from desktop_calendar.win.single_instance import SingleInstance
from desktop_calendar.win.tray import CommandPump, TrayIcon

log = logging.getLogger(LOGGER_NAME)

RESTORE_QUESTION = ("予定データを読み込めませんでした。\n{when} のバックアップから復元しますか？\n"
                    "（元のファイルは保存してあります）")
ERROR_MESSAGE = "エラーが発生しました。詳しくはログを確認してください。\n{log_path}"
UNAVAILABLE_MESSAGE = (
    "予定データのファイルを開けませんでした。ファイルは変更していません。\n"
    "ほかにカレンダーが起動していれば閉じてから、もう一度起動してください。"
    "新しい版のカレンダーで使ったデータの場合は、アプリを更新してください。\n"
    "詳しくはログを確認してください。\n{log_path}")
FOLDER_QUESTION = "保存先 {path} を開けません。\n［はい］既定の場所 {default} で開く／［いいえ］終了"
LOCATION_QUESTION = ("保存先の記録（location.json）を読めません。\n"
                     "［はい］既定の場所 {default} で開く／［いいえ］終了")
REWRITE_FAILED = "保存先の記録を書き換えられませんでした（今回は既定の場所で開きます）"
ICON_NAME = "app.ico"


class _Session:
    """main() が開いたものを覚えておき、最後にまとめて閉じる。"""

    def __init__(self) -> None:
        self.log_path: Path | None = None
        self.instance: SingleInstance | None = None
        self.root: tk.Tk | None = None
        self.conn = None
        self.tray: TrayIcon | None = None
        self.app: CalendarApp | None = None
        self.pump: CommandPump | None = None
        self._showing_error = False

    def error_text(self) -> str:
        if self.log_path is None:
            return ERROR_MESSAGE.split("\n", 1)[0]
        return ERROR_MESSAGE.format(log_path=self.log_path)

    def show_error(self, message: str) -> None:
        """エラーを知らせる。Tk で出せなければ Windows 標準の画面で、それも無理ならログだけ。
        表示中に重ねて出さない。"""
        if self._showing_error:
            return
        self._showing_error = True
        temp_root = None
        try:
            if self.root is None:
                temp_root = tk.Tk()
                temp_root.withdraw()
            messagebox.showerror(APP_TITLE, message)
        except Exception:
            log.exception("could not show the error dialog")
            try:
                native_error_box(APP_TITLE, message)
            except Exception:
                log.exception("could not show the native error box")
        finally:
            self._showing_error = False
            if temp_root is not None:
                try:
                    temp_root.destroy()
                except tk.TclError:
                    pass

    def report_tk_error(self, exc, val, tb) -> None:
        """Tk のコールバック内の例外（root.report_callback_exception）。"""
        log.error("unexpected error in Tk callback", exc_info=(exc, val, tb))
        self.show_error(self.error_text())

    def cleanup(self) -> None:
        """後片付け。各手順は独立に行い、失敗してもログに残して次へ進む。"""
        if self.pump is not None:
            _guarded("stop command pump", self.pump.stop)
        if self.app is not None:
            app = self.app
            # 通常終了なら保存済み（2回目は何もしない）。取得中でも待たずに終える（反映前なら無変更）
            if not _guarded("quit app", lambda: app.quit(wait_fetch=False)):
                _guarded("save settings", app.save_settings)
            self.conn = app.conn  # 復元で開き直していることがある
        if self.tray is not None:
            _guarded("stop tray", self.tray.stop)
        if self.conn is not None:
            _guarded("close database", self.conn.close)
        if self.root is not None:
            _guarded("destroy window", self._destroy_root)
        if self.instance is not None:
            _guarded("release single-instance lock", self.instance.release)

    def _destroy_root(self) -> None:
        try:
            exists = bool(self.root.winfo_exists())
        except tk.TclError:
            exists = False
        if exists:
            self.root.destroy()


def _guarded(what: str, func) -> bool:
    try:
        func()
        return True
    except Exception:
        log.exception("cleanup step failed: %s", what)
        return False


def _ask_restore(info: BackupInfo) -> bool:
    return messagebox.askyesno(
        APP_TITLE, RESTORE_QUESTION.format(when=f"{info.created:%Y/%m/%d %H:%M}"))


def _inform(message: str) -> None:
    messagebox.showinfo(APP_TITLE, message)


def _icon_path() -> Path | None:
    path = resource_path(ICON_NAME)
    return path if path.is_file() else None


def _apply_window_icon(root: tk.Tk, icon: Path | None) -> None:
    """窓（と子ウィンドウ）の既定アイコンを設定する。Windows 以外・失敗時は何もしない。"""
    if os.name != "nt" or icon is None:
        return
    try:
        root.iconbitmap(default=str(icon))
    except tk.TclError as exc:
        log.debug("could not set the window icon: %s", exc)


def _use_default(paths):
    """location.json を既定に書き換える。書けなくても今回は既定で開く（知らせる）。"""
    try:
        save_data_dir(paths.base, paths.base)
        log.info("data folder reset to the default: %s", paths.base)
    except OSError as exc:
        log.error("could not rewrite location.json: %s", exc)
        messagebox.showinfo(APP_TITLE, REWRITE_FAILED)
    return paths


def _choose_data_folder(s: _Session, paths):
    """使うデータフォルダの AppPaths。終了を選ばれたら None。黙って既定に切り替えない。"""
    try:
        data = load_data_dir(paths.base)
    except LocationUnreadable:
        if not messagebox.askyesno(APP_TITLE, LOCATION_QUESTION.format(default=paths.base)):
            log.info("user chose to exit")
            return None
        return _use_default(paths)
    if same_dir(data, paths.base):
        return paths
    # 外付けドライブなどの可能性があるので作らない。予定のファイルが無いのも開けない扱い
    if is_usable_dir(data) and (data / "calendar.db").is_file():
        log.info("data folder: %s", data)
        return app_paths(data=data)
    log.warning("data folder cannot be opened: %s", data)
    if not messagebox.askyesno(APP_TITLE, FOLDER_QUESTION.format(path=data, default=paths.base)):
        log.info("user chose to exit")
        return None
    return _use_default(paths)


def _run(s: _Session) -> int:
    enable_dpi_awareness()
    paths = app_paths()
    s.log_path = paths.log_dir / LOG_FILE
    setup_logging(paths.log_dir)
    log.info("start (version %s)", __version__)

    s.instance = SingleInstance()
    if not s.instance.acquire():
        log.info("another instance is running; asking it to show its window")
        s.instance.notify_existing()
        return 0

    s.root = tk.Tk()
    _apply_window_icon(s.root, _icon_path())
    s.root.withdraw()
    s.root.title(APP_TITLE)
    s.root.report_callback_exception = s.report_tk_error

    paths = _choose_data_folder(s, paths)
    if paths is None:
        return 0

    try:
        s.conn = open_with_recovery(paths, ask_restore=_ask_restore, inform=_inform)
    except DatabaseUnavailable as exc:
        log.error("database unavailable: %s", exc)
        s.show_error(UNAVAILABLE_MESSAGE.format(log_path=s.log_path))
        return 1

    try:
        created = daily_backup(s.conn, paths.backup_dir, datetime.now())
        if created is not None:
            log.info("daily backup created: %s", created.name)
    except Exception as exc:
        log.warning("daily backup failed: %s", exc)

    settings = load_settings(paths.settings)
    autostart = Autostart()
    autostart.refresh_path_if_enabled()

    commands: queue.Queue[str] = queue.Queue()
    s.tray = TrayIcon(on_command=commands.put, icon_path=_icon_path())
    tray_ok = s.tray.start()
    if not tray_ok:
        log.info("tray icon is not available; closing the window quits")

    root = s.root
    services = AppServices(paths=paths, autostart=autostart, tray_available=tray_ok,
                           monitors=lambda: get_monitors(root),
                           tray_checks=s.tray.set_checks, bring_to_front=bring_to_front)
    s.app = CalendarApp(root, s.conn, settings, services)
    s.pump = CommandPump(root, commands, s.app.handle_command)
    root.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    """アプリを起動し、終了コードを返す（0: 正常・既に起動中、1: エラー）。argv は未使用。"""
    s = _Session()
    code = 1
    try:
        code = _run(s)
    except Exception:
        log.exception("unexpected error")
        s.show_error(s.error_text())
        code = 1
    finally:
        s.cleanup()
        log.info("exit (code %d)", code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
