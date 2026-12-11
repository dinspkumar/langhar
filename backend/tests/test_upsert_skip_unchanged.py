from app.services.sync_engine import upsert_docs_batch
from tests.fake_firestore import FakeFirestoreClient


def test_unchanged_docs_are_not_rewritten_and_changed_ones_are():
    fs = FakeFirestoreClient()
    items = [('a', {'name': 'A', 'amount': '1.00'}), ('b', {'name': 'B'})]
    assert len(upsert_docs_batch(fs, 'ledgers', items)) == 2
    created = fs.collection('ledgers')._docs['a']['created_at']

    assert upsert_docs_batch(fs, 'ledgers', items) == {}  # nothing written

    changed = [('a', {'name': 'A', 'amount': '2.00'}), ('b', {'name': 'B'})]
    written = upsert_docs_batch(fs, 'ledgers', changed)
    assert list(written) == ['a']
    assert fs.collection('ledgers')._docs['a']['created_at'] == created
