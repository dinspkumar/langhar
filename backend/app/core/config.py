"""Runtime settings, read from the environment on each call (no caching, so
tests can point the app at a throwaway SQLite DB via monkeypatch)."""

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def bundle_dir() -> Path:
    """Base directory for bundled read-only backend resources (``backend/`` in dev, ``_MEIPASS`` when frozen)."""
    if is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    """Writable runtime data directory for SQLite langhar.db, usage state, and logs."""
    override = (os.getenv("LANGHAR_DATA_DIR") or "").strip()
    if override:
        return Path(override).expanduser()
    if is_frozen():
        if os.name == "nt" or sys.platform == "win32":
            local_app_data = (os.getenv("LOCALAPPDATA") or "").strip()
            if local_app_data:
                return Path(local_app_data) / "Langhar"
            return Path(sys.executable).resolve().parent / "data"
        xdg_data = (os.getenv("XDG_DATA_HOME") or "").strip()
        if xdg_data:
            return Path(xdg_data).expanduser() / "Langhar"
        return Path.home() / ".local" / "share" / "Langhar"
    return bundle_dir() / "data"


BACKEND_DIR = bundle_dir()
DATA_DIR = data_dir()

_DEFAULT_CORS_ORIGINS = ("http://localhost:4200", "http://127.0.0.1:4200")


def db_path() -> Path:
    """SQLite database holding Tally config, company profile, sync history, and synced Tally data."""
    raw = os.getenv("LANGHAR_DB_PATH") or os.getenv("META_DB_PATH")
    if raw:
        path = Path(raw).expanduser()
        if path.is_absolute():
            return path
        return (data_dir() if is_frozen() else BACKEND_DIR) / path
    return data_dir() / "langhar.db"


def auto_sync_today_on_startup() -> bool:
    """Whether to sync today's Tally data automatically when the app starts.

    Enabled by default; set ``LANGHAR_AUTO_SYNC_ON_STARTUP=0`` to disable.
    """
    return (os.getenv("LANGHAR_AUTO_SYNC_ON_STARTUP") or "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def cors_origins() -> tuple[str, ...]:
    raw = os.getenv("CORS_ORIGINS")
    if raw:
        return tuple(o.strip() for o in raw.split(",") if o.strip())
    return _DEFAULT_CORS_ORIGINS
