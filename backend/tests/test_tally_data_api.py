"""Tests for the synced Tally data read APIs (/api/tally/*)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from fake_firestore import FakeFirestoreClient
from test_sync_engine import FakeTallyClient

from app.api import tally_data as tally_data_api
from app.core.meta_db import session_scope
from app.services import sync_engine


def _seed_synced_firestore(fs_client: FakeFirestoreClient) -> None:
    fake_tally = FakeTallyClient()
    run_id = sync_engine.create_run_record(
        session_factory=session_scope,
        tally_host="localhost",
        tally_port=9000,
        from_date="2024-01-01",
        to_date="2024-02-15",
        company_name="Acme Traders",
    )
    result = sync_engine.run_sync(
        run_id,
        tally_cfg={"host": "localhost", "port": 9000, "company": "Acme Traders"},
        target_client_factory=lambda: fs_client,
        client_factory=lambda _cfg: fake_tally,
        from_date="2024-01-01",
        to_date="2024-02-15",
        meta_session_factory=session_scope,
    )
    assert result["status"] == "succeeded"


def test_tally_data_requires_firestore_config(client, monkeypatch):
    monkeypatch.setattr(tally_data_api, "_build_target_client", lambda: None)
    resp = client.get("/api/tally/overview")
    assert resp.status_code == 422


def test_tally_data_endpoints_serve_synced_collections(client, monkeypatch):
    fs_client = FakeFirestoreClient()
    _seed_synced_firestore(fs_client)
    monkeypatch.setattr(tally_data_api, "_build_target_client", lambda: fs_client)

    overview = client.get("/api/tally/overview")
    assert overview.status_code == 200
    ov = overview.json()
    assert ov["counts"]["vouchers"] == 2
    assert ov["counts"]["ledgers"] == 2
    assert ov["counts"]["stock_items"] == 1
    assert ov["companies"][0]["name"] == "Acme Traders"
    assert ov["last_run"]["status"] == "succeeded"

    vouchers_resp = client.get("/api/tally/vouchers")
    assert vouchers_resp.status_code == 200
    v_body = vouchers_resp.json()
    assert v_body["total"] == 2
    assert "Sales" in v_body["voucher_types"]
    first = v_body["vouchers"][0]
    assert first["party"]["name"] == "Acme Traders"
    assert len(first["ledger_entries"]) >= 2
    jan_vouchers = [v for v in v_body["vouchers"] if v["date"] == "2024-01-15"]
    assert len(jan_vouchers) == 1
    assert jan_vouchers[0]["taxes"]["cgst"] == 90.0
    assert jan_vouchers[0]["taxes"]["sgst"] == 90.0

    filtered = client.get("/api/tally/vouchers", params={"from_date": "2024-02-01"})
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1

    ledgers = client.get("/api/tally/ledgers")
    assert ledgers.status_code == 200
    assert ledgers.json()["total"] == 2

    stock = client.get("/api/tally/stock-items")
    assert stock.status_code == 200
    assert stock.json()["total"] == 1
    assert stock.json()["stock_items"][0]["name"] == "Wheat"

    tb = client.get("/api/tally/trial-balance")
    assert tb.status_code == 200
    tb_body = tb.json()
    assert tb_body["total"] >= 2
    assert tb_body["period_from"] == "2024-01-01"
    assert tb_body["totals"]["debit"] >= 0

    masters = client.get("/api/tally/masters")
    assert masters.status_code == 200
    assert len(masters.json()["companies"]) == 1
    assert len(masters.json()["units"]) == 1


def test_clear_firestore_data_deletes_all_collections(client, monkeypatch):
    fs_client = FakeFirestoreClient()
    _seed_synced_firestore(fs_client)
    monkeypatch.setattr(tally_data_api, "_build_target_client", lambda: fs_client)

    resp = client.delete("/api/tally/data")
    assert resp.status_code == 200
    body = resp.json()
    assert body["cleared"] is True
    assert body["deleted_total"] > 0
    assert body["collections"]["vouchers"] == 2
    assert body["collections"]["ledgers"] == 2

    overview = client.get("/api/tally/overview")
    assert overview.status_code == 200
    assert overview.json()["counts"]["vouchers"] == 0
    assert overview.json()["counts"]["ledgers"] == 0


def test_clear_firestore_data_conflicts_while_sync_running(client, monkeypatch):
    from app.models.meta import SyncRunRecord

    fs_client = FakeFirestoreClient()
    monkeypatch.setattr(tally_data_api, "_build_target_client", lambda: fs_client)

    with session_scope() as session:
        session.add(SyncRunRecord(status="running", steps=[], counts={}))

    resp = client.delete("/api/tally/data")
    assert resp.status_code == 409
    assert "in progress" in resp.json()["detail"]


def test_read_responses_are_cached_and_invalidated_on_write(client, monkeypatch):
    fs_client = FakeFirestoreClient()
    _seed_synced_firestore(fs_client)
    monkeypatch.setattr(tally_data_api, "_build_target_client", lambda: fs_client)

    first = client.get("/api/tally/ledgers").json()
    assert first["total"] == 2

    # Direct write that bypasses sync_engine: cached response is still served.
    fs_client.collection("ledgers").document("zzz").set({"name": "Zed", "external_id": "zzz"})
    assert client.get("/api/tally/ledgers").json()["total"] == 2

    # A tracked write (version bump) invalidates the cache.
    sync_engine.bump_data_version()
    assert client.get("/api/tally/ledgers").json()["total"] == 3


def test_voucher_window_filter_and_projection(client, monkeypatch):
    fs_client = FakeFirestoreClient()
    _seed_synced_firestore(fs_client)
    monkeypatch.setattr(tally_data_api, "_build_target_client", lambda: fs_client)

    body = client.get(
        "/api/tally/vouchers",
        params={"from_date": "2024-01-01", "to_date": "2024-01-31"},
    ).json()
    assert body["total"] == 1
    assert body["vouchers"][0]["date"] == "2024-01-15"
