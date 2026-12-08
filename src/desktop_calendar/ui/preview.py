"""見た目確認用プレビュー: 一時フォルダの DB でアプリ本体（CalendarApp）を起動する。

`python -m desktop_calendar.ui.preview`。実データ・実設定には触れない。
"""
from __future__ import annotations

import tempfile
import tkinter as tk
from datetime import date
from pathlib import Path

from desktop_calendar.app import AppServices, CalendarApp
from desktop_calendar.core import database
from desktop_calendar.core.repository import EventRepository
from desktop_calendar.core.settings import Settings
from desktop_calendar.win.paths import AppPaths

D = date
SAMPLE: list[tuple[date, str | None, str]] = [
    (D(2026, 12, 3), "10:00", "定例会議"),
    (D(2026, 12, 7), "09:00", "設備点検"),
    (D(2026, 12, 7), "14:00", "棚卸準備"),
    (D(2026, 12, 10), None, "健康診断"),
    (D(2026, 12, 15), "17:00", "部品発注締切"),
    (D(2026, 12, 18), "18:30", "忘年会"),
    (D(2026, 12, 22), "13:00", "品質会議"),
    (D(2026, 12, 22), "15:00", "来客対応"),
    (D(2026, 12, 22), "16:30", "日報確認"),
    (D(2026, 12, 28), None, "仕事納め"),
]


class _NoAutostart:
    def is_enabled(self) -> bool:
        return False

    def set_enabled(self, on: bool) -> None:
        pass


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        paths = AppPaths(root=base, db=base / "calendar.db", settings=base / "settings.json",
                         google_ical=base / "google_ical.bin",
                         backup_dir=base / "backup", log_dir=base / "logs")
        paths.backup_dir.mkdir()
        paths.log_dir.mkdir()
        conn = database.connect(paths.db)
        app = None
        try:
            repo = EventRepository(conn)
            for d, start, title in SAMPLE:
                repo.add(title, d, start)
            root = tk.Tk()
            app = CalendarApp(root, conn, Settings(), AppServices(paths, _NoAutostart()),
                              today=lambda: date(2026, 12, 7))  # 再現性のため固定
            root.mainloop()
        finally:
            if app is not None:
                app.conn.close()  # 復元で接続が差し替わっていることがある
            conn.close()


if __name__ == "__main__":
    main()
