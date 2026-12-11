"""Meta-store models (local SQLite). Holds the Tally endpoint config and
sync-run records; Firestore settings come from environment / ADC."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class TallyConfigRecord(Base):
    """Singleton row (id = 1) with the Tally Prime endpoint entered in the
    frontend set-up page. Holds no secrets."""

    __tablename__ = "tally_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False, default=9000)
    # Expected company name; empty means "whatever single company is loaded".
    company: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    timeout_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SyncRunRecord(Base):
    """One manual sync run. Kept in the local meta-store (not Firestore) so
    the history page and run-status polling keep working even when Firestore
    is unreachable."""

    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # running | succeeded | partial | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    company_name: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    tally_host: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    tally_port: Mapped[int] = mapped_column(Integer, nullable=False, default=9000)
    from_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    to_date: Mapped[str] = mapped_column(String(10), nullable=False, default="")
    # [{"name": ..., "status": ..., "count": int, "error": str | null,
    #   "started_at": iso | null, "finished_at": iso | null}]
    steps: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    # {"ledgers": 12, "vouchers": 340, ...}
    counts: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class CompanyProfileRecord(Base):
    """Singleton row (id = 1) holding the editable billing details printed on
    generated invoice and delivery-note PDFs."""

    __tablename__ = "company_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    company_name: Mapped[str] = mapped_column(String(200), nullable=False)
    tagline: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    gstin: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    pan: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    phone: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    email: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class FirestoreConfigRecord(Base):
    """Singleton row (id = 1) holding user-saved Firestore target settings."""

    __tablename__ = "firestore_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # "emulator" | "cloud"
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="emulator")
    project_id: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    database_id: Mapped[str] = mapped_column(String(255), nullable=False, default="(default)")
    emulator_host: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    credentials_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
