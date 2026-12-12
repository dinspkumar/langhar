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


def _parse_entries(lines: list[str], start_line_number: int = 1) -> list[LogEntry]:
    entries: list[LogEntry] = []
    for idx, line in enumerate(lines, start=start_line_number):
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


def _count_total_lines(path) -> int:
    """Line count (splitlines semantics) via a fast C-level newline scan."""
    total = 0
    last_byte = b""
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            total += chunk.count(b"\n")
            last_byte = chunk[-1:]
    if last_byte and last_byte != b"\n":
        total += 1
    return total


def _tail_raw_lines(path, wanted_entries: int) -> list[str]:
    """Return complete lines from the end of the file holding at least
    ``wanted_entries`` entry starts, growing the tail window until it does.

    Multi-line entries (continuation lines) are safe: the last
    ``wanted_entries`` entries are fully inside the window once it contains
    that many entry starts, and any leading orphan continuation parses into
    a placeholder entry that the caller's slice drops.
    """
    size = path.stat().st_size
    tail_size = min(size, max(64 * 1024, wanted_entries * 512))
    while True:
        offset = size - tail_size
        with path.open("rb") as handle:
            handle.seek(offset)
            raw = handle.read(tail_size)
        lines = raw.decode("utf-8", errors="replace").splitlines()
        if offset > 0 and lines:
            lines = lines[1:]  # first line is a partial fragment
        starts = sum(1 for line in lines if _LOG_LINE_RE.match(line))
        if offset == 0 or starts >= wanted_entries:
            return lines
        tail_size = min(size, tail_size * 2)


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

    if not level and not (q and q.strip()):
        # Unfiltered fast path: tail from the end and parse only the lines
        # that can be returned, instead of regex-parsing the whole file
        # (up to the 2 MiB rotation cap) to keep the last ``lines`` entries.
        total_lines = _count_total_lines(path)
        tail_lines = _tail_raw_lines(path, lines)
        first_line_number = total_lines - len(tail_lines) + 1
        entries = _parse_entries(tail_lines, start_line_number=first_line_number)
        return LogsResponse(
            path=str(path),
            exists=True,
            size_bytes=size_bytes,
            total_lines=total_lines,
            entries=entries[-lines:],
        )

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
