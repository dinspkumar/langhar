"""Read APIs for synced Tally data stored in SQLite (langhar.db)."""

from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import asc, case, desc, func, or_, select, text

from app.core.config import db_path
from app.core.meta_db import session_scope
from app.models import target as t
from app.models.meta import SyncRunRecord, TallyDocRecord
from app.services import sync_engine
from app.tally.parser import classify_tax_bucket

router = APIRouter(prefix="/api/tally", tags=["tally-data"])

# -- Response cache ----------------------------------------------------------
# Synced data only changes when documents are written (sync / import / clear),
# which bumps ``sync_engine.data_version()``. A short TTL covers writes made by
# other processes.

_CACHE_TTL_SECONDS = 300
_CACHE_MAX_ENTRIES = 32
_CACHE: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_STATE = {"version": -1}


def clear_response_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _cache_get(key: tuple, version: int) -> tuple[Any, bool]:
    now = time.monotonic()
    with _CACHE_LOCK:
        if _CACHE_STATE["version"] != version:
            _CACHE.clear()
            _CACHE_STATE["version"] = version
        hit = _CACHE.get(key)
        if hit is not None:
            if now - hit[0] < _CACHE_TTL_SECONDS:
                _CACHE.move_to_end(key)
                return hit[1], True
            del _CACHE[key]
    return None, False


def _cache_put(key: tuple, version: int, value: Any) -> None:
    now = time.monotonic()
    with _CACHE_LOCK:
        if _CACHE_STATE["version"] == version:
            _CACHE[key] = (now, value)
            _CACHE.move_to_end(key)
            while len(_CACHE) > _CACHE_MAX_ENTRIES:
                _CACHE.popitem(last=False)


def _cached(name: str, params: tuple, build) -> Any:
    version = sync_engine.data_version()
    key = (str(db_path()), name, params)
    value, hit = _cache_get(key, version)
    if hit:
        return value
    value = build()
    _cache_put(key, version, value)
    return value


# -- Helpers -----------------------------------------------------------------


def _money_float(doc: dict[str, Any], field: str) -> float:
    paise = doc.get(f"{field}_paise")
    if paise is not None:
        return round(int(paise) / 100.0, 2)
    return float(t.to_decimal(doc.get(field)))


def _qty_float(doc: dict[str, Any], field: str) -> float:
    milli = doc.get(f"{field}_milli")
    if milli is not None:
        return round(int(milli) / 1000.0, 3)
    return float(t.to_decimal(doc.get(field)))


def _extract_taxes(entries: list[dict[str, Any]]) -> dict[str, float]:
    taxes = {
        "cgst": 0.0,
        "sgst": 0.0,
        "igst": 0.0,
        "round_off": 0.0,
        "other_charges": 0.0,
    }
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_amount = _money_float(entry, "amount")
        abs_amount = abs(raw_amount)
        bucket = classify_tax_bucket(str(entry.get("ledger_name") or ""))
        if bucket == "round_off":
            taxes[bucket] += raw_amount
        elif bucket is not None:
            taxes[bucket] += abs_amount
    return {k: round(v, 2) for k, v in taxes.items()}


def _voucher_out(doc_id: str, doc: dict[str, Any]) -> dict[str, Any]:
    raw_entries = [e for e in (doc.get("entries") or []) if isinstance(e, dict)]
    raw_inv = [i for i in (doc.get("inventory_entries") or []) if isinstance(i, dict)]

    inventory_entries = []
    for item in raw_inv:
        batch_name = str(item.get("batch_name") or "")
        godown_name = str(item.get("godown_name") or "")
        batches = (
            [{"batch_name": batch_name, "godown_name": godown_name}]
            if (batch_name or godown_name)
            else []
        )
        inventory_entries.append(
            {
                "item_name": str(item.get("stock_item_name") or item.get("item_name") or ""),
                "billed_qty": str(item.get("billed_qty") or ""),
                "quantity": _qty_float(item, "quantity"),
                "unit": str(item.get("unit") or ""),
                "rate": _money_float(item, "rate"),
                "amount": _money_float(item, "amount"),
                "batches": batches,
            }
        )

    ledger_entries = []
    for entry in raw_entries:
        raw_amount = _money_float(entry, "amount")
        ledger_entries.append(
            {
                "ledger_name": str(entry.get("ledger_name") or ""),
                "amount": round(abs(raw_amount), 2),
                "raw_amount": raw_amount,
                "is_deemed_positive": bool(entry.get("is_deemed_positive")),
            }
        )

    return {
        "doc_id": doc_id,
        "external_id": str(doc.get("external_id") or doc_id),
        "guid": str(doc.get("guid") or doc.get("external_id") or doc_id),
        "voucher_number": str(doc.get("voucher_number") or ""),
        "voucher_type": str(doc.get("voucher_type") or ""),
        "date": str(doc.get("voucher_date") or ""),
        "vehicle_number": str(doc.get("vehicle_number") or ""),
        "party": {
            "ledger_name": str(doc.get("party_ledger_name") or ""),
            "name": str(doc.get("party_name") or ""),
            "state": str(doc.get("party_state") or ""),
            "place_of_supply": str(doc.get("place_of_supply") or ""),
            "gstin": str(doc.get("party_gstin") or ""),
        },
        "inventory_entries": inventory_entries,
        "ledger_entries": ledger_entries,
        "taxes": _extract_taxes(raw_entries),
        "total_amount": _money_float(doc, "total_amount"),
        "narration": str(doc.get("narration") or ""),
        "reference": str(doc.get("reference") or ""),
    }


def _company_out(doc_id: str, doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "external_id": str(doc.get("external_id") or doc_id),
        "name": str(doc.get("name") or ""),
        "state": str(doc.get("state") or ""),
        "country": str(doc.get("country") or ""),
        "gstin": str(doc.get("gstin") or ""),
        "pan": str(doc.get("pan") or ""),
        "books_from": doc.get("books_from"),
    }


def _load_docs(
    session: Any,
    collection_name: str,
    *,
    filters: list[Any] | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    """Load documents for ``collection_name`` from SQLite."""
    try:
        stmt = select(TallyDocRecord.id, TallyDocRecord.data).where(
            TallyDocRecord.collection == collection_name
        )
        for flt in filters or []:
            stmt = stmt.where(flt)
        rows = session.execute(stmt).all()
        return [(doc_id, doc or {}) for doc_id, doc in rows]
    except Exception as err:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Could not read {collection_name} from SQLite: {err}",
        ) from err


# -- Endpoints ----------------------------------------------------------------


@router.get("/overview")
def get_overview() -> dict[str, Any]:
    # ``last_run`` is deliberately kept outside the cache so the UI always
    # sees the freshest run; only the overview payload is cached. On a cache
    # miss one session serves both builds.
    version = sync_engine.data_version()
    key = (str(db_path()), "overview", ())
    base, hit = _cache_get(key, version)
    if hit:
        return {**base, "last_run": _last_run()}
    with session_scope() as session:
        base = _build_overview(session)
        last_run = _last_run(session)
    _cache_put(key, version, base)
    return {**base, "last_run": last_run}


def _build_overview(session: Any) -> dict[str, Any]:
    try:
        raw_counts = dict(
            session.execute(
                select(TallyDocRecord.collection, func.count())
                .group_by(TallyDocRecord.collection)
            ).all()
        )
        counts = {
            name: int(raw_counts.get(name, 0)) for name in t.TARGET_COLLECTIONS
        }
        companies = [
            _company_out(doc_id, doc)
            for doc_id, doc in _load_docs(session, t.COMPANIES)
        ]
        companies.sort(key=lambda c: c["name"].casefold())
    except HTTPException:
        raise
    except Exception as err:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Could not read Tally overview from SQLite: {err}",
        ) from err
    return {"counts": counts, "companies": companies}


def _query_last_run(session: Any) -> dict[str, Any] | None:
    row = session.query(SyncRunRecord).order_by(desc(SyncRunRecord.id)).first()
    if row is None:
        return None
    return {
        "id": row.id,
        "status": row.status,
        "company_name": row.company_name or "",
        "from_date": row.from_date or "",
        "to_date": row.to_date or "",
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
    }


def _last_run(session: Any = None) -> dict[str, Any] | None:
    try:
        if session is not None:
            return _query_last_run(session)
        with session_scope() as own_session:
            return _query_last_run(own_session)
    except Exception:  # noqa: BLE001
        return None


@router.get("/vouchers")
def list_vouchers(
    from_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
    voucher_type: list[str] = Query(default=[]),
    q: Optional[str] = Query(default=None),
    sort: str = Query(default="date"),
    order: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
) -> dict[str, Any]:
    normalized_types = tuple(
        sorted(
            {
                part.strip().casefold()
                for raw in voucher_type
                for part in raw.split(",")
                if part.strip()
            }
        )
    )
    normalized_q = q.strip() if q and q.strip() else None
    normalized_sort = sort if sort in ("date", "voucher_number", "party", "amount", "items") else "date"
    normalized_order = "asc" if order == "asc" else "desc"
    return _cached(
        "vouchers",
        (from_date, to_date, normalized_types, normalized_q, normalized_sort, normalized_order, page, page_size),
        lambda: _build_vouchers(
            from_date=from_date,
            to_date=to_date,
            voucher_types_filter=normalized_types,
            search_query=normalized_q,
            sort_field=normalized_sort,
            sort_order=normalized_order,
            page=page,
            page_size=page_size,
        ),
    )


def _search_filter(session: Any, search_query: str) -> Any:
    """Substring filter across the voucher search columns.

    Uses the FTS5 trigram index (``tally_docs_fts``, maintained by the sync
    engine) when available: the trigram tokenizer gives the same substring
    semantics as ``LIKE '%…%'`` without a full scan. Trigrams need a run of
    at least 3 alphanumeric characters, and the table is absent on databases
    that never went through ``init_meta_db`` — both cases fall back to the
    LIKE filter. The query is phrased (quoted) so it stays a per-column
    substring phrase, matching the old OR-of-LIKEs semantics.
    """
    pattern = f"%{search_query}%"
    like_filter = or_(
        TallyDocRecord.voucher_number.ilike(pattern),
        TallyDocRecord.voucher_type.ilike(pattern),
        TallyDocRecord.party_name.ilike(pattern),
        TallyDocRecord.party_ledger_name.ilike(pattern),
        TallyDocRecord.vehicle_number.ilike(pattern),
        TallyDocRecord.external_id.ilike(pattern),
    )
    runs = re.findall(r"[^\W_]+", search_query, flags=re.UNICODE)
    if not any(len(run) >= 3 for run in runs):
        return like_filter
    if not sync_engine.fts_table_exists(session):
        return like_filter
    phrase = '"' + search_query.replace('"', '""') + '"'
    return text(
        "EXISTS (SELECT 1 FROM tally_docs_fts "
        "WHERE tally_docs_fts MATCH :fts_q "
        "AND tally_docs_fts.collection = tally_docs.collection "
        "AND tally_docs_fts.doc_id = tally_docs.id)"
    ).bindparams(fts_q=phrase)


def _build_vouchers(
    *,
    from_date: Optional[str],
    to_date: Optional[str],
    voucher_types_filter: tuple[str, ...],
    search_query: Optional[str],
    sort_field: str,
    sort_order: str,
    page: int,
    page_size: int,
) -> dict[str, Any]:
    window_filters: list[Any] = [TallyDocRecord.collection == t.VOUCHERS]
    if from_date:
        window_filters.append(TallyDocRecord.voucher_date >= from_date)
    if to_date:
        window_filters.append(TallyDocRecord.voucher_date <= to_date)

    filtered_filters = list(window_filters)
    if voucher_types_filter:
        filtered_filters.append(
            func.lower(func.coalesce(TallyDocRecord.voucher_type, "")).in_(voucher_types_filter)
        )
    # The search clause is added inside the session below: choosing between
    # the FTS5 index and the LIKE fallback needs to know whether
    # ``tally_docs_fts`` exists in this database.

    direction = asc if sort_order == "asc" else desc
    vnum_expr = func.coalesce(TallyDocRecord.voucher_number, "")
    if sort_field == "voucher_number":
        order_clauses = [direction(func.length(vnum_expr)), direction(vnum_expr)]
    elif sort_field == "party":
        order_clauses = [direction(func.lower(func.coalesce(TallyDocRecord.party_name, "")))]
    elif sort_field == "amount":
        order_clauses = [direction(func.coalesce(TallyDocRecord.total_paise, 0))]
    elif sort_field == "items":
        order_clauses = [direction(func.coalesce(TallyDocRecord.item_count, 0))]
    else:
        order_clauses = [
            direction(func.coalesce(TallyDocRecord.voucher_date, "")),
            direction(func.length(vnum_expr)),
            direction(vnum_expr),
        ]

    with session_scope() as session:
        if search_query:
            filtered_filters.append(_search_filter(session, search_query))
        raw_types = session.execute(
            select(TallyDocRecord.voucher_type)
            .where(*window_filters, TallyDocRecord.voucher_type.is_not(None))
            .distinct()
        ).scalars().all()
        voucher_types = sorted({vt for vt in raw_types if vt}, key=str.casefold)

        agg_row = session.execute(
            select(
                # ``total_synced`` (all vouchers, unfiltered) rides along as a
                # scalar subquery instead of a separate COUNT round trip.
                select(func.count())
                .where(TallyDocRecord.collection == t.VOUCHERS)
                .scalar_subquery()
                .label("total_synced"),
                func.count().label("total"),
                func.coalesce(func.sum(TallyDocRecord.total_paise), 0).label("total_paise"),
                func.count(
                    func.distinct(func.lower(func.coalesce(TallyDocRecord.party_name, "")))
                ).label("distinct_parties"),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                func.trim(func.coalesce(TallyDocRecord.vehicle_number, "")) != "",
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ).label("vehicles_count"),
            ).where(*filtered_filters)
        ).one()

        total_synced = int(agg_row.total_synced or 0)
        total = int(agg_row.total or 0)
        total_paise = int(agg_row.total_paise or 0)
        distinct_parties = int(agg_row.distinct_parties or 0) if total > 0 else 0
        vehicles_count = int(agg_row.vehicles_count or 0)

        rows = session.execute(
            select(
                TallyDocRecord.id,
                TallyDocRecord.external_id,
                TallyDocRecord.voucher_number,
                TallyDocRecord.voucher_type,
                TallyDocRecord.voucher_date,
                TallyDocRecord.vehicle_number,
                TallyDocRecord.party_name,
                TallyDocRecord.party_ledger_name,
                TallyDocRecord.total_paise,
                TallyDocRecord.item_count,
            )
            .where(*filtered_filters)
            .order_by(*order_clauses)
            .limit(page_size)
            .offset((page - 1) * page_size)
        ).all()

    vouchers = [
        {
            "doc_id": row.id,
            "external_id": row.external_id,
            "guid": row.external_id,
            "voucher_number": row.voucher_number or "",
            "voucher_type": row.voucher_type or "",
            "date": row.voucher_date or "",
            "vehicle_number": row.vehicle_number or "",
            "party": {
                "name": row.party_name or "",
                "ledger_name": row.party_ledger_name or "",
            },
            "total_amount": round((row.total_paise or 0) / 100.0, 2),
            "item_count": int(row.item_count or 0),
        }
        for row in rows
    ]
    return {
        "total": total,
        "total_synced": total_synced,
        "page": page,
        "page_size": page_size,
        "voucher_types": voucher_types,
        "summary": {
            "total_amount": round(total_paise / 100.0, 2),
            "distinct_parties": distinct_parties,
            "vehicles_count": vehicles_count,
        },
        "vouchers": vouchers,
    }


@router.get("/vouchers/{doc_id}")
def get_voucher_detail(doc_id: str) -> dict[str, Any]:
    with session_scope() as session:
        row = session.execute(
            select(TallyDocRecord.id, TallyDocRecord.data).where(
                TallyDocRecord.collection == t.VOUCHERS,
                or_(TallyDocRecord.id == doc_id, TallyDocRecord.external_id == doc_id),
            )
        ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Voucher not found.")
    return _voucher_out(row.id, row.data or {})


@router.get("/ledgers")
def list_ledgers() -> dict[str, Any]:
    return _cached("ledgers", (), _build_ledgers)


def _build_ledgers() -> dict[str, Any]:
    with session_scope() as session:
        raw_docs = _load_docs(session, t.LEDGERS)

    groups: set[str] = set()
    ledgers = []
    for doc_id, doc in raw_docs:
        parent = str(doc.get("parent_name") or "")
        if parent:
            groups.add(parent)
        ledgers.append(
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "guid": str(doc.get("guid") or ""),
                "name": str(doc.get("name") or ""),
                "parent_name": parent,
                "opening_balance": _money_float(doc, "opening_balance"),
                "gstin": str(doc.get("gstin") or ""),
                "gst_registration_type": str(doc.get("gst_registration_type") or ""),
                "pan": str(doc.get("pan") or ""),
                "mailing_name": str(doc.get("mailing_name") or ""),
                "address": str(doc.get("address") or ""),
                "state": str(doc.get("state") or ""),
                "country": str(doc.get("country") or ""),
                "pincode": str(doc.get("pincode") or ""),
                "email": str(doc.get("email") or ""),
                "phone": str(doc.get("phone") or ""),
                "is_active": bool(doc.get("is_active", True)),
            }
        )

    ledgers.sort(key=lambda item: item["name"].casefold())
    return {
        "total": len(ledgers),
        "groups": sorted(groups, key=str.casefold),
        "ledgers": ledgers,
    }


@router.get("/stock-items")
def list_stock_items() -> dict[str, Any]:
    return _cached("stock_items", (), _build_stock_items)


def _build_stock_items() -> dict[str, Any]:
    with session_scope() as session:
        raw_docs = _load_docs(session, t.STOCK_ITEMS)

    groups: set[str] = set()
    items = []
    for doc_id, doc in raw_docs:
        parent = str(doc.get("parent_name") or "")
        if parent:
            groups.add(parent)
        items.append(
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "guid": str(doc.get("guid") or ""),
                "name": str(doc.get("name") or ""),
                "parent_name": parent,
                "base_unit": str(doc.get("base_unit") or ""),
                "hsn_code": str(doc.get("hsn_code") or ""),
                "opening_quantity": _qty_float(doc, "opening_quantity"),
                "opening_quantity_raw": str(doc.get("opening_quantity_raw") or ""),
                "opening_rate": _money_float(doc, "opening_rate"),
                "opening_value": _money_float(doc, "opening_value"),
            }
        )

    items.sort(key=lambda item: item["name"].casefold())
    return {
        "total": len(items),
        "groups": sorted(groups, key=str.casefold),
        "stock_items": items,
    }


@router.get("/trial-balance")
def list_trial_balance(
    period_from: Optional[str] = Query(default=None),
    period_to: Optional[str] = Query(default=None),
) -> dict[str, Any]:
    return _cached(
        "trial_balance",
        (period_from, period_to),
        lambda: _build_trial_balance(period_from, period_to),
    )


def _build_trial_balance(
    period_from: Optional[str], period_to: Optional[str]
) -> dict[str, Any]:
    with session_scope() as session:
        distinct_periods = session.execute(
            select(TallyDocRecord.period_from, TallyDocRecord.period_to)
            .where(TallyDocRecord.collection == t.TRIAL_BALANCE_LINES)
            .distinct()
        ).all()

        periods = sorted(
            {
                (p_from or "", p_to or "")
                for p_from, p_to in distinct_periods
                if p_from or p_to
            },
            key=lambda p: (p[1], p[0]),
            reverse=True,
        )
        active_from = period_from if period_from is not None else (periods[0][0] if periods else "")
        active_to = period_to if period_to is not None else (periods[0][1] if periods else "")

        filters: list[Any] = []
        if active_from or active_to:
            filters.append(
                TallyDocRecord.period_from == active_from
                if active_from
                else TallyDocRecord.period_from.is_(None)
            )
            filters.append(
                TallyDocRecord.period_to == active_to
                if active_to
                else TallyDocRecord.period_to.is_(None)
            )
        raw_docs = _load_docs(session, t.TRIAL_BALANCE_LINES, filters=filters)

    lines = []
    opening_paise = 0
    debit_paise = 0
    credit_paise = 0
    closing_paise = 0

    for doc_id, doc in raw_docs:
        p_from = str(doc.get("period_from") or "")
        p_to = str(doc.get("period_to") or "")
        ob = _money_float(doc, "opening_balance")
        dr = _money_float(doc, "debit")
        cr = _money_float(doc, "credit")
        cb = _money_float(doc, "closing_balance")
        opening_paise += t.money_pair(ob)[1]
        debit_paise += t.money_pair(dr)[1]
        credit_paise += t.money_pair(cr)[1]
        closing_paise += t.money_pair(cb)[1]
        lines.append(
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "ledger_name": str(doc.get("ledger_name") or ""),
                "group_name": str(doc.get("group_name") or ""),
                "period_from": p_from,
                "period_to": p_to,
                "opening_balance": ob,
                "debit": dr,
                "credit": cr,
                "closing_balance": cb,
                "source": str(doc.get("source") or "tally"),
            }
        )

    lines.sort(key=lambda item: item["ledger_name"].casefold())
    return {
        "total": len(lines),
        "periods": [{"period_from": p[0], "period_to": p[1]} for p in periods],
        "period_from": active_from,
        "period_to": active_to,
        "totals": {
            "opening_balance": round(opening_paise / 100.0, 2),
            "debit": round(debit_paise / 100.0, 2),
            "credit": round(credit_paise / 100.0, 2),
            "closing_balance": round(closing_paise / 100.0, 2),
        },
        "lines": lines,
    }


@router.get("/masters")
def list_masters() -> dict[str, Any]:
    return _cached("masters", (), _build_masters)


def _build_masters() -> dict[str, Any]:
    with session_scope() as session:
        companies = [
            _company_out(doc_id, doc)
            for doc_id, doc in _load_docs(session, t.COMPANIES)
        ]
        ledger_groups = [
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "name": str(doc.get("name") or ""),
                "parent_name": str(doc.get("parent_name") or ""),
            }
            for doc_id, doc in _load_docs(session, t.LEDGER_GROUPS)
        ]
        stock_groups = [
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "name": str(doc.get("name") or ""),
                "parent_name": str(doc.get("parent_name") or ""),
            }
            for doc_id, doc in _load_docs(session, t.STOCK_GROUPS)
        ]
        units = [
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "name": str(doc.get("name") or ""),
                "symbol": str(doc.get("symbol") or ""),
                "is_base_unit": bool(doc.get("is_base_unit", False)),
            }
            for doc_id, doc in _load_docs(session, t.UNITS)
        ]
        godowns = [
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "name": str(doc.get("name") or ""),
                "parent_name": str(doc.get("parent_name") or ""),
            }
            for doc_id, doc in _load_docs(session, t.GODOWNS)
        ]

    for collection in (companies, ledger_groups, stock_groups, units, godowns):
        collection.sort(key=lambda row: row["name"].casefold())

    return {
        "companies": companies,
        "ledger_groups": ledger_groups,
        "stock_groups": stock_groups,
        "units": units,
        "godowns": godowns,
    }


@router.delete("/data")
def clear_tally_data() -> dict[str, Any]:
    with session_scope() as session:
        running = (
            session.query(SyncRunRecord)
            .filter(SyncRunRecord.status == "running")
            .one_or_none()
        )
        if running is not None:
            raise HTTPException(
                status_code=409,
                detail=f"Cannot clear Tally data while sync run #{running.id} is in progress.",
            )
        counts = sync_engine.clear_target_data(session)

    return {
        "cleared": True,
        "deleted_total": sum(counts.values()),
        "collections": counts,
    }
