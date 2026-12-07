"""ログの設定（logs/app.log、1MB×3世代）。予定名・メモは記録しない（呼び出し側の約束）。"""
from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_NAME = "desktop_calendar"
LOG_FILE = "app.log"
MAX_BYTES = 1_000_000
BACKUP_COUNT = 3
FORMAT = "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"


def setup_logging(log_dir: Path) -> logging.Logger:
    """アプリのロガーに app.log のハンドラーを1つだけ付けて返す。

    何度呼んでもハンドラーは増えない。別のフォルダを渡すと、前のハンドラーを閉じて付け替える。
    """
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    path = Path(log_dir) / LOG_FILE
    target = os.path.abspath(path)
    for h in list(logger.handlers):
        if isinstance(h, RotatingFileHandler):
            if h.baseFilename == target:
                return logger
            logger.removeHandler(h)
            h.close()
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter(FORMAT))
    logger.addHandler(handler)
    return logger
