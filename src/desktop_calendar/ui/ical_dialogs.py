"""Googleカレンダー（iCal）の設定画面と取得結果の表示。URL は画面に出さない。"""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import messagebox

from desktop_calendar.ui import theme
from desktop_calendar.win import monitors

TITLE = "Googleカレンダーの設定"
HELP = "Googleカレンダーの［設定と共有］→［iCal 形式の非公開アドレス］を貼り付けてください"
REGISTERED = "登録済み"
HTTPS_ONLY = "https:// で始まるアドレスを貼り付けてください。"
DELETE_EVENTS = "取り込んだ予定も消す"


@dataclass(frozen=True)
class UrlEdit:
    action: str  # "save" | "delete"
    url: str | None
    delete_events: bool


class UrlDialog(tk.Toplevel):
    def __init__(self, master, registered: bool):
        super().__init__(master, bg=theme.BG)
        self.title(TITLE)
        self.transient(master)
        self.resizable(False, False)
        self.result: UrlEdit | None = None
        f = theme.fonts(self)
        self._fonts = f
        s = theme.ui_scale(self)
        body = tk.Frame(self, bg=theme.BG, padx=theme.scaled(14, s), pady=theme.scaled(12, s))
        body.pack(fill="both")

        def label(text, fg=theme.INK):
            w = tk.Label(body, text=text, bg=theme.BG, fg=fg, font=f["day"], anchor="w",
                         justify="left", wraplength=theme.scaled(380, s))
            w.pack(fill="x", pady=(0, theme.scaled(6, s)))
            return w

        label(HELP)
        if registered:
            label(REGISTERED)
        self.entry = tk.Entry(body, show="●", font=f["day"], width=44)
        self.entry.pack(fill="x", pady=(0, theme.scaled(4, s)))
        self.error = label("", fg=theme.DOT)
        self.delete_events = tk.BooleanVar(self, value=False)
        buttons = tk.Frame(body, bg=theme.BG)
        self.delete_button: tk.Button | None = None
        if registered:
            tk.Checkbutton(body, text=DELETE_EVENTS, variable=self.delete_events, bg=theme.BG,
                           font=f["day"], anchor="w").pack(fill="x")
        buttons.pack(fill="x", pady=(theme.scaled(6, s), 0))
        tk.Button(buttons, text="キャンセル", font=f["day"], width=10,
                  command=self.destroy).pack(side="right")
        tk.Button(buttons, text="保存", font=f["day"], width=10,
                  command=self.save).pack(side="right", padx=theme.scaled(6, s))
        if registered:
            self.delete_button = tk.Button(buttons, text="URLを削除", font=f["day"], width=10,
                                           command=self.delete)
            self.delete_button.pack(side="left")
        self.bind("<Return>", lambda e: self.save())
        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()
        self.entry.focus_set()
        x, y = monitors.dialog_origin(master, self.winfo_reqwidth(), self.winfo_reqheight())
        self.geometry(f"+{x}+{y}")

    def save(self) -> None:
        url = self.entry.get().strip()
        if url[:8].lower() != "https://":
            self.error.configure(text=HTTPS_ONLY)
            return
        self.result = UrlEdit("save", url, False)
        self.destroy()

    def delete(self) -> None:
        self.result = UrlEdit("delete", None, bool(self.delete_events.get()))
        self.destroy()


def edit_url(master, registered: bool) -> UrlEdit | None:
    dialog = UrlDialog(master, registered)
    dialog.wait_visibility()
    try:
        dialog.grab_set()
    except tk.TclError:
        pass
    master.wait_window(dialog)
    return dialog.result


def show_result(master, text: str) -> None:
    messagebox.showinfo("カレンダー", text, parent=master)
