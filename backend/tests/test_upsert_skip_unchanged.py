from app.core.meta_db import session_scope
from app.models.meta import TallyDocRecord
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
