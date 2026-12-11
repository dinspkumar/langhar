"""Pydantic schemas for Tally sync runs and step progress."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

SyncRunStatus = Literal["running", "succeeded", "partial", "failed", "cancelled"]
SyncStepStatus = Literal["pending", "running", "succeeded", "failed", "skipped"]


class SyncRunCreate(BaseModel):
    # ISO dates (yyyy-mm-dd) from the frontend date inputs, or YYYYMMDD.
    # Both optional: the backend defaults to the current Indian financial
    # year (1 Apr) through today, or company books_from when all_history=True.
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    all_history: bool = False


class SyncStepOut(BaseModel):
    name: str
    status: SyncStepStatus
    count: int = 0
    error: Optional[str] = None
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None


class SyncRunOut(BaseModel):
    id: int
    status: SyncRunStatus
    company_name: str
    tally_host: str
    tally_port: int
    from_date: str
    to_date: str
    steps: list[SyncStepOut] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    error: str = ""
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None
