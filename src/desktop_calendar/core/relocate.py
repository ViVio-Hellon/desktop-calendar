"""データフォルダ（calendar.db・backup・google_ical.bin）の移動。元の場所のファイルは消さない。"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from desktop_calendar.core.database import DatabaseError, connect
from desktop_calendar.win.paths import AppPaths, same_dir, save_data_dir

log = logging.getLogger(__name__)

REJECT_SAME = "今の保存先と同じフォルダです。"
REJECT_BACKUP = "バックアップのフォルダの中は選べません。"
REJECT_UNWRITABLE = "このフォルダには書き込めません。別のフォルダを選んでください。"


class RelocateFailed(Exception):
    """移動できなかった（新しいフォルダの作りかけは消し、元の保存先のまま）。"""


def is_usable_dir(path: Path) -> bool:
    """フォルダがあり、一時ファイルを作って消せれば True。フォルダは作らない。"""
    try:
        if not Path(path).is_dir():
            return False
        fd, name = tempfile.mkstemp(prefix=".write_test_", dir=path)
        os.close(fd)
        os.unlink(name)
        return True
    except OSError:
        return False


def _inside(child: Path, parent: Path) -> bool:
    try:
        return Path(os.path.realpath(child)).is_relative_to(os.path.realpath(parent))
    except OSError:
        return False


def rejection(paths: AppPaths, target: Path) -> str | None:
    """選べないフォルダなら理由の文言、選べれば None。"""
    if same_dir(paths.data, target) or same_dir(os.path.realpath(paths.data),
                                                  os.path.realpath(target)):
        return REJECT_SAME
    if _inside(target, paths.backup_dir):
        return REJECT_BACKUP
    if not is_usable_dir(target):
        return REJECT_UNWRITABLE
    return None


def has_calendar(target: Path) -> bool:
    return (Path(target) / "calendar.db").exists()


def _integrity_ok(db: Path) -> bool:
    c = sqlite3.connect(db)
    try:
        row = c.execute("PRAGMA integrity_check").fetchone()
        return bool(row) and row[0] == "ok"
    finally:
        c.close()


def relocate(conn: sqlite3.Connection, paths: AppPaths, target: Path, *,
             copy: bool, replace_existing: bool = False,
             now: datetime | None = None) -> AppPaths:
    """target へ移し、location.json を書いて新しい AppPaths を返す。接続は閉じない。

    replace_existing=True は target の calendar.db を backup\calendar_replaced_日時.db へ
    改名してから移す（消さない。失敗したら元へ戻す）。
    copy=False は target にある calendar.db をそのまま使う（開けるか確かめるだけ）。
    失敗は RelocateFailed。このとき target に作ったものは消し、location.json は変えない。
    """
    new = AppPaths.for_dirs(paths.base, Path(target).absolute())
    created: list[Path] = []  # 作った順。失敗したら逆順に消す
    moved_aside: Path | None = None

    def track(p: Path) -> Path:
        if not p.exists():
            created.append(p)
        return p

    log.info("relocating data from %s to %s (copy=%s)", paths.data, new.data, copy)
    try:
        if copy and replace_existing and new.db.exists():
            if not new.backup_dir.exists():
                track(new.backup_dir).mkdir()
            stamp = f"{now or datetime.now():%Y%m%d_%H%M%S}"
            aside = new.backup_dir / f"calendar_replaced_{stamp}.db"
            n = 0
            while aside.exists():
                n += 1
                aside = new.backup_dir / f"calendar_replaced_{stamp}_{n}.db"
            os.replace(new.db, aside)
            moved_aside = aside
            log.info("moved the existing database aside to %s", aside)
        if copy:
            tmp = track(new.data / "calendar.db.tmp")
            dest = sqlite3.connect(tmp)
            try:
                conn.backup(dest)
            finally:
                dest.close()
            if not _integrity_ok(tmp):
                raise DatabaseError("integrity_check failed on the copy")
            if paths.backup_dir.is_dir():
                sources = sorted(f for f in paths.backup_dir.iterdir() if f.is_file())
                if sources:
                    if not new.backup_dir.exists():
                        track(new.backup_dir).mkdir()
                    for f in sources:
                        out = new.backup_dir / f.name
                        if not out.exists():  # 同じ名前の既存ファイルは上書きしない
                            shutil.copy2(f, track(out))
            if paths.google_ical.is_file():
                url_tmp = track(new.data / "google_ical.bin.tmp")
                shutil.copy2(paths.google_ical, url_tmp)
            track(new.db)
            os.replace(tmp, new.db)
            created.remove(tmp)
            if paths.google_ical.is_file():
                track(new.google_ical)
                os.replace(url_tmp, new.google_ical)
                created.remove(url_tmp)
        else:
            connect(new.db).close()  # 壊れている・新しい版なら DatabaseError
        save_data_dir(paths.base, new.data)
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        log.warning("relocation to %s failed: %s", new.data, exc)
        for p in reversed(created):
            try:
                if p.is_dir():
                    p.rmdir()
                else:
                    p.unlink(missing_ok=True)
            except OSError as e:
                log.warning("could not remove %s: %s", p, e)
        if moved_aside is not None:
            try:
                os.replace(moved_aside, new.db)
                if new.backup_dir in created:
                    new.backup_dir.rmdir()
            except OSError as e:
                log.warning("could not put back %s: %s", moved_aside, e)
        raise RelocateFailed(str(exc)) from exc
    log.info("data folder is now %s", new.data)
    return new
