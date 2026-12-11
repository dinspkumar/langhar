"""Pydantic schemas for Tally connection config."""

from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, Field, StringConstraints


class TallyConfigIn(BaseModel):
    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    port: int = Field(default=9000, ge=1, le=65535)
    # Expected company name; blank = accept the single loaded company.
    company: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    timeout_seconds: int = Field(default=30, ge=1, le=300)


class TallyConfigOut(BaseModel):
    configured: bool
    host: str
    port: int
    company: str
    timeout_seconds: int
    configured_at: Optional[datetime] = None


class TallyTestResult(BaseModel):
    ok: bool
    message: str
    companies: list[str] = Field(default_factory=list)
    active_company: Optional[str] = None
    latency_ms: Optional[int] = None
