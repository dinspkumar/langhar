"""Health status endpoint."""

from fastapi import APIRouter

from app.core.config import firestore_settings
from app.core.meta_db import session_scope
from app.models.meta import TallyConfigRecord

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health")
def health() -> dict[str, str | bool]:
    db_configured = bool(firestore_settings()["configured"])
    tally_configured = False
    try:
        with session_scope() as session:
            tally_configured = session.get(TallyConfigRecord, 1) is not None
    except Exception:  # noqa: BLE001 - health must stay responsive
        tally_configured = False
    return {"status": "ok", "db_configured": db_configured, "tally_configured": tally_configured}
