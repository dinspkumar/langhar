"""Portable export/import API: download the SQLite Tally store as JSON and import it back."""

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

_DEFAULT_MAX_IMPORT_BYTES = 256 * 1024 * 1024
_UPLOAD_CHUNK_BYTES = 1024 * 1024


def _max_import_bytes() -> int:
    """Upload size cap; overridable via ``LANGHAR_MAX_IMPORT_BYTES``."""
    raw = os.environ.get("LANGHAR_MAX_IMPORT_BYTES", "").strip()
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_MAX_IMPORT_BYTES
    return value if value > 0 else _DEFAULT_MAX_IMPORT_BYTES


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
    # Spool the upload to disk in chunks instead of holding bytes + decoded
    # text + parsed objects simultaneously; oversized uploads are rejected
    # before anything is parsed.
    max_bytes = _max_import_bytes()
    fd, tmp_name = tempfile.mkstemp(prefix="langhar-import-", suffix=".json")
    tmp_path = Path(tmp_name)
    total = 0
    try:
        with os.fdopen(fd, "wb") as spool:
            while chunk := await file.read(_UPLOAD_CHUNK_BYTES):
                total += len(chunk)
                if total > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Export file exceeds the {max_bytes}-byte import limit.",
                    )
                spool.write(chunk)
    except BaseException:
        _remove_temp_file(tmp_path)
        raise

    def _parse_and_import() -> dict:
        try:
            with tmp_path.open("r", encoding="utf-8") as handle:
                data = json.load(handle)
        except (UnicodeDecodeError, json.JSONDecodeError, OSError) as err:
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

    try:
        return await run_in_threadpool(_parse_and_import)
    finally:
        _remove_temp_file(tmp_path)
