import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from app.core import meta_db

    for var in (
        "FIRESTORE_EMULATOR_HOST",
        "FIREBASE_PROJECT_ID",
        "GOOGLE_CLOUD_PROJECT",
        "FIRESTORE_DATABASE_ID",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "USE_CLOUD_FIRESTORE",
    ):
        monkeypatch.delenv(var, raising=False)

    monkeypatch.setenv("META_DB_PATH", str(tmp_path / "meta.db"))
    for engine in meta_db._engines.values():
        engine.dispose()
    meta_db._engines.clear()

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client

    for engine in meta_db._engines.values():
        engine.dispose()
    meta_db._engines.clear()
