"""Sync run API tests: prerequisites, start/poll, conflict."""

import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_sync_engine import FakeTallyClient

from app.core.meta_db import session_scope
from app.models.meta import SyncRunRecord


def configure_tally(client):
    tally_resp = client.post(
        "/api/config/tally",
        json={"host": "localhost", "port": 9000, "company": "", "timeout_seconds": 5},
    )
    assert tally_resp.status_code == 200


def patch_seams(monkeypatch, fake=None):
    from app.api import sync as sync_api

    fake = fake or FakeTallyClient()
    monkeypatch.setattr(sync_api, "_build_tally_client", lambda cfg: fake)
    return fake


def wait_for_run(client, run_id, timeout=10.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/api/sync/runs/{run_id}").json()
        if last["status"] != "running":
            return last
        time.sleep(0.05)
    raise AssertionError(f"run {run_id} still running: {last}")


def test_start_requires_tally_config(client):
    resp = client.post("/api/sync/runs", json={})
    assert resp.status_code == 422
    assert "Tally" in resp.json()["detail"]


def test_start_poll_list_and_detail(client, monkeypatch):
    configure_tally(client)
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


def test_start_conflicts_with_already_running_run(client):
    configure_tally(client)
    with session_scope() as session:
        session.add(SyncRunRecord(status="running", steps=[], counts={}))
    resp = client.post("/api/sync/runs", json={})
    assert resp.status_code == 409
    assert "already in progress" in resp.json()["detail"]


def test_empty_history(client):
    assert client.get("/api/sync/runs").json() == []


def test_cancel_stale_and_non_running_runs(client):
    assert client.post("/api/sync/runs/99999/cancel").status_code == 404

    with session_scope() as session:
        running = SyncRunRecord(
            status="running",
            steps=[
                {"name": "connection", "status": "succeeded", "count": 1},
                {"name": "companies", "status": "running", "count": 0},
                {"name": "ledgers", "status": "pending", "count": 0},
            ],
            counts={},
        )
        done = SyncRunRecord(status="succeeded", steps=[], counts={})
        session.add_all([running, done])
        session.flush()
        running_id = running.id
        done_id = done.id

    conflict = client.post(f"/api/sync/runs/{done_id}/cancel")
    assert conflict.status_code == 409

    cancelled = client.post(f"/api/sync/runs/{running_id}/cancel")
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["status"] == "cancelled"
    assert body["error"] == "Cancelled by user."
    statuses = {s["name"]: s["status"] for s in body["steps"]}
    assert statuses["connection"] == "succeeded"
    assert statuses["companies"] == "failed"
    assert statuses["ledgers"] == "skipped"


def test_cancel_active_sync_run(client):
    import threading
    from app.services import sync_engine

    configure_tally(client)
    entered_vouchers = threading.Event()
    proceed_vouchers = threading.Event()

    class SlowTallyClient(FakeTallyClient):
        def fetch_vouchers(self, from_yyyymmdd, to_yyyymmdd):
            entered_vouchers.set()
            proceed_vouchers.wait(timeout=5.0)
            return super().fetch_vouchers(from_yyyymmdd, to_yyyymmdd)

    run_id = sync_engine.create_run_record(
        session_factory=session_scope,
        tally_host="localhost",
        tally_port=9000,
        from_date="2024-01-01",
        to_date="2024-02-15",
    )

    result_holder: dict = {}

    def _worker():
        result_holder["res"] = sync_engine.run_sync(
            run_id,
            tally_cfg={"host": "localhost", "port": 9000, "company": "", "timeout_seconds": 5},
            client_factory=lambda _cfg: SlowTallyClient(),
            from_date="2024-01-01",
            to_date="2024-02-15",
            meta_session_factory=session_scope,
        )

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()

    assert entered_vouchers.wait(timeout=5.0)
    cancel_resp = client.post(f"/api/sync/runs/{run_id}/cancel")
    assert cancel_resp.status_code == 200
    proceed_vouchers.set()
    thread.join(timeout=5.0)

    assert result_holder["res"]["status"] == "cancelled"
    finished = client.get(f"/api/sync/runs/{run_id}").json()
    assert finished["status"] == "cancelled"
    assert finished["error"] == "Cancelled by user."
    assert not sync_engine.is_run_active(run_id)


# -- Auto-sync today at app startup -------------------------------------------


def test_auto_sync_startup_env_toggle(monkeypatch):
    from app.core.config import auto_sync_today_on_startup

    monkeypatch.delenv("LANGHAR_AUTO_SYNC_ON_STARTUP", raising=False)
    assert auto_sync_today_on_startup() is True
    monkeypatch.setenv("LANGHAR_AUTO_SYNC_ON_STARTUP", "0")
    assert auto_sync_today_on_startup() is False
    monkeypatch.setenv("LANGHAR_AUTO_SYNC_ON_STARTUP", "off")
    assert auto_sync_today_on_startup() is False
    monkeypatch.setenv("LANGHAR_AUTO_SYNC_ON_STARTUP", "1")
    assert auto_sync_today_on_startup() is True


def test_auto_sync_skipped_without_tally_config(client):
    from app.api import sync as sync_api

    assert sync_api.run_auto_today_sync() is None
    assert client.get("/api/sync/runs").json() == []


def test_auto_sync_skipped_when_run_already_running(client, monkeypatch):
    from app.api import sync as sync_api

    configure_tally(client)
    patch_seams(monkeypatch)
    with session_scope() as session:
        session.add(SyncRunRecord(status="running", steps=[], counts={}))

    assert sync_api.run_auto_today_sync() is None
    runs = client.get("/api/sync/runs").json()
    assert len(runs) == 1 and runs[0]["status"] == "running"


def test_auto_sync_skipped_when_tally_unreachable(client, monkeypatch):
    from app.api import sync as sync_api

    configure_tally(client)
    # Ambiguous company -> check_connection() reports ok=False.
    patch_seams(monkeypatch, FakeTallyClient(ambiguous=True))

    assert sync_api.run_auto_today_sync() is None
    assert client.get("/api/sync/runs").json() == []


def test_auto_sync_today_runs_single_day_window(client, monkeypatch):
    from app.api import sync as sync_api

    configure_tally(client)
    fake = patch_seams(monkeypatch)

    thread = sync_api.start_auto_today_sync()
    thread.join(timeout=10.0)
    assert not thread.is_alive()

    today = date.today().isoformat()
    runs = client.get("/api/sync/runs").json()
    assert len(runs) == 1
    assert runs[0]["from_date"] == today and runs[0]["to_date"] == today
    assert runs[0]["status"] == "succeeded"
    # The fake's vouchers are dated 2024, so a today window queries no rows.
    assert fake.voucher_calls == [(today.replace("-", ""), today.replace("-", ""))]


def _startup_runs(tmp_path, monkeypatch, enabled):
    """Seed a Tally config, start the app (lifespan), return its sync runs."""
    from fastapi.testclient import TestClient

    from app.core import meta_db
    from app.core.meta_db import init_meta_db
    from app.main import app
    from app.models.meta import TallyConfigRecord

    monkeypatch.setenv("LANGHAR_DB_PATH", str(tmp_path / "langhar.db"))
    monkeypatch.delenv("META_DB_PATH", raising=False)
    monkeypatch.setenv("LANGHAR_AUTO_SYNC_ON_STARTUP", "1" if enabled else "0")
    for engine in meta_db._engines.values():
        engine.dispose()
    meta_db._engines.clear()
    meta_db._sessionmakers.clear()

    init_meta_db()
    with session_scope() as session:
        session.add(
            TallyConfigRecord(
                id=1, host="localhost", port=9000, company="", timeout_seconds=5
            )
        )
    patch_seams(monkeypatch)

    with TestClient(app) as startup_client:
        deadline = time.time() + 10.0
        runs = []
        while time.time() < deadline:
            runs = startup_client.get("/api/sync/runs").json()
            if not runs or runs[0]["status"] != "running":
                break
            time.sleep(0.05)
    return runs


def test_app_startup_auto_syncs_today(tmp_path, monkeypatch):
    runs = _startup_runs(tmp_path, monkeypatch, enabled=True)

    today = date.today().isoformat()
    assert len(runs) == 1
    assert runs[0]["from_date"] == today and runs[0]["to_date"] == today
    assert runs[0]["status"] == "succeeded"


def test_app_startup_auto_sync_disabled_by_env(tmp_path, monkeypatch):
    assert _startup_runs(tmp_path, monkeypatch, enabled=False) == []
