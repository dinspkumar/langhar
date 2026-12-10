"""Runtime settings, read from the environment on each call (no caching, so
tests can point the app at a throwaway meta DB / Firestore via monkeypatch)."""

import json
import os
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BACKEND_DIR / "data"

_DEFAULT_CORS_ORIGINS = ("http://localhost:4200", "http://127.0.0.1:4200")
_DEFAULT_EMULATOR_PROJECT = "demo-langhar"
_DEFAULT_DATABASE_ID = "(default)"


def meta_db_path() -> Path:
    """SQLite meta-store holding Tally config, company profile, and sync history."""
    raw = os.getenv("META_DB_PATH")
    if raw:
        path = Path(raw).expanduser()
        return path if path.is_absolute() else BACKEND_DIR / path
    return DATA_DIR / "meta.db"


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


def firestore_settings() -> dict[str, Any]:
    """Read Cloud Firestore / local emulator configuration from env vars."""
    emulator_host = (os.getenv("FIRESTORE_EMULATOR_HOST") or "").strip() or None
    database_id = (os.getenv("FIRESTORE_DATABASE_ID") or "").strip() or _DEFAULT_DATABASE_ID
    project_id = (
        os.getenv("FIREBASE_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT") or ""
    ).strip()
    creds_path = (os.getenv("GOOGLE_APPLICATION_CREDENTIALS") or "").strip() or None
    use_cloud = (os.getenv("USE_CLOUD_FIRESTORE") or "").strip() == "1"

    if emulator_host:
        return {
            "configured": True,
            "mode": "emulator",
            "project_id": project_id or _DEFAULT_EMULATOR_PROJECT,
            "database_id": database_id,
            "emulator_host": emulator_host,
            "credentials_source": "emulator",
            "credentials_path": None,
            "credentials_exists": None,
        }

    if project_id or creds_path or use_cloud:
        creds_exists = Path(creds_path).expanduser().is_file() if creds_path else None
        if not project_id and creds_path and creds_exists:
            project_id = _read_service_account_project_id(creds_path)
        credentials_source = "service_account" if creds_path else "adc"
        return {
            "configured": bool(project_id) and (creds_exists is not False),
            "mode": "cloud",
            "project_id": project_id,
            "database_id": database_id,
            "emulator_host": None,
            "credentials_source": credentials_source,
            "credentials_path": creds_path,
            "credentials_exists": creds_exists,
        }

    return {
        "configured": False,
        "mode": "unconfigured",
        "project_id": "",
        "database_id": database_id,
        "emulator_host": None,
        "credentials_source": "none",
        "credentials_path": None,
        "credentials_exists": None,
    }
