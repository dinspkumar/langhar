"""Pydantic schemas for Firestore target status and Tally connection config."""

from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, StringConstraints

FirestoreMode = Literal["emulator", "cloud", "unconfigured"]
CredentialsSource = Literal["emulator", "service_account", "adc", "none"]


class DbConfigOut(BaseModel):
    configured: bool
    mode: FirestoreMode
    project_id: str
    database_id: str
    emulator_host: Optional[str] = None
    credentials_source: CredentialsSource


class DbConfigDetailsOut(DbConfigOut):
    credentials_path: Optional[str] = None
    source: Literal["saved", "env", "none"] = "none"


class DbConfigIn(BaseModel):
    mode: Literal["emulator", "cloud"]
    project_id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] = ""
    database_id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] = "(default)"
    emulator_host: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)]] = None
    credentials_path: Optional[Annotated[str, StringConstraints(strip_whitespace=True, max_length=1024)]] = None


class DbCredentialsUploadIn(BaseModel):
    content: Annotated[str, StringConstraints(min_length=2, max_length=262144)]


class DbCredentialsUploadOut(BaseModel):
    credentials_path: str
    project_id: str


class DbTestResult(BaseModel):
    ok: bool
    message: str
    mode: FirestoreMode = "unconfigured"
    project_id: str = ""
    database_id: str = "(default)"
    latency_ms: Optional[int] = None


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
