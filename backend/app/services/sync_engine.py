"""Sync engine (Firestore): Tally Prime -> Cloud Firestore, manually run.

Steps, in order: connection (with the unambiguous-company rule) ->
companies -> ledger groups -> ledgers -> stock groups -> units ->
stock items -> godowns -> vouchers (monthly DayBook chunks) ->
trial balance. Every step is recorded on the meta-store ``SyncRunRecord``
so the UI can poll progress; a failed *critical* step (connection /
companies / ledgers) aborts the run, a failed later step leaves the run
``partial``.

All target writes are idempotent upserts keyed by ``external_id`` (the
Tally GUID, or a stable synthetic hash when Tally supplies none) used as the
Firestore document ID. Voucher documents embed ``entries`` and
``inventory_entries`` so re-syncing a voucher replaces its lines atomically.

Precision convention: money and quantities are stored as both exact decimal
strings and signed integer minor units (``*_paise`` / ``*_milli``).
Signed-money convention throughout: **positive = Dr, negative = Cr**.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
from collections.abc import Callable, Iterator
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from google.cloud.firestore_v1.base_query import FieldFilter

from app.core.meta_db import session_scope as default_session_scope
from app.models import target as t
from app.models.meta import SyncRunRecord
from app.services import firestore_guard as g
from app.tally.company import company_matches
from app.tally.parser import safe_decimal, safe_float

logger = logging.getLogger("langhar.sync")

STEP_NAMES = [
    "connection",
    "companies",
    "ledger_groups",
    "ledgers",
    "stock_groups",
    "stock_categories",
    "units",
    "stock_items",
    "godowns",
    "voucher_types",
    "cost_categories",
    "cost_centres",
    "currencies",
    "vouchers",
    "trial_balance",
]

CRITICAL_STEPS = {"connection", "companies", "ledgers"}

ZERO = Decimal("0")
_BATCH_SIZE = 500

_CANCEL_LOCK = threading.Lock()
_CANCELLED_RUNS: set[int] = set()
_ACTIVE_RUNS: set[int] = set()


_DATA_VERSION = 0


def data_version() -> int:
    """Monotonic counter bumped whenever target documents change (cache key)."""
    return _DATA_VERSION


def bump_data_version() -> None:
    global _DATA_VERSION
    with _CANCEL_LOCK:
        _DATA_VERSION += 1


class SyncCancelledError(Exception):
    """Raised when a running sync is cancelled by the user."""


def request_cancel(run_id: int) -> None:
    with _CANCEL_LOCK:
        _CANCELLED_RUNS.add(run_id)


def is_cancelled(run_id: int | None) -> bool:
    if run_id is None:
        return False
    with _CANCEL_LOCK:
        return run_id in _CANCELLED_RUNS


def is_run_active(run_id: int) -> bool:
    with _CANCEL_LOCK:
        return run_id in _ACTIVE_RUNS


def clear_cancel(run_id: int) -> None:
    with _CANCEL_LOCK:
        _CANCELLED_RUNS.discard(run_id)


# --------------------------------------------------------------------------
# Dates / ids / formatting
# --------------------------------------------------------------------------


def financial_year_start(day: date) -> date:
    """1 April of the Indian financial year containing ``day``."""
    return date(day.year, 4, 1) if day.month >= 4 else date(day.year - 1, 4, 1)


def parse_sync_date(value: str | date | None) -> date | None:
    """Accept ``YYYY-MM-DD``, ``YYYYMMDD`` or a date; ``None`` stays ``None``."""
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    s = str(value).strip()
    if not s:
        return None
    if len(s) == 8 and s.isdigit():
        s = f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return date.fromisoformat(s[:10])


def resolve_window(
    from_date: str | date | None, to_date: str | date | None
) -> tuple[date, date]:
    today = date.today()
    end = parse_sync_date(to_date) or today
    start = parse_sync_date(from_date) or financial_year_start(end)
    if start > end:
        start, end = end, start
    return start, end


def _yyyymmdd(day: date) -> str:
    return day.strftime("%Y%m%d")


def monthly_chunks(start: date, end: date) -> Iterator[tuple[date, date]]:
    """Calendar-month windows covering [start, end] inclusive."""
    cursor = start
    while cursor <= end:
        if cursor.month == 12:
            next_month = date(cursor.year + 1, 1, 1)
        else:
            next_month = date(cursor.year, cursor.month + 1, 1)
        chunk_last = date.fromordinal(next_month.toordinal() - 1)
        yield cursor, min(chunk_last, end)
        cursor = next_month


def synthetic_external_id(kind: str, parts: list[Any], guid: str = "") -> str:
    """The Tally GUID if present, else a stable hash of the identifying fields."""
    guid = (guid or "").strip()
    if guid:
        return guid
    joined = "|".join(str(p).strip().casefold() for p in parts if str(p).strip() != "")
    digest = hashlib.sha256(f"{kind}|{joined}".encode("utf-8")).hexdigest()[:40]
    return f"synthetic-{digest}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _money(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(round(safe_float(value), 2)))


def _str(value: Any, limit: int | None = None) -> str:
    text = "" if value is None else str(value)
    return text[:limit] if limit else text


def _friendly_error(err: Exception) -> str:
    message = str(err) or err.__class__.__name__
    message = re.sub(r"[a-zA-Z][a-zA-Z0-9+.-]*://\S+", "<connection>", message)
    return message.strip()[:500]


def _store_raw_payload() -> bool:
    """Set ``LANGHAR_STORE_RAW_PAYLOAD=0`` to skip storing raw Tally payloads
    (smaller documents; the portable export then carries no raw data)."""
    return os.environ.get("LANGHAR_STORE_RAW_PAYLOAD", "1").strip().lower() not in (
        "0",
        "false",
        "no",
    )


def _clean_raw(raw: Any) -> dict | None:
    if not _store_raw_payload():
        return None
    return raw if isinstance(raw, dict) else None


# --------------------------------------------------------------------------
# Run bookkeeping (meta store)
# --------------------------------------------------------------------------


def initial_steps() -> list[dict[str, Any]]:
    return [
        {
            "name": name,
            "status": "pending",
            "count": 0,
            "error": None,
            "started_at": None,
            "finished_at": None,
        }
        for name in STEP_NAMES
    ]


def create_run_record(
    session_factory: Callable = default_session_scope,
    *,
    tally_host: str = "",
    tally_port: int = 9000,
    from_date: str = "",
    to_date: str = "",
    company_name: str = "",
) -> int:
    with session_factory() as session:
        row = SyncRunRecord(
            status="running",
            company_name=company_name,
            tally_host=tally_host,
            tally_port=tally_port,
            from_date=from_date,
            to_date=to_date,
            steps=initial_steps(),
            counts={},
            error="",
        )
        session.add(row)
        session.flush()
        return int(row.id)


class _RunRecorder:
    """Persists per-step progress on the SyncRunRecord (fresh session per write)."""

    def __init__(self, run_id: int, session_factory: Callable):
        self.run_id = run_id
        self._factory = session_factory

    def _update(self, mutator: Callable[[SyncRunRecord], None]) -> None:
        with self._factory() as session:
            row = session.get(SyncRunRecord, self.run_id)
            if row is None:
                return
            mutator(row)

    @staticmethod
    def _step_in(row: SyncRunRecord, steps: list[dict], name: str) -> dict[str, Any]:
        for step in steps:
            if step.get("name") == name:
                return step
        step = {
            "name": name,
            "status": "pending",
            "count": 0,
            "error": None,
            "started_at": None,
            "finished_at": None,
        }
        steps.append(step)
        return step

    def start_step(self, name: str) -> None:
        def mutate(row: SyncRunRecord) -> None:
            steps = [dict(s) for s in (row.steps or [])]
            step = self._step_in(row, steps, name)
            step["status"] = "running"
            step["started_at"] = _now_iso()
            step["error"] = None
            row.steps = steps

        self._update(mutate)

    def finish_step(self, name: str, count: int) -> None:
        def mutate(row: SyncRunRecord) -> None:
            steps = [dict(s) for s in (row.steps or [])]
            step = self._step_in(row, steps, name)
            step["status"] = "succeeded"
            step["count"] = int(count)
            step["finished_at"] = _now_iso()
            row.steps = steps
            row.counts = {**dict(row.counts or {}), name: int(count)}

        self._update(mutate)

    def fail_step(self, name: str, error: str) -> None:
        def mutate(row: SyncRunRecord) -> None:
            steps = [dict(s) for s in (row.steps or [])]
            step = self._step_in(row, steps, name)
            step["status"] = "failed"
            step["error"] = error
            step["finished_at"] = _now_iso()
            row.steps = steps

        self._update(mutate)

    def skip_remaining(self, names: list[str]) -> None:
        def mutate(row: SyncRunRecord) -> None:
            steps = [dict(s) for s in (row.steps or [])]
            for step in steps:
                if step.get("name") in names and step.get("status") == "pending":
                    step["status"] = "skipped"
                    step["finished_at"] = _now_iso()
            row.steps = steps

        self._update(mutate)

    def finish_run(self, status: str, error: str = "", company_name: str | None = None) -> None:
        def mutate(row: SyncRunRecord) -> None:
            row.status = status
            row.error = error
            row.finished_at = datetime.now(timezone.utc)
            if company_name is not None:
                row.company_name = company_name

        self._update(mutate)


# --------------------------------------------------------------------------
# Firestore target helpers
# --------------------------------------------------------------------------


_HASH_FIELD = "_content_hash"
_NAME_MAPS: dict[tuple[int, str], dict[str, str]] = {}


def _content_hash(doc: dict[str, Any]) -> str:
    stable = {
        k: v for k, v in doc.items() if k not in ("created_at", "updated_at", _HASH_FIELD)
    }
    payload = json.dumps(stable, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _apply_written_to_name_map(
    fs_client: Any, collection_name: str, written: dict[str, dict[str, Any]]
) -> None:
    """Keep a cached name map current after writes (no re-read of the collection)."""
    mapping = _NAME_MAPS.get((id(fs_client), collection_name))
    if mapping is None:
        return
    for key, doc in written.items():
        ext_id = str(doc.get("external_id") or key)
        for stale in [k for k, v in mapping.items() if v == ext_id]:
            del mapping[stale]
        name = doc.get("name")
        if name:
            mapping[str(name).strip().casefold()] = ext_id


def _seed_name_map(
    fs_client: Any, collection_name: str, items: list[tuple[str, dict[str, Any]]]
) -> dict[str, str]:
    """Build the name map from the just-synced payload instead of re-reading Firestore."""
    mapping: dict[str, str] = {}
    for key, doc in items:
        name = doc.get("name")
        if name:
            mapping[str(name).strip().casefold()] = str(doc.get("external_id") or key)
    _NAME_MAPS[(id(fs_client), collection_name)] = mapping
    return mapping


def upsert_docs_batch(
    fs_client: Any,
    collection_name: str,
    items: list[tuple[str, dict[str, Any]]],
    *,
    doc_id_fn: Callable[[str], str] = t.safe_doc_id,
    chunk_size: int = _BATCH_SIZE,
) -> dict[str, dict[str, Any]]:
    """Idempotent batched upsert into a Firestore collection.

    Preserves ``created_at`` for existing documents and updates ``updated_at``
    on every write. Commits in chunks of at most 500 operations.
    """
    if not items:
        return {}

    deduped: dict[str, dict[str, Any]] = {}
    for key, values in items:
        deduped[key] = values

    col_ref = fs_client.collection(collection_name)
    ordered = list(deduped.items())
    written: dict[str, dict[str, Any]] = {}
    now = _now_iso()
    chunk_size = min(chunk_size, g.MAX_BATCH_OPS)

    for offset in range(0, len(ordered), chunk_size):
        chunk = ordered[offset : offset + chunk_size]
        refs = [col_ref.document(doc_id_fn(key)) for key, _ in chunk]

        # One read per doc, limited to the two fields we need (cheap on the wire).
        g.charge("reads", len(refs))
        existing: dict[str, dict[str, Any]] = {}
        for snap in g.with_backoff(
            lambda: list(fs_client.get_all(refs, field_paths=["created_at", _HASH_FIELD]))
        ):
            if snap.exists:
                existing[snap.id] = snap.to_dict() or {}

        pending: list[tuple[str, Any, dict[str, Any], int]] = []
        for (key, values), ref in zip(chunk, refs):
            doc = dict(values)
            doc.setdefault("external_id", key)
            digest = _content_hash(doc)
            prior = existing.get(ref.id)
            if prior is not None and prior.get(_HASH_FIELD) == digest:
                continue  # unchanged: skip the write entirely
            doc[_HASH_FIELD] = digest
            fitted = g.fit_document(doc, key)
            if fitted is None:
                continue
            fitted["created_at"] = (
                (prior or {}).get("created_at") or fitted.get("created_at") or now
            )
            fitted["updated_at"] = now
            pending.append((key, ref, fitted, g.estimate_bytes(fitted)))

        # Commit in groups bounded by op count and request size (10 MiB limit).
        group: list[tuple[str, Any, dict[str, Any], int]] = []
        group_bytes = 0
        for entry in [*pending, None]:
            if entry is not None and (
                not group
                or (
                    len(group) < g.MAX_BATCH_OPS
                    and group_bytes + entry[3] <= g.MAX_COMMIT_BYTES
                )
            ):
                group.append(entry)
                group_bytes += entry[3]
                continue
            if group:
                g.charge("writes", len(group))
                batch = fs_client.batch()
                for _key, ref, doc, _size in group:
                    batch.set(ref, doc)
                g.with_backoff(batch.commit)
                for key, _ref, doc, _size in group:
                    written[key] = doc
            group = [entry] if entry is not None else []
            group_bytes = entry[3] if entry is not None else 0

    if written:
        _apply_written_to_name_map(fs_client, collection_name, written)
        bump_data_version()
    logger.info(
        "%s: %d submitted, %d written, %d unchanged/skipped",
        collection_name,
        len(ordered),
        len(written),
        len(ordered) - len(written),
    )
    return written


def delete_docs_batch(fs_client: Any, refs: list[Any], chunk_size: int = _BATCH_SIZE) -> None:
    for offset in range(0, len(refs), chunk_size):
        part = refs[offset : offset + chunk_size]
        g.charge("deletes", len(part))
        batch = fs_client.batch()
        for ref in part:
            batch.delete(ref)
        g.with_backoff(batch.commit)


def clear_target_data(fs_client: Any) -> dict[str, int]:
    """Delete all synced documents across every Langhar Firestore collection."""
    counts: dict[str, int] = {}
    for collection_name in t.TARGET_COLLECTIONS:
        refs = [snap.reference for snap in fs_client.collection(collection_name).stream()]
        if refs:
            delete_docs_batch(fs_client, refs)
        counts[collection_name] = len(refs)
    for key in [k for k in _NAME_MAPS if k[0] == id(fs_client)]:
        del _NAME_MAPS[key]
    bump_data_version()
    return counts


def _name_map(fs_client: Any, collection_name: str) -> dict[str, str]:
    """Case-folded master name -> external_id, from Firestore.

    Cached per run (each full-collection stream bills one read per document);
    the cache entry is dropped whenever the collection is written.
    """
    cache_key = (id(fs_client), collection_name)
    cached = _NAME_MAPS.get(cache_key)
    if cached is not None:
        return cached
    mapping: dict[str, str] = {}
    count = 0
    for snap in fs_client.collection(collection_name).stream():
        count += 1
        data = snap.to_dict() or {}
        name = data.get("name")
        ext_id = data.get("external_id") or snap.id
        if name:
            mapping[str(name).strip().casefold()] = str(ext_id)
    g.charge("reads", count)
    _NAME_MAPS[cache_key] = mapping
    return mapping


# --------------------------------------------------------------------------
# Step implementations (each returns the number of rows synced)
# --------------------------------------------------------------------------


class _SyncContext:
    def __init__(
        self,
        client: Any,
        tally_cfg: dict,
        start: date,
        end: date,
        *,
        all_history: bool = False,
        run_id: int | None = None,
        meta_session_factory: Callable = default_session_scope,
    ):
        self.client = client
        self.tally_cfg = tally_cfg
        self.start = start
        self.end = end
        self.all_history = all_history
        self.run_id = run_id
        self.meta_session_factory = meta_session_factory
        self.company_name = ""
        self.company_external_id: str | None = None
        self.ledger_map: dict[str, str] = {}
        self.stock_item_map: dict[str, str] = {}


def _step_connection(ctx: _SyncContext, _fs: Any) -> int:
    outcome = ctx.client.check_connection()
    if not outcome.ok:
        raise RuntimeError(outcome.message or "Tally connection check failed.")
    configured = _str(ctx.tally_cfg.get("company")).strip()
    ctx.company_name = outcome.active_company or configured or ""
    return len(getattr(outcome, "companies", []) or []) or 1


def _step_companies(ctx: _SyncContext, fs_client: Any) -> int:
    rows = ctx.client.fetch_companies()
    if not rows:
        if not ctx.company_name:
            raise RuntimeError("Tally reported no company to sync.")
        ext = synthetic_external_id("company", [ctx.company_name])
        upsert_docs_batch(
            fs_client,
            t.COMPANIES,
            [
                (
                    ext,
                    {
                        "external_id": ext,
                        "guid": None,
                        "name": ctx.company_name,
                        "books_from": None,
                        "state": "",
                        "country": "",
                        "gstin": "",
                        "pan": "",
                        "raw_payload": None,
                    },
                )
            ],
        )
        ctx.company_external_id = ext
        return 1

    matched_ext: str | None = None
    matched_books_from: date | None = None
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("company", [name], _str(row.get("guid")))
        books_from_iso = t.iso_date_str(row.get("books_from"))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "books_from": books_from_iso,
                    "state": _str(row.get("state")),
                    "country": _str(row.get("country")),
                    "gstin": _str(row.get("gstin"), 20),
                    "pan": _str(row.get("pan"), 20),
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
        is_match = (ctx.company_name and company_matches(name, ctx.company_name)) or len(rows) == 1
        if is_match:
            matched_ext = ext
            if books_from_iso:
                matched_books_from = parse_sync_date(books_from_iso)

    upsert_docs_batch(fs_client, t.COMPANIES, items)
    if matched_ext is None:
        raise RuntimeError(
            f"Synced company list does not include the active company '{ctx.company_name}'."
        )
    ctx.company_external_id = matched_ext
    if ctx.all_history and matched_books_from and matched_books_from <= ctx.end:
        ctx.start = matched_books_from
        if ctx.run_id is not None:
            with ctx.meta_session_factory() as session:
                run_row = session.get(SyncRunRecord, ctx.run_id)
                if run_row is not None:
                    run_row.from_date = ctx.start.isoformat()
    return len(rows)


def _link_parents(items: list[tuple[str, dict[str, Any]]]) -> None:
    """Fill ``parent_external_id`` from the same payload (no extra Firestore pass)."""
    by_name = {
        str(doc["name"]).strip().casefold(): doc["external_id"] for _k, doc in items
    }
    for _key, doc in items:
        parent = str(doc.get("parent_name") or "").strip().casefold()
        own = str(doc["name"]).strip().casefold()
        if parent and parent != own:
            doc["parent_external_id"] = by_name.get(parent)


def _named_masters_step(
    ctx: _SyncContext, fs_client: Any, fetch: Callable, collection_name: str
) -> int:
    rows = fetch()
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id(collection_name, [name], _str(row.get("guid")))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "parent_name": _str(row.get("parent_name")),
                    "parent_external_id": None,
                    "company_external_id": ctx.company_external_id,
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    # Parent links come from the same payload (Tally returns every master), so
    # no second read/merge pass over the collection is needed.
    _link_parents(items)
    upsert_docs_batch(fs_client, collection_name, items)
    _seed_name_map(fs_client, collection_name, items)
    return len(rows)


def _step_ledger_groups(ctx: _SyncContext, fs_client: Any) -> int:
    return _named_masters_step(
        ctx, fs_client, ctx.client.fetch_ledger_groups, t.LEDGER_GROUPS
    )


def _step_stock_groups(ctx: _SyncContext, fs_client: Any) -> int:
    return _named_masters_step(
        ctx, fs_client, ctx.client.fetch_stock_groups, t.STOCK_GROUPS
    )


def _step_ledgers(ctx: _SyncContext, fs_client: Any) -> int:
    group_map = _name_map(fs_client, t.LEDGER_GROUPS)
    rows = ctx.client.fetch_ledgers()
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("ledger", [name], _str(row.get("guid")))
        parent_name = _str(row.get("parent_name"))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "parent_name": parent_name,
                    "ledger_group_external_id": group_map.get(
                        parent_name.strip().casefold()
                    ),
                    "company_external_id": ctx.company_external_id,
                    **t.money_fields(
                        "opening_balance", safe_decimal(row.get("opening_balance"))
                    ),
                    "gstin": _str(row.get("gstin"), 20),
                    "gst_registration_type": _str(row.get("gst_registration_type")),
                    "pan": _str(row.get("pan"), 20),
                    "mailing_name": _str(row.get("mailing_name")),
                    "address": _str(row.get("address")),
                    "state": _str(row.get("state")),
                    "country": _str(row.get("country")),
                    "pincode": _str(row.get("pincode"), 20),
                    "email": _str(row.get("email")),
                    "phone": _str(row.get("phone")),
                    "is_active": bool(row.get("is_active", True)),
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    upsert_docs_batch(fs_client, t.LEDGERS, items)
    ctx.ledger_map = _seed_name_map(fs_client, t.LEDGERS, items)
    return len(rows)


def _step_units(ctx: _SyncContext, fs_client: Any) -> int:
    rows = ctx.client.fetch_units()
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("unit", [name], _str(row.get("guid")))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "symbol": _str(row.get("symbol")) or name,
                    "is_base_unit": bool(row.get("is_base_unit", False)),
                    "company_external_id": ctx.company_external_id,
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    upsert_docs_batch(fs_client, t.UNITS, items)
    return len(rows)


def _step_stock_items(ctx: _SyncContext, fs_client: Any) -> int:
    group_map = _name_map(fs_client, t.STOCK_GROUPS)
    rows = ctx.client.fetch_stock_items()
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("stock_item", [name], _str(row.get("guid")))
        parent_name = _str(row.get("parent_name"))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "parent_name": parent_name,
                    "stock_group_external_id": group_map.get(
                        parent_name.strip().casefold()
                    ),
                    "company_external_id": ctx.company_external_id,
                    "base_unit": _str(row.get("base_unit")),
                    "hsn_code": _str(row.get("hsn_code"), 20),
                    **t.qty_fields(
                        "opening_quantity", safe_decimal(row.get("opening_quantity"))
                    ),
                    "opening_quantity_raw": _str(row.get("opening_quantity_raw")),
                    **t.money_fields(
                        "opening_rate", safe_decimal(row.get("opening_rate"))
                    ),
                    **t.money_fields(
                        "opening_value", safe_decimal(row.get("opening_value"))
                    ),
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    upsert_docs_batch(fs_client, t.STOCK_ITEMS, items)
    ctx.stock_item_map = _seed_name_map(fs_client, t.STOCK_ITEMS, items)
    return len(rows)


def _step_godowns(ctx: _SyncContext, fs_client: Any) -> int:
    rows = ctx.client.fetch_godowns()
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("godown", [name], _str(row.get("guid")))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "parent_name": _str(row.get("parent_name")),
                    "company_external_id": ctx.company_external_id,
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    upsert_docs_batch(fs_client, t.GODOWNS, items)
    return len(rows)


def _fetch_optional(client: Any, method_name: str) -> list[dict[str, Any]]:
    fn = getattr(client, method_name, None)
    if fn is None:
        return []
    return fn() or []


def _step_stock_categories(ctx: _SyncContext, fs_client: Any) -> int:
    return _named_masters_step(
        ctx,
        fs_client,
        lambda: _fetch_optional(ctx.client, "fetch_stock_categories"),
        t.STOCK_CATEGORIES,
    )


def _step_voucher_types(ctx: _SyncContext, fs_client: Any) -> int:
    rows = _fetch_optional(ctx.client, "fetch_voucher_types")
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("voucher_type", [name], _str(row.get("guid")))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "parent_name": _str(row.get("parent_name")),
                    "parent_external_id": None,
                    "numbering_method": _str(row.get("numbering_method")),
                    "is_deemed_positive": bool(row.get("is_deemed_positive", False)),
                    "is_optional": bool(row.get("is_optional", False)),
                    "is_active": bool(row.get("is_active", True)),
                    "company_external_id": ctx.company_external_id,
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    _link_parents(items)
    upsert_docs_batch(fs_client, t.VOUCHER_TYPES, items)
    return len(rows)


def _step_cost_categories(ctx: _SyncContext, fs_client: Any) -> int:
    rows = _fetch_optional(ctx.client, "fetch_cost_categories")
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("cost_category", [name], _str(row.get("guid")))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "allocate_revenue": bool(row.get("allocate_revenue", True)),
                    "allocate_non_revenue": bool(row.get("allocate_non_revenue", False)),
                    "company_external_id": ctx.company_external_id,
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    upsert_docs_batch(fs_client, t.COST_CATEGORIES, items)
    return len(rows)


def _step_cost_centres(ctx: _SyncContext, fs_client: Any) -> int:
    cat_map = _name_map(fs_client, t.COST_CATEGORIES)
    rows = _fetch_optional(ctx.client, "fetch_cost_centres")
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("cost_centre", [name], _str(row.get("guid")))
        category = _str(row.get("category"))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "parent_name": _str(row.get("parent_name")),
                    "parent_external_id": None,
                    "category": category,
                    "cost_category_external_id": cat_map.get(category.strip().casefold()),
                    "company_external_id": ctx.company_external_id,
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    _link_parents(items)
    upsert_docs_batch(fs_client, t.COST_CENTRES, items)
    return len(rows)


def _step_currencies(ctx: _SyncContext, fs_client: Any) -> int:
    rows = _fetch_optional(ctx.client, "fetch_currencies")
    items: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        name = _str(row.get("name"))
        if not name:
            continue
        ext = synthetic_external_id("currency", [name], _str(row.get("guid")))
        items.append(
            (
                ext,
                {
                    "external_id": ext,
                    "guid": _str(row.get("guid")) or None,
                    "name": name,
                    "symbol": _str(row.get("symbol")) or name,
                    "formal_name": _str(row.get("formal_name")),
                    "decimal_places": int(row.get("decimal_places", 2) or 2),
                    "company_external_id": ctx.company_external_id,
                    "raw_payload": _clean_raw(row.get("raw")),
                },
            )
        )
    upsert_docs_batch(fs_client, t.CURRENCIES, items)
    return len(rows)


def _build_voucher_entries(ctx: _SyncContext, voucher: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for entry in voucher.get("ledger_entries") or []:
        ledger_name = _str(entry.get("ledger_name"))
        if not ledger_name:
            continue
        amount = abs(_money(entry.get("amount")))
        signed = amount if entry.get("is_deemed_positive") else -amount
        entries.append(
            {
                "ledger_name": ledger_name,
                "ledger_external_id": ctx.ledger_map.get(ledger_name.strip().casefold()),
                **t.money_fields("amount", signed),
                "is_deemed_positive": bool(entry.get("is_deemed_positive")),
                "bill_allocations": list(entry.get("bill_allocations") or []),
                "cost_centre_allocations": list(entry.get("cost_centre_allocations") or []),
                "bank_allocations": list(entry.get("bank_allocations") or []),
                "raw_payload": _clean_raw(entry),
            }
        )
    return entries


def _build_voucher_inventory_entries(
    ctx: _SyncContext, voucher: dict[str, Any]
) -> list[dict[str, Any]]:
    inv_entries: list[dict[str, Any]] = []
    for item in voucher.get("inventory_entries") or []:
        item_name = _str(item.get("item_name"))
        if not item_name:
            continue
        batches = item.get("batches") or []
        first_batch = batches[0] if batches and isinstance(batches[0], dict) else {}
        inv_entries.append(
            {
                "stock_item_name": item_name,
                "stock_item_external_id": ctx.stock_item_map.get(
                    item_name.strip().casefold()
                ),
                "billed_qty": _str(item.get("billed_qty")),
                **t.qty_fields("quantity", safe_decimal(item.get("quantity"))),
                "unit": _str(item.get("unit")),
                **t.money_fields("rate", _money(item.get("rate"))),
                **t.money_fields("amount", _money(item.get("amount"))),
                "discount": float(item.get("discount") or 0.0),
                "hsn_code": _str(item.get("hsn_code"), 20),
                "batch_name": _str(first_batch.get("batch_name")),
                "godown_name": _str(first_batch.get("godown_name")),
                "batches": [b for b in batches if isinstance(b, dict)],
                "raw_payload": _clean_raw(item),
            }
        )
    return inv_entries


def _in_window(raw_date: Any, start: date, end: date) -> bool:
    try:
        day = parse_sync_date(_str(raw_date))
    except ValueError:
        return False
    return day is not None and start <= day <= end


def _step_vouchers(ctx: _SyncContext, fs_client: Any) -> int:
    ctx.ledger_map = _name_map(fs_client, t.LEDGERS)
    ctx.stock_item_map = _name_map(fs_client, t.STOCK_ITEMS)
    total = 0
    for chunk_from, chunk_to in monthly_chunks(ctx.start, ctx.end):
        if is_cancelled(ctx.run_id):
            raise SyncCancelledError("Sync cancelled by user.")
        rows = ctx.client.fetch_vouchers(_yyyymmdd(chunk_from), _yyyymmdd(chunk_to))
        # Safety net: Tally may ignore the requested range; enforce it here.
        rows = [
            v
            for v in rows
            if _in_window(v.get("date"), max(chunk_from, ctx.start), min(chunk_to, ctx.end))
        ]
        if not rows:
            continue
        voucher_items: list[tuple[str, dict[str, Any]]] = []
        for voucher in rows:
            party = voucher.get("party") or {}
            ext = synthetic_external_id(
                "voucher",
                [
                    voucher.get("voucher_type"),
                    voucher.get("voucher_number"),
                    voucher.get("date"),
                    party.get("ledger_name") or party.get("name"),
                ],
                _str(voucher.get("guid")),
            )
            voucher_items.append(
                (
                    ext,
                    {
                        "external_id": ext,
                        "guid": _str(voucher.get("guid")) or None,
                        "master_id": _str(voucher.get("master_id")) or None,
                        "alter_id": _str(voucher.get("alter_id")) or None,
                        "company_external_id": ctx.company_external_id,
                        "voucher_number": _str(voucher.get("voucher_number")),
                        "voucher_type": _str(voucher.get("voucher_type")),
                        "voucher_date": t.iso_date_str(voucher.get("date")),
                        "effective_date": t.iso_date_str(voucher.get("effective_date")),
                        "is_optional": bool(voucher.get("is_optional", False)),
                        "is_postdated": bool(voucher.get("is_postdated", False)),
                        "is_cancelled": bool(voucher.get("is_cancelled", False)),
                        "is_invoice": bool(voucher.get("is_invoice", False)),
                        "irn": _str(voucher.get("irn")),
                        "party_ledger_name": _str(party.get("ledger_name")),
                        "party_name": _str(party.get("name")),
                        "party_state": _str(party.get("state")),
                        "place_of_supply": _str(party.get("place_of_supply")),
                        "party_gstin": _str(party.get("gstin"), 20),
                        "narration": _str(voucher.get("narration")),
                        "reference": _str(voucher.get("reference")),
                        "vehicle_number": _str(voucher.get("vehicle_number")),
                        **t.money_fields("total_amount", _money(voucher.get("total_amount"))),
                        "entries": _build_voucher_entries(ctx, voucher),
                        "inventory_entries": _build_voucher_inventory_entries(
                            ctx, voucher
                        ),
                        "raw_payload": _clean_raw(voucher.get("raw")),
                    },
                )
            )
            total += 1
        upsert_docs_batch(fs_client, t.VOUCHERS, voucher_items)
    return total


def _step_trial_balance(ctx: _SyncContext, fs_client: Any) -> int:
    rows = ctx.client.fetch_trial_balance(_yyyymmdd(ctx.start), _yyyymmdd(ctx.end))
    start_iso = ctx.start.isoformat()
    end_iso = ctx.end.isoformat()

    if rows:
        ctx.ledger_map = _name_map(fs_client, t.LEDGERS)
        items: list[tuple[str, dict[str, Any]]] = []
        for row in rows:
            ledger_name = _str(row.get("ledger_name"))
            if not ledger_name:
                continue
            ext = ctx.ledger_map.get(
                ledger_name.strip().casefold()
            ) or synthetic_external_id("ledger", [ledger_name])
            doc_id = t.trial_balance_doc_id(start_iso, end_iso, ext)
            items.append(
                (
                    doc_id,
                    {
                        "external_id": ext,
                        "guid": None,
                        "company_external_id": ctx.company_external_id,
                        "period_from": start_iso,
                        "period_to": end_iso,
                        "ledger_name": ledger_name,
                        "group_name": _str(row.get("group_name")),
                        **t.money_fields(
                            "opening_balance", safe_decimal(row.get("opening_balance"))
                        ),
                        **t.money_fields("debit", safe_decimal(row.get("debit"))),
                        **t.money_fields("credit", safe_decimal(row.get("credit"))),
                        **t.money_fields(
                            "closing_balance", safe_decimal(row.get("closing_balance"))
                        ),
                        "source": "tally",
                        "raw_payload": _clean_raw(row.get("raw")),
                    },
                )
            )
        upsert_docs_batch(
            fs_client,
            t.TRIAL_BALANCE_LINES,
            items,
            doc_id_fn=lambda doc_id: doc_id,
        )
        return len(rows)

    return _derive_trial_balance(ctx, fs_client)


def _derive_trial_balance(ctx: _SyncContext, fs_client: Any) -> int:
    """Derive lines from synced ledgers + voucher entries when Tally gives none.

    Uses integer paise arithmetic throughout so there is no float drift.
    Closing = opening + debit - credit under the +Dr/-Cr convention.
    """
    start_iso = ctx.start.isoformat()
    end_iso = ctx.end.isoformat()

    # Existing lines for this exact period (single-field Firestore filter +
    # Python check on period_to avoids a composite index). They are upserted
    # in place (unchanged lines cost no write) and only stale ones are deleted.
    existing_lines = {
        snap.id: snap.reference
        for snap in fs_client.collection(t.TRIAL_BALANCE_LINES)
        .where(filter=FieldFilter("period_from", "==", start_iso))
        .stream()
        if (snap.to_dict() or {}).get("period_to") == end_iso
    }
    g.charge("reads", len(existing_lines))

    # Accumulate voucher movements inside the sync window using integer paise.
    movements: dict[str, dict[str, Any]] = {}
    voucher_query = (
        fs_client.collection(t.VOUCHERS)
        .where(filter=FieldFilter("voucher_date", ">=", start_iso))
        .where(filter=FieldFilter("voucher_date", "<=", end_iso))
    )
    for snap in voucher_query.stream():
        voucher_doc = snap.to_dict() or {}
        for entry in voucher_doc.get("entries") or []:
            ledger_name = str(entry.get("ledger_name") or "")
            key = ledger_name.strip().casefold()
            if not key:
                continue
            paise = int(
                entry.get("amount_paise")
                if entry.get("amount_paise") is not None
                else t.money_pair(entry.get("amount"))[1]
            )
            bucket = movements.setdefault(
                key,
                {"debit_paise": 0, "credit_paise": 0, "display": ledger_name},
            )
            if paise >= 0:
                bucket["debit_paise"] += paise
            else:
                bucket["credit_paise"] += -paise

    items: list[tuple[str, dict[str, Any]]] = []
    seen: set[str] = set()

    for snap in fs_client.collection(t.LEDGERS).stream():
        ledger = snap.to_dict() or {}
        name = str(ledger.get("name") or "")
        key = name.strip().casefold()
        seen.add(key)
        bucket = movements.get(key)
        opening_paise = int(
            ledger.get("opening_balance_paise")
            if ledger.get("opening_balance_paise") is not None
            else t.money_pair(ledger.get("opening_balance"))[1]
        )
        debit_paise = bucket["debit_paise"] if bucket else 0
        credit_paise = bucket["credit_paise"] if bucket else 0
        if opening_paise == 0 and debit_paise == 0 and credit_paise == 0:
            continue

        closing_paise = opening_paise + debit_paise - credit_paise
        ext = str(ledger.get("external_id") or snap.id)
        doc_id = t.trial_balance_doc_id(start_iso, end_iso, ext)
        items.append(
            (
                doc_id,
                {
                    "external_id": ext,
                    "company_external_id": ctx.company_external_id,
                    "period_from": start_iso,
                    "period_to": end_iso,
                    "guid": ledger.get("guid"),
                    "ledger_name": name,
                    "group_name": str(ledger.get("parent_name") or ""),
                    "opening_balance": t.paise_to_money_str(opening_paise),
                    "opening_balance_paise": opening_paise,
                    "debit": t.paise_to_money_str(debit_paise),
                    "debit_paise": debit_paise,
                    "credit": t.paise_to_money_str(credit_paise),
                    "credit_paise": credit_paise,
                    "closing_balance": t.paise_to_money_str(closing_paise),
                    "closing_balance_paise": closing_paise,
                    "source": "derived",
                    "raw_payload": None,
                },
            )
        )

    for key, bucket in movements.items():
        if key in seen:
            continue
        debit_paise = bucket["debit_paise"]
        credit_paise = bucket["credit_paise"]
        closing_paise = debit_paise - credit_paise
        ext = synthetic_external_id("ledger", [bucket["display"]])
        doc_id = t.trial_balance_doc_id(start_iso, end_iso, ext)
        items.append(
            (
                doc_id,
                {
                    "external_id": ext,
                    "company_external_id": ctx.company_external_id,
                    "period_from": start_iso,
                    "period_to": end_iso,
                    "guid": None,
                    "ledger_name": bucket["display"],
                    "group_name": "",
                    "opening_balance": "0.00",
                    "opening_balance_paise": 0,
                    "debit": t.paise_to_money_str(debit_paise),
                    "debit_paise": debit_paise,
                    "credit": t.paise_to_money_str(credit_paise),
                    "credit_paise": credit_paise,
                    "closing_balance": t.paise_to_money_str(closing_paise),
                    "closing_balance_paise": closing_paise,
                    "source": "derived",
                    "raw_payload": None,
                },
            )
        )

    upsert_docs_batch(
        fs_client,
        t.TRIAL_BALANCE_LINES,
        items,
        doc_id_fn=lambda doc_id: doc_id,
    )
    new_ids = {doc_id for doc_id, _ in items}
    stale = [ref for doc_id, ref in existing_lines.items() if doc_id not in new_ids]
    if stale:
        delete_docs_batch(fs_client, stale)
    return len(items)


_STEP_FUNCS: dict[str, Callable[[_SyncContext, Any], int]] = {
    "connection": _step_connection,
    "companies": _step_companies,
    "ledger_groups": _step_ledger_groups,
    "ledgers": _step_ledgers,
    "stock_groups": _step_stock_groups,
    "stock_categories": _step_stock_categories,
    "units": _step_units,
    "stock_items": _step_stock_items,
    "godowns": _step_godowns,
    "voucher_types": _step_voucher_types,
    "cost_categories": _step_cost_categories,
    "cost_centres": _step_cost_centres,
    "currencies": _step_currencies,
    "vouchers": _step_vouchers,
    "trial_balance": _step_trial_balance,
}


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------


def run_sync(
    run_id: int,
    *,
    tally_cfg: dict,
    target_client_factory: Callable[[], Any],
    client_factory: Callable[[dict], Any],
    from_date: str | date | None = None,
    to_date: str | date | None = None,
    all_history: bool = False,
    meta_session_factory: Callable = default_session_scope,
) -> dict[str, Any]:
    """Execute one sync run end-to-end and record it in the meta store.

    ``target_client_factory`` / ``client_factory`` are callables so tests can
    inject an in-memory fake Firestore client and a fake Tally client; the API
    wires ``app.services.target_db.make_target_client`` and
    ``app.tally.client.TallyClient``.
    """
    start, end = resolve_window(from_date, to_date)
    _NAME_MAPS.clear()  # never trust maps cached by a previous run
    recorder = _RunRecorder(run_id, meta_session_factory)
    client = client_factory(tally_cfg)
    ctx = _SyncContext(
        client,
        tally_cfg,
        start,
        end,
        all_history=all_history,
        run_id=run_id,
        meta_session_factory=meta_session_factory,
    )

    with meta_session_factory() as session:
        row = session.get(SyncRunRecord, run_id)
        if row is not None:
            row.from_date = start.isoformat()
            row.to_date = end.isoformat()
            row.tally_host = _str(tally_cfg.get("host"))
            row.tally_port = int(tally_cfg.get("port", 9000) or 9000)

    fs_client = target_client_factory()
    with _CANCEL_LOCK:
        _ACTIVE_RUNS.add(run_id)
    cancelled = False
    failed_steps: list[str] = []
    critical_error = ""
    try:
        # Verify Firestore reachability up front so an unreachable emulator/cloud
        # fails cleanly on step 0 without touching Tally yet.
        try:
            fs_client.collection("_langhar_health").document("ping").get(timeout=5)
        except Exception as err:  # noqa: BLE001 - recorded on the run, not raised
            message = _friendly_error(err)
            logger.exception("sync run %s: target Firestore check failed", run_id)
            recorder.fail_step("connection", f"Target Firestore unavailable: {message}")
            recorder.skip_remaining([s for s in STEP_NAMES if s != "connection"])
            recorder.finish_run("failed", error=message)
            return {"status": "failed", "error": message}

        aborted = False

        for index, name in enumerate(STEP_NAMES):
            if aborted or is_cancelled(run_id):
                if is_cancelled(run_id):
                    cancelled = True
                recorder.skip_remaining(STEP_NAMES[index:])
                break
            recorder.start_step(name)
            try:
                count = _STEP_FUNCS[name](ctx, fs_client)
            except SyncCancelledError:
                cancelled = True
                recorder.fail_step(name, "Cancelled by user.")
                recorder.skip_remaining(STEP_NAMES[index + 1 :])
                break
            except Exception as err:  # noqa: BLE001 - recorded per-step, run continues
                message = _friendly_error(err)
                logger.warning("sync run %s step %s failed: %s", run_id, name, message)
                recorder.fail_step(name, message)
                failed_steps.append(name)
                if name in CRITICAL_STEPS:
                    critical_error = message
                    aborted = True
            else:
                recorder.finish_step(name, count)
    finally:
        with _CANCEL_LOCK:
            _ACTIVE_RUNS.discard(run_id)
        clear_cancel(run_id)
        if hasattr(fs_client, "close"):
            fs_client.close()

    if cancelled:
        status, error = "cancelled", "Cancelled by user."
    elif critical_error:
        status, error = "failed", critical_error
    elif failed_steps:
        status = "partial"
        error = f"Steps failed: {', '.join(failed_steps)}"
    else:
        status, error = "succeeded", ""

    recorder.finish_run(status, error=error, company_name=ctx.company_name or None)
    return {"status": status, "error": error, "failed_steps": failed_steps}
