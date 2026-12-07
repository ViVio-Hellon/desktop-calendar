"""バックアップの作成・世代管理・復元。"""
from __future__ import annotations

import os
import re
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from desktop_calendar.core.database import connect

BACKUP_KEEP = 7

_NAME_RE = re.compile(r"^calendar_(\d{8})_(\d{6})(?:_(\d+))?\.db$")


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    created: datetime


def _unique_path(directory: Path, prefix: str, now: datetime) -> Path:
    base = f"{prefix}_{now:%Y%m%d_%H%M%S}"
    candidate = directory / f"{base}.db"
    n = 0
    while candidate.exists():
        n += 1
        candidate = directory / f"{base}_{n}.db"
    return candidate


def create_backup(conn: sqlite3.Connection, backup_dir: Path, now: datetime) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = _unique_path(backup_dir, "calendar", now)
    dest = sqlite3.connect(target)
    try:
        conn.backup(dest)
    except BaseException:
        dest.close()
        target.unlink(missing_ok=True)
        raise
    dest.close()
    rotate(backup_dir)
    return target


def list_backups(backup_dir: Path) -> list[BackupInfo]:
    """calendar_*.db を新しい順に返す（名前から日時を読めないものは無視）。"""
    if not backup_dir.is_dir():
        return []
    found = []
    for p in backup_dir.glob("calendar_*.db"):
        m = _NAME_RE.match(p.name)
        if not m:
            continue
        try:
            created = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        except ValueError:
            continue
        found.append((created, int(m.group(3) or 0), BackupInfo(p, created)))
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [t[2] for t in found]


def rotate(backup_dir: Path, keep: int = BACKUP_KEEP) -> list[Path]:
    removed = []
    for info in list_backups(backup_dir)[keep:]:
        info.path.unlink()
        removed.append(info.path)
    return removed


def daily_backup(conn: sqlite3.Connection, backup_dir: Path, now: datetime) -> Path | None:
    if any(b.created.date() == now.date() for b in list_backups(backup_dir)):
        return None
    return create_backup(conn, backup_dir, now)


def restore_backup(backup: Path, db_path: Path, backup_dir: Path,
                   now: datetime) -> Path | None:
    """backup で db_path を置き換える。呼び出し側が接続を閉じてから呼ぶ。

    backup は一時コピーで検証する（原本は変更しない）。不正なら DatabaseError
    を送出し、現 DB は無変更。戻り値は復元前 DB の退避先（現 DB が無ければ None）。
    """
    with tempfile.TemporaryDirectory(dir=db_path.parent) as tmp:
        checked = Path(tmp) / "checked.db"
        shutil.copy2(backup, checked)
        connect(checked).close()  # DatabaseError ならここで中断
        saved = None
        if db_path.exists():
            backup_dir.mkdir(parents=True, exist_ok=True)
            saved = _unique_path(backup_dir, "before_restore", now)
            shutil.copy2(db_path, saved)
        os.replace(checked, db_path)
    return saved
