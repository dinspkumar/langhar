"""Parser + query tests for the Tally XML layer (Phase 3)."""

from decimal import Decimal

from app.tally import parser
from app.tally.queries import (
    build_collection_query,
    build_company_info_query,
    build_trial_balance_query,
    build_vouchers_query,
)


def envelope(inner: str) -> str:
    return f"<ENVELOPE><BODY><DATA><COLLECTION>{inner}</COLLECTION></DATA></BODY></ENVELOPE>"


def test_parse_tally_date():
    assert parser.parse_tally_date("20240401") == "2024-04-01"
    assert parser.parse_tally_date("2024-04-01") == "2024-04-01"
    assert parser.parse_tally_date("") is None
    assert parser.parse_tally_date(None) is None


def test_parse_tally_quantity_dual_unit_prefers_bag():
    qty, unit = parser.parse_tally_quantity("25.00 QTL = 100 BAG")
    assert qty == 100.0
    assert unit.upper() == "BAG"
    qty, unit = parser.parse_tally_quantity("10 NOS")
    assert (qty, unit) == (10.0, "NOS")


def test_xml_to_dict_repeated_tags_become_list():
    body = parser.xml_to_dict("<ROOT><A>1</A><A>2</A><B x='3'>t</B></ROOT>")["ROOT"]
    assert body["A"] == ["1", "2"]
    assert body["B"]["@x"] == "3"
    assert body["B"]["#text"] == "t"


def test_malformed_xml_returns_empty():
    assert parser.xml_to_dict("not xml <<<") == {}
    assert parser.parse_tally_vouchers_xml("junk") == []
    assert parser.parse_ledgers_xml("") == []


def test_undeclared_udf_prefix_and_control_chars_parse():
    xml = envelope(
        '<VOUCHER><GUID>v-udf-1</GUID><VOUCHERNUMBER>101</VOUCHERNUMBER><DATE>20260913</DATE>'
        '<VOUCHERTYPENAME>RICE SALES TAXABLE</VOUCHERTYPENAME><PARTYLEDGERNAME>Acme</PARTYLEDGERNAME>'
        '<NARRATION>ok&#x04;\x07</NARRATION>'
        '<UDF:_UDF_788532072.LIST DESC="" ISLIST="YES" TYPE="String">'
        '<UDF:_UDF_788532072>val</UDF:_UDF_788532072>'
        '</UDF:_UDF_788532072.LIST></VOUCHER>'
    )
    vouchers = parser.parse_tally_vouchers_xml(xml)
    assert len(vouchers) == 1
    assert vouchers[0]["voucher_type"] == "RICE SALES TAXABLE"
    assert vouchers[0]["narration"] == "ok"


LEDGERS_XML = envelope(
    "<LEDGER><NAME>Acme Traders</NAME><GUID>guid-acme</GUID><PARENT>Creditors</PARENT>"
    "<OPENINGBALANCE>5000</OPENINGBALANCE><OPENINGBALANCETYPE>Cr</OPENINGBALANCETYPE>"
    "<GSTIN>29ABCDE1234F1Z5</GSTIN><GSTREGISTRATIONTYPE>Regular</GSTREGISTRATIONTYPE>"
    "<STATENAME>Karnataka</STATENAME><PINCODE>560001</PINCODE><ISACTIVE>Yes</ISACTIVE></LEDGER>"
    "<LEDGER><NAME>Sales</NAME><GUID>guid-sales</GUID><PARENT>Primary</PARENT>"
    "<OPENINGBALANCE>10000</OPENINGBALANCE><OPENINGBALANCETYPE>Cr</OPENINGBALANCETYPE></LEDGER>"
)


def test_parse_ledgers_xml_signed_opening_type_wins():
    ledgers = parser.parse_ledgers_xml(LEDGERS_XML)
    names = [row["name"] for row in ledgers]
    assert "Acme Traders" in names and "Sales" in names
    acme = next(r for r in ledgers if r["name"] == "Acme Traders")
    assert acme["guid"] == "guid-acme"
    assert acme["parent_name"] == "Creditors"
    assert acme["opening_balance"] == Decimal("-5000")  # Cr -> negative
    assert acme["gstin"] == "29ABCDE1234F1Z5"
    assert acme["pincode"] == "560001"
    sales = next(r for r in ledgers if r["name"] == "Sales")
    assert sales["opening_balance"] == Decimal("-10000")


def test_parse_master_collections():
    companies = parser.parse_companies_xml(
        envelope(
            "<COMPANY><NAME>Acme Traders (2024-2025)</NAME><GUID>c1</GUID>"
            "<BOOKSFROM>20240401</BOOKSFROM><STATENAME>Karnataka</STATENAME>"
            "<GSTIN>29ABCDE1234F1Z5</GSTIN></COMPANY>"
        )
    )
    assert companies[0]["books_from"] == "2024-04-01"
    assert companies[0]["state"] == "Karnataka"

    groups = parser.parse_ledger_groups_xml(
        envelope("<GROUP><NAME>Creditors</NAME><PARENT>Primary</PARENT></GROUP>")
    )
    assert groups[0]["parent_name"] == "Primary"

    legacy_groups = parser.parse_ledger_groups_xml(
        envelope("<LEDGERGROUP><NAME>Debtors</NAME><PARENT>Primary</PARENT></LEDGERGROUP>")
    )
    assert legacy_groups[0]["name"] == "Debtors"

    units = parser.parse_units_xml(
        envelope("<UNIT>< singly><NAME>Bags</NAME><SYMBOL>Bag</SYMBOL><ISBASEUNIT>Yes</ISBASEUNIT></UNIT>".replace("< singly>", ""))
    )
    assert units[0]["symbol"] == "Bag" and units[0]["is_base_unit"] is True

    items = parser.parse_stock_items_xml(
        envelope(
            "<STOCKITEM><NAME>Wheat</NAME><PARENT>Grains</PARENT><BASEUNIT>Bags</BASEUNIT>"
            "<OPENINGBALANCE>25 QTL = 100 BAG</OPENINGBALANCE><OPENINGRATE>2000</OPENINGRATE>"
            "<HSNCODE>1001</HSNCODE></STOCKITEM>"
        )
    )
    assert items[0]["parent_name"] == "Grains"
    assert items[0]["opening_quantity"] == Decimal("100")
    assert items[0]["hsn_code"] == "1001"


VOUCHER_XML = envelope(
    "<VOUCHER><GUID>v-guid-1</GUID><VOUCHERNUMBER>42</VOUCHERNUMBER><DATE>20240115</DATE>"
    "<VOUCHERTYPENAME>Sales</VOUCHERTYPENAME><PARTYLEDGERNAME>Acme Traders</PARTYLEDGERNAME>"
    "<PARTYNAME>Acme Traders</PARTYNAME><STATENAME>Karnataka</STATENAME><NARRATION>sale</NARRATION>"
    "<ALLLEDGERENTRIES.LIST><LEDGERNAME>Acme Traders</LEDGERNAME><AMOUNT>1180</AMOUNT>"
    "<ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE></ALLLEDGERENTRIES.LIST>"
    "<ALLLEDGERENTRIES.LIST><LEDGERNAME>Sales</LEDGERNAME><AMOUNT>-1000</AMOUNT>"
    "<ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE></ALLLEDGERENTRIES.LIST>"
    "<ALLLEDGERENTRIES.LIST><LEDGERNAME>CGST</LEDGERNAME><AMOUNT>-90</AMOUNT>"
    "<ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE></ALLLEDGERENTRIES.LIST>"
    "<ALLINVENTORYENTRIES.LIST><STOCKITEMNAME>Wheat</STOCKITEMNAME>"
    "<BILLEDQTY>10 BAG</BILLEDQTY><RATE>100/BAG</RATE><AMOUNT>1000</AMOUNT>"
    "</ALLINVENTORYENTRIES.LIST></VOUCHER>"
)


def test_parse_vouchers_xml():
    vouchers = parser.parse_tally_vouchers_xml(VOUCHER_XML)
    assert len(vouchers) == 1
    v = vouchers[0]
    assert v["guid"] == "v-guid-1"
    assert v["voucher_type"] == "Sales"
    assert v["date"] == "2024-01-15"
    assert v["party"]["ledger_name"] == "Acme Traders"
    assert v["taxes"]["cgst"] == 90
    entries = {e["ledger_name"]: e for e in v["ledger_entries"]}
    assert entries["Acme Traders"]["is_deemed_positive"] is True
    assert entries["Sales"]["is_deemed_positive"] is False
    assert v["inventory_entries"][0]["item_name"] == "Wheat"
    assert v["inventory_entries"][0]["quantity"] == 10.0


def test_parse_trial_balance_xml_type_wins_over_sign():
    xml = envelope(
        "<TRIALBALANCE><LEDGERNAME>Sales</LEDGERNAME><GROUPNAME>Primary</GROUPNAME>"
        "<OPENINGBALANCE>10000</OPENINGBALANCE><OPENINGBALANCETYPE>Cr</OPENINGBALANCETYPE>"
        "<DEBIT>0</DEBIT><CREDIT>5000</CREDIT>"
        "<CLOSINGBALANCE>15000</CLOSINGBALANCE><CLOSINGBALANCETYPE>Cr</CLOSINGBALANCETYPE>"
        "</TRIALBALANCE>"
    )
    lines = parser.parse_trial_balance_xml(xml)
    assert len(lines) == 1
    assert lines[0]["opening_balance"] == Decimal("-10000")
    assert lines[0]["closing_balance"] == Decimal("-15000")
    assert lines[0]["credit"] == Decimal("5000")


def test_parse_trial_balance_xml_no_rows_returns_empty():
    assert parser.parse_trial_balance_xml(envelope("<SOMETHING/>")) == []


def test_queries_never_force_current_company():
    for query in (
        build_company_info_query(),
        build_collection_query("Ledger"),
        build_vouchers_query("20240101", "20240131"),
        build_trial_balance_query("20240101", "20240131"),
    ):
        assert "SVCURRENTCOMPANY" not in query
        assert "ALTERID" not in query


def test_voucher_query_dates_and_collection_query():
    query = build_vouchers_query("20240101", "20240131")
    assert "<SVFROMDATE>20240101</SVFROMDATE>" in query
    assert "<SVTODATE>20240131</SVTODATE>" in query
    assert "VoucherCollection" in query
    ledger_query = build_collection_query("Ledger")
    assert "<ID>LangharLedgerCollection</ID>" in ledger_query
    assert "<TYPE>Ledger</TYPE>" in ledger_query
    group_query = build_collection_query("LedgerGroup")
    assert "<ID>LangharGroupCollection</ID>" in group_query
    assert "<TYPE>Group</TYPE>" in group_query
    assert "<ID>Company</ID>" in build_company_info_query()
