"""Sync run API tests: prerequisites, start/poll, conflict."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fake_firestore import FakeFirestoreClient
from test_sync_engine import FakeTallyClient

from app.core.meta_db import session_scope
from app.models.meta import SyncRunRecord


def configure_both(client, monkeypatch):
    tally_resp = client.post(
        "/api/config/tally",
        json={"host": "localhost", "port": 9000, "company": "", "timeout_seconds": 5},
    )
    assert tally_resp.status_code == 200
    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "127.0.0.1:8080")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "demo-langhar")


def patch_seams(monkeypatch, fake=None, fs_client=None):
    from app.api import sync as sync_api

    fake = fake or FakeTallyClient()
    fs_client = fs_client or FakeFirestoreClient()
    monkeypatch.setattr(sync_api, "_build_tally_client", lambda cfg: fake)
    monkeypatch.setattr(sync_api, "_build_target_client", lambda cfg: fs_client)
    return fake, fs_client


def wait_for_run(client, run_id, timeout=10.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/sync/runs/{run_id}").json()
        if last["status"] != "running":
            return last
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} still running: {last}")


def test_start_requires_tally_then_firestore_config(client, monkeypatch):
    resp = client.post("/api/sync/runs", json={})
    assert resp.status_code == 422
    assert "Tally" in resp.json()["detail"]

    client.post(
        "/api/config/tally",
        json={"host": "localhost", "port": 9000, "company": "", "timeout_seconds": 5},
    )
    resp = client.post("/api/sync/runs", json={})
    assert resp.status_code == 422
    assert "firestore" in resp.json()["detail"].lower()


def test_start_poll_list_and_detail(client, monkeypatch):
    configure_both(client, monkeypatch)
    patch_seams(monkeypatch)

    resp = client.post(
        "/api/sync/runs", json={"from_date": "2024-01-01", "to_date": "2024-02-15"}
    )
    assert resp.status_code == 202
    started = resp.json()
    assert started["status"] in ("running", "succeeded")
    assert started["from_date"] == "2024-01-01"

    finished = wait_for_run(client, started["id"])
    assert finished["status"] == "succeeded"
    assert finished["counts"]["vouchers"] == 2
    assert finished["counts"]["ledgers"] == 2
    step_names = [s["name"] for s in finished["steps"]]
    assert step_names[0] == "connection" and "trial_balance" in step_names

    listing = client.get("/api/sync/runs").json()
    assert [r["id"] for r in listing] == [started["id"]]

    bad = client.get("/api/sync/runs/99999")
    assert bad.status_code == 404


def test_start_conflicts_with_already_running_run(client, monkeypatch):
    configure_both(client, monkeypatch)
    with session_scope() as session:
        session.add(SyncRunRecord(status="running", steps=[], counts={}))
    resp = client.post("/api/sync/runs", json={})
    assert resp.status_code == 409
    assert "already in progress" in resp.json()["detail"]


def test_empty_history(client):
    assert client.get("/api/sync/runs").json() == []
