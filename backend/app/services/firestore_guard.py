"""Cloud Firestore quota guard and write helpers.

Keeps sync inside Firestore limits when pointing at a real project:

* Spark (free) daily quotas: 50k reads / 20k writes / 20k deletes. A
  persisted per-day counter (day rolls over at midnight Pacific, like the
  real quota) refuses work that would exceed a safety budget instead of
  letting Firestore fail with ``RESOURCE_EXHAUSTED`` mid-run. Because syncs
  skip unchanged documents, re-running the next day resumes cheaply.
* Per-document 1 MiB and per-commit 10 MiB limits (size estimation helpers).
* Retry with exponential backoff on ``RESOURCE_EXHAUSTED``/``UNAVAILABLE``.

Enforcement applies to Cloud mode only; the emulator is unlimited. Tune with
``FIRESTORE_DAILY_READ_LIMIT`` / ``FIRESTORE_DAILY_WRITE_LIMIT`` /
``FIRESTORE_DAILY_DELETE_LIMIT`` (``0`` disables; Blaze plan users usually
want ``0``).
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, TypeVar

from app.core.config import firestore_settings

logger = logging.getLogger("langhar.sync")

T = TypeVar("T")

# ~90% of the Spark quotas.
_DEFAULTS = {"reads": 45_000, "writes": 18_000, "deletes": 18_000}
_ENV = {
    "reads": "FIRESTORE_DAILY_READ_LIMIT",
    "writes": "FIRESTORE_DAILY_WRITE_LIMIT",
    "deletes": "FIRESTORE_DAILY_DELETE_LIMIT",
}

MAX_DOC_BYTES = 950_000  # Firestore hard limit is 1 MiB (1,048,576)
MAX_COMMIT_BYTES = 8_000_000  # Firestore hard limit is 10 MiB per request
MAX_BATCH_OPS = 500
_USAGE_FILE = Path(__file__).resolve().parents[2] / "data" / "firestore_usage.json"
_lock = threading.Lock()


class FirestoreQuotaError(RuntimeError):
    """Raised when the daily safety budget would be exceeded."""


def _quota_day() -> str:
    # Firestore quotas reset at midnight Pacific time (approximated as UTC-8).
    return (datetime.now(timezone.utc) + timedelta(hours=-8)).date().isoformat()


def _limit(kind: str) -> int:
    raw = (os.getenv(_ENV[kind]) or "").strip()
    return int(raw) if raw.isdigit() else _DEFAULTS[kind]


def _enforced() -> bool:
    try:
        return firestore_settings().get("mode") == "cloud"
    except Exception:  # pragma: no cover - defensive
        return False


def _load() -> dict[str, Any]:
    try:
        data = json.loads(_USAGE_FILE.read_text(encoding="utf-8"))
        if data.get("day") == _quota_day():
            return data
    except (OSError, ValueError):
        pass
    return {"day": _quota_day(), "reads": 0, "writes": 0, "deletes": 0}


def _save(data: dict[str, Any]) -> None:
    try:
        _USAGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _USAGE_FILE.write_text(json.dumps(data), encoding="utf-8")
    except OSError:  # pragma: no cover - best effort
        logger.warning("Could not persist Firestore usage counters")


def usage_snapshot() -> dict[str, Any]:
    with _lock:
        data = _load()
    return {
        **data,
        "limits": {k: _limit(k) for k in _DEFAULTS},
        "enforced": _enforced(),
    }


def charge(kind: str, count: int) -> None:
    """Record ``count`` operations; raise if it would blow the daily budget."""
    if count <= 0 or not _enforced():
        return
    with _lock:
        data = _load()
        limit = _limit(kind)
        if limit and data[kind] + count > limit:
            raise FirestoreQuotaError(
                f"Daily Firestore {kind} budget reached ({data[kind]}/{limit}). "
                "Unchanged documents are skipped, so re-run the sync after the "
                "quota resets (midnight Pacific), narrow the date range, or "
                f"raise {_ENV[kind]} / set it to 0 on a paid plan."
            )
        data[kind] += count
        _save(data)


def estimate_bytes(doc: dict[str, Any]) -> int:
    return len(json.dumps(doc, default=str, ensure_ascii=False).encode("utf-8"))


def fit_document(doc: dict[str, Any], key: str) -> dict[str, Any] | None:
    """Return ``doc`` shrunk under the 1 MiB limit, or None if impossible."""
    if estimate_bytes(doc) <= MAX_DOC_BYTES:
        return doc
    slim = dict(doc)
    slim["raw_payload"] = None  # the largest, least useful field
    if estimate_bytes(slim) <= MAX_DOC_BYTES:
        logger.warning("Dropped raw_payload of %s (document too large)", key)
        return slim
    logger.error("Skipping %s: document exceeds Firestore 1 MiB limit", key)
    return None


def with_backoff(fn: Callable[[], T], *, attempts: int = 6) -> T:
    """Retry transient quota/availability errors with exponential backoff."""
    delay = 1.0
    for attempt in range(attempts):
        try:
            return fn()
        except Exception as err:  # noqa: BLE001
            name = err.__class__.__name__
            transient = name in {"ResourceExhausted", "ServiceUnavailable", "Aborted"}
            if not transient or attempt == attempts - 1:
                raise
            logger.warning("Firestore %s, retrying in %.0fs", name, delay)
            time.sleep(delay)
            delay = min(delay * 2, 30.0)
    raise RuntimeError("unreachable")  # pragma: no cover
