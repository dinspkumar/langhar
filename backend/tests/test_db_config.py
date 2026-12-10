import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fake_firestore import FakeFirestoreClient


def test_unconfigured_by_default(client):
    resp = client.get("/api/config/db")
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "configured": False,
        "mode": "unconfigured",
        "project_id": "",
        "database_id": "(default)",
        "emulator_host": None,
        "credentials_source": "none",
    }


def test_health_reflects_env(client, monkeypatch):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "db_configured": False, "tally_configured": False}

    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["db_configured"] is True


def test_emulator_config_and_test_connection(client, monkeypatch):
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "demo-langhar")

    cfg = client.get("/api/config/db").json()
    assert cfg["configured"] is True
    assert cfg["mode"] == "emulator"
    assert cfg["project_id"] == "demo-langhar"
    assert cfg["emulator_host"] == "127.0.0.1:8080"
    assert cfg["credentials_source"] == "emulator"

    fake = FakeFirestoreClient()
    monkeypatch.setattr("app.services.target_db.make_target_client", lambda _cfg: fake)
    res = client.post("/api/config/db/test", json={}).json()
    assert res["ok"] is True
    assert res["mode"] == "emulator"
    assert res["project_id"] == "demo-langhar"
    assert fake.closed is True


def test_cloud_service_account_detection_and_missing_file(client, monkeypatch, tmp_path):
    creds_file = tmp_path / "sa.json"
    creds_file.write_text(json.dumps({"project_id": "prod-langhar"}), encoding="utf-8")

    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(creds_file))
    cfg = client.get("/api/config/db").json()
    assert cfg["configured"] is True
    assert cfg["mode"] == "cloud"
    assert cfg["project_id"] == "prod-langhar"
    assert cfg["credentials_source"] == "service_account"

    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(tmp_path / "missing.json"))
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "prod-langhar")
    missing_cfg = client.get("/api/config/db").json()
    assert missing_cfg["configured"] is False
    res = client.post("/api/config/db/test", json={}).json()
    assert res["ok"] is False
    assert "does not exist" in res["message"]


def test_test_connection_unconfigured_and_unreachable(client, monkeypatch):
    res = client.post("/api/config/db/test", json={}).json()
    assert res["ok"] is False
    assert "not configured" in res["message"].lower()

    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    monkeypatch.setattr(
        "app.services.target_db.make_target_client",
        lambda _cfg: FakeFirestoreClient(fail_ping=True),
    )
    fail_res = client.post("/api/config/db/test", json={}).json()
    assert fail_res["ok"] is False
    assert "could not reach the firestore emulator at 127.0.0.1:8080" in fail_res["message"].lower()
