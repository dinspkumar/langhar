"""Sync run API: start a run, list runs, get one run.

Runs execute in a FastAPI ``BackgroundTasks`` worker after the 202
response; progress is polled from the ``sync_runs`` table in SQLite.
At app startup, today's data is synced automatically on a background
thread (see ``start_auto_today_sync``).
"""

import logging
import threading
from datetime import date, datetime, timezone
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import desc
from sqlalchemy.orm import Session

from app.core.meta_db import get_db_session, session_scope
from app.models.meta import SyncRunRecord, TallyConfigRecord
from app.schemas import SyncRunCreate as SyncRunCreateSchema
from app.schemas import SyncRunOut, SyncStepOut
from app.services import sync_engine
from app.tally.client import TallyClient

logger = logging.getLogger("langhar.sync")

router = APIRouter(prefix="/api/sync", tags=["sync"])

DbSession = Annotated[Session, Depends(get_db_session)]


# -- Injectable seams (patched by tests) ------------------------------------


def _build_tally_client(tally_cfg: dict) -> TallyClient:
    return TallyClient(
        host=tally_cfg.get("host") or "localhost",
        port=int(tally_cfg.get("port") or 9000),
        company=tally_cfg.get("company") or None,
        timeout=int(tally_cfg.get("timeout_seconds") or 30),
    )


def _tally_config_dict(tally_row: TallyConfigRecord) -> dict:
    return {
        "host": tally_row.host,
        "port": tally_row.port,
        "company": tally_row.company,
        "timeout_seconds": tally_row.timeout_seconds,
    }


# -- Mapping -----------------------------------------------------------------


def _to_out(row: SyncRunRecord) -> SyncRunOut:
    steps = []
    for step in row.steps or []:
        if not isinstance(step, dict):
            continue
        steps.append(
            SyncStepOut(
                name=str(step.get("name", "")),
                status=step.get("status", "pending")
                if step.get("status")
                in ("pending", "running", "succeeded", "failed", "skipped")
                else "pending",
                count=int(step.get("count") or 0),
                error=step.get("error"),
                started_at=step.get("started_at"),
                finished_at=step.get("finished_at"),
            )
        )
    status = (
        row.status
        if row.status in ("running", "succeeded", "partial", "failed", "cancelled")
        else "running"
    )
    return SyncRunOut(
        id=row.id,
        status=status,
        company_name=row.company_name or "",
        tally_host=row.tally_host or "",
        tally_port=row.tally_port or 9000,
        from_date=row.from_date or "",
        to_date=row.to_date or "",
        steps=steps,
        counts=dict(row.counts or {}),
        error=row.error or "",
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


# -- Auto-sync at startup -----------------------------------------------------
#
# When the app starts, today's data is synced in the background so today's
# vouchers are available for invoice / delivery-note generation without a
# manual sync. Skipped (logged only, no run recorded) when Tally is not
# configured, another run is already in progress, or Tally Prime is not
# reachable yet — a manual sync then records the detailed failure as usual.


def run_auto_today_sync() -> int | None:
    """Sync today only, synchronously. Returns the new run id, or None if skipped."""
    today = date.today().isoformat()
    with session_scope() as session:
        tally_row = session.get(TallyConfigRecord, 1)
        if tally_row is None:
            logger.info("Auto-sync skipped: Tally connection is not configured.")
            return None
        tally_cfg = _tally_config_dict(tally_row)
        running = (
            session.query(SyncRunRecord)
            .filter(SyncRunRecord.status == "running")
            .one_or_none()
        )
        if running is not None:
            logger.info(
                "Auto-sync skipped: sync run #%s is already in progress.", running.id
            )
            return None

    try:
        outcome = _build_tally_client(tally_cfg).check_connection()
    except Exception as err:  # noqa: BLE001 - auto-sync must never crash startup
        logger.warning("Auto-sync skipped: Tally connection check failed (%s).", err)
        return None
    if not outcome.ok:
        logger.warning("Auto-sync skipped: %s", outcome.message)
        return None

    run_id = sync_engine.create_run_record(
        tally_host=tally_cfg["host"],
        tally_port=tally_cfg["port"],
        from_date=today,
        to_date=today,
        company_name=tally_cfg["company"],
    )
    logger.info("Auto-sync started run #%s for %s.", run_id, today)
    sync_engine.run_sync(
        run_id,
        tally_cfg=tally_cfg,
        client_factory=lambda cfg: _build_tally_client(cfg),
        from_date=today,
        to_date=today,
        all_history=False,
        meta_session_factory=session_scope,
    )
    return run_id


def start_auto_today_sync() -> threading.Thread:
    """Start today's auto-sync on a daemon thread so app startup never blocks."""

    def _worker() -> None:
        try:
            run_auto_today_sync()
        except Exception:  # noqa: BLE001 - logged; a manual sync can be retried
            logger.exception(
                "Auto-sync at startup failed; start a sync manually from the Sync page."
            )

    thread = threading.Thread(
        target=_worker, daemon=True, name="langhar-auto-sync"
    )
    thread.start()
    return thread


# -- Endpoints ----------------------------------------------------------------


@router.post("/runs", response_model=SyncRunOut, status_code=202)
def start_run(
    payload: SyncRunCreateSchema,
    background_tasks: BackgroundTasks,
    session: DbSession,
) -> SyncRunOut:
    tally_row = session.get(TallyConfigRecord, 1)
    if tally_row is None:
        raise HTTPException(
            status_code=422,
            detail="Tally connection is not configured. Save the Tally setup first.",
        )
    running = (
        session.query(SyncRunRecord)
        .filter(SyncRunRecord.status == "running")
        .one_or_none()
    )
    if running is not None:
        raise HTTPException(
            status_code=409,
            detail=f"A sync run (#{running.id}) is already in progress.",
        )

    tally_cfg = _tally_config_dict(tally_row)
    run_id = sync_engine.create_run_record(
        tally_host=tally_cfg["host"],
        tally_port=tally_cfg["port"],
        from_date=payload.from_date or "",
        to_date=payload.to_date or "",
        company_name=tally_cfg["company"],
    )

    def _execute() -> None:
        sync_engine.run_sync(
            run_id,
            tally_cfg=tally_cfg,
            client_factory=lambda cfg: _build_tally_client(cfg),
            from_date=payload.from_date,
            to_date=payload.to_date,
            all_history=payload.all_history,
            meta_session_factory=session_scope,
        )

    background_tasks.add_task(_execute)

    with session_scope() as fresh:
        row = fresh.get(SyncRunRecord, run_id)
        assert row is not None
        return _to_out(row)


@router.get("/runs", response_model=list[SyncRunOut])
def list_runs(
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[SyncRunOut]:
    rows = (
        session.query(SyncRunRecord)
        .order_by(desc(SyncRunRecord.id))
        .limit(limit)
        .all()
    )
    return [_to_out(row) for row in rows]


@router.get("/runs/{run_id}", response_model=SyncRunOut)
def get_run(run_id: int, session: DbSession) -> SyncRunOut:
    row = session.get(SyncRunRecord, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"Sync run {run_id} was not found.")
    return _to_out(row)


@router.post("/runs/{run_id}/cancel", response_model=SyncRunOut)
def cancel_run(run_id: int, session: DbSession) -> SyncRunOut:
    row = session.get(SyncRunRecord, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"Sync run {run_id} was not found.")
    if row.status != "running":
        raise HTTPException(
            status_code=409,
            detail=f"Sync run #{run_id} is not running (status: {row.status}).",
        )

    # If the run is not executing in this process (e.g. left over from a crash),
    # mark it cancelled immediately so it does not block future sync runs.
    if not sync_engine.is_run_active(run_id):
        now_iso = datetime.now(timezone.utc).isoformat()
        steps = [dict(s) for s in (row.steps or [])]
        for step in steps:
            if step.get("status") == "running":
                step["status"] = "failed"
                step["error"] = "Cancelled by user."
                step["finished_at"] = now_iso
            elif step.get("status") == "pending":
                step["status"] = "skipped"
                step["finished_at"] = now_iso
        row.steps = steps
        row.status = "cancelled"
        row.error = "Cancelled by user."
        row.finished_at = datetime.now(timezone.utc)
        session.commit()
        session.refresh(row)
    else:
        sync_engine.request_cancel(run_id)

    return _to_out(row)
