"""Tests for company invoice profile settings and PDF generation endpoints."""

from pathlib import Path

from app.documents.common import (
    _format_header_address,
    build_company_header,
    font_name,
    format_date,
    format_item_qty,
    format_item_qty_with_unit,
    indian_amount_in_words,
    indian_format,
    make_styles,
    mono_font_name,
    pdf_density,
)


def test_company_profile_default_and_update(client):
    resp = client.get("/api/settings/company")
    assert resp.status_code == 200
    data = resp.json()
    assert data["company_name"] == "Sri Lakshmi Modern Rice Mill"
    assert data["gstin"] == "33AEWFS6320P1Z9"

    bad = client.put(
        "/api/settings/company",
        json={
            "company_name": "Acme Traders",
            "address": "123 Market Road",
            "gstin": "INVALID",
        },
    )
    assert bad.status_code == 422

    updated = client.put(
        "/api/settings/company",
        json={
            "company_name": "A & B Rice Mills",
            "tagline": "Quality Grains",
            "address": "12 Main St\nChennai 600001",
            "state": "Tamil Nadu (33)",
            "gstin": "33 abcde1234f1z5",
            "pan": "abcde1234f",
            "phone": "+91 90000 11111",
            "email": "billing@example.com",
        },
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["company_name"] == "A & B Rice Mills"
    assert body["gstin"] == "33ABCDE1234F1Z5"
    assert body["pan"] == "ABCDE1234F"

    reread = client.get("/api/settings/company")
    assert reread.status_code == 200
    assert reread.json()["company_name"] == "A & B Rice Mills"


def test_generate_invoice_and_delivery_note_pdf(client):
    client.put(
        "/api/settings/company",
        json={
            "company_name": "A & B Rice Mills",
            "address": "12 Main St, Chennai",
            "gstin": "33ABCDE1234F1Z5",
        },
    )

    sale_payload = {
        "voucherNumber": "INV/2025/001",
        "voucherType": "RICE SALES TAXABLE",
        "dateISO": "2025-04-15",
        "partyName": "Sri Murugan & Co",
        "partyState": "Tamil Nadu",
        "partyGstin": "33AAAAA0000A1Z5",
        "truckNumber": "TN09AB1234",
        "reference": "DN-42",
        "invoiceNumber": "INV/2025/001",
        "items": [
            {
                "name": "Ponni Boiled Rice",
                "quantity": 100,
                "rate": 1500.0,
                "amount": 150000.0,
                "unit": "BAG",
                "billed_qty": "25.00 QTL = 100 BAG",
            }
        ],
        "totalAmount": 157500.0,
        "totalGst": 7500.0,
    }

    inv = client.post("/api/documents/invoice.pdf", json=sale_payload)
    assert inv.status_code == 200
    assert inv.headers["content-type"] == "application/pdf"
    assert inv.content.startswith(b"%PDF-")
    assert "invoice-INV-2025-001.pdf" in inv.headers["content-disposition"]

    dn = client.post("/api/documents/delivery-note.pdf", json=sale_payload)
    assert dn.status_code == 200
    assert dn.headers["content-type"] == "application/pdf"
    assert dn.content.startswith(b"%PDF-")
    assert "delivery-note-INV-2025-001.pdf" in dn.headers["content-disposition"]


def test_document_formatting_helpers():
    assert indian_format(1234567.5) == "12,34,567.50"
    assert indian_format(-42) == "-42.00"
    assert format_date("2025-04-09") == "09/04/25"
    assert format_item_qty({"billed_qty": "25.00 QTL = 100 BAG", "quantity": 25}) == "100"
    assert format_item_qty({"quantity": 12.0}) == "12"
    assert (
        format_item_qty_with_unit(
            {"billed_qty": "25.00 QTL = 100 BAG", "quantity": 25, "unit": "BAG"}
        )
        == "100 BAGS"
    )
    assert format_item_qty_with_unit({"quantity": 1, "unit": "BAG"}) == "1 BAG"
    assert format_item_qty_with_unit({"quantity": 1.0, "unit": "BAGS"}) == "1 BAG"
    assert format_item_qty_with_unit({"quantity": 2, "unit": "bag"}) == "2 bags"
    assert format_item_qty_with_unit({"quantity": 50, "unit": "QTL"}) == "50 QTL"
    assert format_item_qty_with_unit({"quantity": 12.0}) == "12"
    assert (
        indian_amount_in_words(259087.50)
        == "Rupees Two Lakh Fifty-Nine Thousand Eighty-Seven and Fifty Paise Only"
    )
    assert indian_amount_in_words(150000) == "Rupees One Lakh Fifty Thousand Only"
    assert indian_amount_in_words(0) == "Rupees Zero Only"


def test_multipage_long_items_and_minimal_profile(client):
    items = [
        {
            "name": f"Ponni Boiled Rice Super Fine Export Quality Sortex Grade #{i}",
            "quantity": 100 + i,
            "rate": 1500.0,
            "amount": (100 + i) * 1500.0,
            "unit": "BAG",
        }
        for i in range(1, 26)
    ]
    sale_payload = {
        "voucherNumber": "INV/2025/099",
        "voucherType": "RICE SALES",
        "dateISO": "2025-04-20",
        "partyName": "Kaveri Agro Exports Private Limited",
        "truckNumber": "N/A",
        "items": items,
        "totalAmount": sum(item["amount"] for item in items),
    }

    inv = client.post("/api/documents/invoice.pdf", json=sale_payload)
    assert inv.status_code == 200
    assert inv.content.startswith(b"%PDF-")

    dn = client.post("/api/documents/delivery-note.pdf", json=sale_payload)
    assert dn.status_code == 200
    assert dn.content.startswith(b"%PDF-")


def test_header_address_normalization_and_contact_strip():
    assert (
        _format_header_address("878 , MGR Road\nRattinamangalam, Arni - 632301 ")
        == "878, MGR Road, Rattinamangalam, Arni - 632301"
    )
    assert _format_header_address("") == ""

    density = pdf_density()
    styles = make_styles(density)
    compact_header = build_company_header(
        {
            "company_name": "Sri Lakshmi Modern Rice Mill",
            "address": "878, MGR Road, Arni",
            "gstin": "33AEWFS6320P1Z9",
            "phone": "+91 98947 04173",
            "email": "langhar@gmail.com",
        },
        density,
        styles,
        "TAX INVOICE",
    )
    # Full-width info strip is placed right after the logo/brand table (index 1)
    info_strip = compact_header[1]
    assert len(info_strip._cellvalues) == 2  # address row + single combined tax/contact row

    full_header = build_company_header(
        {
            "company_name": "Sri Lakshmi Modern Rice Mill",
            "address": "878, MGR Road, Arni",
            "gstin": "33AEWFS6320P1Z9",
            "pan": "AEWFS6320P",
            "state": "Tamil Nadu (33)",
            "phone": "+91 98947 04173",
            "email": "langhar@gmail.com",
        },
        density,
        styles,
        "TAX INVOICE",
    )
    full_strip = full_header[1]
    assert len(full_strip._cellvalues) == 3  # address row + tax row + contact row


def test_font_names_resolved_once_without_repeated_stat(monkeypatch):
    # Prime the resolution cache, then prove later lookups perform no
    # filesystem probing at all.
    expected = font_name(True)
    assert mono_font_name(False)
    monkeypatch.setattr(
        Path,
        "exists",
        lambda self: (_ for _ in ()).throw(AssertionError("Path.exists called after caching")),
    )
    assert font_name(True) == expected
    assert font_name(False)
    assert mono_font_name(True)


def test_make_styles_cached_per_item_font_size():
    density = pdf_density()
    first = make_styles(density)
    second = make_styles(pdf_density())
    assert first["itemCell"] is second["itemCell"]
    assert first["companyName"] is second["companyName"]

    other = make_styles({**density, "item_font_size": density["item_font_size"] + 1})
    assert other["itemCell"] is not first["itemCell"]
