"""Application log inspection, download, and clearing endpoints."""
from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from app.core.logging_setup import log_file_path
from app.schemas.logs import LogEntry, LogsResponse

router = APIRouter(prefix="/api/logs", tags=["logs"])

_LOG_LINE_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:,\d+)?)\s+\[([A-Z]+)\]\s+([^:]+):\s*(.*)$"
)

_LEVEL_GROUPS: dict[str, set[str]] = {
    "ERROR": {"ERROR", "CRITICAL"},
    "WARNING": {"WARNING", "ERROR", "CRITICAL"},
    "INFO": {"INFO", "WARNING", "ERROR", "CRITICAL"},
    "DEBUG": {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"},
}


def _parse_entries(lines: list[str]) -> list[LogEntry]:
    entries: list[LogEntry] = []
    for idx, line in enumerate(lines, start=1):
        match = _LOG_LINE_RE.match(line)
        if match:
            timestamp, level, logger_name, message = match.groups()
            entries.append(
                LogEntry(
                    line_number=idx,
                    timestamp=timestamp,
                    level=level.upper(),
                    logger=logger_name.strip(),
                    message=message,
                )
            )
        elif entries:
            entries[-1].message = f"{entries[-1].message}\n{line}" if entries[-1].message else line
        else:
            entries.append(
                LogEntry(
                    line_number=idx,
                    timestamp=None,
                    level="INFO",
                    logger=None,
                    message=line,
                )
            )
    return entries


@router.get("", response_model=LogsResponse)
def get_logs(
    lines: int = Query(200, ge=1, le=2000),
    level: str | None = Query(None, description="Minimum log level filter: ERROR, WARNING, INFO, DEBUG"),
    q: str | None = Query(None, description="Case-insensitive text filter"),
) -> LogsResponse:
    path = log_file_path()
    if not path.is_file():
        return LogsResponse(
            path=str(path),
            exists=False,
            size_bytes=0,
            total_lines=0,
            entries=[],
        )

    size_bytes = path.stat().st_size
    raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    entries = _parse_entries(raw_lines)

    if level:
        normalized = level.strip().upper()
        allowed = _LEVEL_GROUPS.get(normalized, {normalized})
        entries = [entry for entry in entries if entry.level in allowed]

    if q and q.strip():
        needle = q.strip().lower()
        entries = [
            entry
            for entry in entries
            if needle in entry.message.lower()
            or (entry.logger and needle in entry.logger.lower())
            or needle in entry.level.lower()
        ]

    return LogsResponse(
        path=str(path),
        exists=True,
        size_bytes=size_bytes,
        total_lines=len(raw_lines),
        entries=entries[-lines:],
    )


@router.get("/download")
def download_logs() -> FileResponse:
    path = log_file_path()
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Log file not found")
    return FileResponse(
        path,
        media_type="text/plain; charset=utf-8",
        filename="langhar.log",
    )


@router.delete("")
def clear_logs() -> dict[str, bool]:
    path = log_file_path()
    if path.is_file():
        path.write_text("", encoding="utf-8")
    return {"cleared": True}
