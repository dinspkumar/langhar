"""Runtime settings, read from the environment on each call (no caching, so
tests can point the app at a throwaway meta DB / Firestore via monkeypatch)."""

import json
import os
import sys
from pathlib import Path
from typing import Any


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def bundle_dir() -> Path:
    """Base directory for bundled read-only backend resources (``backend/`` in dev, ``_MEIPASS`` when frozen)."""
    if is_frozen():
        return Path(sys._MEIPASS)  # type: ignore[attr-defined]
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    """Writable runtime data directory for SQLite meta.db, usage state, and logs."""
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
_DEFAULT_EMULATOR_PROJECT = "demo-langhar"
_DEFAULT_DATABASE_ID = "(default)"


def meta_db_path() -> Path:
    """SQLite meta-store holding Tally config, company profile, and sync history."""
    raw = os.getenv("META_DB_PATH")
    if raw:
        path = Path(raw).expanduser()
        if path.is_absolute():
            return path
        return (data_dir() if is_frozen() else BACKEND_DIR) / path
    return data_dir() / "meta.db"


def cors_origins() -> tuple[str, ...]:
    raw = os.getenv("CORS_ORIGINS")
    if raw:
        return tuple(o.strip() for o in raw.split(",") if o.strip())
    return _DEFAULT_CORS_ORIGINS


def _read_service_account_project_id(creds_path: str) -> str:
    try:
        data = json.loads(Path(creds_path).expanduser().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return str(data.get("project_id") or "").strip()
    except (OSError, ValueError, TypeError):
        pass
    return ""


def resolve_firestore_settings(
    *,
    mode: str | None = None,
    project_id: str | None = None,
    database_id: str | None = None,
    emulator_host: str | None = None,
    credentials_path: str | None = None,
) -> dict[str, Any]:
    """Build a normalized Firestore settings dict from explicit values."""
    clean_db = (database_id or "").strip() or _DEFAULT_DATABASE_ID
    clean_project = (project_id or "").strip()
    clean_emu = (emulator_host or "").strip() or None
    clean_creds = (credentials_path or "").strip() or None

    if mode == "emulator" or (mode is None and clean_emu):
        return {
            "configured": True,
            "mode": "emulator",
            "project_id": clean_project or _DEFAULT_EMULATOR_PROJECT,
            "database_id": clean_db,
            "emulator_host": clean_emu or "127.0.0.1:8080",
            "credentials_source": "emulator",
            "credentials_path": None,
            "credentials_exists": None,
        }

    if mode == "cloud":
        creds_exists = Path(clean_creds).expanduser().is_file() if clean_creds else None
        if not clean_project and clean_creds and creds_exists:
            clean_project = _read_service_account_project_id(clean_creds)
        credentials_source = "service_account" if clean_creds else "adc"
        return {
            "configured": bool(clean_project) and (creds_exists is not False),
            "mode": "cloud",
            "project_id": clean_project,
            "database_id": clean_db,
            "emulator_host": None,
            "credentials_source": credentials_source,
            "credentials_path": clean_creds,
            "credentials_exists": creds_exists,
        }

    return {
        "configured": False,
        "mode": "unconfigured",
        "project_id": "",
        "database_id": clean_db,
        "emulator_host": None,
        "credentials_source": "none",
        "credentials_path": None,
        "credentials_exists": None,
    }


def _load_saved_firestore_row() -> dict[str, Any] | None:
    """Return saved FirestoreConfigRecord fields from meta.db if present."""
    db_file = meta_db_path()
    if not db_file.is_file():
        return None
    try:
        from sqlalchemy.exc import SQLAlchemyError

        from app.core.meta_db import get_sessionmaker
        from app.models.meta import FirestoreConfigRecord

        with get_sessionmaker()() as session:
            row = session.get(FirestoreConfigRecord, 1)
            if row is None:
                return None
            return {
                "mode": row.mode,
                "project_id": row.project_id,
                "database_id": row.database_id,
                "emulator_host": row.emulator_host,
                "credentials_path": row.credentials_path,
            }
    except SQLAlchemyError:
        return None


def _env_firestore_settings() -> dict[str, Any]:
    emulator_host = (os.getenv("FIRESTORE_EMULATOR_HOST") or "").strip() or None
    database_id = (os.getenv("FIRESTORE_DATABASE_ID") or "").strip() or _DEFAULT_DATABASE_ID
    project_id = (
        os.getenv("FIREBASE_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT") or ""
    ).strip()
    creds_path = (os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or "").strip() or None
    use_cloud = (os.getenv("USE_CLOUD_FIRESTORE") or "").strip() == "1"

    if emulator_host:
        return resolve_firestore_settings(
            mode="emulator",
            project_id=project_id,
            database_id=database_id,
            emulator_host=emulator_host,
        )

    if project_id or creds_path or use_cloud:
        return resolve_firestore_settings(
            mode="cloud",
            project_id=project_id,
            database_id=database_id,
            credentials_path=creds_path,
        )

    return resolve_firestore_settings(mode="unconfigured", database_id=database_id)


def firestore_settings_details() -> dict[str, Any]:
    """Read Firestore config (saved meta.db override first, then env vars / ADC)."""
    saved = _load_saved_firestore_row()
    if saved is not None:
        settings = resolve_firestore_settings(
            mode=saved["mode"],
            project_id=saved["project_id"],
            database_id=saved["database_id"],
            emulator_host=saved["emulator_host"],
            credentials_path=saved["credentials_path"],
        )
        settings["source"] = "saved"
        return settings

    settings = _env_firestore_settings()
    settings["source"] = "env" if settings["mode"] != "unconfigured" else "none"
    return settings


def firestore_settings() -> dict[str, Any]:
    """Read Cloud Firestore / local emulator configuration (saved override or env vars)."""
    details = firestore_settings_details()
    details.pop("source", None)
    return details


def apply_firestore_env(settings: dict[str, Any]) -> None:
    """Sync FIRESTORE_EMULATOR_HOST with active settings for google-cloud-firestore."""
    if settings.get("mode") == "emulator" and settings.get("emulator_host"):
        os.environ["FIRESTORE_EMULATOR_HOST"] = str(settings["emulator_host"])
    elif settings.get("mode") == "cloud":
        os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
