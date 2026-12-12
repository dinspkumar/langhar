"""SQLite engine and session helpers for langhar.db."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import db_path
from app.models.meta import Base

logger = logging.getLogger("langhar.meta_db")

_engines: dict[str, Engine] = {}
_sessionmakers: dict[str, tuple[Engine, sessionmaker[Session]]] = {}


def get_engine() -> Engine:
    path = db_path()
    key = str(path)
    engine = _engines.get(key)
    if engine is None:
        path.parent.mkdir(parents=True, exist_ok=True)
        engine = create_engine(
            f"sqlite:///{path}", connect_args={"check_same_thread": False}
        )

        @event.listens_for(engine, "connect")
        def _configure_sqlite(dbapi_conn, _record):  # noqa: ANN001
            cursor = dbapi_conn.cursor()
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

        _engines[key] = engine
        _sessionmakers[key] = (engine, sessionmaker(bind=engine, expire_on_commit=False))
    return engine


_TALLY_DOC_EXTRA_COLUMNS: tuple[tuple[str, str], ...] = (
    ("voucher_number", "VARCHAR(120)"),
    ("party_name", "VARCHAR(500)"),
    ("party_ledger_name", "VARCHAR(500)"),
    ("vehicle_number", "VARCHAR(64)"),
    ("total_paise", "INTEGER"),
    ("item_count", "INTEGER"),
)

_INDEX_STATEMENTS = (
    "CREATE INDEX IF NOT EXISTS ix_sync_runs_status ON sync_runs (status)",
    "CREATE INDEX IF NOT EXISTS ix_tally_docs_col_vtype_vdate ON tally_docs (collection, voucher_type, voucher_date)",
    "CREATE INDEX IF NOT EXISTS ix_tally_docs_col_name ON tally_docs (collection, name)",
)

# Voucher free-text search. The trigram tokenizer gives substring matching
# (LIKE '%…%' semantics) backed by an inverted index; the default unicode61
# tokenizer would only match whole tokens / prefixes. ``collection`` and
# ``doc_id`` are UNINDEXED join keys back to ``tally_docs``; rows are kept in
# sync by ``sync_engine.upsert_docs_batch`` / ``clear_target_data``.
_FTS_TABLE = "tally_docs_fts"
_FTS_CREATE_STATEMENT = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS tally_docs_fts USING fts5("
    "collection UNINDEXED, doc_id UNINDEXED, voucher_number, voucher_type, "
    "party_name, party_ledger_name, vehicle_number, external_id, "
    "tokenize='trigram')"
)
_FTS_BACKFILL_STATEMENT = """
    INSERT INTO tally_docs_fts
        (collection, doc_id, voucher_number, voucher_type, party_name,
         party_ledger_name, vehicle_number, external_id)
    SELECT collection, id,
           COALESCE(voucher_number, ''), COALESCE(voucher_type, ''),
           COALESCE(party_name, ''), COALESCE(party_ledger_name, ''),
           COALESCE(vehicle_number, ''), COALESCE(external_id, '')
    FROM tally_docs
    WHERE collection = 'vouchers'
"""


def init_meta_db() -> None:
    engine = get_engine()
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        existing_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(tally_docs)")).all()
        }
        added_cols = False
        for col_name, col_type in _TALLY_DOC_EXTRA_COLUMNS:
            if col_name not in existing_cols:
                conn.execute(
                    text(f"ALTER TABLE tally_docs ADD COLUMN {col_name} {col_type}")
                )
                added_cols = True
        if added_cols:
            conn.execute(
                text(
                    """
                    UPDATE tally_docs
                    SET
                        voucher_number = NULLIF(json_extract(data, '$.voucher_number'), ''),
                        party_name = NULLIF(
                            COALESCE(
                                NULLIF(json_extract(data, '$.party_name'), ''),
                                json_extract(data, '$.party_ledger_name')
                            ),
                            ''
                        ),
                        party_ledger_name = NULLIF(json_extract(data, '$.party_ledger_name'), ''),
                        vehicle_number = NULLIF(json_extract(data, '$.vehicle_number'), ''),
                        total_paise = CAST(COALESCE(json_extract(data, '$.total_amount_paise'), 0) AS INTEGER),
                        item_count = COALESCE(json_array_length(json_extract(data, '$.inventory_entries')), 0)
                    WHERE collection = 'vouchers' AND total_paise IS NULL
                    """
                )
            )
        for ddl in _INDEX_STATEMENTS:
            conn.execute(text(ddl))
        _init_fts_table(conn)


def _init_fts_table(conn) -> None:
    """Create the voucher-search FTS5 table and backfill it when empty.

    Failure (SQLite built without FTS5) leaves search on the LIKE fallback,
    so it must never block startup.
    """
    try:
        conn.execute(text(_FTS_CREATE_STATEMENT))
        fts_count = conn.execute(text(f"SELECT COUNT(*) FROM {_FTS_TABLE}")).scalar_one()
        if not fts_count:
            conn.execute(text(_FTS_BACKFILL_STATEMENT))
    except Exception:  # noqa: BLE001 - search degrades to LIKE scans
        logger.warning("Voucher FTS5 table unavailable; search will use LIKE.", exc_info=True)


def get_sessionmaker() -> sessionmaker[Session]:
    engine = get_engine()
    key = str(db_path())
    cached = _sessionmakers.get(key)
    if cached is None or cached[0] is not engine:
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        _sessionmakers[key] = (engine, factory)
        return factory
    return cached[1]


@contextmanager
def session_scope() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db_session() -> Iterator[Session]:
    session = get_sessionmaker()()
    try:
        yield session
    finally:
        session.close()
