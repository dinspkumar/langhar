"""SQLite engine and session helpers for langhar.db."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import db_path
from app.models.meta import Base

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


def init_meta_db() -> None:
    Base.metadata.create_all(get_engine())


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
