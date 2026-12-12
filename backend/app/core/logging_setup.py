"""Application logging setup shared by uvicorn dev mode and the launcher.

``ensure_file_logging`` is the dev-mode entry point: it only attaches the
rotating file handler (once) and only lowers the root level.
``configure_logging(..., stream=True)`` is the launcher entry point: it
resets the root handlers via ``basicConfig(force=True)`` with a stderr
stream handler plus the same file handler, and sets the level
unconditionally.
"""
from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.core.config import data_dir

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
_LOG_MAX_BYTES = 2 * 1024 * 1024
_LOG_BACKUP_COUNT = 3


def log_file_path() -> Path:
    """Return the active rotating application log file path."""
    return data_dir() / "logs" / "langhar.log"


def _make_file_handler() -> RotatingFileHandler | None:
    """Create the rotating langhar.log handler, or None if it cannot be opened."""
    target = log_file_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            target,
            maxBytes=_LOG_MAX_BYTES,
            backupCount=_LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except OSError:
        return None
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    return handler


def _attach_file_handler(root: logging.Logger) -> tuple[Path | None, bool]:
    """Attach the file handler to ``root`` unless an equivalent one exists.

    Returns ``(path, already_attached)``; ``path`` is None only when the
    log file could not be opened.
    """
    target = log_file_path()
    try:
        resolved = target.resolve()
    except OSError:
        resolved = target

    for handler in root.handlers:
        base = getattr(handler, "baseFilename", None)
        if base:
            try:
                if Path(base).resolve() == resolved:
                    return target, True
            except OSError:
                continue

    file_handler = _make_file_handler()
    if file_handler is None:
        return None, False
    root.addHandler(file_handler)
    return target, False


def configure_logging(level: int = logging.INFO, *, stream: bool = False) -> Path | None:
    """Configure root logging; see module docstring for the two modes."""
    root = logging.getLogger()
    if stream:
        handlers: list[logging.Handler] = []
        if sys.stderr is not None:
            handlers.append(logging.StreamHandler(sys.stderr))
        file_handler = _make_file_handler()
        if file_handler is not None:
            handlers.append(file_handler)
        logging.basicConfig(
            level=level,
            format=LOG_FORMAT,
            handlers=handlers or None,
            force=True,
        )
        return log_file_path() if file_handler is not None else None

    target, already_attached = _attach_file_handler(root)
    if already_attached:
        return target
    if root.level == logging.NOTSET or root.level > level:
        root.setLevel(level)
    return target


def ensure_file_logging(level: int = logging.INFO) -> Path | None:
    """Attach a rotating file handler for langhar.log if one is not already active."""
    return configure_logging(level)
