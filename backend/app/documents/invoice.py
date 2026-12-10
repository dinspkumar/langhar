"""Invoice PDF generation with ReportLab."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from app.documents.common import (
    BORDER,
    BORDER_DARK,
    CONTENT_WIDTH,
    INK,
    INK_MUTED,
    INVOICE_FOOTER_TEXT,
    ROW_ALT,
    SURFACE_SUBTLE,
    TABLE_HEADER,
    TEXT_MUTED,
    build_company_header,
    build_continuation_header,
    build_party_info_table,
    font_name,
    format_date,
    format_item_qty,
    format_item_qty_with_unit,
    indian_amount_in_words,
    indian_format,
    p_esc,
    render_document,
)

_VEHICLE_PLACEHOLDERS = {"N/A", "NA", "-", "\u2014", "NIL", "NONE", "NULL"}


def clean_vehicle_number(raw: Any) -> str:
    text = str(raw).strip() if raw is not None else ""
    if not text or text.upper() in _VEHICLE_PLACEHOLDERS:
        return ""
    return text


def _invoice_doc_title(sale: Dict[str, Any]) -> str:
    gst = sale.get("totalGst")
    is_taxable = (sale.get("voucherType") or "").strip().upper() == "RICE SALES TAXABLE"
    if (gst is not None and float(gst) > 0) or is_taxable:
        return "TAX INVOICE"
    return "INVOICE"


def _invoice_meta_rows(sale: Dict[str, Any]) -> List[Tuple[str, str]]:
    rows: List[Tuple[str, str]] = [
        ("DATE", format_date(sale.get("dateISO", ""))),
    ]
    if sale.get("invoiceNumber"):
        rows.append(("INVOICE NO.", str(sale["invoiceNumber"])))
    if sale.get("reference"):
        rows.append(("DELIVERY NOTE", str(sale["reference"])))
    truck_number = clean_vehicle_number(sale.get("truckNumber"))
    if truck_number:
        rows.append(("VEHICLE NO.", truck_number))
    return rows


def _build_story(sale: Dict[str, Any], profile: Dict[str, Any], density: dict, styles: dict):
    story = []
    info_table = build_party_info_table(
        "BILL TO",
        sale,
        _invoice_meta_rows(sale),
        density,
        styles,
    )
    story.append(info_table)
    story.append(Spacer(1, 8))

    header = ["#", "ITEM", "QTY", "RATE", "AMOUNT"]
    col_num = 22
    col_qty = 58
    col_rate = 62
    col_amt = 74
    col_item = round(CONTENT_WIDTH - (col_num + col_qty + col_rate + col_amt), 2)
    widths = [col_num, col_item, col_qty, col_rate, col_amt]

    rows: List[List[Any]] = [header]
    total_qty = 0.0
    units_seen: set[str] = set()
    for i, item in enumerate(sale.get("items", [])):
        qstr = format_item_qty(item)
        try:
            total_qty += float(qstr)
        except (TypeError, ValueError):
            pass
        unit = (item.get("unit") or "").strip()
        if unit:
            units_seen.add(unit)
        rows.append(
            [
                str(i + 1),
                p_esc(item.get("name", ""), styles["itemCell"]),
                format_item_qty_with_unit(item) or "\u2014",
                f"\u20b9 {indian_format(item.get('rate'))}",
                f"\u20b9 {indian_format(item.get('amount'))}",
            ]
        )

    items_table = Table(rows, colWidths=widths, repeatRows=1)
    pad = 4 if density["compact"] else 6
    style_cmds = [
        ("FONTNAME", (0, 0), (-1, -1), font_name(False)),
        ("FONTSIZE", (0, 0), (-1, -1), density["item_font_size"]),
        ("TEXTCOLOR", (0, 0), (-1, -1), INK),
        ("FONTNAME", (0, 0), (-1, 0), font_name(True)),
        ("FONTSIZE", (0, 0), (-1, 0), 7),
        ("TEXTCOLOR", (0, 0), (-1, 0), BORDER_DARK),
        ("BACKGROUND", (0, 0), (-1, 0), TABLE_HEADER),
        ("LINEABOVE", (0, 0), (-1, 0), 0.75, BORDER_DARK),
        ("LINEBELOW", (0, 0), (-1, 0), 1.0, BORDER_DARK),
        ("LINEBELOW", (0, -1), (-1, -1), 0.75, BORDER_DARK),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (2, -1), "RIGHT"),
        ("ALIGN", (3, 0), (4, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), pad),
        ("RIGHTPADDING", (0, 0), (-1, -1), pad),
        ("TOPPADDING", (0, 0), (-1, -1), density["table_padding"]),
        ("BOTTOMPADDING", (0, 0), (-1, -1), density["table_padding"]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]
    if len(rows) > 2:
        style_cmds.append(("LINEBELOW", (0, 1), (-1, -2), 0.35, BORDER))
    for r in range(2, len(rows), 2):
        style_cmds.append(("BACKGROUND", (0, r), (-1, r), ROW_ALT))
    items_table.setStyle(TableStyle(style_cmds))
    story.append(items_table)
    story.append(Spacer(1, 6))

    grand_total = float(sale.get("totalAmount") or 0)
    total_gst = sale.get("totalGst")
    subtotal = grand_total - float(total_gst) if total_gst is not None else grand_total

    total_rows = [
        ["Subtotal", f"\u20b9 {indian_format(subtotal)}"],
    ]
    if total_gst is not None and float(total_gst) > 0:
        total_rows.append(["GST", f"\u20b9 {indian_format(total_gst)}"])
    total_rows.append(["TOTAL", f"\u20b9 {indian_format(grand_total)}"])

    label_col = 72
    amt_col = 92
    totals_w = label_col + amt_col
    totals_table = Table(total_rows, colWidths=[label_col, amt_col])
    last = len(total_rows) - 1
    tcmds = [
        ("FONTNAME", (0, 0), (-1, -1), font_name(False)),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("TEXTCOLOR", (0, 0), (0, last - 1), INK_MUTED),
        ("TEXTCOLOR", (1, 0), (1, last - 1), INK),
        ("ALIGN", (0, 0), (1, -1), "RIGHT"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LINEBELOW", (0, 0), (1, last - 1), 0.35, BORDER),
        # Highlighted Grand Total row
        ("BACKGROUND", (0, last), (1, last), TABLE_HEADER),
        ("FONTNAME", (0, last), (1, last), font_name(True)),
        ("FONTSIZE", (0, last), (1, last), 9.5),
        ("TEXTCOLOR", (0, last), (1, last), INK),
        ("TOPPADDING", (0, last), (1, last), 5),
        ("BOTTOMPADDING", (0, last), (1, last), 5),
        ("LINEABOVE", (0, last), (1, last), 1.0, BORDER_DARK),
    ]
    totals_table.setStyle(TableStyle(tcmds))

    # Left side of summary card: Total Qty (when present) + Amount in Words
    left_summary_w = round(CONTENT_WIDTH - totals_w, 2)
    left_blocks: List[Any] = []
    if total_qty > 0:
        tq_display = str(int(total_qty)) if total_qty.is_integer() else str(round(total_qty, 3))
        if len(units_seen) == 1:
            tq_display = f"{tq_display} {next(iter(units_seen))}"
        qty_label_style = ParagraphStyle(
            "invQtyLabel",
            fontName=font_name(True),
            fontSize=6.2,
            textColor=TEXT_MUTED,
            leading=8,
            characterSpacing=0.6,
            spaceAfter=1,
        )
        qty_val_style = ParagraphStyle(
            "invTotalQty",
            fontName=font_name(True),
            fontSize=8.5,
            textColor=INK,
            leading=10.5,
            spaceAfter=5,
        )
        left_blocks.append(Paragraph("TOTAL QUANTITY", qty_label_style))
        left_blocks.append(p_esc(tq_display, qty_val_style))

    words_label_style = ParagraphStyle(
        "wordsLabel",
        fontName=font_name(True),
        fontSize=6.2,
        textColor=TEXT_MUTED,
        leading=8,
        characterSpacing=0.6,
        spaceAfter=1.5,
    )
    words_val_style = ParagraphStyle(
        "wordsVal",
        fontName=font_name(False),
        fontSize=7.5,
        textColor=INK_MUTED,
        leading=9.5,
    )
    left_blocks.append(Paragraph("AMOUNT IN WORDS", words_label_style))
    left_blocks.append(p_esc(indian_amount_in_words(grand_total), words_val_style))

    summary_table = Table(
        [[left_blocks, totals_table]],
        colWidths=[left_summary_w, totals_w],
    )
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), SURFACE_SUBTLE),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("LINEBEFORE", (1, 0), (1, 0), 0.6, BORDER),
                ("VALIGN", (0, 0), (0, 0), "MIDDLE"),
                ("VALIGN", (1, 0), (1, 0), "TOP"),
                ("LEFTPADDING", (0, 0), (0, 0), 8),
                ("RIGHTPADDING", (0, 0), (0, 0), 8),
                ("TOPPADDING", (0, 0), (0, 0), 6),
                ("BOTTOMPADDING", (0, 0), (0, 0), 6),
                ("LEFTPADDING", (1, 0), (1, 0), 0),
                ("RIGHTPADDING", (1, 0), (1, 0), 0),
                ("TOPPADDING", (1, 0), (1, 0), 0),
                ("BOTTOMPADDING", (1, 0), (1, 0), 0),
            ]
        )
    )

    company_upper = (profile.get("company_name") or "").strip().upper()
    sig_for_style = ParagraphStyle(
        "invSigFor",
        fontName=font_name(True),
        fontSize=6.8,
        textColor=INK,
        leading=8.5,
        alignment=TA_CENTER,
    )
    sig_label_style = ParagraphStyle(
        "invSigLabel",
        fontName=font_name(False),
        fontSize=7,
        textColor=INK_MUTED,
        leading=9,
        alignment=TA_CENTER,
    )
    sig_note_style = ParagraphStyle(
        "invSigNote",
        fontName=font_name(False),
        fontSize=6.5,
        textColor=TEXT_MUTED,
        leading=8.5,
        alignment=TA_CENTER,
    )
    sig_col_w = 148
    gap_w = round(CONTENT_WIDTH - sig_col_w * 2, 2)
    sig_table = Table(
        [
            [
                Paragraph("E. &amp; O.E.", sig_note_style),
                "",
                p_esc(f"For {company_upper}", sig_for_style) if company_upper else "",
            ],
            ["", "", ""],
            [
                Paragraph("Receiver's Signature", sig_label_style),
                "",
                Paragraph("Authorised Signatory", sig_label_style),
            ],
        ],
        colWidths=[sig_col_w, gap_w, sig_col_w],
        rowHeights=[None, 18, None],
    )
    sig_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, 0), "TOP"),
                ("VALIGN", (0, 2), (-1, 2), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ("LINEABOVE", (0, 2), (0, 2), 0.65, BORDER_DARK),
                ("LINEABOVE", (2, 2), (2, 2), 0.65, BORDER_DARK),
                ("TOPPADDING", (0, 2), (0, 2), 3.5),
                ("TOPPADDING", (2, 2), (2, 2), 3.5),
            ]
        )
    )

    story.append(KeepTogether([summary_table, Spacer(1, 12), sig_table]))
    return story


def build_invoice_pdf(sale: Dict[str, Any], profile: Dict[str, Any]) -> bytes:
    holder: Dict[str, int] = {"total": 0}
    doc_title = _invoice_doc_title(sale)
    voucher_no = (sale.get("invoiceNumber") or sale.get("voucherNumber") or "").strip()
    pdf_title = f"{voucher_no} \u2014 {doc_title}" if voucher_no else doc_title
    return render_document(
        lambda density, styles: _build_story(sale, profile, density, styles),
        lambda density, styles: build_company_header(profile, density, styles, doc_title),
        INVOICE_FOOTER_TEXT,
        holder,
        build_cont_header=lambda _density, styles: build_continuation_header(
            profile, styles, doc_title
        ),
        pdf_title=pdf_title,
        pdf_author=str(profile.get("company_name") or ""),
    )
