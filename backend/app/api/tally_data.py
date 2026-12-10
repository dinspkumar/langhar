"""Read APIs for synced Tally data stored in Cloud Firestore."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import desc

from app.core.meta_db import session_scope
from app.models import target as t
from app.models.meta import SyncRunRecord
from app.services.target_db import load_firestore_config, make_target_client

router = APIRouter(prefix="/api/tally", tags=["tally-data"])


# -- Injectable seam (patched by tests) ------------------------------------


def _build_target_client():
    cfg = load_firestore_config()
    if cfg is None:
        return None
    return make_target_client(cfg)


def _require_client():
    client = _build_target_client()
    if client is None:
        raise HTTPException(
            status_code=422,
            detail="Target Firestore is not configured.",
        )
    return client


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
        name_lower = str(entry.get("ledger_name") or "").lower()
        raw_amount = _money_float(entry, "amount")
        abs_amount = abs(raw_amount)
        if "cgst" in name_lower:
            taxes["cgst"] += abs_amount
        elif "sgst" in name_lower or "utgst" in name_lower:
            taxes["sgst"] += abs_amount
        elif "igst" in name_lower:
            taxes["igst"] += abs_amount
        elif "round" in name_lower and "off" in name_lower:
            taxes["round_off"] += raw_amount
        elif any(k in name_lower for k in ("freight", "shipping", "delivery", "packing", "tcs")):
            taxes["other_charges"] += abs_amount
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


def _stream_docs(client: Any, collection_name: str) -> list[tuple[str, dict[str, Any]]]:
    try:
        return [
            (snap.id, snap.to_dict() or {})
            for snap in client.collection(collection_name).stream()
        ]
    except Exception as err:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Could not read {collection_name} from Firestore: {err}",
        ) from err


# -- Endpoints ----------------------------------------------------------------


@router.get("/overview")
def get_overview() -> dict[str, Any]:
    client = _require_client()
    try:
        counts = {
            name: sum(1 for _ in client.collection(name).stream())
            for name in t.TARGET_COLLECTIONS
        }
        companies = [
            _company_out(snap.id, snap.to_dict() or {})
            for snap in client.collection(t.COMPANIES).stream()
        ]
        companies.sort(key=lambda c: c["name"].casefold())
    except Exception as err:  # noqa: BLE001
        raise HTTPException(
            status_code=503,
            detail=f"Could not read Tally overview from Firestore: {err}",
        ) from err
    finally:
        if hasattr(client, "close"):
            client.close()

    last_run = None
    try:
        with session_scope() as session:
            row = session.query(SyncRunRecord).order_by(desc(SyncRunRecord.id)).first()
            if row is not None:
                last_run = {
                    "id": row.id,
                    "status": row.status,
                    "company_name": row.company_name or "",
                    "from_date": row.from_date or "",
                    "to_date": row.to_date or "",
                    "started_at": row.started_at.isoformat() if row.started_at else None,
                    "finished_at": row.finished_at.isoformat() if row.finished_at else None,
                }
    except Exception:  # noqa: BLE001
        last_run = None

    return {"counts": counts, "companies": companies, "last_run": last_run}


@router.get("/vouchers")
def list_vouchers(
    from_date: Optional[str] = Query(default=None),
    to_date: Optional[str] = Query(default=None),
    voucher_type: Optional[str] = Query(default=None),
) -> dict[str, Any]:
    client = _require_client()
    try:
        raw_docs = _stream_docs(client, t.VOUCHERS)
    finally:
        if hasattr(client, "close"):
            client.close()

    voucher_types: set[str] = set()
    vouchers: list[dict[str, Any]] = []
    type_filter = voucher_type.strip().casefold() if voucher_type else ""

    for doc_id, doc in raw_docs:
        v_type = str(doc.get("voucher_type") or "")
        if v_type:
            voucher_types.add(v_type)
        v_date = str(doc.get("voucher_date") or "")
        if from_date and v_date and v_date < from_date:
            continue
        if to_date and v_date and v_date > to_date:
            continue
        if type_filter and v_type.casefold() != type_filter:
            continue
        vouchers.append(_voucher_out(doc_id, doc))

    vouchers.sort(key=lambda v: (v["date"], v["voucher_number"]), reverse=True)
    return {
        "total": len(vouchers),
        "voucher_types": sorted(voucher_types, key=str.casefold),
        "vouchers": vouchers,
    }


@router.get("/ledgers")
def list_ledgers() -> dict[str, Any]:
    client = _require_client()
    try:
        raw_docs = _stream_docs(client, t.LEDGERS)
    finally:
        if hasattr(client, "close"):
            client.close()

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
    client = _require_client()
    try:
        raw_docs = _stream_docs(client, t.STOCK_ITEMS)
    finally:
        if hasattr(client, "close"):
            client.close()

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
    client = _require_client()
    try:
        raw_docs = _stream_docs(client, t.TRIAL_BALANCE_LINES)
    finally:
        if hasattr(client, "close"):
            client.close()

    periods_set: set[tuple[str, str]] = set()
    all_lines = []
    for doc_id, doc in raw_docs:
        p_from = str(doc.get("period_from") or "")
        p_to = str(doc.get("period_to") or "")
        if p_from or p_to:
            periods_set.add((p_from, p_to))
        all_lines.append((doc_id, p_from, p_to, doc))

    periods = sorted(periods_set, key=lambda p: (p[1], p[0]), reverse=True)
    active_from = period_from if period_from is not None else (periods[0][0] if periods else "")
    active_to = period_to if period_to is not None else (periods[0][1] if periods else "")

    lines = []
    opening_paise = 0
    debit_paise = 0
    credit_paise = 0
    closing_paise = 0

    for doc_id, p_from, p_to, doc in all_lines:
        if (active_from or active_to) and (p_from != active_from or p_to != active_to):
            continue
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
    client = _require_client()
    try:
        companies = [
            _company_out(doc_id, doc)
            for doc_id, doc in _stream_docs(client, t.COMPANIES)
        ]
        ledger_groups = [
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "name": str(doc.get("name") or ""),
                "parent_name": str(doc.get("parent_name") or ""),
            }
            for doc_id, doc in _stream_docs(client, t.LEDGER_GROUPS)
        ]
        stock_groups = [
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "name": str(doc.get("name") or ""),
                "parent_name": str(doc.get("parent_name") or ""),
            }
            for doc_id, doc in _stream_docs(client, t.STOCK_GROUPS)
        ]
        units = [
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "name": str(doc.get("name") or ""),
                "symbol": str(doc.get("symbol") or ""),
                "is_base_unit": bool(doc.get("is_base_unit", False)),
            }
            for doc_id, doc in _stream_docs(client, t.UNITS)
        ]
        godowns = [
            {
                "external_id": str(doc.get("external_id") or doc_id),
                "name": str(doc.get("name") or ""),
                "parent_name": str(doc.get("parent_name") or ""),
            }
            for doc_id, doc in _stream_docs(client, t.GODOWNS)
        ]
    finally:
        if hasattr(client, "close"):
            client.close()

    for collection in (companies, ledger_groups, stock_groups, units, godowns):
        collection.sort(key=lambda row: row["name"].casefold())

    return {
        "companies": companies,
        "ledger_groups": ledger_groups,
        "stock_groups": stock_groups,
        "units": units,
        "godowns": godowns,
    }
