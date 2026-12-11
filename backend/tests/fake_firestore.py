"""In-memory fake matching the google-cloud-firestore Client surface used by Langhar."""

from __future__ import annotations

import copy
from typing import Any


class FakeSnapshot:
    def __init__(self, ref: FakeDocRef, data: dict[str, Any] | None):
        self.reference = ref
        self.id = ref.id
        self.exists = data is not None
        self._data = copy.deepcopy(data) if data is not None else None

    def to_dict(self) -> dict[str, Any] | None:
        return copy.deepcopy(self._data) if self._data is not None else None


class FakeDocRef:
    def __init__(self, col: FakeCollection, doc_id: str):
        self._col = col
        self.id = doc_id

    @property
    def reference(self) -> FakeDocRef:
        return self

    def get(self, timeout: float | None = None) -> FakeSnapshot:
        _ = timeout
        if self._col._client.fail_ping:
            raise RuntimeError("Unavailable: Firestore emulator unreachable")
        return FakeSnapshot(self, self._col._docs.get(self.id))

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        if merge and self.id in self._col._docs:
            merged = copy.deepcopy(self._col._docs[self.id])
            merged.update(copy.deepcopy(data))
            self._col._docs[self.id] = merged
        else:
            self._col._docs[self.id] = copy.deepcopy(data)

    def delete(self) -> None:
        self._col._docs.pop(self.id, None)


class FakeQuery:
    def __init__(self, col: FakeCollection, filters: list[tuple[str, str, Any]]):
        self._col = col
        self._filters = filters

    def where(self, *, filter: Any) -> FakeQuery:
        return FakeQuery(
            self._col,
            [*self._filters, (filter.field_path, filter.op_string, filter.value)],
        )

    def select(self, field_paths) -> FakeQuery:
        q = FakeQuery(self._col, self._filters)
        q._fields = list(field_paths)
        return q

    def count(self):
        return _FakeCount(sum(1 for _ in self.stream()))

    _fields: list[str] | None = None

    def stream(self):
        for doc_id, data in list(self._col._docs.items()):
            if all(_matches(data.get(field), op, val) for field, op, val in self._filters):
                if self._fields is not None:
                    data = {k: v for k, v in data.items() if k in self._fields}
                yield FakeSnapshot(FakeDocRef(self._col, doc_id), data)


class _FakeCount:
    def __init__(self, n: int):
        self._n = n

    def get(self):
        class _Agg:
            def __init__(self, v):
                self.value = v

        return [[_Agg(self._n)]]


def _matches(actual: Any, op: str, expected: Any) -> bool:
    if op == "==":
        return actual == expected
    if actual is None:
        return False
    if op == ">=":
        return actual >= expected
    if op == "<=":
        return actual <= expected
    if op == ">":
        return actual > expected
    if op == "<":
        return actual < expected
    if op == "in":
        return actual in expected
    raise ValueError(f"Unsupported filter op in FakeQuery: {op!r}")


class FakeCollection:
    def __init__(self, client: FakeFirestoreClient, name: str):
        self._client = client
        self.name = name
        self._docs: dict[str, dict[str, Any]] = {}

    def document(self, doc_id: str) -> FakeDocRef:
        return FakeDocRef(self, doc_id)

    def where(self, *, filter: Any) -> FakeQuery:
        return FakeQuery(self, [(filter.field_path, filter.op_string, filter.value)])

    def select(self, field_paths) -> FakeQuery:
        return FakeQuery(self, []).select(field_paths)

    def count(self):
        return FakeQuery(self, []).count()

    def stream(self):
        for doc_id, data in list(self._docs.items()):
            yield FakeSnapshot(FakeDocRef(self, doc_id), data)


class FakeWriteBatch:
    def __init__(self, client: FakeFirestoreClient):
        self._client = client
        self._ops: list[tuple[str, FakeDocRef, dict[str, Any] | None, bool]] = []

    def set(self, ref: FakeDocRef, data: dict[str, Any], merge: bool = False) -> None:
        self._ops.append(("set", ref, copy.deepcopy(data), merge))

    def delete(self, ref: FakeDocRef) -> None:
        self._ops.append(("delete", ref, None, False))

    def commit(self) -> None:
        if len(self._ops) > 500:
            raise ValueError(f"Firestore batch limit exceeded: {len(self._ops)} > 500")
        for kind, ref, data, merge in self._ops:
            if kind == "set":
                assert data is not None
                ref.set(data, merge=merge)
            elif kind == "delete":
                ref.delete()
        self._ops.clear()


class FakeFirestoreClient:
    def __init__(self, *, fail_ping: bool = False):
        self.fail_ping = fail_ping
        self._collections: dict[str, FakeCollection] = {}
        self.closed = False

    def collection(self, name: str) -> FakeCollection:
        col = self._collections.get(name)
        if col is None:
            col = FakeCollection(self, name)
            self._collections[name] = col
        return col

    def get_all(self, references: list[FakeDocRef], field_paths=None):
        _ = field_paths
        for ref in references:
            yield ref.get()

    def batch(self) -> FakeWriteBatch:
        return FakeWriteBatch(self)

    def close(self) -> None:
        self.closed = True
