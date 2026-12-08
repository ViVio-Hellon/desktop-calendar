"""窓位置の補正。標準ライブラリのみ・UI非依存。"""
from __future__ import annotations

from dataclasses import dataclass

from .settings import MIN_HEIGHT, MIN_WIDTH

TITLE_STRIP = 30
MARGIN = 16


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int


def _intersects(a: Rect, b: Rect) -> bool:
    return (min(a.right, b.right) > max(a.left, b.left)
            and min(a.bottom, b.bottom) > max(a.top, b.top))


def place_window(x: int | None, y: int | None, w: int, h: int,
                 monitors: list[Rect], work_area: Rect, *,
                 min_w: int = MIN_WIDTH, min_h: int = MIN_HEIGHT) -> tuple[int, int, int, int]:
    """保存位置が画面外なら主モニター右上（作業領域内）へ。サイズは作業領域に収める。"""
    w = max(min(w, work_area.right - work_area.left), min_w)
    h = max(min(h, work_area.bottom - work_area.top), min_h)
    if x is not None and y is not None:
        strip = Rect(x, y, x + w, y + TITLE_STRIP)
        if any(_intersects(strip, m) for m in monitors):
            return (x, y, w, h)
    return (max(work_area.right - w - MARGIN, work_area.left),
            work_area.top + MARGIN, w, h)


def fit_in_area(x: int, y: int, w: int, h: int, area: Rect) -> tuple[int, int]:
    """(x, y) を、幅 w・高さ h の窓が area に収まるようにずらす。大きすぎれば左上に合わせる。"""
    x = max(area.left, min(x, area.right - w))
    y = max(area.top, min(y, area.bottom - h))
    return x, y
