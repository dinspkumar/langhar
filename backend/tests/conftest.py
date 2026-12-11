import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from app.core import meta_db

    monkeypatch.setenv("LANGHAR_DB_PATH", str(tmp_path / "langhar.db"))
    monkeypatch.delenv("META_DB_PATH", raising=False)
    for engine in meta_db._engines.values():
        engine.dispose()
    meta_db._engines.clear()
    meta_db._sessionmakers.clear()

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client

    for engine in meta_db._engines.values():
        engine.dispose()
    meta_db._engines.clear()
    meta_db._sessionmakers.clear()
