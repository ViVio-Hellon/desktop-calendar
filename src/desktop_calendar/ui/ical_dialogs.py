"""Googleカレンダー・iCloudカレンダー（iCal）の設定画面と取得結果の表示。URL は画面に出さない。"""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import messagebox
from typing import Callable
from urllib.parse import urlparse

from desktop_calendar.ical.sources import GOOGLE, Source, normalize_url
from desktop_calendar.ui import theme
from desktop_calendar.win import monitors

TITLE_FORMAT = "{}の設定"
TITLE = TITLE_FORMAT.format(GOOGLE.label)
HELP = GOOGLE.help_text
REGISTERED_HOST = "登録中のアドレス: {}"
REGISTERED_UNREADABLE = "登録済み（読み取れません）"
REPLACE_HINT = "新しいアドレスを貼り付けて［保存］を押すと置き換わります"
SHOW_TEXT = "入力中の文字を表示"
GOOGLE_HOST = GOOGLE.allowed_host_suffix
HTTPS_ONLY = "https:// で始まるアドレスを貼り付けてください。"
DELETE_EVENTS = "取り込んだ予定も消す"


@dataclass(frozen=True)
class UrlEdit:
    action: str  # "save" | "delete"
    url: str | None
    delete_events: bool


class UrlDialog(tk.Toplevel):
    def __init__(self, master, registered_host: str | None,
                 confirm: Callable[[str], bool] | None = None, source: Source = GOOGLE):
        super().__init__(master, bg=theme.BG)
        title = TITLE_FORMAT.format(source.label)
        self.title(title)
        self.source = source
        self.transient(master)
        self.resizable(False, False)
        self.result: UrlEdit | None = None
        registered = registered_host is not None  # "" は登録済みだが読み取れない
        self._confirm = confirm or (lambda msg: messagebox.askyesno(title, msg, parent=self))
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

        label(source.help_text)
        if registered:
            label(REGISTERED_HOST.format(registered_host) if registered_host
                  else REGISTERED_UNREADABLE)
        self.entry = tk.Entry(body, show="●", font=f["day"], width=44)
        self.entry.pack(fill="x", pady=(0, theme.scaled(4, s)))
        label(REPLACE_HINT)
        self.show_text = tk.BooleanVar(self, value=False)
        tk.Checkbutton(body, text=SHOW_TEXT, variable=self.show_text, bg=theme.BG,
                       font=f["day"], anchor="w",
                       command=self._toggle_show).pack(fill="x")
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

    def _toggle_show(self) -> None:
        self.entry.configure(show="" if self.show_text.get() else "●")

    def save(self) -> None:
        url = normalize_url(self.entry.get())  # webcal:// は https:// に直す
        if url[:8].lower() != "https://":
            self.error.configure(text=HTTPS_ONLY)
            return
        host = _host_of(url)
        if not self.source.host_ok(host) and not self._confirm(
                f"{self.source.label}のアドレスではないようです（{host or '不明'}）。"
                "このまま保存しますか？"):
            return
        self.result = UrlEdit("save", url, False)
        self.destroy()

    def delete(self) -> None:
        self.result = UrlEdit("delete", None, bool(self.delete_events.get()))
        self.destroy()


def _host_of(url: str) -> str:
    """ホスト名だけ返す（パス・クエリは秘密なので扱わない）。"""
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def host_of_registered(url: str) -> str:
    return _host_of(url)


def edit_url(master, registered_host: str | None,
             source: Source = GOOGLE) -> UrlEdit | None:
    dialog = UrlDialog(master, registered_host, source=source)
    dialog.wait_visibility()
    try:
        dialog.grab_set()
    except tk.TclError:
        pass
    master.wait_window(dialog)
    return dialog.result


def show_result(master, text: str) -> None:
    messagebox.showinfo("カレンダー", text, parent=master)
