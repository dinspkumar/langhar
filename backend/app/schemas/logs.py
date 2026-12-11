"""Schemas for the application logs endpoint."""
from __future__ import annotations

from pydantic import BaseModel


class LogEntry(BaseModel):
    line_number: int
    timestamp: str | None = None
    level: str
    logger: str | None = None
    message: str


class LogsResponse(BaseModel):
    path: str
    exists: bool
    size_bytes: int
    total_lines: int
    entries: list[LogEntry]
