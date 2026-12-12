"""Invoice PDF generation with ReportLab."""
from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, List, Tuple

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
    build_sale_meta_rows,
    build_signature_block,
    font_name,
    format_item_qty_with_unit,
    format_total_qty_display,
    indian_amount_in_words,
    indian_format,
    is_taxable_rice_sale,
    p_esc,
    render_document,
)


@lru_cache(maxsize=1)
def _summary_styles() -> Tuple[ParagraphStyle, ParagraphStyle, ParagraphStyle, ParagraphStyle, ParagraphStyle]:
    """Static summary-card styles (qty label/value, words label/value, E&OE note).

    Built once and shared across renders; treated as immutable.
    """
    return (
        ParagraphStyle(
            "invQtyLabel",
            fontName=font_name(True),
            fontSize=6.2,
            textColor=TEXT_MUTED,
            leading=8,
            characterSpacing=0.6,
            spaceAfter=1,
        ),
        ParagraphStyle(
            "invTotalQty",
            fontName=font_name(True),
            fontSize=8.5,
            textColor=INK,
            leading=10.5,
            spaceAfter=5,
        ),
        ParagraphStyle(
            "wordsLabel",
            fontName=font_name(True),
            fontSize=6.2,
            textColor=TEXT_MUTED,
            leading=8,
            characterSpacing=0.6,
            spaceAfter=1.5,
        ),
        ParagraphStyle(
            "wordsVal",
            fontName=font_name(False),
            fontSize=7.5,
            textColor=INK_MUTED,
            leading=9.5,
        ),
        ParagraphStyle(
            "invEoeNote",
            fontName=font_name(False),
            fontSize=6.5,
            textColor=TEXT_MUTED,
            leading=8.5,
        ),
    )


def _invoice_doc_title(sale: Dict[str, Any]) -> str:
    gst = sale.get("totalGst")
    if (gst is not None and float(gst) > 0) or is_taxable_rice_sale(sale):
        return "TAX INVOICE"
    return "INVOICE"


def _build_story(sale: Dict[str, Any], profile: Dict[str, Any], density: dict, styles: dict):
    story = []
    info_table = build_party_info_table(
        "BILL TO",
        sale,
        build_sale_meta_rows(sale, "DATE"),
        density,
        styles,
    )
    story.append(info_table)
    story.append(Spacer(1, 8))

    header = ["#", "ITEM", "QTY", "RATE", "AMOUNT"]
    col_num = 22
    col_qty = 56
    col_rate = 66
    col_amt = 78
    col_item = round(CONTENT_WIDTH - (col_num + col_qty + col_rate + col_amt), 2)
    widths = [col_num, col_item, col_qty, col_rate, col_amt]

    items = sale.get("items", [])
    rows: List[List[Any]] = [header]
    for i, item in enumerate(items):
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
    pad = 6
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

    label_col = 68
    amt_col = 98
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
    qty_label_style, qty_val_style, words_label_style, words_val_style, eoe_style = (
        _summary_styles()
    )
    tq_display = format_total_qty_display(items)
    if tq_display:
        left_blocks.append(Paragraph("TOTAL QUANTITY", qty_label_style))
        left_blocks.append(p_esc(tq_display, qty_val_style))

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
    sig_table = build_signature_block(
        "Receiver's Signature",
        "Authorised Signatory",
        right_top=f"For {company_upper}" if company_upper else "",
        right_top_bold=True,
    )
    eoe_note = Paragraph("E. &amp; O.E.", eoe_style)

    story.append(KeepTogether([summary_table, Spacer(1, 4), eoe_note, Spacer(1, 10), sig_table]))
    return story


def build_invoice_pdf(sale: Dict[str, Any], profile: Dict[str, Any]) -> bytes:
    doc_title = _invoice_doc_title(sale)
    voucher_no = (sale.get("invoiceNumber") or sale.get("voucherNumber") or "").strip()
    pdf_title = f"{voucher_no} \u2014 {doc_title}" if voucher_no else doc_title
    return render_document(
        lambda density, styles: _build_story(sale, profile, density, styles),
        lambda density, styles: build_company_header(profile, density, styles, doc_title),
        INVOICE_FOOTER_TEXT,
        build_cont_header=lambda _density, styles: build_continuation_header(
            profile, styles, doc_title
        ),
        pdf_title=pdf_title,
        pdf_author=str(profile.get("company_name") or ""),
    )
