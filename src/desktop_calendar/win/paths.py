"""保存先とリソースのパス解決。"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppPaths:
    root: Path
    db: Path
    settings: Path
    google_ical: Path
    backup_dir: Path
    log_dir: Path


def _data_root() -> Path:
    env = os.environ.get("DESKTOP_CALENDAR_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "DesktopCalendar"
    return Path.home() / ".local" / "share" / "DesktopCalendar"


def app_paths(create: bool = True) -> AppPaths:
    root = _data_root()
    paths = AppPaths(root=root, db=root / "calendar.db",
                     settings=root / "settings.json",
                     google_ical=root / "google_ical.bin",
                     backup_dir=root / "backup", log_dir=root / "logs")
    if create:
        for d in (paths.root, paths.backup_dir, paths.log_dir):
            d.mkdir(parents=True, exist_ok=True)
    return paths


def resource_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "assets" / name  # type: ignore[attr-defined]
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / "assets" / name
