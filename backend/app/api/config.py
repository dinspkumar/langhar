"""Target Firestore configuration, credentials upload, and connectivity test."""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.core.config import (
    apply_firestore_env,
    data_dir,
    firestore_settings,
    firestore_settings_details,
    resolve_firestore_settings,
)
from app.core.meta_db import get_db_session
from app.models.meta import FirestoreConfigRecord
from app.schemas import (
    DbConfigDetailsOut,
    DbConfigIn,
    DbConfigOut,
    DbCredentialsUploadIn,
    DbCredentialsUploadOut,
    DbTestResult,
)
from app.services.target_db import test_connection

router = APIRouter(prefix="/api/config", tags=["config"])

DbSession = Annotated[Session, Depends(get_db_session)]


def _details_out(settings: dict[str, Any]) -> DbConfigDetailsOut:
    return DbConfigDetailsOut(
        configured=settings["configured"],
        mode=settings["mode"],
        project_id=settings["project_id"],
        database_id=settings["database_id"],
        emulator_host=settings["emulator_host"],
        credentials_source=settings["credentials_source"],
        credentials_path=settings.get("credentials_path"),
        source=settings.get("source", "none"),
    )


@router.get("/db", response_model=DbConfigOut)
def get_db_config() -> DbConfigOut:
    settings = firestore_settings()
    return DbConfigOut(
        configured=settings["configured"],
        mode=settings["mode"],
        project_id=settings["project_id"],
        database_id=settings["database_id"],
        emulator_host=settings["emulator_host"],
        credentials_source=settings["credentials_source"],
    )


@router.get("/db/details", response_model=DbConfigDetailsOut)
def get_db_config_details() -> DbConfigDetailsOut:
    return _details_out(firestore_settings_details())


@router.put("/db", response_model=DbConfigDetailsOut)
def save_db_config(payload: DbConfigIn, session: DbSession) -> DbConfigDetailsOut:
    resolved = resolve_firestore_settings(
        mode=payload.mode,
        project_id=payload.project_id,
        database_id=payload.database_id,
        emulator_host=payload.emulator_host,
        credentials_path=payload.credentials_path,
    )
    if resolved["mode"] == "cloud":
        if resolved.get("credentials_exists") is False:
            raise HTTPException(
                status_code=422,
                detail="The specified service account JSON file does not exist.",
            )
        if not resolved["project_id"]:
            raise HTTPException(
                status_code=422,
                detail="Project ID is required for Cloud Firestore.",
            )

    row = session.get(FirestoreConfigRecord, 1)
    if row is None:
        row = FirestoreConfigRecord(id=1)
        session.add(row)

    row.mode = resolved["mode"]
    row.project_id = resolved["project_id"]
    row.database_id = resolved["database_id"]
    row.emulator_host = resolved["emulator_host"] or ""
    row.credentials_path = resolved["credentials_path"] or ""
    session.commit()

    apply_firestore_env(resolved)
    resolved["source"] = "saved"
    return _details_out(resolved)


@router.delete("/db", status_code=204)
def delete_db_config(session: DbSession) -> Response:
    row = session.get(FirestoreConfigRecord, 1)
    if row is not None:
        session.delete(row)
        session.commit()
    return Response(status_code=204)


@router.post("/db/credentials", response_model=DbCredentialsUploadOut)
def upload_db_credentials(payload: DbCredentialsUploadIn) -> DbCredentialsUploadOut:
    try:
        parsed = json.loads(payload.content)
    except ValueError as err:
        raise HTTPException(status_code=422, detail="Invalid JSON file.") from err

    if not isinstance(parsed, dict) or parsed.get("type") != "service_account":
        raise HTTPException(
            status_code=422,
            detail="Expected a Firebase/Google Cloud service account JSON file.",
        )

    target_dir = data_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / "firebase-service-account.json"
    dest.write_text(json.dumps(parsed, indent=2), encoding="utf-8")

    return DbCredentialsUploadOut(
        credentials_path=str(dest),
        project_id=str(parsed.get("project_id") or "").strip(),
    )


@router.post("/db/test", response_model=DbTestResult)
def test_db_config(
    payload: Annotated[dict[str, Any] | None, Body()] = None,
) -> DbTestResult:
    if payload:
        draft = DbConfigIn.model_validate(payload)
        resolved = resolve_firestore_settings(
            mode=draft.mode,
            project_id=draft.project_id,
            database_id=draft.database_id,
            emulator_host=draft.emulator_host,
            credentials_path=draft.credentials_path,
        )
        return test_connection(settings_override=resolved)
    return test_connection()
