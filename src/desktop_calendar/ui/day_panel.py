"""選択日の予定パネル: 見出し ＋ ＋追加 ＋ 予定行（Treeview）/ 空表示。"""
from __future__ import annotations

import tkinter as tk
from datetime import date
from tkinter import ttk
from typing import Callable

from desktop_calendar.core.formatting import panel_heading
from desktop_calendar.ui import theme

EMPTY_TEXT = "（予定はありません）"
# 100%（96 dpi）のときの画素数。表示倍率を掛けて使う
ROW_HEIGHT = 22
ROW_PAD = 3       # 文字の行の高さに足す余白（行の高さの下限の計算用）
TIME_COL = 48
TITLE_COL = 120
GOOGLE_MARK = "G"  # Google の予定の印（ttk の行は文字ごとに色を変えられない）


class DayPanel(tk.Frame):
    def __init__(self, master, *, on_add: Callable[[], None],
                 on_edit: Callable[[int], None], on_delete: Callable[[int], None],
                 on_detail: Callable[[int], None]):
        super().__init__(master, bg=theme.BG)
        self._on_edit = on_edit
        self._on_delete = on_delete
        self._on_detail = on_detail
        self._google_ids: set[int] = set()
        fonts = theme.fonts(self)
        s = theme.ui_scale(self)
        # 文字が切れない高さ（フォントの行の高さ＋余白）と、100% の 22 を倍率に合わせた高さの大きい方
        rowheight = max(theme.scaled(ROW_HEIGHT, s),
                        fonts["day"].metrics("linespace") + theme.scaled(ROW_PAD, s))

        head = tk.Frame(self, bg=theme.BG)
        head.pack(fill="x", padx=6, pady=(4, 2))
        self.heading = tk.Label(head, bg=theme.BG, fg=theme.INK, font=fonts["day_bold"], anchor="w")
        self.heading.pack(side="left", fill="x", expand=True)
        self.add_btn = ttk.Button(head, text="＋ 追加", command=on_add)
        self.add_btn.pack(side="right")

        self.body = tk.Frame(self, bg=theme.BG)
        self.body.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        style = ttk.Style(self)
        style.configure("Day.Treeview", font=fonts["day"], rowheight=rowheight,
                        background=theme.BG, fieldbackground=theme.BG, foreground=theme.INK,
                        borderwidth=0)
        style.map("Day.Treeview", background=[("selected", theme.SELECTED_ROW_BG)],
                  foreground=[("selected", theme.INK)])
        self.list_frame = tk.Frame(self.body, bg=theme.BG)
        self.tree = ttk.Treeview(self.list_frame, show="", columns=("time", "title"),
                                 selectmode="browse", height=3, style="Day.Treeview")
        self.scroll = ttk.Scrollbar(self.list_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=self.scroll.set)
        self.tree.column("time", width=theme.scaled(TIME_COL, s), stretch=False, anchor="w")
        self.tree.column("title", width=theme.scaled(TITLE_COL, s), stretch=True, anchor="w")
        self.empty_label = tk.Label(self.body, text=EMPTY_TEXT, bg=theme.BG, fg=theme.OTHER_INK,
                                    font=fonts["day"], anchor="w")

        self.tree.bind("<Double-1>", lambda e: self._edit())
        self.tree.bind("<Return>", lambda e: self._edit())
        self.tree.bind("<Delete>", lambda e: self._delete())
        self.tree.bind("<Button-3>", self._popup)
        self.menu = tk.Menu(self, tearoff=0)

    def show(self, d: date, holiday: str, rows: list[tuple[int, str, str, str | bool]]) -> None:
        self.heading.configure(text=panel_heading(d, holiday))
        self.tree.delete(*self.tree.get_children())
        if not rows:
            self.list_frame.pack_forget()
            self.empty_label.pack(fill="x", pady=4)
            return
        self.empty_label.pack_forget()
        self.list_frame.pack(fill="both", expand=True)
        self.scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        # 4番目: 取り込み元の印（"G"・"i"）。自分の予定は "" / False。True は Google
        marks = {rid: GOOGLE_MARK if m is True else (m or "") for rid, _, _, m in rows}
        self._google_ids = {rid for rid, m in marks.items() if m}  # 見るだけの行
        for rid, time_text, title, _m in rows:
            mark = marks[rid]
            shown = f"{mark}  {title}" if mark else title
            self.tree.insert("", "end", iid=str(rid), values=(time_text, shown))

    def heading_text(self) -> str:
        return self.heading.cget("text")

    def row_ids(self) -> list[int]:
        return [int(i) for i in self.tree.get_children()]

    def selected_id(self) -> int | None:
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _edit(self) -> None:
        rid = self.selected_id()
        if rid is None:
            return
        if rid in self._google_ids:
            self._on_detail(rid)
        else:
            self._on_edit(rid)

    def _delete(self) -> None:
        rid = self.selected_id()
        if rid is not None and rid not in self._google_ids:
            self._on_delete(rid)

    def _popup(self, e) -> None:
        row = self.tree.identify_row(e.y)
        if row:
            self._popup_for(row, e.x_root, e.y_root)

    def _popup_for(self, row: str, x: int, y: int, *, popup: bool = True) -> None:
        self.tree.selection_set(row)
        self.menu.delete(0, "end")
        if int(row) in self._google_ids:
            self.menu.add_command(label="詳細", command=self._edit)
        else:
            self.menu.add_command(label="編集", command=self._edit)
            self.menu.add_command(label="削除", command=self._delete)
        if popup:
            self.menu.tk_popup(x, y)
