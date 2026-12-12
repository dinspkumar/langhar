"""Tests for the synced Tally data read APIs (/api/tally/*)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_sync_engine import FakeTallyClient

from app.core.meta_db import session_scope
from app.models.meta import SyncRunRecord, TallyDocRecord
from app.services import sync_engine


def _seed_synced_data() -> None:
    fake_tally = FakeTallyClient()
    run_id = sync_engine.create_run_record(
        session_factory=session_scope,
        tally_host="localhost",
        tally_port=9000,
        from_date="2024-01-01",
        to_date="2024-02-15",
        company_name="Acme Traders",
    ).id
    result = sync_engine.run_sync(
        run_id,
        tally_cfg={"host": "localhost", "port": 9000, "company": "Acme Traders"},
        client_factory=lambda _cfg: fake_tally,
        from_date="2024-01-01",
        to_date="2024-02-15",
        meta_session_factory=session_scope,
    )
    assert result["status"] == "succeeded"


def test_tally_data_endpoints_serve_synced_collections(client):
    _seed_synced_data()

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
    assert v_body["total_synced"] == 2
    assert "Sales" in v_body["voucher_types"]
    assert v_body["summary"]["distinct_parties"] >= 1
    first = v_body["vouchers"][0]
    assert first["party"]["name"] == "Acme Traders"
    assert "ledger_entries" not in first
    assert "inventory_entries" not in first

    jan_vouchers = [v for v in v_body["vouchers"] if v["date"] == "2024-01-15"]
    assert len(jan_vouchers) == 1
    jan_detail_resp = client.get(f"/api/tally/vouchers/{jan_vouchers[0]['doc_id']}")
    assert jan_detail_resp.status_code == 200
    jan_detail = jan_detail_resp.json()
    assert len(jan_detail["ledger_entries"]) >= 2
    assert jan_detail["taxes"]["cgst"] == 90.0
    assert jan_detail["taxes"]["sgst"] == 90.0

    missing_detail = client.get("/api/tally/vouchers/does-not-exist")
    assert missing_detail.status_code == 404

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


def test_clear_tally_data_deletes_all_collections(client):
    _seed_synced_data()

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


def test_clear_tally_data_conflicts_while_sync_running(client):
    with session_scope() as session:
        session.add(SyncRunRecord(status="running", steps=[], counts={}))

    resp = client.delete("/api/tally/data")
    assert resp.status_code == 409
    assert "in progress" in resp.json()["detail"]


def test_read_responses_are_cached_and_invalidated_on_write(client):
    _seed_synced_data()

    first = client.get("/api/tally/ledgers").json()
    assert first["total"] == 2

    # Direct SQLite write bypassing sync_engine: cached response is still served.
    with session_scope() as session:
        session.add(
            TallyDocRecord(
                collection="ledgers",
                id="zzz",
                external_id="zzz",
                name="Zed",
                content_hash="0" * 32,
                data={"name": "Zed", "external_id": "zzz"},
                created_at="2024-01-01T00:00:00+00:00",
                updated_at="2024-01-01T00:00:00+00:00",
            )
        )
    assert client.get("/api/tally/ledgers").json()["total"] == 2

    # A tracked write (version bump) invalidates the cache.
    sync_engine.bump_data_version()
    assert client.get("/api/tally/ledgers").json()["total"] == 3


def test_voucher_window_filter_and_projection(client):
    _seed_synced_data()

    body = client.get(
        "/api/tally/vouchers",
        params={"from_date": "2024-01-01", "to_date": "2024-01-31"},
    ).json()
    assert body["total"] == 1
    assert body["total_synced"] == 2
    assert body["vouchers"][0]["date"] == "2024-01-15"


def test_voucher_pagination_search_and_sort(client):
    _seed_synced_data()

    page1 = client.get(
        "/api/tally/vouchers",
        params={"page": 1, "page_size": 1, "sort": "date", "order": "asc"},
    ).json()
    assert page1["total"] == 2
    assert page1["page"] == 1
    assert page1["page_size"] == 1
    assert len(page1["vouchers"]) == 1
    assert page1["vouchers"][0]["date"] == "2024-01-15"

    page2 = client.get(
        "/api/tally/vouchers",
        params={"page": 2, "page_size": 1, "sort": "date", "order": "asc"},
    ).json()
    assert len(page2["vouchers"]) == 1
    assert page2["vouchers"][0]["date"] == "2024-02-10"

    searched = client.get(
        "/api/tally/vouchers",
        params={"q": "Acme", "voucher_type": ["Sales"]},
    ).json()
    assert searched["total"] == 2

    empty_search = client.get(
        "/api/tally/vouchers",
        params={"q": "nonexistent-party-xyz"},
    ).json()
    assert empty_search["total"] == 0
    assert empty_search["total_synced"] == 2
    assert empty_search["summary"]["distinct_parties"] == 0


def test_voucher_search_substring_short_fallback_and_cross_column(client):
    _seed_synced_data()

    # Mid-token substring: FTS5 trigram path, both parties are "Acme Traders".
    substring = client.get("/api/tally/vouchers", params={"q": "cme Trad"}).json()
    assert substring["total"] == 2
    assert substring["total_synced"] == 2

    # Too short for trigrams: LIKE fallback must still match.
    short = client.get("/api/tally/vouchers", params={"q": "ac"}).json()
    assert short["total"] == 2

    # A phrase spanning two columns matches neither column (old LIKE parity).
    cross = client.get("/api/tally/vouchers", params={"q": "Acme Sales"}).json()
    assert cross["total"] == 0
    assert cross["total_synced"] == 2
