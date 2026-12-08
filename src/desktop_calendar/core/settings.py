"""設定（settings.json）の読み書き。標準ライブラリのみ・UI非依存。"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

# 100%（96 dpi）のときの画素数。画面側で表示倍率に合わせて使う
DEFAULT_WIDTH = 260
DEFAULT_HEIGHT = 430
MIN_WIDTH = 220
MIN_HEIGHT = 360

_log = logging.getLogger(__name__)


@dataclass
class Settings:
    x: int | None = None
    y: int | None = None
    width: int | None = None   # None: まだ保存していない（既定の大きさを使う）
    height: int | None = None
    topmost: bool = False
    visible: bool = True


def _is_int(v: object) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def load_settings(path: Path) -> Settings:
    """読めない・壊れている場合は既定値。項目単位で正しい型のものだけ採用する。"""
    path = Path(path)
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return Settings()
    except (OSError, UnicodeDecodeError) as e:
        _log.warning("設定を読み込めません。既定値を使います: %s", e)
        return Settings()
    try:
        data = json.loads(raw)
    except ValueError as e:
        _log.warning("設定のJSONが不正です。既定値を使います: %s", e)
        return Settings()
    if not isinstance(data, dict):
        _log.warning("設定がオブジェクトではありません。既定値を使います")
        return Settings()

    s = Settings()
    for name in ("x", "y"):
        v = data.get(name)
        if v is None or _is_int(v):
            setattr(s, name, v)
    for name, minimum in (("width", MIN_WIDTH), ("height", MIN_HEIGHT)):
        v = data.get(name)
        if _is_int(v):
            setattr(s, name, max(v, minimum))
    for name in ("topmost", "visible"):
        v = data.get(name)
        if isinstance(v, bool):
            setattr(s, name, v)
    return s


def save_settings(path: Path, s: Settings) -> None:
    """同じフォルダの一時ファイルに書いてから os.replace で置き換える。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"version": 1, **asdict(s)}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
