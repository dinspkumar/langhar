"""Application file-logging setup shared by uvicorn dev mode and launcher."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.core.config import data_dir

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def log_file_path() -> Path:
    """Return the active rotating application log file path."""
    return data_dir() / "logs" / "langhar.log"


def ensure_file_logging(level: int = logging.INFO) -> Path | None:
    """Attach a rotating file handler for langhar.log if one is not already active."""
    target = log_file_path()
    try:
        resolved = target.resolve()
    except OSError:
        resolved = target

    root = logging.getLogger()
    for handler in root.handlers:
        base = getattr(handler, "baseFilename", None)
        if base:
            try:
                if Path(base).resolve() == resolved:
                    return target
            except OSError:
                continue

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            target,
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
    except OSError:
        return None

    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(file_handler)
    if root.level == logging.NOTSET or root.level > level:
        root.setLevel(level)
    return target
