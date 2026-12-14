"""データフォルダ（calendar.db・backup・google_ical.bin・icloud_ical.bin）の移動。元の場所のファイルは消さない。"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path

from desktop_calendar.core.database import DatabaseError, connect
from desktop_calendar.ical.sources import SOURCES, url_path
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


def _aside_name(directory: Path, stem: str, suffix: str, now: datetime) -> Path:
    base = f"{stem}_{now:%Y%m%d_%H%M%S}"
    out = directory / f"{base}{suffix}"
    n = 0
    while out.exists():
        n += 1
        out = directory / f"{base}_{n}{suffix}"
    return out


def relocate(conn: sqlite3.Connection, paths: AppPaths, target: Path, *,
             copy: bool, replace_existing: bool = False,
             now: datetime | None = None) -> AppPaths:
    """target へ移し、location.json を書いて新しい AppPaths を返す。接続は閉じない。

    copy=True: 今の予定を写す。replace_existing=True なら target の calendar.db を
    backup\calendar_replaced_日時.db へ改名してから写す。target の google_ical.bin・
    icloud_ical.bin は backup\google_ical_replaced_日時.bin などへ改名してから置き換える
    （どれも消さない）。
    copy=False: target の calendar.db をそのまま使う（開けるか確かめる）。URL が target に
    無ければ写し、バックアップは target に無いものだけ写す。
    失敗は RelocateFailed。改名したものを元へ戻し、作ったものを消す。location.json は変えない。
    """
    new = AppPaths.for_dirs(paths.base, Path(target).absolute())
    stamp_time = now or datetime.now()
    created: list[Path] = []          # 作った順（失敗したら逆順に消す）
    asides: list[tuple[Path, Path]] = []  # (改名後, 元の名前)

    def track(p: Path) -> Path:
        if not p.exists():
            created.append(p)
        return p

    def ensure_backup_dir() -> None:
        if not new.backup_dir.exists():
            track(new.backup_dir).mkdir()

    def move_aside(original: Path, stem: str, suffix: str) -> None:
        ensure_backup_dir()
        aside = _aside_name(new.backup_dir, stem, suffix, stamp_time)
        os.replace(original, aside)
        asides.append((aside, original))
        log.info("moved %s aside to %s", original, aside)

    def copy_backups() -> None:
        if not paths.backup_dir.is_dir():
            return
        sources = sorted(f for f in paths.backup_dir.iterdir() if f.is_file())
        if not sources:
            return
        ensure_backup_dir()
        for f in sources:
            out = new.backup_dir / f.name
            if not out.exists():  # 同じ名前の既存ファイルは上書きしない
                shutil.copy2(f, track(out))

    log.info("relocating data from %s to %s (copy=%s)", paths.data, new.data, copy)
    try:
        # 取り込み元ごとの URL ファイル: (元, 先, 一時, 改名の頭)
        urls = [(url_path(paths, src), url_path(new, src),
                 new.data / (src.url_file + ".tmp"), Path(src.url_file).stem + "_replaced")
                for src in SOURCES]
        if copy:
            tmp = new.data / "calendar.db.tmp"
            for leftover in [tmp] + [u[2] for u in urls]:
                if leftover.exists():  # 誰かのファイルかもしれないので触らない
                    raise OSError(f"{leftover} already exists")
            urls = [u for u in urls if u[0].is_file()]
            if replace_existing and new.db.exists():
                move_aside(new.db, "calendar_replaced", ".db")
            if new.db.exists():
                raise OSError(f"{new.db} already exists")
            track(tmp)
            dest = sqlite3.connect(tmp)
            try:
                conn.backup(dest)
            finally:
                dest.close()
            if not _integrity_ok(tmp):
                raise DatabaseError("integrity_check failed on the copy")
            copy_backups()
            for src, _dst, url_tmp, _stem in urls:
                shutil.copy2(src, track(url_tmp))
            track(new.db)
            os.replace(tmp, new.db)
            created.remove(tmp)
            for _src, dst, url_tmp, stem in urls:
                if dst.exists():
                    move_aside(dst, stem, ".bin")
                track(dst)
                os.replace(url_tmp, dst)
                created.remove(url_tmp)
        else:
            connect(new.db).close()  # 壊れている・新しい版なら DatabaseError
            copy_backups()
            for src, dst, _tmp, _stem in urls:
                if src.is_file() and not dst.exists():
                    shutil.copy2(src, track(dst))
        save_data_dir(paths.base, new.data)
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        log.warning("relocation to %s failed: %s", new.data, exc)
        _undo(created, asides)
        raise RelocateFailed(str(exc)) from exc
    log.info("data folder is now %s", new.data)
    return new


def _undo(created: list[Path], asides: list[tuple[Path, Path]]) -> None:
    """作ったファイルを消し、改名したものを元へ戻し、最後に作ったフォルダ（空）を消す。"""
    dirs = [p for p in created if p.is_dir()]
    for p in reversed(created):
        if p in dirs:
            continue
        try:
            p.unlink(missing_ok=True)
        except OSError as e:
            log.warning("could not remove %s: %s", p, e)
    for aside, original in reversed(asides):
        try:
            os.replace(aside, original)
        except OSError as e:
            log.warning("could not put back %s: %s", aside, e)
    for d in reversed(dirs):
        try:
            d.rmdir()
        except OSError as e:
            log.warning("could not remove %s: %s", d, e)
