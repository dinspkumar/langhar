"""Tally connection config: test / save / get / delete (Phase 3).

Mirrors the DB config endpoints in ``app.api.config``. The Tally endpoint
holds no secrets. Saving does not require Tally to be reachable — the test
endpoint is where reachability is checked, and the sync run re-checks it.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.core.meta_db import get_db_session
from app.models.meta import TallyConfigRecord
from app.schemas import TallyConfigIn, TallyConfigOut, TallyTestResult
from app.tally.client import TallyClient

router = APIRouter(prefix="/api/config", tags=["config"])

DbSession = Annotated[Session, Depends(get_db_session)]


def _build_tally_client(host: str, port: int, company: str, timeout_seconds: int) -> TallyClient:
    """Seam for tests: module-level factory, patchable via monkeypatch."""
    return TallyClient(host=host, port=port, company=company or None, timeout=timeout_seconds)


def _get_row(session: Session) -> TallyConfigRecord | None:
    return session.get(TallyConfigRecord, 1)


def _to_out(row: TallyConfigRecord | None) -> TallyConfigOut:
    if row is None:
        return TallyConfigOut(
            configured=False,
            host="localhost",
            port=9000,
            company="",
            timeout_seconds=30,
            configured_at=None,
        )
    return TallyConfigOut(
        configured=True,
        host=row.host,
        port=row.port,
        company=row.company,
        timeout_seconds=row.timeout_seconds,
        configured_at=row.created_at,
    )


@router.post("/tally/test", response_model=TallyTestResult)
def test_tally_config(payload: TallyConfigIn) -> TallyTestResult:
    client = _build_tally_client(payload.host, payload.port, payload.company, payload.timeout_seconds)
    outcome = client.check_connection()
    return TallyTestResult(
        ok=outcome.ok,
        message=outcome.message,
        companies=outcome.companies,
        active_company=outcome.active_company,
        latency_ms=outcome.latency_ms,
    )


@router.post("/tally", response_model=TallyConfigOut)
def save_tally_config(payload: TallyConfigIn, session: DbSession) -> TallyConfigOut:
    row = _get_row(session)
    if row is None:
        row = TallyConfigRecord(id=1)
        session.add(row)
    row.host = payload.host
    row.port = payload.port
    row.company = payload.company
    row.timeout_seconds = payload.timeout_seconds
    session.commit()
    session.refresh(row)
    return _to_out(row)


@router.get("/tally", response_model=TallyConfigOut)
def get_tally_config(session: DbSession) -> TallyConfigOut:
    return _to_out(_get_row(session))


@router.delete("/tally", status_code=204)
def delete_tally_config(session: DbSession) -> Response:
    row = _get_row(session)
    if row is not None:
        session.delete(row)
        session.commit()
    return Response(status_code=204)
