"""Google・iCloud から取り込んだ予定の詳細（見るだけのモーダル）。"""
from __future__ import annotations

import tkinter as tk
from datetime import date

from desktop_calendar.core.formatting import WEEKDAYS_JA
from desktop_calendar.core.repository import Event
from desktop_calendar.ical.sources import by_origin
from desktop_calendar.ui import theme
from desktop_calendar.win import monitors

NOTICE = "この予定は Google カレンダーで編集してください"


def _day(d: date) -> str:
    return f"{d:%Y/%m/%d}（{WEEKDAYS_JA[d.weekday()]}）"


def date_text(ev: Event) -> str:
    if ev.end_date and ev.end_date != ev.event_date:
        return f"{_day(ev.event_date)}〜 {_day(ev.end_date)}"
    return _day(ev.event_date)


def time_text(ev: Event) -> str:
    if not ev.start_time:
        return "終日"
    return f"{ev.start_time} 〜 {ev.end_time}" if ev.end_time else ev.start_time


class DetailDialog(tk.Toplevel):
    def __init__(self, master, ev: Event):
        super().__init__(master, bg=theme.BG)
        self.title("予定の詳細")
        self.transient(master)
        self.resizable(False, False)
        f = theme.fonts(self)
        self._fonts = f  # Font の参照を保持（手放すとウィジェットのフォントが消える）
        s = theme.ui_scale(self)
        body = tk.Frame(self, bg=theme.BG, padx=theme.scaled(14, s), pady=theme.scaled(12, s))
        body.pack(fill="both")

        def label(text, font, fg=theme.INK, pady=(0, theme.scaled(6, s))):
            tk.Label(body, text=text, bg=theme.BG, fg=fg, font=font, anchor="w",
                     justify="left", wraplength=theme.scaled(360, s)).pack(fill="x", pady=pady)

        label(ev.title, f["day_bold"])
        label(date_text(ev), f["day"], pady=0)
        label(time_text(ev), f["day"])
        memo = tk.Text(body, font=f["day"], width=40, height=5, wrap="word")
        memo.insert("1.0", ev.memo)
        memo.configure(state="disabled")
        memo.pack(fill="x", pady=(0, theme.scaled(6, s)))
        source = by_origin(ev.origin)
        label(source.detail_notice if source else NOTICE, f["small"], fg=theme.DOT)
        close = tk.Button(body, text="閉じる", font=f["day"], width=10, command=self.destroy)
        close.pack(side="right")
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()
        close.focus_set()
        x, y = monitors.dialog_origin(master, self.winfo_reqwidth(), self.winfo_reqheight())
        self.geometry(f"+{x}+{y}")


def show_detail(master, ev: Event) -> None:
    dialog = DetailDialog(master, ev)
    dialog.wait_visibility()
    try:
        dialog.grab_set()
    except tk.TclError:
        pass
    master.wait_window(dialog)
