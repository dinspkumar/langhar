"""Target Firestore status and connectivity test (env-var / ADC driven)."""

from fastapi import APIRouter

from app.core.config import firestore_settings
from app.schemas import DbConfigOut, DbTestResult
from app.services.target_db import test_connection

router = APIRouter(prefix="/api/config", tags=["config"])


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


@router.post("/db/test", response_model=DbTestResult)
def test_db_config() -> DbTestResult:
    return test_connection()
