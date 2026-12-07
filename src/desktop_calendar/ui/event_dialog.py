"""予定の登録・編集ダイアログ（モーダル）。"""
from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from datetime import date

from desktop_calendar.core.validation import (
    MEMO_MAX, TITLE_MAX, ValidationError, parse_date, parse_time, validate_event)
from desktop_calendar.ui import theme


@dataclass(frozen=True)
class DialogResult:
    action: str  # "save" | "delete"
    title: str
    event_date: date
    start_time: str | None
    memo: str


class EventDialog(tk.Toplevel):
    def __init__(self, master, *, title: str = "", event_date: date,
                 start_time: str | None = None, memo: str = "", editing: bool = False):
        super().__init__(master, bg=theme.BG)
        self.result: DialogResult | None = None
        self._master = master
        self.title("予定の編集" if editing else "予定の追加")
        self.transient(master)
        self.resizable(False, False)
        f = theme.fonts(self)
        self._fonts = f  # Font の参照を保持
        body = tk.Frame(self, bg=theme.BG, padx=14, pady=12)
        body.pack(fill="both")
        self._errors: dict[str, tk.Label] = {}
        self._error_texts: dict[str, str] = {}

        def field(label, key, widget):
            tk.Label(body, text=label, bg=theme.BG, fg=theme.INK, font=f["day"],
                     anchor="w").pack(fill="x")
            widget.pack(fill="x")
            err = tk.Label(body, text="", bg=theme.BG, fg=theme.SUN, font=f["small"],
                           anchor="w", justify="left", wraplength=320)
            err.pack(fill="x", pady=(0, 6))
            self._errors[key] = err

        self.title_entry = tk.Entry(body, font=f["day"], width=40)
        self.title_entry.insert(0, title)
        field("予定名（必須）", "title", self.title_entry)
        self.date_entry = tk.Entry(body, font=f["day"], width=40)
        self.date_entry.insert(0, event_date.strftime("%Y-%m-%d"))
        field("日付（必須）", "date", self.date_entry)
        self.time_entry = tk.Entry(body, font=f["day"], width=40)
        self.time_entry.insert(0, start_time or "")
        field("開始時刻（任意）", "time", self.time_entry)
        self.memo_text = tk.Text(body, font=f["day"], width=40, height=5, wrap="word")
        self.memo_text.insert("1.0", memo)
        field("メモ", "memo", self.memo_text)

        bar = tk.Frame(body, bg=theme.BG)
        bar.pack(fill="x", pady=(4, 0))
        tk.Button(bar, text="保存", font=f["day"], width=8, command=self.save
                  ).pack(side="right")
        tk.Button(bar, text="キャンセル", font=f["day"], width=10, command=self.cancel
                  ).pack(side="right", padx=6)
        self.delete_button = None
        if editing:
            self.delete_button = tk.Button(bar, text="削除", font=f["day"], width=8,
                                           command=self.request_delete)
            self.delete_button.pack(side="left")

        for w in (self.title_entry, self.date_entry, self.time_entry):
            w.bind("<Return>", lambda e: self.save())
        self.bind("<Escape>", lambda e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self._place()
        self.title_entry.focus_set()

    def _place(self):
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        m = self._master
        try:
            x = m.winfo_rootx() + 30
            y = m.winfo_rooty() + 30
        except tk.TclError:
            x = y = 50
        x = max(0, min(x, self.winfo_screenwidth() - w))
        y = max(0, min(y, self.winfo_screenheight() - h))
        self.geometry(f"+{x}+{y}")

    def error_text(self, field: str) -> str:
        return self._error_texts.get(field, "")

    def _set_error(self, field: str, text: str):
        self._error_texts[field] = text
        self._errors[field].config(text=text)

    def _values(self):
        return (self.title_entry.get(), self.date_entry.get(), self.time_entry.get(),
                self.memo_text.get("1.0", "end-1c"))

    def save(self) -> bool:
        title, dt, tm, memo = self._values()
        errs = {k: "" for k in self._errors}

        def check(fn):
            try:
                fn()
            except ValidationError as e:
                errs[e.field] = e.message

        t = title.strip()
        if not t:
            errs["title"] = "予定名を入力してください"
        elif len(t) > TITLE_MAX:
            errs["title"] = f"予定名は{TITLE_MAX}文字以内にしてください"
        check(lambda: parse_date(dt))
        check(lambda: parse_time(tm))
        if len(memo) > MEMO_MAX:
            errs["memo"] = f"メモは{MEMO_MAX}文字以内にしてください"
        for k, v in errs.items():
            self._set_error(k, v)
        if any(errs.values()):
            return False
        try:
            vt, vd, vs, vm = validate_event(title, dt, tm, memo)
        except ValidationError as e:  # 念のため
            self._set_error(e.field, e.message)
            return False
        self.result = DialogResult("save", vt, vd, vs, vm)
        self.destroy()
        return True

    def cancel(self) -> None:
        self.result = None
        self.destroy()

    def request_delete(self) -> None:
        title, dt, tm, memo = self._values()
        try:
            d = parse_date(dt)
        except ValidationError:
            d = date.today()
        self.result = DialogResult("delete", title.strip(), d, tm.strip() or None, memo)
        self.destroy()


def ask_event(master, **kwargs) -> DialogResult | None:
    dialog = EventDialog(master, **kwargs)
    dialog.grab_set()
    master.wait_window(dialog)
    return dialog.result
