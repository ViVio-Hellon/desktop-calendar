"""見た目確認用プレビュー（ダミーデータ・DBなし）。Task 9 で置き換える。"""
from __future__ import annotations

import tkinter as tk
from datetime import date

from desktop_calendar.core.calendar_grid import month_holidays, shift_month
from desktop_calendar.ui import theme
from desktop_calendar.ui.calendar_view import CalendarView
from desktop_calendar.ui.day_panel import DayPanel

D = date
SAMPLE: dict[date, list[tuple[int, str | None, str]]] = {
    D(2026, 12, 3): [(1, "10:00", "定例会議")],
    D(2026, 12, 7): [(2, "09:00", "設備点検"), (3, "14:00", "棚卸準備")],
    D(2026, 12, 10): [(4, None, "健康診断")],
    D(2026, 12, 15): [(5, "17:00", "部品発注締切")],
    D(2026, 12, 18): [(6, "18:30", "忘年会")],
    D(2026, 12, 22): [(7, "13:00", "品質会議"), (8, "15:00", "来客対応"), (9, "16:30", "日報確認")],
    D(2026, 12, 28): [(10, None, "仕事納め")],
}


def main() -> None:
    root = tk.Tk()
    root.title("カレンダー")
    root.geometry("260x430")
    root.minsize(220, 360)
    root.configure(bg=theme.BG)
    today = date(2026, 12, 7)  # 再現性のため固定
    state = {"y": 2026, "m": 12, "sel": date(2026, 12, 7)}

    def refresh() -> None:
        hol = month_holidays(state["y"], state["m"])
        view.show(state["y"], state["m"], selected=state["sel"], today=today,
                  marked=set(SAMPLE), holidays=hol)
        panel.show(state["sel"], hol.get(state["sel"], ""), SAMPLE.get(state["sel"], []))

    def shift(delta: int) -> None:
        state["y"], state["m"] = shift_month(state["y"], state["m"], delta)
        refresh()

    def select(d: date) -> None:
        state["sel"] = d
        state["y"], state["m"] = d.year, d.month
        refresh()

    def go_today() -> None:
        select(today)

    view = CalendarView(root, on_shift=shift, on_today=go_today,
                        on_select=select, on_activate=lambda d: None)
    panel = DayPanel(root, on_add=lambda: None, on_edit=lambda i: None, on_delete=lambda i: None)
    root.grid_columnconfigure(0, weight=1)
    root.grid_rowconfigure(0, weight=6, minsize=200)
    root.grid_rowconfigure(1, weight=4, minsize=110)
    view.grid(row=0, column=0, sticky="nsew")
    panel.grid(row=1, column=0, sticky="nsew")
    refresh()
    root.mainloop()


if __name__ == "__main__":
    main()
