"""バックアップの作成・世代管理・復元。"""
from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from desktop_calendar.core.database import (
    DatabaseCorrupt, connect)

log = logging.getLogger(__name__)

BACKUP_KEEP = 7

FETCH_BACKUP_KEEP = 3


def _name_re(prefix: str) -> re.Pattern:
    return re.compile(rf"^{re.escape(prefix)}_(\d{{8}})_(\d{{6}})(?:_(\d+))?\.db$")


@dataclass(frozen=True)
class BackupInfo:
    path: Path
    created: datetime


def unique_backup_path(directory: Path, prefix: str, now: datetime) -> Path:
    """<prefix>_日時.db の、まだ無い名前（移行前バックアップなどで使う）。"""
    return _unique_path(directory, prefix, now)


def _unique_path(directory: Path, prefix: str, now: datetime) -> Path:
    base = f"{prefix}_{now:%Y%m%d_%H%M%S}"
    candidate = directory / f"{base}.db"
    n = 0
    while candidate.exists():
        n += 1
        candidate = directory / f"{base}_{n}.db"
    return candidate


def _snapshot(conn: sqlite3.Connection, backup_dir: Path, now: datetime,
              prefix: str) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = _unique_path(backup_dir, prefix, now)
    part = target.with_name(target.name + ".part")  # <prefix>_*.db に一致しない
    dest = sqlite3.connect(part)
    try:
        conn.backup(dest)
    except BaseException:
        dest.close()
        part.unlink(missing_ok=True)
        raise
    dest.close()
    os.replace(part, target)
    return target


def create_backup(conn: sqlite3.Connection, backup_dir: Path, now: datetime) -> Path:
    target = _snapshot(conn, backup_dir, now, "calendar")
    rotate(backup_dir, protect=target)
    return target


def create_fetch_backup(conn: sqlite3.Connection, backup_dir: Path,
                        now: datetime) -> Path:
    """iCal 反映前の退避。before_fetch_* だけを新しい3つ残す。"""
    target = _snapshot(conn, backup_dir, now, "before_fetch")
    rotate(backup_dir, FETCH_BACKUP_KEEP, protect=target, prefix="before_fetch")
    return target


def list_backups(backup_dir: Path, prefix: str = "calendar") -> list[BackupInfo]:
    """<prefix>_*.db を新しい順に返す（名前から日時を読めないものは無視）。"""
    if not backup_dir.is_dir():
        return []
    found = []
    name_re = _name_re(prefix)
    for p in backup_dir.glob(f"{prefix}_*.db"):
        m = name_re.match(p.name)
        if not m:
            continue
        try:
            created = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        except ValueError:
            continue
        found.append((created, int(m.group(3) or 0), BackupInfo(p, created)))
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return [t[2] for t in found]


def rotate(backup_dir: Path, keep: int = BACKUP_KEEP,
           protect: Path | None = None, prefix: str = "calendar") -> list[Path]:
    removed = []
    for info in list_backups(backup_dir, prefix)[keep:]:
        if info.path == protect:
            continue
        try:
            info.path.unlink()
        except OSError as exc:
            log.warning("could not delete old backup %s: %s", info.path.name, exc)
            continue
        removed.append(info.path)
    return removed


def daily_backup(conn: sqlite3.Connection, backup_dir: Path, now: datetime) -> Path | None:
    if any(b.created.date() == now.date() for b in list_backups(backup_dir)):
        return None
    return create_backup(conn, backup_dir, now)


def _require_existing_schema(path: Path) -> None:
    """connect() は空ファイルを初期化してしまうので、先に読み取り専用で確認する。"""
    if path.stat().st_size == 0:
        raise DatabaseCorrupt("backup is empty")
    try:
        # as_uri() は # % ? などを百分率符号化する（そのまま埋め込むと別のファイル名になる）
        ro = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            version = ro.execute("PRAGMA user_version").fetchone()[0]
            has_events = ro.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='events'"
            ).fetchone()
        finally:
            ro.close()
    except sqlite3.Error as exc:
        raise DatabaseCorrupt(str(exc)) from exc
    if version == 0 or not has_events:
        raise DatabaseCorrupt("backup has no calendar schema")


def restore_backup(backup: Path, db_path: Path, backup_dir: Path,
                   now: datetime) -> Path | None:
    """backup で db_path を置き換える。呼び出し側が接続を閉じてから呼ぶ。

    backup は一時コピーで検証する（原本は変更しない）。不正なら DatabaseError
    を送出し、現 DB は無変更。戻り値は復元前 DB の退避先（現 DB が無ければ None）。
    """
    # 置き換えの後で一時フォルダを消せなくても（ウイルス対策の掴みなど）復元は済んでいる
    with tempfile.TemporaryDirectory(dir=db_path.parent, ignore_cleanup_errors=True) as tmp:
        checked = Path(tmp) / "checked.db"
        shutil.copy2(backup, checked)
        _require_existing_schema(checked)
        connect(checked).close()  # DatabaseError ならここで中断
        saved = None
        if db_path.exists():
            backup_dir.mkdir(parents=True, exist_ok=True)
            saved = _unique_path(backup_dir, "before_restore", now)
            try:
                shutil.copy2(db_path, saved)
            except BaseException:
                saved.unlink(missing_ok=True)
                raise
        os.replace(checked, db_path)
    return saved
