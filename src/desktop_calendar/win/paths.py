"""保存先とリソースのパス解決。

基準フォルダ（base）: settings.json・logs・location.json を置く（固定）。
データフォルダ（data）: calendar.db・backup・google_ical.bin・icloud_ical.bin を置く（設定で変更できる。既定は base）。
"""
from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

LOCATION_FILE = "location.json"


@dataclass(frozen=True)
class AppPaths:
    base: Path
    data: Path
    db: Path
    settings: Path
    google_ical: Path
    icloud_ical: Path
    backup_dir: Path
    log_dir: Path
    location: Path

    @classmethod
    def for_dirs(cls, base: Path, data: Path | None = None) -> "AppPaths":
        base = Path(base)
        data = base if data is None else Path(data)
        return cls(base=base, data=data, db=data / "calendar.db",
                   settings=base / "settings.json",
                   google_ical=data / "google_ical.bin",
                   icloud_ical=data / "icloud_ical.bin",
                   backup_dir=data / "backup", log_dir=base / "logs",
                   location=base / LOCATION_FILE)

    @property
    def is_default(self) -> bool:
        return same_dir(self.base, self.data)


def same_dir(a: Path, b: Path) -> bool:
    def norm(p: Path) -> str:
        return os.path.normcase(os.path.abspath(p))
    return norm(a) == norm(b)


def _data_root() -> Path:
    env = os.environ.get("DESKTOP_CALENDAR_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "DesktopCalendar"
    return Path.home() / ".local" / "share" / "DesktopCalendar"


class LocationUnreadable(Exception):
    """location.json があるのに読めない・壊れている。"""


def load_data_dir(base: Path) -> Path:
    """location.json のデータフォルダ。無ければ base。読めない・壊れていれば LocationUnreadable。"""
    path = Path(base) / LOCATION_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Path(base)
    except (OSError, UnicodeDecodeError) as exc:
        log.warning("could not read %s: %s", LOCATION_FILE, exc)
        raise LocationUnreadable() from exc
    try:
        value = json.loads(text)["data_dir"]
        if not isinstance(value, str) or not os.path.isabs(value):
            raise ValueError("data_dir must be an absolute path")
    except (ValueError, KeyError, TypeError) as exc:
        log.warning("broken %s: %s", LOCATION_FILE, type(exc).__name__)
        raise LocationUnreadable() from exc
    return Path(value)


def save_data_dir(base: Path, data: Path) -> None:
    """location.json を一時ファイル経由で置き換える。"""
    path = Path(base) / LOCATION_FILE
    tmp = path.with_name(path.name + ".tmp")
    text = json.dumps({"data_dir": str(Path(data).absolute())}, ensure_ascii=False)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def app_paths(create: bool = True, data: Path | None = None) -> AppPaths:
    """data を省くと既定（基準フォルダ）。指定したデータフォルダ自体は作らない（外付けなど）。"""
    paths = AppPaths.for_dirs(_data_root(), data)
    if create:
        for d in (paths.base, paths.log_dir):
            d.mkdir(parents=True, exist_ok=True)
        if paths.is_default:
            paths.backup_dir.mkdir(parents=True, exist_ok=True)
        else:
            paths.backup_dir.mkdir(exist_ok=True)
    return paths


def resource_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "assets" / name  # type: ignore[attr-defined]
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "assets" / name
