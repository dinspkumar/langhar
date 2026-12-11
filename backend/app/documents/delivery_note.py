"""Delivery note PDF generation with ReportLab."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from reportlab.platypus import KeepTogether, Spacer, Table, TableStyle

from app.documents.common import (
    BORDER,
    BORDER_DARK,
    CONTENT_WIDTH,
    DELIVERY_NOTE_FOOTER_TEXT,
    INK,
    INK_MUTED,
    ROW_ALT,
    SURFACE_SUBTLE,
    TABLE_HEADER,
    build_company_header,
    build_continuation_header,
    build_party_info_table,
    build_sale_meta_rows,
    build_signature_block,
    font_name,
    format_item_qty_with_unit,
    format_total_qty_display,
    indian_format,
    is_taxable_rice_sale,
    mono_font_name,
    p_esc,
    render_document,
)


def _build_story(sale: Dict[str, Any], profile: Dict[str, Any], density: dict, styles: dict):
    story = []
    is_taxable = is_taxable_rice_sale(sale)

    info_table = build_party_info_table(
        "DISPATCH / CONSIGNEE",
        sale,
        build_sale_meta_rows(sale, "DISPATCH DATE"),
        density,
        styles,
    )
    story.append(info_table)
    story.append(Spacer(1, 8))

    header = ["#", "DESCRIPTION OF GOODS", "DISPATCHED QTY", "PRICE / UNIT"]
    col_num = 22
    col_qty = 80
    col_price = 96
    col_desc = round(CONTENT_WIDTH - (col_num + col_qty + col_price), 2)
    widths = [col_num, col_desc, col_qty, col_price]

    items = sale.get("items", [])
    rows: List[List[Any]] = [header]
    for i, item in enumerate(items):
        qty_display = format_item_qty_with_unit(item) or "\u2014"
        price = f"\u20b9 {indian_format(item.get('rate'))}" + (" + GST" if is_taxable else "")
        rows.append(
            [
                str(i + 1),
                p_esc(item.get("name", ""), styles["itemCell"]),
                qty_display,
                price,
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
        ("ALIGN", (3, 0), (3, -1), "RIGHT"),
        ("FONTNAME", (0, 1), (0, -1), mono_font_name(False)),
        ("FONTNAME", (2, 1), (2, -1), mono_font_name(True)),
        ("FONTNAME", (3, 1), (3, -1), mono_font_name(False)),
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

    tq_display = format_total_qty_display(items) or "\u2014"

    item_count = len(items)
    items_label = f"{item_count} ITEM" if item_count == 1 else f"{item_count} ITEMS"
    tq_table = Table(
        [[f"DISPATCH SUMMARY: {items_label}", "TOTAL DISPATCHED QTY", tq_display]],
        colWidths=[round(CONTENT_WIDTH - 196, 2), 116, 80],
    )
    tq_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), SURFACE_SUBTLE),
                ("BACKGROUND", (1, 0), (2, 0), TABLE_HEADER),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("LINEBEFORE", (1, 0), (1, 0), 0.6, BORDER),
                ("FONTNAME", (0, 0), (0, 0), font_name(True)),
                ("FONTSIZE", (0, 0), (0, 0), 7),
                ("TEXTCOLOR", (0, 0), (0, 0), INK_MUTED),
                ("FONTNAME", (1, 0), (1, 0), font_name(True)),
                ("FONTNAME", (2, 0), (2, 0), mono_font_name(True)),
                ("FONTSIZE", (1, 0), (1, 0), 7.5),
                ("FONTSIZE", (2, 0), (2, 0), 9.5),
                ("TEXTCOLOR", (1, 0), (2, 0), INK),
                ("ALIGN", (0, 0), (0, 0), "LEFT"),
                ("ALIGN", (1, 0), (2, 0), "RIGHT"),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )

    company_upper = (profile.get("company_name") or "").strip().upper()
    sig = build_signature_block(
        "Dispatcher / Sender Signature",
        "Received by / Consignee Signature",
        left_top=f"For {company_upper}" if company_upper else "",
        left_top_bold=True,
        right_top="Received goods in good condition",
    )

    story.append(KeepTogether([tq_table, Spacer(1, 12), sig]))
    return story


def build_delivery_note_pdf(sale: Dict[str, Any], profile: Dict[str, Any]) -> bytes:
    doc_title = "DELIVERY NOTE"
    voucher_no = (sale.get("reference") or sale.get("voucherNumber") or "").strip()
    pdf_title = f"{voucher_no} \u2014 {doc_title}" if voucher_no else doc_title
    return render_document(
        lambda density, styles: _build_story(sale, profile, density, styles),
        lambda density, styles: build_company_header(profile, density, styles, doc_title),
        DELIVERY_NOTE_FOOTER_TEXT,
        build_cont_header=lambda _density, styles: build_continuation_header(
            profile, styles, doc_title
        ),
        pdf_title=pdf_title,
        pdf_author=str(profile.get("company_name") or ""),
    )
