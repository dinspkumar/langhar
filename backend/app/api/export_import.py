"""Portable export/import API: download the SQLite Tally store as JSON and import it back."""

import inspect
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.core.meta_db import session_scope
from app.services import sync_engine
from app.services.portable_export import (
    FORMAT_VERSION,
    import_export,
    validate_export,
    write_export,
)

router = APIRouter(prefix="/api/export", tags=["export"])


def _remove_temp_file(path: str | Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


@router.get("/download")
def download_export(
    from_date: str | None = None, to_date: str | None = None
) -> FileResponse:
    fd, tmp_name = tempfile.mkstemp(prefix="langhar-export-", suffix=".json")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with session_scope() as session:
            write_export(
                session,
                tmp_path,
                project_id="sqlite",
                from_date=from_date or None,
                to_date=to_date or None,
            )
    except Exception:
        _remove_temp_file(tmp_path)
        raise
    filename = f"langhar-export-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    return FileResponse(
        tmp_path,
        media_type="application/json",
        filename=filename,
        background=BackgroundTask(_remove_temp_file, tmp_path),
    )


@router.post("/import")
async def import_export_file(file: UploadFile = File(...)) -> dict:
    body = file.read()
    if inspect.isawaitable(body):
        body = await body

    def _parse_and_import() -> dict:
        try:
            text = (
                body.decode("utf-8")
                if isinstance(body, (bytes, bytearray))
                else body
            )
            data = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError, TypeError, AttributeError) as err:
            raise HTTPException(
                status_code=422, detail=f"Invalid export file: {err}"
            ) from err
        try:
            validate_export(data)
        except ValueError as err:
            raise HTTPException(status_code=422, detail=str(err)) from err
        try:
            with session_scope() as session:
                imported = import_export(session, data)
        except ValueError as err:
            raise HTTPException(status_code=422, detail=str(err)) from err
        finally:
            sync_engine.bump_data_version()  # invalidate cached read responses
        return {"format_version": FORMAT_VERSION, "imported": imported}

    return await run_in_threadpool(_parse_and_import)
