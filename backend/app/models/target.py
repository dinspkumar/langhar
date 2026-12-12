"""SQLite target collections (``tally_docs``), precision helpers, and document helpers.

Money and quantities are stored using **both** exact decimal strings (e.g.
``"1250.50"``) and integer minor units (``*_paise`` for 2-decimal money,
``*_milli`` for 3-decimal quantities) so arithmetic has zero floating-point
drift and numeric range/sort queries remain possible in SQLite.

Signed-money convention throughout: **positive = Dr, negative = Cr**.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

COMPANIES = "companies"
LEDGER_GROUPS = "ledger_groups"
LEDGERS = "ledgers"
STOCK_GROUPS = "stock_groups"
UNITS = "units"
STOCK_ITEMS = "stock_items"
GODOWNS = "godowns"
VOUCHER_TYPES = "voucher_types"
COST_CATEGORIES = "cost_categories"
COST_CENTRES = "cost_centres"
STOCK_CATEGORIES = "stock_categories"
CURRENCIES = "currencies"
VOUCHERS = "vouchers"
TRIAL_BALANCE_LINES = "trial_balance_lines"

TARGET_COLLECTIONS = (
    COMPANIES,
    LEDGER_GROUPS,
    LEDGERS,
    STOCK_GROUPS,
    UNITS,
    STOCK_ITEMS,
    GODOWNS,
    VOUCHER_TYPES,
    COST_CATEGORIES,
    COST_CENTRES,
    STOCK_CATEGORIES,
    CURRENCIES,
    VOUCHERS,
    TRIAL_BALANCE_LINES,
)

QUANT_MONEY = Decimal("0.01")
QUANT_QTY = Decimal("0.001")
_SAFE_DOC_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def to_decimal(value: Any, default: str = "0") -> Decimal:
    if value is None or value == "":
        return Decimal(default)
    if isinstance(value, Decimal):
        return value
    try:
        if isinstance(value, float):
            return Decimal(str(value))
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(default)


def money_pair(value: Any) -> tuple[str, int]:
    """Return ``(exact_2dp_string, signed_paise_int)`` for a money amount."""
    quantized = to_decimal(value).quantize(QUANT_MONEY, rounding=ROUND_HALF_UP)
    paise = int((quantized * 100).to_integral_value(rounding=ROUND_HALF_UP))
    return f"{quantized:.2f}", paise


def money_fields(field: str, value: Any) -> dict[str, Any]:
    text, paise = money_pair(value)
    return {field: text, f"{field}_paise": paise}


def paise_to_money_str(paise: int) -> str:
    quantized = (Decimal(int(paise)) / Decimal(100)).quantize(
        QUANT_MONEY, rounding=ROUND_HALF_UP
    )
    return f"{quantized:.2f}"


def qty_pair(value: Any) -> tuple[str, int]:
    """Return ``(exact_3dp_string, signed_milli_units_int)`` for a quantity."""
    quantized = to_decimal(value).quantize(QUANT_QTY, rounding=ROUND_HALF_UP)
    milli = int((quantized * 1000).to_integral_value(rounding=ROUND_HALF_UP))
    return f"{quantized:.3f}", milli


def qty_fields(field: str, value: Any) -> dict[str, Any]:
    text, milli = qty_pair(value)
    return {field: text, f"{field}_milli": milli}


def safe_doc_id(raw: str) -> str:
    """Ensure a string is a safe ``tally_docs`` document ID, else a hashed fallback."""
    text = (raw or "").strip()
    if (
        text
        and text not in (".", "..")
        and len(text.encode("utf-8")) <= 1400
        and _SAFE_DOC_ID_RE.match(text)
    ):
        return text
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:40]
    return f"doc-{digest}"


def trial_balance_doc_id(period_from: str, period_to: str, external_id: str) -> str:
    return safe_doc_id(f"{period_from}_{period_to}_{external_id}")


def iso_date_str(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    s = str(value).strip()
    if not s:
        return None
    if len(s) == 8 and s.isdigit():
        s = f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return date.fromisoformat(s[:10]).isoformat()
