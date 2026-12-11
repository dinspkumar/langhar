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
    "Group": (
        "Name,GUID,Parent,AlterID,IsRevenue,AffectsGrossProfit,"
        "IsSubledger,AddlAllocType"
    ),
    "Ledger": (
        "Name,GUID,Parent,AlterID,MasterID,OpeningBalance,OpeningBalanceType,BalanceType,"
        "IsBillWiseOn,CreditLimit,CreditDays,BillCreditPeriod,IsCostCentresOn,InterestRate,"
        "GSTIN,PartyGSTIN,GSTRegistrationType,GSTType,HSNCode,PANNo,IncomeTaxNumber,"
        "EMail,LedgerPhone,Phone,LedgerContact,LedgerMobile,Website,MailingName,Address,"
        "StateName,LedStateName,CountryName,PinCode,IsActive,"
        "BankDetails,IFSCCode,AccountNumber,BranchName,BankName,"
        "LEDGSTREGDETAILS.LIST.GSTIN,LEDGSTREGDETAILS.LIST.GSTRegistrationType"
    ),
    "StockGroup": "Name,GUID,Parent,AlterID,IsAddable",
    "StockItem": (
        "Name,GUID,Parent,Category,AlterID,MasterID,BaseUnits,BaseUnit,"
        "AdditionalUnits,Denominator,Conversion,"
        "OpeningBalance,OpeningRate,OpeningValue,StandardCost,StandardPrice,"
        "CostingMethod,ValuationMethod,ReorderLevel,MinimumLevel,"
        "HSNCode,HSNDETAILS.LIST.HSNCode,"
        "MRPDETAILS.LIST.MRPRate,MRPDETAILS.LIST.FROMDATE,"
        "GSTDETAILS.LIST.APPLICABLEFROM,GSTDETAILS.LIST.HSNCODE,"
        "GSTDETAILS.LIST.TAXABILITY,"
        "GSTDETAILS.LIST.STATEWISEDETAILS.LIST.RATEDETAILS.LIST.GSTRATEDUTYHEAD,"
        "GSTDETAILS.LIST.STATEWISEDETAILS.LIST.RATEDETAILS.LIST.GSTRATE"
    ),
    "Unit": (
        "Name,GUID,Symbol,OriginalName,IsSimpleUnit,IsBaseUnit,"
        "AlterID,DecimalPlaces,BaseUnits,AdditionalUnits,Conversion"
    ),
    "Godown": "Name,GUID,Parent,AlterID,Address,HasNoSpace,HasNoStock,IsExternal,IsInternal",
    "VoucherType": (
        "Name,GUID,Parent,AlterID,NumberingMethod,IsDeemedPositive,"
        "IsOptional,IsActive,BeginningNumber"
    ),
    "CostCategory": "Name,GUID,AlterID,AllocateRevenue,AllocateNonRevenue",
    "CostCentre": "Name,GUID,Parent,Category,AlterID,Email,Phone",
    "StockCategory": "Name,GUID,Parent,AlterID",
    "Currency": "Name,GUID,Symbol,FormalName,DecimalPlaces,DecimalSymbol,AlterID,InMillions",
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


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _tdl_date_literal(value: Optional[str]) -> Optional[str]:
    """``YYYYMMDD`` -> ``D-Mon-YYYY`` for TDL date formulae (None if invalid)."""
    if not value or len(value) != 8 or not value.isdigit():
        return None
    month = int(value[4:6])
    if not 1 <= month <= 12:
        return None
    return f"{int(value[6:])}-{_MONTHS[month - 1]}-{value[:4]}"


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
    # Tally frequently ignores SVFROMDATE/SVTODATE for custom collections, so
    # also restrict the collection itself by voucher date.
    range_checks: list[str] = []
    from_lit = _tdl_date_literal(from_date)
    to_lit = _tdl_date_literal(to_date)
    if from_lit:
        range_checks.append(f'$Date >= $$Date:"{from_lit}"')
    if to_lit:
        range_checks.append(f'$Date <= $$Date:"{to_lit}"')
    if range_checks:
        filters.append("<FILTER>FilterByDateRange</FILTER>")
        formula_text = escape(" AND ".join(range_checks))
        formulae.append(
            f'<SYSTEM TYPE="Formulae" NAME="FilterByDateRange">{formula_text}</SYSTEM>'
        )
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

    # Fetch core voucher fields plus nested ledger, inventory, batch, bill,
    # cost-centre, bank, and e-invoice/e-waybill sub-collections for mining.
    fetch_fields = (
        "GUID,MASTERID,ALTERID,VOUCHERNUMBER,DATE,EFFECTIVEDATE,VOUCHERTYPENAME,"
        "VOUCHERTYPEORIGNAME,ISOPTIONAL,ISPOSTDATED,ISCANCELLED,ISINVOICE,"
        "PARTYLEDGERNAME,PARTYNAME,STATENAME,PLACEOFSUPPLY,PARTYGSTIN,"
        "BASICBUYERNAME,CONSIGNEENAME,CONSIGNEEGSTIN,CONSIGNEESTATENAME,"
        "IRN,IRNACKNO,IRNACKDATE,"
        "BASICSHIPVESSELNO,VEHICLENO,"
        "EWAYBILLDETAILS.LIST.EWAYBILLNO,EWAYBILLDETAILS.LIST.EWAYBILLDATE,"
        "EWAYBILLDETAILS.LIST.VEHICLENO,EWAYBILLDETAILS.LIST.BASICSHIPVESSELNO,"
        "NARRATION,REFERENCE,"
        "ALLLEDGERENTRIES.LIST.LEDGERNAME,ALLLEDGERENTRIES.LIST.AMOUNT,"
        "ALLLEDGERENTRIES.LIST.ISDEEMEDPOSITIVE,"
        "ALLLEDGERENTRIES.LIST.BILLALLOCATIONS.LIST.NAME,"
        "ALLLEDGERENTRIES.LIST.BILLALLOCATIONS.LIST.BILLTYPE,"
        "ALLLEDGERENTRIES.LIST.BILLALLOCATIONS.LIST.AMOUNT,"
        "ALLLEDGERENTRIES.LIST.BILLALLOCATIONS.LIST.BILLCREDITPERIOD,"
        "ALLLEDGERENTRIES.LIST.COSTCENTREALLOCATIONS.LIST.NAME,"
        "ALLLEDGERENTRIES.LIST.COSTCENTREALLOCATIONS.LIST.AMOUNT,"
        "ALLLEDGERENTRIES.LIST.CATEGORYALLOCATIONS.LIST.CATEGORY,"
        "ALLLEDGERENTRIES.LIST.CATEGORYALLOCATIONS.LIST.COSTCENTREALLOCATIONS.LIST.NAME,"
        "ALLLEDGERENTRIES.LIST.CATEGORYALLOCATIONS.LIST.COSTCENTREALLOCATIONS.LIST.AMOUNT,"
        "ALLLEDGERENTRIES.LIST.BANKALLOCATIONS.LIST.INSTRUMENTNUMBER,"
        "ALLLEDGERENTRIES.LIST.BANKALLOCATIONS.LIST.INSTRUMENTDATE,"
        "ALLLEDGERENTRIES.LIST.BANKALLOCATIONS.LIST.TRANSACTIONTYPE,"
        "ALLLEDGERENTRIES.LIST.BANKALLOCATIONS.LIST.BANKERSDATE,"
        "ALLLEDGERENTRIES.LIST.BANKALLOCATIONS.LIST.AMOUNT,"
        "ALLLEDGERENTRIES.LIST.BANKALLOCATIONS.LIST.PAYMENTFAVOURING,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.STOCKITEMNAME,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BILLEDQTY,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.ACTUALQTY,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.RATE,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.AMOUNT,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.DISCOUNT,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.HSNCODE,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BATCHALLOCATIONS.LIST.BATCHNAME,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BATCHALLOCATIONS.LIST.GODOWNNAME,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BATCHALLOCATIONS.LIST.EXPIRYPERIOD,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BATCHALLOCATIONS.LIST.MFDON,"
        "ALLLEDGERENTRIES.LIST.INVENTORYALLOCATIONS.LIST.BATCHALLOCATIONS.LIST.ORDERNO,"
        "ALLINVENTORYENTRIES.LIST.STOCKITEMNAME,ALLINVENTORYENTRIES.LIST.BILLEDQTY,"
        "ALLINVENTORYENTRIES.LIST.ACTUALQTY,ALLINVENTORYENTRIES.LIST.RATE,"
        "ALLINVENTORYENTRIES.LIST.AMOUNT,ALLINVENTORYENTRIES.LIST.DISCOUNT,"
        "ALLINVENTORYENTRIES.LIST.HSNCODE,"
        "ALLINVENTORYENTRIES.LIST.BATCHALLOCATIONS.LIST.BATCHNAME,"
        "ALLINVENTORYENTRIES.LIST.BATCHALLOCATIONS.LIST.GODOWNNAME,"
        "ALLINVENTORYENTRIES.LIST.BATCHALLOCATIONS.LIST.EXPIRYPERIOD,"
        "ALLINVENTORYENTRIES.LIST.BATCHALLOCATIONS.LIST.MFDON,"
        "ALLINVENTORYENTRIES.LIST.BATCHALLOCATIONS.LIST.ORDERNO"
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
