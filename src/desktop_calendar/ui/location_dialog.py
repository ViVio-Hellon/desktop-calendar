"""保存先の設定画面（モーダル）。押したボタンを "choose" / "default" / None で返す。"""
from __future__ import annotations

import tkinter as tk
from pathlib import Path

from desktop_calendar.ui import theme
from desktop_calendar.win import monitors

TITLE = "保存先の設定"
CURRENT = "現在の保存先: {}"
CHOOSE = "別のフォルダを選ぶ…"
DEFAULT = "既定の場所に戻す"
CLOSE = "閉じる"


class LocationDialog(tk.Toplevel):
    def __init__(self, master, current: Path, is_default: bool):
        super().__init__(master, bg=theme.BG)
        self.title(TITLE)
        self.transient(master)
        self.resizable(False, False)
        self.result: str | None = None
        f = theme.fonts(self)
        self._fonts = f  # Font の参照を保持
        body = tk.Frame(self, bg=theme.BG, padx=12, pady=10)
        body.pack(fill="both", expand=True)
        self.current_label = tk.Label(body, text=CURRENT.format(current), bg=theme.BG,
                                      fg=theme.INK, font=f["day"], anchor="w",
                                      justify="left", wraplength=420)
        self.current_label.pack(fill="x", pady=(0, 8))
        bar = tk.Frame(body, bg=theme.BG)
        bar.pack(fill="x")
        self.choose_button = tk.Button(bar, text=CHOOSE, font=f["day"],
                                       command=lambda: self._done("choose"))
        self.choose_button.pack(side="left")
        self.default_button = tk.Button(bar, text=DEFAULT, font=f["day"],
                                        command=lambda: self._done("default"),
                                        state="disabled" if is_default else "normal")
        self.default_button.pack(side="left", padx=6)
        self.close_button = tk.Button(bar, text=CLOSE, font=f["day"], width=8,
                                      command=lambda: self._done(None))
        self.close_button.pack(side="right")
        self.bind("<Escape>", lambda e: self._done(None))
        self.protocol("WM_DELETE_WINDOW", lambda: self._done(None))
        self.update_idletasks()
        x, y = monitors.dialog_origin(master, self.winfo_reqwidth(), self.winfo_reqheight())
        self.geometry(f"+{x}+{y}")
        self.choose_button.focus_set()

    def _done(self, result: str | None) -> None:
        self.result = result
        self.destroy()


def ask_location(master, current: Path, is_default: bool) -> str | None:
    """呼び出し側が master を表示してから呼ぶ。"""
    dialog = LocationDialog(master, current, is_default)
    dialog.wait_visibility()
    try:
        dialog.grab_set()
    except tk.TclError:
        pass
    master.wait_window(dialog)
    return dialog.result
