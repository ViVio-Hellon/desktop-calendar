"""月カレンダー（案B）: ヘッダー（◀ 月見出し ▶ 今日）＋ Canvas の6x7格子。"""
from __future__ import annotations

import tkinter as tk
from datetime import date
from tkinter import ttk
from typing import Callable

from desktop_calendar.core.calendar_grid import can_shift, day_tone, month_grid
from desktop_calendar.core.formatting import month_title
from desktop_calendar.ui import theme

_WEEK_HEAD = ("日", "月", "火", "水", "木", "金", "土")
# 以下は 100%（96 dpi）のときの画素数。表示倍率を掛けて使う
_HEAD_H = 20          # 曜日行の高さ(px)
_DOT_D = 5            # 予定の点の直径
_TODAY_MAX = 24       # 今日の丸の直径上限
_NUM_UP = 3           # 日付の数字をセルの中心から上げる量
_DOT_GAP = 14         # 数字の中心から予定の点の中心まで


class CalendarView(tk.Frame):
    def __init__(self, master, *, on_shift: Callable[[int], None],
                 on_today: Callable[[], None], on_select: Callable[[date], None],
                 on_activate: Callable[[date], None]):
        super().__init__(master, bg=theme.BG)
        self._on_select = on_select
        self._on_activate = on_activate
        self._fonts = theme.fonts(self)
        s = theme.ui_scale(self)
        self._head_h = theme.scaled(_HEAD_H, s)
        self._dot_d = _DOT_D * s
        self._today_max = _TODAY_MAX * s
        self._num_up = _NUM_UP * s
        self._dot_gap = _DOT_GAP * s
        self._edge = s  # 点とセル下端の間
        self._state: dict | None = None
        self._cells: list[list] = []
        # 1回目のクリックで押した日付。選択で月が変わると格子が描き直されるため、
        # ダブルクリックは座標ではなくこれを使う
        self._clicked: date | None = None

        head = tk.Frame(self, bg=theme.BG)
        head.pack(fill="x", padx=4, pady=(4, 2))
        self.prev_btn = ttk.Button(head, text="◀", width=3, command=lambda: on_shift(-1))
        self.next_btn = ttk.Button(head, text="▶", width=3, command=lambda: on_shift(1))
        self.today_btn = ttk.Button(head, text="今日", width=5, command=on_today)
        self.title_label = tk.Label(head, bg=theme.BG, fg=theme.INK, font=self._fonts["title"])
        self.prev_btn.pack(side="left")
        self.title_label.pack(side="left", expand=True)
        self.today_btn.pack(side="right")
        self.next_btn.pack(side="right", padx=(0, 2))

        self.canvas = tk.Canvas(self, bg=theme.BG, highlightthickness=0, width=1, height=1)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._redraw())
        self.canvas.bind("<Button-1>", self._click)
        self.canvas.bind("<Double-1>", self._double)

    # --- 公開 ---
    def show(self, year: int, month: int, *, selected: date, today: date,
             marked: set[date], holidays: dict[date, str]) -> None:
        self._cells = month_grid(year, month)
        self._state = dict(year=year, month=month, selected=selected, today=today,
                           marked=marked, holidays=holidays)
        self.title_label.configure(text=month_title(year, month))
        self.prev_btn.state(["!disabled" if can_shift(year, month, -1) else "disabled"])
        self.next_btn.state(["!disabled" if can_shift(year, month, 1) else "disabled"])
        self._redraw()

    def cell_center(self, d: date) -> tuple[int, int] | None:
        for r, row in enumerate(self._cells):
            for c, cell in enumerate(row):
                if cell.date == d:
                    x0, y0, x1, y1 = self._cell_box(r, c)
                    return int((x0 + x1) / 2), int((y0 + y1) / 2)
        return None

    # --- 幾何（描画とヒットテストで共用） ---
    def _cell_box(self, r: int, c: int) -> tuple[float, float, float, float]:
        w = max(self.canvas.winfo_width(), 1)
        h = max(self.canvas.winfo_height(), 1)
        cw = w / 7
        hh = self._head_h
        ch = (h - hh) / 6
        return c * cw, hh + r * ch, (c + 1) * cw, hh + (r + 1) * ch

    def _date_at(self, x: int, y: int) -> date | None:
        for r, row in enumerate(self._cells):
            for c, cell in enumerate(row):
                x0, y0, x1, y1 = self._cell_box(r, c)
                if x0 <= x < x1 and y0 <= y < y1:
                    return cell.date
        return None

    def _click(self, e) -> None:
        d = self._date_at(e.x, e.y)
        self._clicked = d
        if d is not None:
            self._on_select(d)

    def _double(self, e) -> None:
        d, self._clicked = self._clicked, None
        if d is None:
            d = self._date_at(e.x, e.y)
        if d is not None:
            self._on_activate(d)

    # --- 描画 ---
    def _redraw(self) -> None:
        cv = self.canvas
        cv.delete("all")
        w = max(cv.winfo_width(), 1)
        for c, name in enumerate(_WEEK_HEAD):
            color = theme.SUN if c == 0 else theme.SAT if c == 6 else theme.INK
            cv.create_text((c + 0.5) * w / 7, self._head_h / 2, text=name,
                           fill=color, font=self._fonts["small"], tags=("weekday_head",))
        if self._state is None:
            return
        st = self._state
        dot_d, today_max = self._dot_d, self._today_max
        for r, row in enumerate(self._cells):
            for c, cell in enumerate(row):
                d = cell.date
                x0, y0, x1, y1 = self._cell_box(r, c)
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                tag = f"cell_{d.isoformat()}"
                if d == st["selected"]:
                    cv.create_rectangle(x0, y0, x1, y1, fill=theme.SELECTED_BG,
                                        outline="", tags=("cell", tag, "selected"))
                is_today = d == st["today"] and cell.in_month
                num_y = cy - self._num_up  # 予定の有無に関わらず固定（点の領域を常に確保）
                if is_today:
                    dia = min(x1 - x0, y1 - y0, today_max / 0.8) * 0.8
                    dia = min(dia, today_max)
                    cv.create_oval(cx - dia / 2, num_y - dia / 2, cx + dia / 2, num_y + dia / 2,
                                   fill=theme.TODAY_FILL, outline="", tags=("cell", tag, "today"))
                    fg, font = theme.TODAY_INK, self._fonts["day_bold"]
                else:
                    tone = day_tone(d, st["holidays"].get(d, ""))
                    fg, font = theme.day_fg(tone, cell.in_month), self._fonts["day"]
                cv.create_text(cx, num_y, text=str(d.day), fill=fg, font=font, tags=("cell", tag))
                if d in st["marked"]:
                    dy = min(num_y + self._dot_gap, y1 - dot_d / 2 - self._edge)
                    cv.create_oval(cx - dot_d / 2, dy - dot_d / 2, cx + dot_d / 2, dy + dot_d / 2,
                                   fill=theme.DOT, outline="", tags=("cell", tag, "dot"))
        cv.create_line(0, self._head_h, w, self._head_h, fill=theme.RULE, tags=("rule",))
