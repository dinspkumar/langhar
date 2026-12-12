from app.core.meta_db import session_scope
from app.models.meta import TallyDocRecord
from app.services import sync_engine
from app.services.sync_engine import upsert_docs_batch


def test_unchanged_docs_are_not_rewritten_and_changed_ones_are(client):
    items = [("a", {"name": "A", "amount": "1.00"}), ("b", {"name": "B"})]
    with session_scope() as session:
        assert len(upsert_docs_batch(session, "ledgers", items)) == 2
        row = session.get(TallyDocRecord, ("ledgers", "a"))
        assert row is not None
        created = row.created_at

    with session_scope() as session:
        assert upsert_docs_batch(session, "ledgers", items) == {}  # nothing written

    changed = [("a", {"name": "A", "amount": "2.00"}), ("b", {"name": "B"})]
    with session_scope() as session:
        written = upsert_docs_batch(session, "ledgers", changed)
        assert list(written) == ["a"]
        row = session.get(TallyDocRecord, ("ledgers", "a"))
        assert row is not None
        assert row.created_at == created


def test_raw_payload_off_by_default_and_excluded_from_hash(monkeypatch):
    monkeypatch.delenv("LANGHAR_STORE_RAW_PAYLOAD", raising=False)
    assert sync_engine._store_raw_payload() is False
    assert sync_engine._clean_raw({"A": 1}) is None

    monkeypatch.setenv("LANGHAR_STORE_RAW_PAYLOAD", "1")
    assert sync_engine._store_raw_payload() is True
    assert sync_engine._clean_raw({"A": 1}) == {"A": 1}

    with_raw = {
        "name": "A",
        "amount": "1.00",
        "raw_payload": {"BIG": "x" * 1000},
        "entries": [{"ledger_name": "Sales", "raw_payload": {"LEDGER": "y" * 500}}],
    }
    without_raw = {
        "name": "A",
        "amount": "1.00",
        "raw_payload": None,
        "entries": [{"ledger_name": "Sales", "raw_payload": None}],
    }
    assert sync_engine._content_hash(with_raw) == sync_engine._content_hash(without_raw)
    changed = {**without_raw, "amount": "2.00"}
    assert sync_engine._content_hash(changed) != sync_engine._content_hash(without_raw)
