"""SQLite models for Langhar (langhar.db): config, sync history, and synced Tally data."""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Index, Integer, String, Text, func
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
    """One manual sync run."""

    __tablename__ = "sync_runs"
    __table_args__ = (Index("ix_sync_runs_status", "status"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # running | succeeded | partial | failed | cancelled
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


class TallyDocRecord(Base):
    """Synced Tally master, voucher, or trial balance record stored in SQLite."""

    __tablename__ = "tally_docs"
    __table_args__ = (
        Index("ix_tally_docs_col_vdate", "collection", "voucher_date"),
        Index("ix_tally_docs_col_vtype_vdate", "collection", "voucher_type", "voucher_date"),
        Index("ix_tally_docs_col_name", "collection", "name"),
        Index("ix_tally_docs_col_period", "collection", "period_from", "period_to"),
    )

    collection: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(String(256), primary_key=True)
    external_id: Mapped[str] = mapped_column(String(256), nullable=False)
    name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    voucher_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    voucher_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    voucher_number: Mapped[str | None] = mapped_column(String(120), nullable=True)
    party_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    party_ledger_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    vehicle_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    total_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    item_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    period_from: Mapped[str | None] = mapped_column(String(10), nullable=True)
    period_to: Mapped[str | None] = mapped_column(String(10), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(32), nullable=False)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)
