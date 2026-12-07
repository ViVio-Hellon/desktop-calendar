"""復元するバックアップを選ぶ小窓（モーダル）。"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from desktop_calendar.core.backup import BackupInfo
from desktop_calendar.ui import theme


class BackupPicker(tk.Toplevel):
    def __init__(self, master, backups: list[BackupInfo]):
        super().__init__(master, bg=theme.BG)
        self.result: BackupInfo | None = None
        self._backups = sorted(backups, key=lambda b: b.created, reverse=True)
        self.title("バックアップから復元")
        self.transient(master)
        self.resizable(False, False)
        f = theme.fonts(self)
        self._fonts = f  # Font の参照を保持

        body = tk.Frame(self, bg=theme.BG, padx=12, pady=10)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="復元するバックアップを選んでください", bg=theme.BG, fg=theme.INK,
                 font=f["day"], anchor="w").pack(fill="x", pady=(0, 4))
        frame = tk.Frame(body, bg=theme.BG)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("created",), show="headings",
                                 selectmode="browse", height=7)
        self.tree.heading("created", text="作成日時")
        self.tree.column("created", width=180, anchor="w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        for i, b in enumerate(self._backups):
            self.tree.insert("", "end", iid=str(i), values=(f"{b.created:%Y/%m/%d %H:%M:%S}",))
        if self._backups:
            self.tree.selection_set("0")
            self.tree.focus("0")

        bar = tk.Frame(body, bg=theme.BG)
        bar.pack(fill="x", pady=(8, 0))
        tk.Button(bar, text="復元", font=f["day"], width=8, command=self.choose
                  ).pack(side="right")
        tk.Button(bar, text="キャンセル", font=f["day"], width=10, command=self.cancel
                  ).pack(side="right", padx=6)

        self.tree.bind("<Double-1>", lambda e: self.choose())
        self.tree.bind("<Return>", lambda e: self.choose())
        self.bind("<Escape>", lambda e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self._place(master)
        self.tree.focus_set()

    def _place(self, master) -> None:
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        try:
            x, y = master.winfo_rootx() + 30, master.winfo_rooty() + 30
        except tk.TclError:
            x = y = 50
        x = max(0, min(x, self.winfo_screenwidth() - w))
        y = max(0, min(y, self.winfo_screenheight() - h))
        self.geometry(f"+{x}+{y}")

    def choose(self) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        self.result = self._backups[int(sel[0])]
        self.destroy()

    def cancel(self) -> None:
        self.result = None
        self.destroy()


def ask_backup(master, backups: list[BackupInfo]) -> BackupInfo | None:
    """呼び出し側が master を表示してから呼ぶ（隠れていると wait_visibility が戻らない）。"""
    picker = BackupPicker(master, backups)
    picker.wait_visibility()
    try:
        picker.grab_set()
    except tk.TclError:
        pass  # グラブできなくても動作は続ける
    master.wait_window(picker)
    return picker.result
