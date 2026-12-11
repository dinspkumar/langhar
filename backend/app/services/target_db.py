"""Cloud Firestore target client and connection health check.

Configuration comes from environment variables / Application Default
Credentials (see ``app.core.config.firestore_settings``):

- Local emulator: ``FIRESTORE_EMULATOR_HOST`` (e.g. ``127.0.0.1:8080``)
  plus optional ``FIREBASE_PROJECT_ID`` (defaults to ``demo-langhar``).
- Cloud Firestore: ``FIREBASE_PROJECT_ID`` (or ``GOOGLE_CLOUD_PROJECT``)
  with ``GOOGLE_APPLICATION_CREDENTIALS`` or Application Default Credentials.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore
from google.oauth2 import service_account

from app.core.config import firestore_settings
from app.schemas import DbTestResult


def load_firestore_config() -> dict[str, Any] | None:
    """Return the active Firestore settings if configured, else ``None``."""
    settings = firestore_settings()
    if not settings["configured"]:
        return None
    return settings


def make_target_client(cfg: dict[str, Any] | None = None) -> firestore.Client:
    """Build a ``google.cloud.firestore.Client`` for the configured target."""
    settings = cfg or firestore_settings()
    if not settings.get("configured"):
        raise RuntimeError(
            "Firestore is not configured. Set FIRESTORE_EMULATOR_HOST or "
            "FIREBASE_PROJECT_ID."
        )

    project_id = settings["project_id"]
    database_id = settings.get("database_id") or "(default)"
    mode = settings.get("mode")

    if mode == "emulator":
        emulator_host = settings.get("emulator_host")
        if emulator_host:
            os.environ["FIRESTORE_EMULATOR_HOST"] = str(emulator_host)
        return firestore.Client(
            project=project_id,
            database=database_id,
            credentials=AnonymousCredentials(),
        )

    os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
    creds_path = settings.get("credentials_path")
    credentials = None
    if creds_path:
        expanded = str(Path(creds_path).expanduser())
        credentials = service_account.Credentials.from_service_account_file(expanded)

    return firestore.Client(
        project=project_id,
        database=database_id,
        credentials=credentials,
    )


def _failure_reason(error: Exception, settings: dict[str, Any]) -> str:
    text_err = str(error).lower()
    if "deadline" in text_err or "timeout" in text_err or "timed out" in text_err:
        return "Timed out waiting for Firestore to respond."
    if "permission" in text_err or "unauthenticated" in text_err or "403" in text_err:
        return "Firestore rejected the credentials or permissions for this project."
    if "not found" in text_err or "404" in text_err:
        return "The Firestore database or project was not found."
    if "unavailable" in text_err or "connection refused" in text_err or "failed to connect" in text_err:
        if settings.get("mode") == "emulator":
            host = settings.get("emulator_host") or "127.0.0.1:8080"
            return f"Could not reach the Firestore emulator at {host}. Make sure it is running."
        return "Could not reach Cloud Firestore."
    if "credentials" in text_err or "default credentials" in text_err:
        return "Google Cloud credentials were not found or could not be loaded."
    return "Firestore connection failed."


def test_connection(
    timeout_seconds: int = 5,
    settings_override: dict[str, Any] | None = None,
) -> DbTestResult:
    settings = settings_override if settings_override is not None else firestore_settings()
    mode = settings["mode"]
    project_id = settings["project_id"]
    database_id = settings["database_id"]

    if mode == "unconfigured":
        return DbTestResult(
            ok=False,
            message=(
                "Firestore is not configured. Set FIRESTORE_EMULATOR_HOST for the local "
                "emulator, or FIREBASE_PROJECT_ID with Google credentials for Cloud Firestore."
            ),
            mode=mode,
            project_id=project_id,
            database_id=database_id,
        )

    if mode == "cloud" and settings.get("credentials_exists") is False:
        return DbTestResult(
            ok=False,
            message="The configured GOOGLE_APPLICATION_CREDENTIALS file does not exist.",
            mode=mode,
            project_id=project_id,
            database_id=database_id,
        )

    if not settings["configured"]:
        return DbTestResult(
            ok=False,
            message="FIREBASE_PROJECT_ID (or GOOGLE_CLOUD_PROJECT) is required for Cloud Firestore.",
            mode=mode,
            project_id=project_id,
            database_id=database_id,
        )

    client = None
    prev_emulator_host = os.environ.get("FIRESTORE_EMULATOR_HOST")
    start = time.monotonic()
    try:
        client = make_target_client(settings)
        # Lightweight existence check — verifies project, database, auth, and reachability.
        client.collection("_langhar_health").document("ping").get(timeout=timeout_seconds)
        latency_ms = int((time.monotonic() - start) * 1000)
        target_label = (
            f"Firestore emulator ({settings['emulator_host']})"
            if mode == "emulator"
            else "Cloud Firestore"
        )
        return DbTestResult(
            ok=True,
            message=(
                f"Connected to {target_label} — project '{project_id}', "
                f"database '{database_id}'."
            ),
            mode=mode,
            project_id=project_id,
            database_id=database_id,
            latency_ms=latency_ms,
        )
    except Exception as err:  # noqa: BLE001 - sanitized message only
        return DbTestResult(
            ok=False,
            message=_failure_reason(err, settings),
            mode=mode,
            project_id=project_id,
            database_id=database_id,
        )
    finally:
        if settings_override is not None:
            if prev_emulator_host is None:
                os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
            else:
                os.environ["FIRESTORE_EMULATOR_HOST"] = prev_emulator_host
        if client is not None and hasattr(client, "close"):
            client.close()


_SHARED_LOCK = threading.Lock()
_SHARED: dict[str, Any] = {"key": None, "client": None}


def get_shared_target_client() -> Any | None:
    """Process-wide cached client for read paths (avoids per-request channel setup).

    Rebuilt automatically when the active Firestore settings change. Callers
    must NOT close the returned client.
    """
    cfg = load_firestore_config()
    if cfg is None:
        return None
    key = repr(sorted((k, str(v)) for k, v in cfg.items()))
    with _SHARED_LOCK:
        if _SHARED["client"] is None or _SHARED["key"] != key:
            old = _SHARED["client"]
            _SHARED["client"] = make_target_client(cfg)
            _SHARED["key"] = key
            if old is not None and hasattr(old, "close"):
                try:
                    old.close()
                except Exception:  # noqa: BLE001
                    pass
        return _SHARED["client"]


def build_configured_target_client() -> Any | None:
    """Load the active Firestore config and return a target client, or None if unconfigured."""
    cfg = load_firestore_config()
    if cfg is None:
        return None
    return make_target_client(cfg)
