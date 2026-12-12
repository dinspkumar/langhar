"""Portable JSON export/import of the SQLite Tally store.

Maintains the ``langhar-portable-export`` v1 JSON format across all logical
tables in ``ORDER`` so exports remain portable between setups:

- On **export**, voucher records' embedded ``entries`` and
  ``inventory_entries`` lists are expanded into ``voucher_entries`` and
  ``voucher_inventory_entries`` tables, and helper minor-unit fields
  (``*_paise`` / ``*_milli``) are omitted so the export matches the
  canonical string-decimal v1 shape.
- On **import**, ``voucher_entries`` and ``voucher_inventory_entries`` are
  grouped back onto their parent ``vouchers`` records, and integer minor
  units (``*_paise`` / ``*_milli``) are computed alongside exact strings.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import target as t
from app.models.meta import TallyDocRecord
from app.services.sync_engine import upsert_docs_batch

FORMAT = "langhar-portable-export"
FORMAT_VERSION = 1

ORDER = [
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
    "voucher_entries",
    "voucher_inventory_entries",
    "trial_balance_lines",
]

_SIMPLE_COLLECTIONS = (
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
    "trial_balance_lines",
)

_MONEY_FIELDS_BY_TABLE: dict[str, tuple[str, ...]] = {
    "ledgers": ("opening_balance",),
    "stock_items": ("opening_rate", "opening_value"),
    "vouchers": ("total_amount",),
    "voucher_entries": ("amount",),
    "voucher_inventory_entries": ("rate", "amount"),
    "trial_balance_lines": (
        "opening_balance",
        "debit",
        "credit",
        "closing_balance",
    ),
}

_QTY_FIELDS_BY_TABLE: dict[str, tuple[str, ...]] = {
    "stock_items": ("opening_quantity",),
    "voucher_inventory_entries": ("quantity",),
}

_DATE_FIELDS_BY_TABLE: dict[str, tuple[str, ...]] = {
    "companies": ("books_from",),
    "vouchers": ("voucher_date",),
    "trial_balance_lines": ("period_from", "period_to"),
}


def _strip_helper_fields(doc: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in doc.items():
        if key.endswith("_paise") or key.endswith("_milli"):
            continue
        cleaned[key] = value
    return cleaned


_EXPORT_CHUNK_SIZE = 500


def _iter_simple_rows(db_session: Session, name: str):
    rows = db_session.execute(
        select(TallyDocRecord.id, TallyDocRecord.data)
        .where(TallyDocRecord.collection == name)
        .order_by(TallyDocRecord.collection, TallyDocRecord.id)
        .execution_options(yield_per=_EXPORT_CHUNK_SIZE)
    )
    for doc_id, doc_raw in rows:
        row = _strip_helper_fields(doc_raw or {})
        row.setdefault("external_id", doc_id)
        yield row


def _voucher_stmt(from_date: str | None, to_date: str | None):
    # Date limiting happens in SQL on the indexed ``voucher_date`` column
    # instead of after loading every voucher blob into Python.
    stmt = (
        select(TallyDocRecord.id, TallyDocRecord.data)
        .where(TallyDocRecord.collection == t.VOUCHERS)
        .order_by(TallyDocRecord.collection, TallyDocRecord.id)
    )
    if from_date:
        stmt = stmt.where(TallyDocRecord.voucher_date >= from_date[:10])
    if to_date:
        stmt = stmt.where(TallyDocRecord.voucher_date <= to_date[:10])
    return stmt.execution_options(yield_per=_EXPORT_CHUNK_SIZE)


def _iter_vouchers(db_session: Session, from_date: str | None, to_date: str | None):
    for doc_id, doc_raw in db_session.execute(_voucher_stmt(from_date, to_date)):
        doc = doc_raw or {}
        voucher_row = _strip_helper_fields(
            {k: v for k, v in doc.items() if k not in ("entries", "inventory_entries")}
        )
        voucher_row.setdefault("external_id", doc.get("external_id") or doc_id)
        yield voucher_row


def _iter_voucher_children(
    db_session: Session, child_key: str, from_date: str | None, to_date: str | None
):
    for doc_id, doc_raw in db_session.execute(_voucher_stmt(from_date, to_date)):
        doc = doc_raw or {}
        v_ext = doc.get("external_id") or doc_id
        for child in doc.get(child_key) or []:
            child_row = _strip_helper_fields(child)
            child_row.setdefault("voucher_external_id", v_ext)
            if doc.get("created_at") and "created_at" not in child_row:
                child_row["created_at"] = doc["created_at"]
            yield child_row


def _iter_table_rows(
    db_session: Session, name: str, from_date: str | None, to_date: str | None
):
    if name in _SIMPLE_COLLECTIONS:
        yield from _iter_simple_rows(db_session, name)
    elif name == "vouchers":
        yield from _iter_vouchers(db_session, from_date, to_date)
    elif name == "voucher_entries":
        yield from _iter_voucher_children(db_session, "entries", from_date, to_date)
    elif name == "voucher_inventory_entries":
        yield from _iter_voucher_children(db_session, "inventory_entries", from_date, to_date)


def build_export(
    db_session: Session,
    *,
    project_id: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
) -> dict:
    """Read every synced collection from SQLite into a portable v1 dict.

    ``from_date``/``to_date`` (ISO ``YYYY-MM-DD``, inclusive) limit vouchers
    (and their entries) by ``voucher_date``; masters are always exported.
    Note this materializes the whole snapshot; ``write_export`` streams.
    """
    tables = {
        name: list(_iter_table_rows(db_session, name, from_date, to_date)) for name in ORDER
    }
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "target_project": project_id,
        "tables": tables,
    }


def validate_export(data: Any) -> None:
    """Raise ``ValueError`` unless ``data`` is a well-formed export."""
    if not isinstance(data, dict):
        raise ValueError("Export data must be a JSON object.")
    if data.get("format") != FORMAT:
        raise ValueError(f"Export format must be {FORMAT!r}.")
    if data.get("format_version") != FORMAT_VERSION:
        raise ValueError(f"Export format_version must be {FORMAT_VERSION}.")
    tables = data.get("tables")
    if not isinstance(tables, dict):
        raise ValueError("Export 'tables' must be an object.")
    unknown = set(tables) - set(ORDER)
    if unknown:
        raise ValueError(
            "Unknown table(s) in export: "
            + ", ".join(sorted(str(name) for name in unknown))
        )


def _dump_compact(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def write_export(
    db_session: Session,
    path: str | Path,
    *,
    project_id: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
) -> None:
    """Stream the export to ``path`` as compact JSON, one row at a time.

    Peak memory stays bounded by a single row (plus the yield-per fetch
    chunk) instead of the whole snapshot dict.
    """
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8") as handle:
        handle.write('{"format":' + _dump_compact(FORMAT))
        handle.write(',"format_version":' + _dump_compact(FORMAT_VERSION))
        handle.write(
            ',"exported_at":'
            + _dump_compact(datetime.now(timezone.utc).isoformat())
        )
        handle.write(',"target_project":' + _dump_compact(project_id))
        handle.write(',"tables":{')
        for index, name in enumerate(ORDER):
            if index:
                handle.write(",")
            handle.write(_dump_compact(name) + ":[")
            first = True
            for row in _iter_table_rows(db_session, name, from_date, to_date):
                if not first:
                    handle.write(",")
                first = False
                handle.write(_dump_compact(row))
            handle.write("]")
        handle.write("}}")


def read_export(path: str | Path) -> dict:
    """Load an export file written by :func:`write_export` and validate it."""
    with Path(path).open(encoding="utf-8") as handle:
        data = json.load(handle)
    validate_export(data)
    return data


def _normalize_row(table_name: str, raw_row: dict[str, Any]) -> dict[str, Any]:
    row = {k: v for k, v in raw_row.items() if k != "id"}
    for field in _DATE_FIELDS_BY_TABLE.get(table_name, ()):
        if field in row:
            row[field] = t.iso_date_str(row[field])
    for field in _MONEY_FIELDS_BY_TABLE.get(table_name, ()):
        if field in row:
            row.update(t.money_fields(field, row[field]))
    for field in _QTY_FIELDS_BY_TABLE.get(table_name, ()):
        if field in row:
            row.update(t.qty_fields(field, row[field]))
    return row


def import_export(db_session: Session, data: dict) -> dict[str, int]:
    """Upsert a portable v1 export into SQLite.

    Returns the number of rows processed per logical table in ``ORDER``.
    """
    validate_export(data)
    tables = data.get("tables") or {}
    counts: dict[str, int] = {name: 0 for name in ORDER}

    for name in _SIMPLE_COLLECTIONS:
        if name == t.TRIAL_BALANCE_LINES:
            continue
        raw_rows = tables.get(name) or []
        counts[name] = len(raw_rows)
        items: list[tuple[str, dict[str, Any]]] = []
        for raw_row in raw_rows:
            row = _normalize_row(name, raw_row)
            ext_id = str(row.get("external_id") or "")
            if not ext_id:
                raise ValueError(f"Row in {name!r} is missing 'external_id'.")
            items.append((ext_id, row))
        upsert_docs_batch(db_session, name, items)

    # Group voucher child rows so they are embedded into each voucher record.
    raw_entries = tables.get("voucher_entries") or []
    raw_inv = tables.get("voucher_inventory_entries") or []
    counts["voucher_entries"] = len(raw_entries)
    counts["voucher_inventory_entries"] = len(raw_inv)

    entries_by_voucher: dict[str, list[dict[str, Any]]] = {}
    for raw_entry in raw_entries:
        entry = _normalize_row("voucher_entries", raw_entry)
        v_ext = str(entry.pop("voucher_external_id", "") or "")
        entry.pop("created_at", None)
        if v_ext:
            entries_by_voucher.setdefault(v_ext, []).append(entry)

    inv_by_voucher: dict[str, list[dict[str, Any]]] = {}
    for raw_item in raw_inv:
        item = _normalize_row("voucher_inventory_entries", raw_item)
        v_ext = str(item.pop("voucher_external_id", "") or "")
        item.pop("created_at", None)
        if v_ext:
            inv_by_voucher.setdefault(v_ext, []).append(item)

    raw_vouchers = tables.get("vouchers") or []
    counts["vouchers"] = len(raw_vouchers)
    voucher_items: list[tuple[str, dict[str, Any]]] = []
    for raw_voucher in raw_vouchers:
        v_row = _normalize_row("vouchers", raw_voucher)
        ext_id = str(v_row.get("external_id") or "")
        if not ext_id:
            raise ValueError("Row in 'vouchers' is missing 'external_id'.")
        if "entries" not in v_row or ext_id in entries_by_voucher:
            v_row["entries"] = entries_by_voucher.get(ext_id, [])
        if "inventory_entries" not in v_row or ext_id in inv_by_voucher:
            v_row["inventory_entries"] = inv_by_voucher.get(ext_id, [])
        voucher_items.append((ext_id, v_row))
    upsert_docs_batch(db_session, t.VOUCHERS, voucher_items)

    raw_tb = tables.get("trial_balance_lines") or []
    counts["trial_balance_lines"] = len(raw_tb)
    tb_items: list[tuple[str, dict[str, Any]]] = []
    for raw_row in raw_tb:
        row = _normalize_row("trial_balance_lines", raw_row)
        ext_id = str(row.get("external_id") or "")
        if not ext_id:
            raise ValueError("Row in 'trial_balance_lines' is missing 'external_id'.")
        doc_id = t.trial_balance_doc_id(
            str(row.get("period_from") or ""),
            str(row.get("period_to") or ""),
            ext_id,
        )
        tb_items.append((doc_id, row))
    upsert_docs_batch(
        db_session,
        t.TRIAL_BALANCE_LINES,
        tb_items,
        doc_id_fn=lambda doc_id: doc_id,
    )

    return counts
