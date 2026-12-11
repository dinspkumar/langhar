"""Sync engine tests (Firestore): fake Tally client + fake Firestore + meta runs."""

import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))

from fake_firestore import FakeFirestoreClient

from app.core.meta_db import session_scope
from app.models import target as t
from app.models.meta import SyncRunRecord
from app.services import sync_engine


def voucher(guid, number, date_iso, entries, items=None):
    return {
        "guid": guid,
        "voucher_number": number,
        "voucher_type": "Sales",
        "date": date_iso,
        "vehicle_number": "",
        "party": {
            "ledger_name": "Acme Traders",
            "name": "Acme Traders",
            "state": "Karnataka",
            "place_of_supply": "Karnataka",
            "gstin": "29ABCDE1234F1Z5",
            "gst_registration_type": "Regular",
        },
        "total_amount": 1180.0,
        "narration": "",
        "reference": "",
        "ledger_entries": [
            {
                "ledger_name": name,
                "amount": abs(amount),
                "raw_amount": amount,
                "is_deemed_positive": amount >= 0,
            }
            for name, amount in entries
        ],
        "inventory_entries": items or [],
        "raw": {"GUID": guid},
    }


class FakeTallyClient:
    """In-memory stand-in for TallyClient with the same method surface."""

    def __init__(self, *, fail_units=False, ambiguous=False, tb_rows=None):
        self.fail_units = fail_units
        self.ambiguous = ambiguous
        self.tb_rows = tb_rows or []
        self.voucher_calls: list[tuple[str, str]] = []

    def check_connection(self):
        if self.ambiguous:
            return SimpleNamespace(
                ok=False,
                message="Tally is reachable, but multiple companies are loaded (A, B).",
                companies=["A", "B"],
                active_company=None,
                latency_ms=1,
            )
        return SimpleNamespace(
            ok=True,
            message="ok",
            companies=["Acme Traders"],
            active_company="Acme Traders",
            latency_ms=1,
        )

    def fetch_companies(self):
        return [
            {
                "name": "Acme Traders",
                "guid": "co-1",
                "books_from": "2024-04-01",
                "state": "Karnataka",
                "country": "India",
                "gstin": "29ABCDE1234F1Z5",
                "pan": "ABCDE1234F",
                "raw": {"NAME": "Acme Traders"},
            }
        ]

    def fetch_ledger_groups(self):
        return [
            {"name": "Primary", "guid": "lg-1", "parent_name": "", "raw": {}},
            {"name": "Creditors", "guid": "lg-2", "parent_name": "Primary", "raw": {}},
        ]

    def fetch_ledgers(self):
        return [
            {
                "name": "Acme Traders",
                "guid": "led-1",
                "parent_name": "Creditors",
                "opening_balance": Decimal("2000"),
                "gstin": "29ABCDE1234F1Z5",
                "gst_registration_type": "Regular",
                "pan": "",
                "email": "",
                "phone": "",
                "mailing_name": "",
                "address": "",
                "state": "Karnataka",
                "country": "India",
                "pincode": "560001",
                "is_active": True,
                "raw": {"NAME": "Acme Traders"},
            },
            {
                "name": "Sales",
                "guid": "led-2",
                "parent_name": "Primary",
                "opening_balance": Decimal("-5000"),
                "gstin": "",
                "gst_registration_type": "",
                "pan": "",
                "email": "",
                "phone": "",
                "mailing_name": "",
                "address": "",
                "state": "",
                "country": "",
                "pincode": "",
                "is_active": True,
                "raw": {},
            },
        ]

    def fetch_stock_groups(self):
        return [{"name": "Grains", "guid": "sg-1", "parent_name": "Primary", "raw": {}}]

    def fetch_units(self):
        if self.fail_units:
            raise RuntimeError("units boom")
        return [{"name": "Bags", "guid": "u-1", "symbol": "Bag", "is_base_unit": True, "raw": {}}]

    def fetch_stock_items(self):
        return [
            {
                "name": "Wheat",
                "guid": "si-1",
                "parent_name": "Grains",
                "base_unit": "Bags",
                "opening_quantity": Decimal("100"),
                "opening_quantity_raw": "100 BAG",
                "opening_rate": Decimal("2000"),
                "opening_value": Decimal("200000"),
                "hsn_code": "1001",
                "raw": {},
            }
        ]

    def fetch_godowns(self):
        return [{"name": "Main Godown", "guid": "g-1", "parent_name": "Primary", "raw": {}}]

    def fetch_vouchers(self, from_date=None, to_date=None):
        self.voucher_calls.append((from_date, to_date))
        all_vouchers = [
            voucher(
                "v-1",
                "42",
                "2024-01-15",
                [("Acme Traders", 1180), ("Sales", -1000), ("CGST", -90), ("SGST", -90)],
                items=[
                    {
                        "item_name": "Wheat",
                        "billed_qty": "10 BAG",
                        "quantity": 10.0,
                        "unit": "BAG",
                        "rate": 100.0,
                        "amount": 1000.0,
                        "batches": [],
                    }
                ],
            ),
            voucher("v-2", "7", "2024-02-10", [("Acme Traders", -500), ("Cash", 500)]),
        ]
        return [
            v
            for v in all_vouchers
            if (not from_date or v["date"].replace("-", "") >= from_date)
            and (not to_date or v["date"].replace("-", "") <= to_date)
        ]

    def fetch_trial_balance(self, from_date=None, to_date=None):
        return list(self.tb_rows)


def run_once(fake, fs_client, from_date="2024-01-01", to_date="2024-02-15"):
    run_id = sync_engine.create_run_record(tally_host="localhost", tally_port=9000)
    result = sync_engine.run_sync(
        run_id,
        tally_cfg={"host": "localhost", "port": 9000, "company": "", "timeout_seconds": 5},
        target_client_factory=lambda: fs_client,
        client_factory=lambda cfg: fake,
        from_date=from_date,
        to_date=to_date,
    )
    with session_scope() as session:
        record = session.get(SyncRunRecord, run_id)
        steps = {s["name"]: s for s in record.steps}
        return result, record.status, steps, dict(record.counts)


def _docs_by_name(fs_client: FakeFirestoreClient, col_name: str) -> dict[str, dict]:
    return {
        (snap.to_dict() or {})["name"]: snap.to_dict()
        for snap in fs_client.collection(col_name).stream()
    }


def test_full_sync_and_monthly_chunks(client):
    fs_client = FakeFirestoreClient()
    fake = FakeTallyClient()
    result, status, steps, counts = run_once(fake, fs_client)
    assert result["status"] == "succeeded" and status == "succeeded"
    assert fake.voucher_calls == [("20240101", "20240131"), ("20240201", "20240215")]
    assert counts["ledgers"] == 2
    assert counts["vouchers"] == 2
    assert steps["companies"]["status"] == "succeeded"

    ledgers = _docs_by_name(fs_client, t.LEDGERS)
    assert ledgers["Acme Traders"]["ledger_group_external_id"] == "lg-2"
    assert ledgers["Acme Traders"]["opening_balance"] == "2000.00"
    assert ledgers["Acme Traders"]["opening_balance_paise"] == 200000

    groups = _docs_by_name(fs_client, t.LEDGER_GROUPS)
    assert groups["Creditors"]["parent_external_id"] == "lg-1"

    vouchers = list(fs_client.collection(t.VOUCHERS).stream())
    assert len(vouchers) == 2
    v1 = fs_client.collection(t.VOUCHERS).document("v-1").get().to_dict()
    assert v1 is not None
    assert len(v1["entries"]) == 4
    sales_entry = next(e for e in v1["entries"] if e["ledger_name"] == "Sales")
    assert sales_entry["amount"] == "-1000.00"
    assert sales_entry["amount_paise"] == -100000
    assert v1["inventory_entries"][0]["quantity"] == "10.000"
    assert v1["inventory_entries"][0]["quantity_milli"] == 10000

    # Derived trial balance: Acme opening 2000 Dr + 1180 Dr - 500 Cr = 2680 Dr.
    tb = {
        (snap.to_dict() or {})["ledger_name"]: snap.to_dict()
        for snap in fs_client.collection(t.TRIAL_BALANCE_LINES).stream()
    }
    acme = tb["Acme Traders"]
    assert acme["source"] == "derived"
    assert acme["opening_balance"] == "2000.00"
    assert acme["opening_balance_paise"] == 200000
    assert acme["debit"] == "1180.00" and acme["credit"] == "500.00"
    assert acme["closing_balance"] == "2680.00"
    assert acme["closing_balance_paise"] == 268000
    sales = tb["Sales"]
    assert sales["closing_balance"] == "-6000.00"
    assert sales["closing_balance_paise"] == -600000


def test_rerun_is_idempotent(client):
    fs_client = FakeFirestoreClient()
    fake = FakeTallyClient()
    run_once(fake, fs_client)
    run_once(fake, fs_client)

    vouchers = [snap.to_dict() for snap in fs_client.collection(t.VOUCHERS).stream()]
    assert len(vouchers) == 2
    assert sum(len(v["entries"]) for v in vouchers) == 6
    assert len(list(fs_client.collection(t.LEDGERS).stream())) == 2
    assert len(list(fs_client.collection(t.TRIAL_BALANCE_LINES).stream())) >= 2


def test_later_step_failure_is_partial(client):
    fs_client = FakeFirestoreClient()
    fake = FakeTallyClient(fail_units=True)
    result, status, steps, counts = run_once(fake, fs_client)
    assert result["status"] == "partial" and status == "partial"
    assert steps["units"]["status"] == "failed"
    assert "units boom" in steps["units"]["error"]
    assert steps["vouchers"]["status"] == "succeeded"


def test_ambiguous_company_fails_run(client):
    fs_client = FakeFirestoreClient()
    fake = FakeTallyClient(ambiguous=True)
    result, status, steps, _counts = run_once(fake, fs_client)
    assert result["status"] == "failed" and status == "failed"
    assert steps["connection"]["status"] == "failed"
    assert steps["companies"]["status"] == "skipped"
    assert steps["ledgers"]["status"] == "skipped"


def test_firestore_unreachable_aborts_run(client):
    fs_client = FakeFirestoreClient(fail_ping=True)
    fake = FakeTallyClient()
    result, status, steps, _counts = run_once(fake, fs_client)
    assert result["status"] == "failed" and status == "failed"
    assert steps["connection"]["status"] == "failed"
    assert "unavailable" in steps["connection"]["error"].lower()
    assert steps["companies"]["status"] == "skipped"


def test_trial_balance_from_tally_rows(client):
    fs_client = FakeFirestoreClient()
    fake = FakeTallyClient(
        tb_rows=[
            {
                "ledger_name": "Sales",
                "group_name": "Primary",
                "opening_balance": Decimal("-5000"),
                "debit": Decimal("0"),
                "credit": Decimal("1000"),
                "closing_balance": Decimal("-6000"),
                "raw": {},
            },
        ]
    )
    _result, status, _steps, _counts = run_once(fake, fs_client)
    assert status == "succeeded"
    lines = [snap.to_dict() for snap in fs_client.collection(t.TRIAL_BALANCE_LINES).stream()]
    assert len(lines) == 1 and lines[0]["source"] == "tally"
    assert lines[0]["closing_balance"] == "-6000.00"
    assert lines[0]["closing_balance_paise"] == -600000


def test_monthly_chunks_and_window_helpers():
    from datetime import date

    assert list(sync_engine.monthly_chunks(date(2024, 1, 15), date(2024, 3, 2))) == [
        (date(2024, 1, 15), date(2024, 1, 31)),
        (date(2024, 2, 1), date(2024, 2, 29)),
        (date(2024, 3, 1), date(2024, 3, 2)),
    ]
    assert sync_engine.financial_year_start(date(2026, 12, 9)) == date(2026, 4, 1)
    assert sync_engine.financial_year_start(date(2026, 2, 1)) == date(2025, 4, 1)
    assert sync_engine.parse_sync_date("20240401") == date(2024, 4, 1)
    assert sync_engine.synthetic_external_id("ledger", ["Sales"], "g-9") == "g-9"
    assert sync_engine.synthetic_external_id("ledger", ["Sales"]) == (
        sync_engine.synthetic_external_id("ledger", ["sales"])
    )


def test_batch_upsert_across_chunks_and_duplicates(client):
    """Batched upserts handle >500 rows and duplicate external_ids in one batch."""

    class LargeBatchClient(FakeTallyClient):
        def fetch_ledgers(self):
            rows = [
                {
                    "name": f"Ledger {i}",
                    "guid": f"led-{i}",
                    "parent_name": "Creditors",
                    "opening_balance": Decimal("10"),
                    "raw": {},
                }
                for i in range(550)
            ]
            rows.append(
                {
                    "name": "Ledger 0 Updated",
                    "guid": "led-0",
                    "parent_name": "Creditors",
                    "opening_balance": Decimal("25"),
                    "raw": {},
                }
            )
            return rows

        def fetch_vouchers(self, from_date=None, to_date=None):
            if from_date != "20240101":
                return []
            return [
                voucher("v-dup", "1", "2024-01-10", [("Ledger 0 Updated", 100), ("Sales", -100)]),
                voucher("v-dup", "1", "2024-01-10", [("Ledger 0 Updated", 200), ("Sales", -200)]),
            ]

    fs_client = FakeFirestoreClient()
    fake = LargeBatchClient()
    result, status, _steps, counts = run_once(fake, fs_client)
    assert status == "succeeded" and result["status"] == "succeeded"
    assert counts["ledgers"] == 551

    ledgers = [snap.to_dict() for snap in fs_client.collection(t.LEDGERS).stream()]
    assert len(ledgers) == 550
    led0 = next(r for r in ledgers if r["external_id"] == "led-0")
    assert led0["name"] == "Ledger 0 Updated"
    assert led0["opening_balance"] == "25.00"
    assert led0["opening_balance_paise"] == 2500

    tb = {
        (snap.to_dict() or {})["external_id"]: snap.to_dict()
        for snap in fs_client.collection(t.TRIAL_BALANCE_LINES).stream()
    }
    assert tb["led-0"]["debit"] == "200.00"
    assert tb["led-0"]["closing_balance"] == "225.00"
    assert tb["led-0"]["closing_balance_paise"] == 22500


def test_sync_additional_masters_and_all_history_from_books_from(client):
    """Additional master collections sync and all_history resolves books_from."""

    class RichTallyClient(FakeTallyClient):
        def fetch_stock_categories(self):
            return [{"name": "Finished", "guid": "sc-1", "parent_name": "", "raw": {}}]

        def fetch_voucher_types(self):
            return [
                {
                    "name": "Sales",
                    "guid": "vt-1",
                    "parent_name": "",
                    "numbering_method": "Automatic",
                    "is_deemed_positive": True,
                    "is_optional": False,
                    "is_active": True,
                    "raw": {},
                }
            ]

        def fetch_cost_categories(self):
            return [
                {
                    "name": "Regions",
                    "guid": "ccat-1",
                    "allocate_revenue": True,
                    "allocate_non_revenue": False,
                    "raw": {},
                }
            ]

        def fetch_cost_centres(self):
            return [
                {
                    "name": "North",
                    "guid": "cc-1",
                    "parent_name": "",
                    "category": "Regions",
                    "raw": {},
                }
            ]

        def fetch_currencies(self):
            return [
                {
                    "name": "INR",
                    "guid": "cur-1",
                    "symbol": "₹",
                    "formal_name": "Indian Rupee",
                    "decimal_places": 2,
                    "raw": {},
                }
            ]

    fs_client = FakeFirestoreClient()
    fake = RichTallyClient()
    run_id = sync_engine.create_run_record(from_date="", to_date="2024-05-31")
    result = sync_engine.run_sync(
        run_id,
        tally_cfg={"host": "localhost", "port": 9000, "company": "Acme Traders"},
        target_client_factory=lambda: fs_client,
        client_factory=lambda _cfg: fake,
        from_date=None,
        to_date="2024-05-31",
        all_history=True,
        meta_session_factory=session_scope,
    )
    assert result["status"] == "succeeded"
    # FakeTallyClient company has books_from="2024-04-01", so monthly chunks start at 20240401
    assert fake.voucher_calls[0][0] == "20240401"
    assert fs_client.collection(t.VOUCHER_TYPES).document("vt-1").get().to_dict()["numbering_method"] == "Automatic"
    assert fs_client.collection(t.COST_CENTRES).document("cc-1").get().to_dict()["cost_category_external_id"] == "ccat-1"
    assert fs_client.collection(t.CURRENCIES).document("cur-1").get().to_dict()["symbol"] == "₹"
    assert fs_client.collection(t.STOCK_CATEGORIES).document("sc-1").get().to_dict()["name"] == "Finished"
