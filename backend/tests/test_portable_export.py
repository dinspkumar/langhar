"""Portable export/import tests for the Firestore target store."""

import copy
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fake_firestore import FakeFirestoreClient

from app.models import target as t

COMPANY_EXT = "co-1"
PARENT_GROUP_EXT = "lg-primary"
CHILD_GROUP_EXT = "lg-creditors"
LEDGER_EXT = "led-acme"
VOUCHER_EXT = "vou-1"
TRIAL_BALANCE_EXT = "tb-acme-fy24"

OPENING_BALANCE = Decimal("12345.67")
VOUCHER_TOTAL = Decimal("1180.00")

COMPANY_RAW = {"COMPANYNAME": "Acme Pvt Ltd", "source": "tally"}
LEDGER_RAW = {
    "LEDGERNAME": "Acme Traders",
    "OPENINGBALANCE": "12345.67",
    "flags": {"active": True},
    "tags": ["a", "b"],
}

EXPECTED_COUNTS = {
    "companies": 1,
    "ledger_groups": 2,
    "ledgers": 1,
    "vouchers": 1,
    "voucher_entries": 1,
    "voucher_inventory_entries": 1,
    "trial_balance_lines": 1,
}


def _portable():
    from app.services import portable_export

    return portable_export


def _seed(fs_client: FakeFirestoreClient) -> None:
    fs_client.collection(t.COMPANIES).document(COMPANY_EXT).set(
        {
            "external_id": COMPANY_EXT,
            "guid": "guid-company-1",
            "name": "Acme Pvt Ltd",
            "books_from": "2024-04-01",
            "state": "Karnataka",
            "country": "India",
            "gstin": "29ABCDE1234F1Z5",
            "pan": "ABCDE1234F",
            "raw_payload": COMPANY_RAW,
        }
    )
    fs_client.collection(t.LEDGER_GROUPS).document(PARENT_GROUP_EXT).set(
        {
            "external_id": PARENT_GROUP_EXT,
            "name": "Primary",
            "parent_name": "",
            "parent_external_id": None,
            "company_external_id": COMPANY_EXT,
            "raw_payload": {"NAME": "Primary"},
        }
    )
    fs_client.collection(t.LEDGER_GROUPS).document(CHILD_GROUP_EXT).set(
        {
            "external_id": CHILD_GROUP_EXT,
            "name": "Creditors",
            "parent_name": "Primary",
            "parent_external_id": PARENT_GROUP_EXT,
            "company_external_id": COMPANY_EXT,
            "raw_payload": {"NAME": "Creditors"},
        }
    )
    fs_client.collection(t.LEDGERS).document(LEDGER_EXT).set(
        {
            "external_id": LEDGER_EXT,
            "guid": "guid-ledger-1",
            "name": "Acme Traders",
            "parent_name": "Creditors",
            "ledger_group_external_id": CHILD_GROUP_EXT,
            "company_external_id": COMPANY_EXT,
            **t.money_fields("opening_balance", OPENING_BALANCE),
            "gstin": "29ABCDE1234F1Z5",
            "is_active": True,
            "raw_payload": LEDGER_RAW,
        }
    )
    fs_client.collection(t.VOUCHERS).document(VOUCHER_EXT).set(
        {
            "external_id": VOUCHER_EXT,
            "guid": "guid-voucher-1",
            "company_external_id": COMPANY_EXT,
            "voucher_number": "1",
            "voucher_type": "Sales",
            "voucher_date": "2024-05-10",
            "party_ledger_name": "Acme Traders",
            "party_name": "Acme Traders",
            **t.money_fields("total_amount", VOUCHER_TOTAL),
            "entries": [
                {
                    "ledger_name": "Acme Traders",
                    "ledger_external_id": LEDGER_EXT,
                    **t.money_fields("amount", Decimal("1000.00")),
                    "is_deemed_positive": False,
                    "raw_payload": {"LEDGERNAME": "Acme Traders"},
                }
            ],
            "inventory_entries": [
                {
                    "stock_item_name": "Widget",
                    "stock_item_external_id": None,
                    "billed_qty": "10 Nos",
                    **t.qty_fields("quantity", Decimal("10.000")),
                    "unit": "Nos",
                    **t.money_fields("rate", Decimal("100.00")),
                    **t.money_fields("amount", Decimal("1000.00")),
                    "raw_payload": {"STOCKITEMNAME": "Widget"},
                }
            ],
            "raw_payload": {"VOUCHERTYPE": "Sales", "number": "1"},
        }
    )
    tb_doc_id = t.trial_balance_doc_id("2024-04-01", "2025-03-31", TRIAL_BALANCE_EXT)
    fs_client.collection(t.TRIAL_BALANCE_LINES).document(tb_doc_id).set(
        {
            "external_id": TRIAL_BALANCE_EXT,
            "company_external_id": COMPANY_EXT,
            "ledger_name": "Acme Traders",
            "group_name": "Creditors",
            "period_from": "2024-04-01",
            "period_to": "2025-03-31",
            **t.money_fields("opening_balance", Decimal("100.00")),
            **t.money_fields("debit", Decimal("1100.00")),
            **t.money_fields("credit", Decimal("0.00")),
            **t.money_fields("closing_balance", OPENING_BALANCE),
            "source": "tally",
            "raw_payload": {"LEDGERNAME": "Acme Traders"},
        }
    )


def _export_file(tmp_path: Path) -> Path:
    portable = _portable()
    src = FakeFirestoreClient()
    _seed(src)
    portable.write_export(src, tmp_path / "export.json", project_id="demo-langhar")
    return tmp_path / "export.json"


def _counts(fs_client: FakeFirestoreClient) -> dict[str, int]:
    vouchers = [snap.to_dict() or {} for snap in fs_client.collection(t.VOUCHERS).stream()]
    return {
        "companies": len(list(fs_client.collection(t.COMPANIES).stream())),
        "ledger_groups": len(list(fs_client.collection(t.LEDGER_GROUPS).stream())),
        "ledgers": len(list(fs_client.collection(t.LEDGERS).stream())),
        "vouchers": len(vouchers),
        "voucher_entries": sum(len(v.get("entries") or []) for v in vouchers),
        "voucher_inventory_entries": sum(len(v.get("inventory_entries") or []) for v in vouchers),
        "trial_balance_lines": len(list(fs_client.collection(t.TRIAL_BALANCE_LINES).stream())),
    }


def test_service_export_import_roundtrip_and_minor_units(tmp_path):
    portable = _portable()
    path = _export_file(tmp_path)
    file_data = json.loads(path.read_text(encoding="utf-8"))

    assert file_data["format"] == "langhar-portable-export"
    assert file_data["format_version"] == 1
    assert file_data["target_project"] == "demo-langhar"

    tables = file_data["tables"]
    ledger_row = next(r for r in tables["ledgers"] if r["external_id"] == LEDGER_EXT)
    assert ledger_row["opening_balance"] == "12345.67"
    assert "opening_balance_paise" not in ledger_row
    assert ledger_row["raw_payload"] == LEDGER_RAW

    dest = FakeFirestoreClient()
    portable.import_export(dest, file_data)
    assert _counts(dest) == EXPECTED_COUNTS

    ledger = dest.collection(t.LEDGERS).document(LEDGER_EXT).get().to_dict()
    assert ledger is not None
    assert ledger["opening_balance"] == "12345.67"
    assert ledger["opening_balance_paise"] == 1234567

    v1 = dest.collection(t.VOUCHERS).document(VOUCHER_EXT).get().to_dict()
    assert v1 is not None
    assert v1["total_amount_paise"] == 118000
    assert v1["entries"][0]["amount_paise"] == 100000
    assert v1["inventory_entries"][0]["quantity_milli"] == 10000


def test_service_import_is_idempotent(tmp_path):
    portable = _portable()
    data = portable.read_export(_export_file(tmp_path))

    dest = FakeFirestoreClient()
    portable.import_export(dest, data)
    first = _counts(dest)
    assert first == EXPECTED_COUNTS

    portable.import_export(dest, data)
    second = _counts(dest)
    assert second == first


def test_validate_export_rejects_wrong_format_and_unknown_table(tmp_path):
    portable = _portable()
    valid = portable.read_export(_export_file(tmp_path))
    portable.validate_export(valid)

    wrong_format = copy.deepcopy(valid)
    wrong_format["format"] = "not-langhar-portable-export"
    with pytest.raises(ValueError):
        portable.validate_export(wrong_format)

    unknown_table = copy.deepcopy(valid)
    unknown_table["tables"]["mystery_table"] = [{"external_id": "x"}]
    with pytest.raises(ValueError):
        portable.validate_export(unknown_table)


def test_api_download_and_import_roundtrip(client, monkeypatch):
    from app.api import export_import as api

    src = FakeFirestoreClient()
    _seed(src)
    monkeypatch.setattr(api, "_build_target_client", lambda: src)
    monkeypatch.setattr(api, "_target_project_id", lambda: "demo-langhar")

    download = client.get("/api/export/download")
    assert download.status_code == 200
    assert "langhar-export" in download.headers.get("content-disposition", "").lower()
    body = download.json()
    assert body["format"] == "langhar-portable-export"
    assert body["format_version"] == 1

    dest = FakeFirestoreClient()
    monkeypatch.setattr(api, "_build_target_client", lambda: dest)
    imported_resp = client.post(
        "/api/export/import",
        files={"file": ("langhar-export.json", download.content, "application/json")},
    )
    assert imported_resp.status_code == 200
    payload = imported_resp.json()
    assert payload["format_version"] == 1
    for table, expected in EXPECTED_COUNTS.items():
        assert payload["imported"][table] == expected
    assert _counts(dest) == EXPECTED_COUNTS


def test_api_import_invalid_json_returns_422(client, monkeypatch):
    from app.api import export_import as api

    dest = FakeFirestoreClient()
    monkeypatch.setattr(api, "_build_target_client", lambda: dest)

    malformed = client.post(
        "/api/export/import",
        files={"file": ("bad.json", b"{not json", "application/json")},
    )
    assert malformed.status_code == 422

    wrong_format = client.post(
        "/api/export/import",
        files={
            "file": (
                "bad.json",
                json.dumps({"format": "bogus", "format_version": 1, "tables": {}}).encode(),
                "application/json",
            )
        },
    )
    assert wrong_format.status_code == 422


def test_api_unconfigured_returns_422(client, monkeypatch, tmp_path):
    from app.api import export_import as api

    monkeypatch.setattr(api, "_build_target_client", lambda: None)

    download = client.get("/api/export/download")
    assert download.status_code == 422

    path = _export_file(tmp_path)
    upload = client.post(
        "/api/export/import",
        files={"file": ("langhar-export.json", path.read_bytes(), "application/json")},
    )
    assert upload.status_code == 422


def test_import_export_multi_chunk_batching():
    """Chunked import handles >500 vouchers + entries and stays idempotent."""
    portable = _portable()
    vouchers = [
        {
            "external_id": f"vou-{i}",
            "guid": f"guid-vou-{i}",
            "company_external_id": None,
            "voucher_number": str(i),
            "voucher_type": "Sales",
            "voucher_date": "2024-05-10",
            "party_ledger_name": "Acme Traders",
            "party_name": "Acme Traders",
            "party_state": "",
            "place_of_supply": "",
            "party_gstin": "",
            "narration": "",
            "reference": "",
            "vehicle_number": "",
            "total_amount": "100.00",
            "raw_payload": None,
        }
        for i in range(550)
    ]
    entries = [
        {
            "voucher_external_id": f"vou-{i}",
            "ledger_name": "Acme Traders",
            "ledger_external_id": None,
            "amount": "100.00",
            "is_deemed_positive": True,
            "raw_payload": None,
        }
        for i in range(550)
    ]
    data = {
        "format": portable.FORMAT,
        "format_version": portable.FORMAT_VERSION,
        "exported_at": "2024-05-10T00:00:00+00:00",
        "target_project": None,
        "tables": {"vouchers": vouchers, "voucher_entries": entries},
    }

    dest = FakeFirestoreClient()
    counts = portable.import_export(dest, data)
    assert counts["vouchers"] == 550
    assert counts["voucher_entries"] == 550
    counts_again = portable.import_export(dest, data)
    assert counts_again["vouchers"] == 550
    docs = [snap.to_dict() or {} for snap in dest.collection(t.VOUCHERS).stream()]
    assert len(docs) == 550
    assert sum(len(d.get("entries") or []) for d in docs) == 550
