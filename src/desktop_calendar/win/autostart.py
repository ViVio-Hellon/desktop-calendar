"""Windows 起動時の自動起動（HKCU の Run キー）。状態はレジストリを正とする。"""
from __future__ import annotations

import logging
import ntpath
import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "DesktopCalendar"

log = logging.getLogger(__name__)


def build_command(frozen: bool, executable: str, script: str | None) -> str:
    """Run キーに書く命令文字列。ソース実行時は python.exe を pythonw.exe に替える。"""
    if frozen:
        return f'"{executable}"'
    if script is None:
        raise ValueError("script is required when not frozen")
    head, tail = ntpath.split(executable)
    if tail.lower() == "python.exe":
        executable = ntpath.join(head, "pythonw.exe")
    return f'"{executable}" "{script}"'


def _current_command() -> str:
    frozen = bool(getattr(sys, "frozen", False))
    script = None if frozen else str(Path(__file__).resolve().parents[3] / "run.pyw")
    return build_command(frozen, sys.executable, script)


class Autostart:
    def __init__(self, *, value_name: str = VALUE_NAME) -> None:
        # 値の名前はテストで実アプリと重ならないよう差し替えられる（既定は実アプリの名前）
        self.value_name = value_name

    def is_enabled(self) -> bool:
        """値があれば有効。読めないとき（FileNotFoundError 以外）は OSError を出す。"""
        if sys.platform != "win32":
            return False
        return self._read() is not None

    def set_enabled(self, on: bool) -> None:
        """有効化・無効化する。失敗時は OSError をそのまま出す。"""
        if sys.platform != "win32":
            return
        import winreg
        if on:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                    winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, self.value_name, 0, winreg.REG_SZ, _current_command())
            return
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, self.value_name)
        except FileNotFoundError:
            pass  # 既に無効

    def refresh_path_if_enabled(self) -> None:
        """有効で、登録済みの命令が現在の実行場所と違えば書き換える（EXE を移動したとき）。"""
        if sys.platform != "win32":
            return
        try:
            current = self._read()
            if current is not None and current != _current_command():
                self.set_enabled(True)
                log.info("autostart command updated")
        except OSError:
            log.warning("could not refresh autostart command", exc_info=True)

    def _read(self) -> str | None:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_QUERY_VALUE) as key:
                value, _type = winreg.QueryValueEx(key, self.value_name)
        except FileNotFoundError:
            return None
        return value if isinstance(value, str) else str(value)
