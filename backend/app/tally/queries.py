"""Tally Prime XML / TDL request templates.

Ported from ``langhar-old/backend/src/tally/queries.py`` (the proven voucher
client/parser/queries), and extended with native collection exports for
masters and a report export for the trial balance.

Safety notes carried over from langhar-old:

- Never send ``SVCURRENTCOMPANY``: forcing a Tally context switch through
  static variables can crash Tally Prime (memory access violation).
- Masters use inline TDL collection exports with explicit ``FETCH`` lists
  matching ``build_vouchers_query`` so Tally does not stall serializing huge
  nested sub-collections or reject missing built-in collection names.
"""

from typing import Optional, Sequence
from xml.sax.saxutils import escape


def _envelope(header_id: str, body_inner: str, header_type: str = "Collection") -> str:
    return f"""<ENVELOPE>
  <HEADER>
    <VERSION>1</VERSION>
    <TALLYREQUEST>Export</TALLYREQUEST>
    <TYPE>{header_type}</TYPE>
    <ID>{header_id}</ID>
  </HEADER>
  <BODY>
{body_inner}
  </BODY>
</ENVELOPE>"""


def _desc(static_vars: list[str], tdl: str = "") -> str:
    vars_xml = "\n        ".join(static_vars)
    tdl_xml = f"\n      <TDL>\n{tdl}\n      </TDL>" if tdl else ""
    return f"""    <DESC>
      <STATICVARIABLES>
        {vars_xml}
      </STATICVARIABLES>{tdl_xml}
    </DESC>"""


def build_company_info_query() -> str:
    """Native Company collection export (all loaded companies)."""
    return _envelope(
        "Company",
        _desc(["<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"]),
    )


_MASTER_ALIASES: dict[str, str] = {
    "LedgerGroup": "Group",
}

_MASTER_FETCH_FIELDS: dict[str, str] = {
    "Group": "Name,GUID,Parent",
    "Ledger": (
        "Name,GUID,Parent,OpeningBalance,OpeningBalanceType,BalanceType,"
        "GSTIN,PartyGSTIN,GSTRegistrationType,PANNo,IncomeTaxNumber,"
        "EMail,LedgerPhone,Phone,MailingName,Address,"
        "StateName,LedStateName,CountryName,PinCode,IsActive,"
        "LEDGSTREGDETAILS.LIST.GSTIN,LEDGSTREGDETAILS.LIST.GSTRegistrationType"
    ),
    "StockGroup": "Name,GUID,Parent",
    "StockItem": (
        "Name,GUID,Parent,BaseUnits,BaseUnit,"
        "OpeningBalance,OpeningRate,OpeningValue,"
        "HSNCode,HSNDETAILS.LIST.HSNCode"
    ),
    "Unit": "Name,GUID,Symbol,OriginalName,IsSimpleUnit,IsBaseUnit",
    "Godown": "Name,GUID,Parent",
}


def build_collection_query(collection_id: str) -> str:
    """Inline TDL collection export for a Tally master type.

    ``collection_id`` is a Tally master type such as ``Group`` (or alias
    ``LedgerGroup``), ``Ledger``, ``StockItem``, ``StockGroup``, ``Unit`` or
    ``Godown``. Defining the collection inline avoids missing built-in
    collection errors (such as ``LedgerGroup``) and bounds the exported fields.
    """
    object_type = _MASTER_ALIASES.get(collection_id, collection_id)
    fetch_fields = _MASTER_FETCH_FIELDS.get(object_type)
    if not fetch_fields:
        return _envelope(
            object_type,
            _desc(["<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"]),
        )
    coll_name = f"Langhar{object_type}Collection"
    tdl = f"""        <TDLMESSAGE>
          <COLLECTION NAME="{escape(coll_name)}" ISMODIFY="No">
            <TYPE>{escape(object_type)}</TYPE>
            <FETCH>{fetch_fields}</FETCH>
          </COLLECTION>
        </TDLMESSAGE>"""
    return _envelope(
        coll_name,
        _desc(["<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"], tdl),
    )


def build_vouchers_query(
    from_date: Optional[str] = None,
    to_date: Optional[str] = None,
    voucher_types: Optional[Sequence[str]] = None,
) -> str:
    """TDL voucher-collection query (ported verbatim fetch list).

    Args:
        from_date/to_date: ``YYYYMMDD``; omitted means Tally's books period.
        voucher_types: optional voucher type names to filter to. Omit to
            export every voucher type in the period (the Phase 4 sync).
    """
    static_vars = ["<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"]
    # Deliberately no SVCURRENTCOMPANY (see module docstring).
    if from_date:
        static_vars.append(f"<SVFROMDATE>{escape(from_date)}</SVFROMDATE>")
    if to_date:
        static_vars.append(f"<SVTODATE>{escape(to_date)}</SVTODATE>")

    filters: list[str] = []
    formulae: list[str] = []
    if voucher_types:
        escaped_types = [escape(v, {'"': "&quot;"}) for v in voucher_types]
        type_checks = " OR ".join(
            f'$$IsEqual:$VoucherTypeName:"{v}"' for v in escaped_types
        )
        filters.append("<FILTER>FilterByVoucherType</FILTER>")
        formulae.append(
            f'<SYSTEM TYPE="Formulae" NAME="FilterByVoucherType">{type_checks}</SYSTEM>'
        )

    filters_xml = "\n            ".join(filters)
    formulae_xml = "\n          ".join(formulae)

    # Fetch only data rendered on the voucher screen (proven in langhar-old).
    fetch_fields = (
        "GUID,VOUCHERNUMBER,DATE,VOUCHERTYPENAME,"
        "PARTYLEDGERNAME,PARTYNAME,STATENAME,PLACEOFSUPPLY,PARTYGSTIN,"
        "BASICSHIPVESSELNO,VEHICLENO,EWAYBILLDETAILS.LIST.VEHICLENO,"
        "EWAYBILLDETAILS.LIST.BASICSHIPVESSELNO,NARRATION,REFERENCE,"
        "ALLLEDGERENTRIES.LIST.LEDGERNAME,ALLLEDGERENTRIES.LIST.AMOUNT,"
        "ALLLEDGERENTRIES.LIST.ISDEEMEDPOSITIVE,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.STOCKITEMNAME,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BILLEDQTY,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.ACTUALQTY,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.RATE,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.AMOUNT,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BATCHALLOCATIONS.LIST.BATCHNAME,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BATCHALLOCATIONS.LIST.GODOWNNAME,"
        "ALLINVENTORYENTRIES.LIST.STOCKITEMNAME,ALLINVENTORYENTRIES.LIST.BILLEDQTY,"
        "ALLINVENTORYENTRIES.LIST.ACTUALQTY,ALLINVENTORYENTRIES.LIST.RATE,"
        "ALLINVENTORYENTRIES.LIST.AMOUNT,"
        "ALLINVENTORYENTRIES.LIST.BATCHALLOCATIONS.LIST.BATCHNAME,"
        "ALLINVENTORYENTRIES.LIST.BATCHALLOCATIONS.LIST.GODOWNNAME"
    )

    tdl = f"""        <TDLMESSAGE>
          <COLLECTION NAME="VoucherCollection" ISMODIFY="No">
            <TYPE>Voucher</TYPE>
            <FETCH>{fetch_fields}</FETCH>
            {filters_xml}
          </COLLECTION>
          {formulae_xml}
        </TDLMESSAGE>"""

    return _envelope("VoucherCollection", _desc(static_vars, tdl))


def build_trial_balance_query(
    from_date: Optional[str] = None, to_date: Optional[str] = None
) -> str:
    """Report (Data) export of Tally's Trial Balance for the period."""
    static_vars = ["<SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"]
    if from_date:
        static_vars.append(f"<SVFROMDATE>{escape(from_date)}</SVFROMDATE>")
    if to_date:
        static_vars.append(f"<SVTODATE>{escape(to_date)}</SVTODATE>")
    return _envelope("Trial Balance", _desc(static_vars), header_type="Data")
