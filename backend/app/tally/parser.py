"""Parser for Tally XML responses.

Ported from ``langhar-old/backend/src/tally/parser.py`` (which used
``xmltodict``); this version uses only the standard library
(:mod:`xml.etree.ElementTree`) and produces the same dict shape
(``@ATTR`` for attributes, ``#text`` for mixed content, lists for repeated
tags) so the voucher normalisation logic ports unchanged. Master and
trial-balance parsers follow the same conventions.
"""

from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from typing import Any

logger = logging.getLogger("langhar.tally.parser")


def ensure_list(item: Any) -> list[Any]:
    if item is None:
        return []
    if isinstance(item, list):
        return item
    return [item]


def safe_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, dict):
        return str(val.get("#text", "")).strip()
    if isinstance(val, list):
        return safe_str(val[0]) if val else ""
    return str(val).strip()


# --------------------------------------------------------------------------
# XML -> dict
# --------------------------------------------------------------------------

_INVALID_ENTITY = re.compile(
    r"&#(?:0*(?:[0-8]|1[12]|1[4-9]|2\d|3[01])|x0*(?:[0-8bBcCeEfF]|1[0-9a-fA-F]));",
    re.IGNORECASE,
)
_INVALID_CTRL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_PREFIXED_TAG_RE = re.compile(r"<([A-Za-z_][\w.-]*):[A-Za-z_][\w.-]*")
_XMLNS_DECL_RE = re.compile(r"\bxmlns:([A-Za-z_][\w.-]*)\s*=")
_ROOT_OPEN_RE = re.compile(r"(<[A-Za-z_][\w.:-]*\b)([^>]*>)")
_LEADING_EQ_RE = re.compile(r"^=+\s*")
_DIGIT_RE = re.compile(r"\d")
_NUMBER_RE = re.compile(r"[-+]?\d*\.?\d+")
_ALPHA_RE = re.compile(r"[a-zA-Z]+")
_BAG_UNIT_RE = re.compile(r"^(bag|bags|bgs|bg)$", re.IGNORECASE)
_WEIGHT_UNIT_RE = re.compile(
    r"^(qtl|qntl|quintal|quintals|kg|kgs|mt|ton|tons|tonne|tonnes)$", re.IGNORECASE
)
_NON_NUMERIC_RE = re.compile(r"[^\d.-]")
_VEHICLE_EXPLICIT_RE = re.compile(
    r"(?i)(?:veh(?:icle)?(?:\s*no\.?|\s*number)?|truck(?:\s*no\.?|\s*number)?|lorry(?:\s*no\.?|\s*number)?|tempo(?:\s*no\.?|\s*number)?)\s*[:\-]?\s*([A-Z0-9 -]{6,16})"
)
_VEHICLE_PLATE_RE = re.compile(r"\b([A-Z]{2}[ -]?[0-9]{1,2}[ -]?[A-Z]{1,3}[ -]?[0-9]{4})\b")
_NON_ALNUM_RE = re.compile(r"[^A-Za-z0-9]")


def _tag(elem: ET.Element) -> str:
    tag = elem.tag
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _element_to_dict(elem: ET.Element) -> Any:
    text = (elem.text or "").strip()
    if len(elem) == 0 and not elem.attrib:
        return text
    result: dict[str, Any] = {}
    for key, value in elem.attrib.items():
        attr_name = key.rsplit("}", 1)[-1] if "}" in key else key
        result[f"@{attr_name}"] = value
    for child in elem:
        key = _tag(child)
        value = _element_to_dict(child)
        if key in result:
            existing = result[key]
            if isinstance(existing, list):
                existing.append(value)
            else:
                result[key] = [existing, value]
        else:
            result[key] = value
    if text:
        result["#text"] = text
    return result


def _declare_missing_prefixes(xml_text: str) -> str:
    """Inject dummy xmlns: declarations on the root tag for Tally prefixes like UDF:."""
    prefixes = set(_PREFIXED_TAG_RE.findall(xml_text)) - {"xml"}
    if not prefixes:
        return xml_text
    declared = set(_XMLNS_DECL_RE.findall(xml_text[:4096]))
    missing = sorted(prefixes - declared)
    if not missing:
        return xml_text
    ns_attrs = "".join(f' xmlns:{p}="urn:tally:{p}"' for p in missing)
    return _ROOT_OPEN_RE.sub(lambda m: f"{m.group(1)}{ns_attrs}{m.group(2)}", xml_text, count=1)


def xml_to_dict(xml_content: str) -> dict[str, Any]:
    """Parse Tally XML into a dict; returns {} on empty/malformed input."""
    if not xml_content or not xml_content.strip():
        return {}
    clean_xml = _INVALID_CTRL_CHARS.sub("", _INVALID_ENTITY.sub("", xml_content))
    try:
        root = ET.fromstring(clean_xml)
    except ET.ParseError as first_err:
        if "unbound prefix" in str(first_err):
            try:
                root = ET.fromstring(_declare_missing_prefixes(clean_xml))
            except ET.ParseError as err:
                first_err = err
            else:
                body = _element_to_dict(root)
                return {_tag(root): body}
        line, col = getattr(first_err, "position", (0, 0))
        lines = clean_xml.splitlines()
        snippet = ""
        if 1 <= line <= len(lines):
            bad = lines[line - 1]
            snippet = bad[max(0, col - 60) : col + 60]
        logger.warning(
            "Tally XML parse error (%s) on %d-char payload; snippet=%r",
            first_err,
            len(xml_content),
            snippet,
        )
        return {}
    body = _element_to_dict(root)
    if isinstance(body, dict):
        return {_tag(root): body}
    return {_tag(root): body}


def parse_collection_xml(xml_content: str, element_name: str) -> list[dict[str, Any]]:
    """Return the raw object dicts for ``element_name`` in a Tally export.

    Handles the shapes Tally produces: ``COLLECTION/<NAME>``,
    ``COLLECTION/TALLYMESSAGE/<NAME>``, ``TALLYMESSAGE/<NAME>``,
    ``IMPORTDATA/REQUESTDATA/TALLYMESSAGE/<NAME>``, and a bare ``DATA/<NAME>``.
    """
    parsed = xml_to_dict(xml_content)
    envelope = parsed.get("ENVELOPE", {})
    if not isinstance(envelope, dict):
        return []
    body = envelope.get("BODY", {})
    if not isinstance(body, dict):
        return []
    data = body.get("DATA", {})
    if isinstance(data, dict):
        collection = data.get("COLLECTION", {})
        if "COLLECTION" in data and (
            collection in ("", None)
            or (
                isinstance(collection, dict)
                and all(k.startswith("@") or k == "#text" for k in collection)
            )
        ):
            return []
        if isinstance(collection, dict):
            if element_name in collection:
                return [o for o in ensure_list(collection[element_name]) if isinstance(o, dict)]
            if "TALLYMESSAGE" in collection:
                objs = []
                for msg in ensure_list(collection["TALLYMESSAGE"]):
                    if isinstance(msg, dict) and element_name in msg:
                        objs.extend(o for o in ensure_list(msg[element_name]) if isinstance(o, dict))
                if objs:
                    return objs
        if "TALLYMESSAGE" in data:
            objs = []
            for msg in ensure_list(data["TALLYMESSAGE"]):
                if isinstance(msg, dict) and element_name in msg:
                    objs.extend(o for o in ensure_list(msg[element_name]) if isinstance(o, dict))
            if objs:
                return objs
        if element_name in data:
            return [o for o in ensure_list(data[element_name]) if isinstance(o, dict)]

    # Standard Tally DayBook / Report export shape: BODY/IMPORTDATA/REQUESTDATA/TALLYMESSAGE
    import_data = body.get("IMPORTDATA", {})
    req_data = import_data.get("REQUESTDATA", {}) if isinstance(import_data, dict) else {}
    if isinstance(req_data, dict) and "TALLYMESSAGE" in req_data:
        objs = []
        for msg in ensure_list(req_data["TALLYMESSAGE"]):
            if isinstance(msg, dict) and element_name in msg:
                objs.extend(o for o in ensure_list(msg[element_name]) if isinstance(o, dict))
        if objs:
            return objs

    if parsed:
        data_keys = list(data.keys()) if isinstance(data, dict) else []
        coll_keys = (
            list(data.get("COLLECTION", {}).keys())
            if isinstance(data, dict) and isinstance(data.get("COLLECTION"), dict)
            else []
        )
        logger.warning(
            "No <%s> found in Tally XML (%d chars); body_keys=%s data_keys=%s collection_keys=%s",
            element_name,
            len(xml_content),
            list(body.keys()),
            data_keys,
            coll_keys,
        )
    return []


def _find_first_upper(obj: Any, target: str) -> Any:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.upper() == target:
                return v
        for v in obj.values():
            found = _find_first_upper(v, target)
            if found not in (None, ""):
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_first_upper(item, target)
            if found not in (None, ""):
                return found
    return None


def find_first(obj: Any, key: str) -> Any:
    """Depth-first search for the first value under ``key`` (case-insensitive)."""
    return _find_first_upper(obj, key.upper())


# --------------------------------------------------------------------------
# Scalar helpers (ported from langhar-old)
# --------------------------------------------------------------------------


def parse_tally_quantity(raw_qty: Any) -> tuple[float, str]:
    """Numeric quantity + unit from a Tally quantity string.

    Dual units (``25.00 QTL = 100 BAG``) prioritise the BAG count.
    """
    s = _LEADING_EQ_RE.sub("", safe_str(raw_qty).replace(",", "").strip())
    if not s:
        return 0.0, ""
    segments = [seg.strip() for seg in s.split("=") if _DIGIT_RE.search(seg)]
    if not segments:
        return 0.0, ""
    parsed_segments = []
    for seg in segments:
        m = _NUMBER_RE.search(seg)
        if m:
            val = abs(float(m.group(0)))
            rest = seg.replace(m.group(0), "").strip()
            u_match = _ALPHA_RE.search(rest)
            parsed_segments.append((val, u_match.group(0).strip() if u_match else ""))
    if not parsed_segments:
        return 0.0, ""
    for val, u in parsed_segments:
        if _BAG_UNIT_RE.match(u):
            return val, u
    if any(_WEIGHT_UNIT_RE.match(u) for _, u in parsed_segments if u):
        for val, u in parsed_segments:
            if u and not _WEIGHT_UNIT_RE.match(u):
                return val, u
    return parsed_segments[0]


def safe_float(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, dict):
        val = val.get("#text", "")
    s = safe_str(val)
    if not s:
        return default
    if "=" in s:
        qty, _ = parse_tally_quantity(s)
        return qty
    cleaned = _NON_NUMERIC_RE.sub("", s.split("/")[0])
    try:
        return float(cleaned)
    except (TypeError, ValueError):
        return default


def safe_decimal(val: Any, default: Decimal = Decimal("0")) -> Decimal:
    """Decimal parser for money fields (never float for persisted amounts)."""
    if val is None:
        return default
    if isinstance(val, Decimal):
        return val
    if isinstance(val, (int, float)):
        return Decimal(str(val))
    s = safe_str(val).replace(",", "")
    if not s:
        return default
    if "=" in s:
        qty, _ = parse_tally_quantity(s)
        return Decimal(str(qty))
    cleaned = _NON_NUMERIC_RE.sub("", s.split("/")[0])
    if cleaned in ("", "-", ".", "-."):
        return default
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return default


def parse_tally_date(date_str: Any) -> str | None:
    """Tally ``YYYYMMDD`` -> ISO ``YYYY-MM-DD`` (already-ISO passes through)."""
    s = safe_str(date_str)
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:]}"
    return s if s else None


def _signed_balance(raw_amount: Any, balance_type: Any) -> Decimal:
    """Signed balance: positive = Dr, negative = Cr (voucher convention).

    If Tally also reports an explicit Dr/Cr type, the type wins over the
    sign so unsigned amounts with a type still land on the right side.
    """
    amount = safe_decimal(raw_amount)
    kind = safe_str(balance_type).lower()
    if kind in ("cr", "credit", "cre"):
        return -abs(amount)
    if kind in ("dr", "debit", "dea"):
        return abs(amount)
    return amount


# --------------------------------------------------------------------------
# Vouchers (ported from langhar-old)
# --------------------------------------------------------------------------


def _is_truthy(val: Any) -> bool:
    return safe_str(val).lower() in ("yes", "true", "1")


def _parse_bill_allocations(entry: dict[str, Any]) -> list[dict[str, Any]]:
    bills: list[dict[str, Any]] = []
    for b in ensure_list(entry.get("BILLALLOCATIONS.LIST")):
        if not isinstance(b, dict):
            continue
        name = safe_str(b.get("NAME"))
        if not name:
            continue
        bills.append({
            "name": name,
            "bill_type": safe_str(b.get("BILLTYPE")),
            "amount": abs(safe_float(b.get("AMOUNT"))),
            "raw_amount": safe_float(b.get("AMOUNT")),
            "credit_period": safe_str(b.get("BILLCREDITPERIOD")),
        })
    return bills


def _parse_cost_centre_allocations(entry: dict[str, Any]) -> list[dict[str, Any]]:
    allocs: list[dict[str, Any]] = []
    for cc in ensure_list(entry.get("COSTCENTREALLOCATIONS.LIST")):
        if not isinstance(cc, dict):
            continue
        name = safe_str(cc.get("NAME"))
        if name:
            allocs.append({
                "category": "",
                "name": name,
                "amount": abs(safe_float(cc.get("AMOUNT"))),
                "raw_amount": safe_float(cc.get("AMOUNT")),
            })
    for cat in ensure_list(entry.get("CATEGORYALLOCATIONS.LIST")):
        if not isinstance(cat, dict):
            continue
        category = safe_str(cat.get("CATEGORY"))
        for cc in ensure_list(cat.get("COSTCENTREALLOCATIONS.LIST")):
            if not isinstance(cc, dict):
                continue
            name = safe_str(cc.get("NAME"))
            if name:
                allocs.append({
                    "category": category,
                    "name": name,
                    "amount": abs(safe_float(cc.get("AMOUNT"))),
                    "raw_amount": safe_float(cc.get("AMOUNT")),
                })
    return allocs


def _parse_bank_allocations(entry: dict[str, Any]) -> list[dict[str, Any]]:
    banks: list[dict[str, Any]] = []
    for b in ensure_list(entry.get("BANKALLOCATIONS.LIST")):
        if not isinstance(b, dict):
            continue
        inst_no = safe_str(b.get("INSTRUMENTNUMBER"))
        tx_type = safe_str(b.get("TRANSACTIONTYPE"))
        if not (inst_no or tx_type or b.get("AMOUNT")):
            continue
        banks.append({
            "instrument_number": inst_no,
            "instrument_date": parse_tally_date(b.get("INSTRUMENTDATE")),
            "transaction_type": tx_type,
            "bankers_date": parse_tally_date(b.get("BANKERSDATE")),
            "amount": abs(safe_float(b.get("AMOUNT"))),
            "payment_favouring": safe_str(b.get("PAYMENTFAVOURING")),
        })
    return banks


def parse_inventory_entries(raw_entries: Any) -> list[dict[str, Any]]:
    items = []
    for entry in ensure_list(raw_entries):
        if not isinstance(entry, dict):
            continue
        item_name = safe_str(entry.get("STOCKITEMNAME"))
        if not item_name:
            continue
        billed_qty_str = safe_str(entry.get("BILLEDQTY"))
        actual_qty_str = safe_str(entry.get("ACTUALQTY"))
        qty_num, unit = parse_tally_quantity(billed_qty_str or actual_qty_str)
        rate_str = safe_str(entry.get("RATE"))
        rate_num = safe_float(rate_str)
        if not unit:
            if "/" in rate_str:
                unit = rate_str.split("/")[-1].strip()
            elif billed_qty_str:
                unit_match = _ALPHA_RE.search(billed_qty_str)
                if unit_match:
                    unit = unit_match.group(0).strip()
        amount = abs(safe_float(entry.get("AMOUNT")))
        discount = safe_float(entry.get("DISCOUNT"))
        batch_list = []
        for b in ensure_list(entry.get("BATCHALLOCATIONS.LIST")):
            if isinstance(b, dict):
                b_billed = safe_str(b.get("BILLEDQTY"))
                b_qty, b_unit = parse_tally_quantity(b_billed)
                batch_list.append({
                    "batch_name": safe_str(b.get("BATCHNAME")),
                    "godown_name": safe_str(b.get("GODOWNNAME")),
                    "amount": abs(safe_float(b.get("AMOUNT"))),
                    "billed_qty": b_billed,
                    "quantity": b_qty,
                    "unit": b_unit,
                    "expiry_period": safe_str(b.get("EXPIRYPERIOD")),
                    "mfd_on": parse_tally_date(b.get("MFDON")),
                    "order_no": safe_str(b.get("ORDERNO")),
                })
        items.append({
            "item_name": item_name,
            "billed_qty": billed_qty_str or (f"{qty_num} {unit}".strip() if qty_num else ""),
            "actual_qty": actual_qty_str,
            "quantity": qty_num,
            "rate": rate_num,
            "rate_raw": rate_str,
            "unit": unit,
            "amount": amount,
            "discount": discount,
            "hsn_code": safe_str(entry.get("HSNCODE")),
            "batches": batch_list,
        })
    return items


def classify_tax_bucket(ledger_name: str) -> str | None:
    """Classify a ledger name into a tax bucket, or None if it is not a tax/charge.

    Order matters (first match wins): ``cgst`` -> ``sgst``/``utgst`` ->
    ``igst`` -> round-off -> freight-like charges (``other_charges``).
    Callers decide sign handling (round-off is signed, the rest use abs).
    """
    name_lower = ledger_name.lower()
    if "cgst" in name_lower:
        return "cgst"
    if "sgst" in name_lower or "utgst" in name_lower:
        return "sgst"
    if "igst" in name_lower:
        return "igst"
    if "round" in name_lower and "off" in name_lower:
        return "round_off"
    if any(k in name_lower for k in ("freight", "shipping", "delivery", "packing", "tcs")):
        return "other_charges"
    return None


def parse_ledger_entries(raw_entries: Any) -> tuple[list[dict[str, Any]], dict[str, float]]:
    ledgers = []
    taxes = {"cgst": 0.0, "sgst": 0.0, "igst": 0.0, "round_off": 0.0, "other_charges": 0.0}
    for entry in ensure_list(raw_entries):
        if not isinstance(entry, dict):
            continue
        ledger_name = safe_str(entry.get("LEDGERNAME"))
        if not ledger_name:
            continue
        raw_amount = safe_float(entry.get("AMOUNT"))
        is_positive = safe_str(entry.get("ISDEEMEDPOSITIVE")).lower() in ("yes", "true", "1")
        abs_amount = abs(raw_amount)
        bucket = classify_tax_bucket(ledger_name)
        if bucket == "round_off":
            taxes[bucket] += raw_amount
        elif bucket is not None:
            taxes[bucket] += abs_amount
        ledgers.append({
            "ledger_name": ledger_name,
            "amount": abs_amount,
            "raw_amount": raw_amount,
            "is_deemed_positive": is_positive,
            "bill_allocations": _parse_bill_allocations(entry),
            "cost_centre_allocations": _parse_cost_centre_allocations(entry),
            "bank_allocations": _parse_bank_allocations(entry),
        })
    return ledgers, taxes


def extract_vehicle_number(v_data: dict[str, Any], narration: str = "", reference: str = "") -> str:
    v_no = safe_str(v_data.get("BASICSHIPVESSELNO")) or safe_str(v_data.get("VEHICLENO"))
    if v_no:
        return v_no
    for entry in ensure_list(v_data.get("EWAYBILLDETAILS.LIST")):
        if isinstance(entry, dict):
            cand = (
                safe_str(entry.get("VEHICLENO"))
                or safe_str(entry.get("BASICSHIPVESSELNO"))
                or safe_str(entry.get("VEHICLE_NO"))
            )
            if cand:
                return cand
    for list_key in ("DISPATCHDETAILS.LIST", "SHIPPINGDETAILS.LIST"):
        for entry in ensure_list(v_data.get(list_key)):
            if isinstance(entry, dict):
                cand = safe_str(entry.get("BASICSHIPVESSELNO")) or safe_str(entry.get("VEHICLENO"))
                if cand:
                    return cand
    text_corpus = f"{reference} {narration}"
    explicit_match = _VEHICLE_EXPLICIT_RE.search(text_corpus)
    if explicit_match:
        cand = explicit_match.group(1).strip()
        if len(_NON_ALNUM_RE.sub("", cand)) >= 5:
            return cand
    plate_match = _VEHICLE_PLATE_RE.search(text_corpus)
    if plate_match:
        return plate_match.group(1).strip()
    return ""


def parse_single_voucher(v_data: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(v_data, dict):
        return None
    raw_v_type = (
        safe_str(v_data.get("VOUCHERTYPENAME"))
        or safe_str(v_data.get("@VCHTYPE"))
        or safe_str(v_data.get("VCHTYPE"))
    )
    if not raw_v_type:
        return None
    party_ledger = safe_str(v_data.get("PARTYLEDGERNAME"))
    party_name = safe_str(v_data.get("PARTYNAME")) or party_ledger
    party_state = safe_str(v_data.get("STATENAME"))
    narration = safe_str(v_data.get("NARRATION"))
    reference = safe_str(v_data.get("REFERENCE"))

    items = parse_inventory_entries(v_data.get("ALLINVENTORYENTRIES.LIST"))
    if not items:
        nested_items = []
        for entry in ensure_list(v_data.get("ALLLEDGERENTRIES.LIST")):
            if isinstance(entry, dict) and "INVENTORYALLOCATIONS.LIST" in entry:
                nested_items.extend(parse_inventory_entries(entry.get("INVENTORYALLOCATIONS.LIST")))
        items = nested_items
    ledgers, taxes = parse_ledger_entries(v_data.get("ALLLEDGERENTRIES.LIST"))

    total_amount = 0.0
    for entry in ledgers:
        if entry["ledger_name"].lower() == party_ledger.lower():
            total_amount = entry["amount"]
            break
    if total_amount == 0.0:
        tax_total = (
            taxes["cgst"] + taxes["sgst"] + taxes["igst"]
            + taxes["other_charges"] + taxes["round_off"]
        )
        total_amount = round(sum(i["amount"] for i in items) + tax_total, 2)
        if total_amount == 0.0 and ledgers:
            total_amount = max(entry["amount"] for entry in ledgers)

    return {
        "guid": safe_str(v_data.get("GUID")),
        "master_id": safe_str(v_data.get("MASTERID")),
        "alter_id": safe_str(v_data.get("ALTERID")),
        "voucher_number": safe_str(v_data.get("VOUCHERNUMBER")),
        "voucher_type": raw_v_type.strip(),
        "date": parse_tally_date(v_data.get("DATE")),
        "effective_date": parse_tally_date(v_data.get("EFFECTIVEDATE")),
        "is_optional": _is_truthy(v_data.get("ISOPTIONAL")),
        "is_postdated": _is_truthy(v_data.get("ISPOSTDATED")),
        "is_cancelled": _is_truthy(v_data.get("ISCANCELLED")),
        "is_invoice": _is_truthy(v_data.get("ISINVOICE")),
        "irn": safe_str(v_data.get("IRN")),
        "vehicle_number": extract_vehicle_number(v_data, narration=narration, reference=reference),
        "party": {
            "ledger_name": party_ledger,
            "name": party_name,
            "state": party_state,
            "place_of_supply": safe_str(v_data.get("PLACEOFSUPPLY")) or party_state,
            "gstin": safe_str(v_data.get("PARTYGSTIN")),
            "gst_registration_type": safe_str(v_data.get("GSTREGISTRATIONTYPE")),
        },
        "total_amount": round(total_amount, 2),
        "narration": narration,
        "reference": reference,
        "inventory_entries": items,
        "ledger_entries": ledgers,
        "taxes": taxes,
        "raw": v_data,
    }


def parse_tally_vouchers_xml(xml_content: str) -> list[dict[str, Any]]:
    results = []
    for raw in parse_collection_xml(xml_content, "VOUCHER"):
        parsed = parse_single_voucher(raw)
        if parsed:
            results.append(parsed)
    return results


# --------------------------------------------------------------------------
# Masters: companies, ledger groups, ledgers, stock, units, godowns
# --------------------------------------------------------------------------


def _master_name(obj: dict[str, Any]) -> str:
    return safe_str(obj.get("NAME")) or safe_str(obj.get("@NAME"))


def parse_companies_xml(xml_content: str) -> list[dict[str, Any]]:
    companies = []
    for obj in parse_collection_xml(xml_content, "COMPANY"):
        name = _master_name(obj)
        if not name:
            continue
        companies.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "books_from": parse_tally_date(obj.get("BOOKSFROM") or find_first(obj, "BOOKSFROM")),
            "state": safe_str(find_first(obj, "STATENAME")),
            "country": safe_str(find_first(obj, "COUNTRYNAME")),
            "gstin": safe_str(find_first(obj, "GSTIN")),
            "pan": safe_str(find_first(obj, "PANNO") or find_first(obj, "INCOMETAXNUMBER")),
            "raw": obj,
        })
    return companies


def _parse_named_masters(xml_content: str, element: str) -> list[dict[str, Any]]:
    out = []
    for obj in parse_collection_xml(xml_content, element):
        name = _master_name(obj)
        if not name:
            continue
        out.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "parent_name": safe_str(obj.get("PARENT")),
            "raw": obj,
        })
    return out


def parse_ledger_groups_xml(xml_content: str) -> list[dict[str, Any]]:
    groups = _parse_named_masters(xml_content, "GROUP")
    return groups or _parse_named_masters(xml_content, "LEDGERGROUP")


def parse_stock_groups_xml(xml_content: str) -> list[dict[str, Any]]:
    return _parse_named_masters(xml_content, "STOCKGROUP")


def parse_godowns_xml(xml_content: str) -> list[dict[str, Any]]:
    return _parse_named_masters(xml_content, "GODOWN")


def parse_voucher_types_xml(xml_content: str) -> list[dict[str, Any]]:
    out = []
    for obj in parse_collection_xml(xml_content, "VOUCHERTYPE"):
        name = _master_name(obj)
        if not name:
            continue
        out.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "parent_name": safe_str(obj.get("PARENT")),
            "numbering_method": safe_str(obj.get("NUMBERINGMETHOD")),
            "is_deemed_positive": _is_truthy(obj.get("ISDEEMEDPOSITIVE")),
            "is_optional": _is_truthy(obj.get("ISOPTIONAL")),
            "is_active": safe_str(obj.get("ISACTIVE") or "yes").lower() not in ("no", "false", "0"),
            "raw": obj,
        })
    return out


def parse_cost_categories_xml(xml_content: str) -> list[dict[str, Any]]:
    out = []
    for obj in parse_collection_xml(xml_content, "COSTCATEGORY"):
        name = _master_name(obj)
        if not name:
            continue
        out.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "parent_name": "",
            "allocate_revenue": _is_truthy(obj.get("ALLOCATEREVENUE")),
            "allocate_non_revenue": _is_truthy(obj.get("ALLOCATENONREVENUE")),
            "raw": obj,
        })
    return out


def parse_cost_centres_xml(xml_content: str) -> list[dict[str, Any]]:
    out = []
    for obj in parse_collection_xml(xml_content, "COSTCENTRE"):
        name = _master_name(obj)
        if not name:
            continue
        out.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "parent_name": safe_str(obj.get("PARENT")),
            "category": safe_str(obj.get("CATEGORY")),
            "raw": obj,
        })
    return out


def parse_stock_categories_xml(xml_content: str) -> list[dict[str, Any]]:
    return _parse_named_masters(xml_content, "STOCKCATEGORY")


def parse_currencies_xml(xml_content: str) -> list[dict[str, Any]]:
    out = []
    for obj in parse_collection_xml(xml_content, "CURRENCY"):
        name = _master_name(obj)
        if not name:
            continue
        out.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "symbol": safe_str(obj.get("SYMBOL")) or name,
            "formal_name": safe_str(obj.get("FORMALNAME")),
            "decimal_places": int(safe_float(obj.get("DECIMALPLACES"), 2)),
            "raw": obj,
        })
    return out


def parse_ledgers_xml(xml_content: str) -> list[dict[str, Any]]:
    ledgers = []
    for obj in parse_collection_xml(xml_content, "LEDGER"):
        name = _master_name(obj)
        if not name:
            continue
        balance_type = safe_str(
            obj.get("OPENINGBALANCETYPE") or obj.get("BALANCETYPE") or find_first(obj, "OPENINGBALANCETYPE")
        )
        addresses = [
            safe_str(a)
            for a in ensure_list(obj.get("ADDRESS.LIST"))
            if safe_str(a)
        ]
        ledgers.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "parent_name": safe_str(obj.get("PARENT")),
            "opening_balance": _signed_balance(obj.get("OPENINGBALANCE"), balance_type),
            "opening_balance_type": balance_type,
            "gstin": safe_str(obj.get("GSTIN") or find_first(obj, "GSTIN")),
            "gst_registration_type": safe_str(
                obj.get("GSTREGISTRATIONTYPE") or find_first(obj, "GSTREGISTRATIONTYPE")
            ),
            "pan": safe_str(obj.get("PANNO") or find_first(obj, "INCOMETAXNUMBER")),
            "email": safe_str(find_first(obj, "EMAIL")),
            "phone": safe_str(
                obj.get("LEDGERPHONE") or find_first(obj, "LEDGERPHONE") or find_first(obj, "PHONE")
            ),
            "mailing_name": safe_str(obj.get("MAILINGNAME")),
            "address": ", ".join(addresses),
            "state": safe_str(
                obj.get("LEDSTATENAME") or obj.get("STATENAME") or find_first(obj, "STATENAME")
            ),
            "country": safe_str(obj.get("COUNTRYNAME") or find_first(obj, "COUNTRYNAME")),
            "pincode": safe_str(find_first(obj, "PINCODE")),
            "is_active": safe_str(obj.get("ISACTIVE") or "yes").lower() not in ("no", "false", "0"),
            "raw": obj,
        })
    return ledgers


def parse_units_xml(xml_content: str) -> list[dict[str, Any]]:
    units = []
    for obj in parse_collection_xml(xml_content, "UNIT"):
        name = _master_name(obj)
        if not name:
            continue
        units.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "symbol": safe_str(obj.get("SYMBOL")) or safe_str(obj.get("ORIGINALNAME")) or name,
            "is_base_unit": safe_str(obj.get("ISBASEUNIT")).lower() in ("yes", "true", "1"),
            "raw": obj,
        })
    return units


def parse_stock_items_xml(xml_content: str) -> list[dict[str, Any]]:
    items = []
    for obj in parse_collection_xml(xml_content, "STOCKITEM"):
        name = _master_name(obj)
        if not name:
            continue
        opening_qty_raw = safe_str(obj.get("OPENINGBALANCE"))
        qty_num, unit = parse_tally_quantity(opening_qty_raw)
        items.append({
            "name": name,
            "guid": safe_str(obj.get("GUID")),
            "parent_name": safe_str(obj.get("PARENT")),  # stock group name
            "base_unit": safe_str(obj.get("BASEUNITS") or obj.get("BASEUNIT")),
            "opening_quantity": Decimal(str(qty_num)),
            "opening_quantity_raw": opening_qty_raw,
            "opening_quantity_unit": unit,
            "opening_rate": safe_decimal(obj.get("OPENINGRATE")),
            "opening_value": safe_decimal(obj.get("OPENINGVALUE")),
            "hsn_code": safe_str(obj.get("HSNCODE") or find_first(obj, "HSNCODE")),
            "raw": obj,
        })
    return items


# --------------------------------------------------------------------------
# Trial balance
# --------------------------------------------------------------------------


def _tb_line(obj: dict[str, Any]) -> dict[str, Any] | None:
    name = safe_str(obj.get("LEDGERNAME")) or safe_str(obj.get("NAME")) or safe_str(obj.get("@NAME"))
    if not name:
        return None
    return {
        "ledger_name": name,
        "group_name": safe_str(obj.get("GROUPNAME") or obj.get("PARENT")),
        "opening_balance": _signed_balance(
            obj.get("OPENINGBALANCE"),
            obj.get("OPENINGBALANCETYPE") or obj.get("OPENINGTYPE"),
        ),
        "debit": safe_decimal(obj.get("DEBIT") or obj.get("TOTALDEBIT") or obj.get("DRAMOUNT")),
        "credit": safe_decimal(obj.get("CREDIT") or obj.get("TOTALCREDIT") or obj.get("CRAMOUNT")),
        "closing_balance": _signed_balance(
            obj.get("CLOSINGBALANCE"),
            obj.get("CLOSINGBALANCETYPE") or obj.get("CLOSINGTYPE"),
        ),
        "raw": obj,
    }


def parse_trial_balance_xml(xml_content: str) -> list[dict[str, Any]]:
    """Parse a Trial Balance export if Tally returns row objects.

    Supports collection shapes (``TRIALBALANCE`` / ``LEDGERBALANCE`` /
    ``BALANCE`` rows). Report-form exports that do not carry these rows
    yield ``[]``; the sync engine then derives the trial balance from the
    synced ledgers + voucher entries instead.
    """
    parsed = xml_to_dict(xml_content)
    envelope = parsed.get("ENVELOPE", {})
    body = envelope.get("BODY") if isinstance(envelope, dict) else None
    if not isinstance(body, dict) or not body:
        return []
    for element in ("TRIALBALANCE", "LEDGERBALANCE", "BALANCE", "LEDGER"):
        lines = []
        for obj in parse_collection_xml(xml_content, element):
            line = _tb_line(obj)
            if line:
                lines.append(line)
        if lines:
            return lines
    return []
