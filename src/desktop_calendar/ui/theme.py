"""色とフォントの定義（他所で直書きしない）。"""
from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from typing import Iterable

BG = "#FFFFFF"
INK = "#1B1B1F"
SUN = "#D6332A"
SAT = "#1F5FD1"
TODAY_FILL = "#EF8200"
TODAY_INK = "#FFFFFF"
SELECTED_BG = "#E9F0FE"
SELECTED_ROW_BG = "#DCE7FD"
OTHER_INK = "#B4B5BB"
OTHER_SUN = "#EDA9A4"
OTHER_SAT = "#A8BEEE"
DOT = "#555B66"
RULE = "#E6E6EA"

FONT_FAMILIES = ("Yu Gothic UI", "Meiryo UI")

BASE_DPI = 96  # Windows の表示スケール 100%

_FG = {
    ("holiday", True): SUN,
    ("sat", True): SAT,
    ("weekday", True): INK,
    ("holiday", False): OTHER_SUN,
    ("sat", False): OTHER_SAT,
    ("weekday", False): OTHER_INK,
}


def day_fg(tone: str, in_month: bool) -> str:
    return _FG[(tone, in_month)]


def pick_font_family(available: Iterable[str]) -> str | None:
    names = set(available)
    for family in FONT_FAMILIES:
        if family in names:
            return family
    return None


def ui_scale(widget) -> float:
    """画素で決めた大きさに掛ける倍率（96 dpi = 1.0、1 未満にはしない）。

    フォントは Tk が DPI に合わせて大きくするが、画素の定数はそのままなので揃える。
    """
    try:
        return max(1.0, float(widget.winfo_fpixels("1i")) / BASE_DPI)
    except tk.TclError:
        return 1.0


def scaled(pixels: float, scale: float) -> int:
    """100% のときの画素数を倍率に合わせる（倍率 1.0 ならそのまま）。"""
    return int(round(pixels * scale))


def fonts(root) -> dict[str, tkfont.Font]:
    family = pick_font_family(tkfont.families(root))
    kw = {"root": root}
    if family:
        kw["family"] = family
    return {
        "day": tkfont.Font(size=10, **kw),
        "day_bold": tkfont.Font(size=10, weight="bold", **kw),
        "title": tkfont.Font(size=12, weight="bold", **kw),
        "small": tkfont.Font(size=9, **kw),
    }
