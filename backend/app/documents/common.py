"""Shared helpers for PDF generation using ReportLab."""
from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A5
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Flowable,
    Frame,
    HRFlowable,
    Image,
    NextPageTemplate,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from app.core.config import BACKEND_DIR
from app.tally.parser import parse_tally_quantity

# ---------- Footer & Brand text ----------
INVOICE_FOOTER_TEXT = "Thank you for your business!"
DELIVERY_NOTE_FOOTER_TEXT = "No rent or freight is payable for the above goods."
BRAND_TITLE = "A. DOSS"
DEFAULT_TRADE_TAGLINE = "PADDY & RICE MERCHANT"


# ---------- Asset resolution ----------
def _asset_candidates() -> list[Path]:
    return [
        BACKEND_DIR / "assets",
        Path(__file__).resolve().parents[2] / "assets",
    ]


def asset_dir() -> Path:
    for candidate in _asset_candidates():
        if candidate.exists():
            return candidate
    return _asset_candidates()[-1]


def font_dir() -> Path:
    backend_fonts = asset_dir() / "fonts"
    if backend_fonts.exists():
        return backend_fonts
    frontend_fonts = BACKEND_DIR.parent / "frontend" / "public" / "assets" / "fonts"
    return frontend_fonts


def logo_path() -> Optional[Path]:
    path = asset_dir() / "pdf-logo.png"
    return path if path.exists() else None


# ---------- Fonts ----------
_FONT_REGISTERED = False


def register_fonts() -> None:
    global _FONT_REGISTERED
    if _FONT_REGISTERED:
        return
    fd = font_dir()
    for pdf_name, filename in (
        ("IBMPlexSans", "IBMPlexSans-Regular.ttf"),
        ("IBMPlexSans-Bold", "IBMPlexSans-Bold.ttf"),
        ("IBMPlexMono", "IBMPlexMono-Regular.ttf"),
        ("IBMPlexMono-Bold", "IBMPlexMono-Bold.ttf"),
    ):
        path = fd / filename
        if path.exists():
            pdfmetrics.registerFont(TTFont(pdf_name, str(path)))
    if (fd / "IBMPlexSans-Regular.ttf").exists() and (fd / "IBMPlexSans-Bold.ttf").exists():
        pdfmetrics.registerFontFamily(
            "IBMPlexSans",
            normal="IBMPlexSans",
            bold="IBMPlexSans-Bold",
        )
    if (fd / "IBMPlexMono-Regular.ttf").exists() and (fd / "IBMPlexMono-Bold.ttf").exists():
        pdfmetrics.registerFontFamily(
            "IBMPlexMono",
            normal="IBMPlexMono",
            bold="IBMPlexMono-Bold",
        )
    _FONT_REGISTERED = True


def font_name(bold: bool = False) -> str:
    register_fonts()
    if bold:
        return "IBMPlexSans-Bold" if (font_dir() / "IBMPlexSans-Bold.ttf").exists() else "Helvetica-Bold"
    return "IBMPlexSans" if (font_dir() / "IBMPlexSans-Regular.ttf").exists() else "Helvetica"


def mono_font_name(bold: bool = False) -> str:
    register_fonts()
    if bold:
        return "IBMPlexMono-Bold" if (font_dir() / "IBMPlexMono-Bold.ttf").exists() else "Courier-Bold"
    return "IBMPlexMono" if (font_dir() / "IBMPlexMono-Regular.ttf").exists() else "Courier"


# ---------- Colors (print-safe high-contrast slate palette) ----------
INK = colors.HexColor("#111827")
INK_MUTED = colors.HexColor("#374151")
TEXT_MUTED = colors.HexColor("#6B7280")
BORDER = colors.HexColor("#CBD5E1")
BORDER_DARK = colors.HexColor("#1E293B")
TABLE_HEADER = colors.HexColor("#F1F5F9")
ROW_ALT = colors.HexColor("#F8FAFC")
SURFACE_SUBTLE = colors.HexColor("#F8FAFC")

# ---------- Page geometry ----------
PAGE_SIZE = A5
A5_PAGE_WIDTH = A5[0]  # ~419.53 pt
SIDE_MARGIN = 14
CONTENT_TOP_MARGIN = 82  # Fallback minimum; render_document measures header dynamically
PINNING_SPACE = 16
BOTTOM_MARGIN = 26
CONTENT_WIDTH = A5_PAGE_WIDTH - SIDE_MARGIN * 2

# ---------- Density ----------
PDF_DENSITY: Dict[str, Any] = {
    "item_font_size": 8,
    "table_padding": 4.5,
    "header_padding": 5,
    "logo_size": 54,
    "compact": False,
    "ultra_compact": False,
}


def pdf_density() -> Dict[str, Any]:
    return dict(PDF_DENSITY)


# ---------- Number formatting ----------
def indian_format(n: Any) -> str:
    try:
        num = float(n) if n is not None else 0.0
    except (TypeError, ValueError):
        num = 0.0
    if num != num:  # NaN
        num = 0.0
    neg = num < 0
    num = abs(num)
    s = f"{num:.2f}"
    int_part, dec_part = s.split(".")
    last_three = int_part[-3:]
    rest = int_part[:-3]
    if rest:
        formatted = rest[::-1]
        chunks = [formatted[i : i + 2] for i in range(0, len(formatted), 2)]
        formatted = ",".join(chunks)[::-1]
        formatted = formatted + "," + last_three
    else:
        formatted = last_three
    out = f"{formatted}.{dec_part}"
    return ("-" + out) if neg else out


_ONES = [
    "",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]
_TENS = [
    "",
    "",
    "Twenty",
    "Thirty",
    "Forty",
    "Fifty",
    "Sixty",
    "Seventy",
    "Eighty",
    "Ninety",
]


def _two_digits_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return f"{_TENS[tens]}-{_ONES[ones]}" if ones else _TENS[tens]


def _int_to_indian_words(n: int) -> str:
    if n == 0:
        return "Zero"
    parts: List[str] = []
    crores, rem = divmod(n, 10_000_000)
    if crores:
        parts.append(f"{_int_to_indian_words(crores)} Crore")
    lakhs, rem = divmod(rem, 100_000)
    if lakhs:
        parts.append(f"{_two_digits_words(lakhs)} Lakh")
    thousands, rem = divmod(rem, 1_000)
    if thousands:
        parts.append(f"{_two_digits_words(thousands)} Thousand")
    hundreds, rem = divmod(rem, 100)
    if hundreds:
        parts.append(f"{_ONES[hundreds]} Hundred")
    if rem:
        parts.append(_two_digits_words(rem))
    return " ".join(parts)


def indian_amount_in_words(n: Any) -> str:
    """Convert a numeric INR amount into Indian numbering words."""
    try:
        num = float(n) if n is not None else 0.0
    except (TypeError, ValueError):
        num = 0.0
    if num != num:  # NaN
        num = 0.0
    neg = num < 0
    total_paise = int(round(abs(num) * 100))
    rupees, paise = divmod(total_paise, 100)
    words = f"Rupees {_int_to_indian_words(rupees)}"
    if paise:
        words += f" and {_two_digits_words(paise)} Paise"
    words += " Only"
    return f"Minus {words}" if neg else words


def format_date(iso: str) -> str:
    try:
        y, m, d = str(iso).split("-")
        return f"{d}/{m}/{y[2:]}"
    except Exception:
        return str(iso)


def _format_qty(value: Any) -> str:
    """Format a quantity without a trailing '.0' for whole numbers."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def format_item_qty(item: Dict[str, Any]) -> str:
    raw_qty = item.get("billed_qty")
    if isinstance(raw_qty, str) and "=" in raw_qty:
        # Dual-unit Tally strings (e.g. "25.00 QTL = 100 BAG") prefer the BAG count.
        qty, _unit = parse_tally_quantity(raw_qty)
        return _format_qty(qty)
    q = item.get("quantity")
    if q is not None:
        return _format_qty(q)
    return ""


def format_item_qty_with_unit(item: Dict[str, Any]) -> str:
    """Format item quantity with its unit suffix when available."""
    qty_str = format_item_qty(item)
    if not qty_str:
        return ""
    unit = (item.get("unit") or "").strip()
    if unit:
        return f"{qty_str} {unit}"
    return qty_str


def p_esc(text: Any, style: ParagraphStyle) -> Paragraph:
    """Escape text for ReportLab Paragraph and preserve newlines."""
    return Paragraph(escape(str(text or "")).replace("\n", "<br/>"), style)


# ---------- Paragraph styles ----------
def make_styles(density: dict) -> dict[str, ParagraphStyle]:
    u = density["ultra_compact"]
    c = density["compact"]

    def fs(ultra: float, compact: float, normal: float) -> float:
        return ultra if u else (compact if c else normal)

    return {
        "companyName": ParagraphStyle(
            "companyName",
            fontName=font_name(True),
            fontSize=fs(9, 11.5, 13.5),
            textColor=INK,
            leading=fs(10.5, 13.5, 16),
        ),
        "companyTagline": ParagraphStyle(
            "companyTagline",
            fontName=font_name(False),
            fontSize=fs(5, 6.5, 7.5),
            textColor=TEXT_MUTED,
            leading=fs(6, 8, 9.5),
        ),
        "companySub": ParagraphStyle(
            "companySub",
            fontName=font_name(False),
            fontSize=fs(5, 6.2, 6.8),
            textColor=INK_MUTED,
            leading=fs(6, 7.8, 9),
        ),
        "docTitle": ParagraphStyle(
            "docTitle",
            fontName=font_name(True),
            fontSize=fs(6.5, 7.5, 8.5),
            textColor=BORDER_DARK,
            leading=fs(8, 9.5, 11),
            alignment=TA_RIGHT,
            characterSpacing=0.6,
        ),
        "sectionLabel": ParagraphStyle(
            "sectionLabel",
            fontName=font_name(True),
            fontSize=fs(5, 6, 6.5),
            textColor=TEXT_MUTED,
            leading=fs(6, 7.5, 8.5),
            characterSpacing=0.8,
            spaceAfter=2,
        ),
        "infoValueBold": ParagraphStyle(
            "infoValueBold",
            fontName=font_name(True),
            fontSize=fs(6, 7.5, 9),
            textColor=INK,
            leading=fs(7.5, 9.5, 11.5),
            spaceAfter=1.5,
        ),
        "infoSmall": ParagraphStyle(
            "infoSmall",
            fontName=font_name(False),
            fontSize=fs(5, 6.5, 7.5),
            textColor=INK_MUTED,
            leading=fs(6.5, 8.5, 10),
        ),
        "metaLabel": ParagraphStyle(
            "metaLabel",
            fontName=font_name(True),
            fontSize=fs(5, 6, 6.5),
            textColor=TEXT_MUTED,
            leading=fs(6.5, 8, 9),
            characterSpacing=0.5,
        ),
        "metaValue": ParagraphStyle(
            "metaValue",
            fontName=mono_font_name(True),
            fontSize=fs(5.5, 7, 8),
            textColor=INK,
            leading=fs(7, 8.5, 10),
            alignment=TA_RIGHT,
        ),
        "itemCell": ParagraphStyle(
            "itemCell",
            fontName=font_name(False),
            fontSize=density["item_font_size"],
            textColor=INK,
            leading=density["item_font_size"] + 2.5,
        ),
    }


# ---------- Shared Header & Info Card ----------
class _FlankedTitleFlowable(Flowable):
    """Centered bold brand title flanked on both sides by parallel horizontal lines."""

    def __init__(
        self,
        text: str,
        width: float,
        font_name_str: str,
        font_size: float = 13.0,
        text_color: colors.Color = INK,
        line_color: colors.Color = BORDER_DARK,
        line_count: int = 5,
    ) -> None:
        super().__init__()
        self.text = text
        self.width = width
        self.height = font_size + 3
        self.font_name_str = font_name_str
        self.font_size = font_size
        self.text_color = text_color
        self.line_color = line_color
        self.line_count = line_count

    def wrap(self, availWidth: float, availHeight: float) -> Tuple[float, float]:
        self.width = min(self.width, availWidth) if availWidth else self.width
        return self.width, self.height

    def draw(self) -> None:
        c = self.canv
        c.saveState()
        c.setFont(self.font_name_str, self.font_size)
        c.setFillColor(self.text_color)
        text_w = c.stringWidth(self.text, self.font_name_str, self.font_size)
        center_x = self.width / 2.0
        baseline_y = 3.0
        c.drawCentredString(center_x, baseline_y, self.text)

        gap = 7.0
        left_end = center_x - (text_w / 2.0) - gap
        right_start = center_x + (text_w / 2.0) + gap

        if left_end > 4.0 and right_start < self.width - 4.0:
            c.setStrokeColor(self.line_color)
            c.setLineWidth(0.55)
            cap_bottom = baseline_y + 1.0
            cap_top = baseline_y + self.font_size * 0.72
            step = (cap_top - cap_bottom) / max(self.line_count - 1, 1)
            for idx in range(self.line_count):
                ly = cap_bottom + idx * step
                c.line(0.0, ly, left_end, ly)
                c.line(right_start, ly, self.width, ly)
        c.restoreState()


def _format_header_address(raw: Any) -> str:
    """Normalize whitespace, commas, and line breaks in the header address."""
    lines = [
        re.sub(r"\s+", " ", re.sub(r"\s*,\s*", ", ", line)).strip(" ,")
        for line in str(raw or "").splitlines()
    ]
    return ", ".join(part for part in lines if part)


def _format_kv_line(items: Sequence[Tuple[str, Any]], style: ParagraphStyle) -> Paragraph:
    """Render bold-labeled key-value pairs separated by subtle vertical dividers."""
    sep = ' <font color="#94A3B8">|</font> '
    markup = sep.join(f"<b>{escape(label)}:</b> {escape(str(val).strip())}" for label, val in items)
    return Paragraph(markup, style)


def build_company_header(
    profile: Dict[str, Any],
    density: dict,
    styles: dict[str, ParagraphStyle],
    doc_title: str = "",
) -> list[Any]:
    """Build the pinned company header with logo, brand lockup, and full-width address/contact bar."""
    lp = logo_path()
    logo_size = density["logo_size"]
    has_logo = lp is not None

    if has_logo:
        img_w, img_h = ImageReader(str(lp)).getSize()
        logo_height = float(logo_size)
        logo_width = round(logo_height * (img_w / img_h), 2) if img_h else logo_height
        logo_col = logo_width + 12
        mid_col = CONTENT_WIDTH - logo_col
    else:
        logo_width = 0.0
        logo_height = 0.0
        logo_col = 0.0
        mid_col = CONTENT_WIDTH

    inner_mid_w = mid_col
    tagline_text = (profile.get("tagline") or "").strip() or DEFAULT_TRADE_TAGLINE
    company_upper = (profile.get("company_name") or "").strip().upper()

    tagline_style = ParagraphStyle(
        "brandTagline",
        parent=styles["companyTagline"],
        fontName=font_name(True),
        fontSize=7.2,
        textColor=INK,
        leading=9,
        alignment=TA_CENTER,
        characterSpacing=0.5,
    )
    banner_style = ParagraphStyle(
        "brandBanner",
        fontName=font_name(True),
        fontSize=9.2,
        textColor=INK,
        leading=11.5,
        alignment=TA_CENTER,
        characterSpacing=0.6,
    )
    address_style = ParagraphStyle(
        "companyAddressCentered",
        parent=styles["companySub"],
        fontName=font_name(False),
        fontSize=7.2,
        textColor=INK,
        leading=9.5,
        alignment=TA_CENTER,
    )
    sub_center_style = ParagraphStyle(
        "companySubCentered",
        parent=styles["companySub"],
        fontSize=6.9,
        textColor=INK_MUTED,
        leading=9.2,
        alignment=TA_CENTER,
    )

    banner_table = Table(
        [[p_esc(company_upper, banner_style)]],
        colWidths=[inner_mid_w],
    )
    banner_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, 0), SURFACE_SUBTLE),
                ("BOX", (0, 0), (0, 0), 0.75, BORDER_DARK),
                ("LEFTPADDING", (0, 0), (0, 0), 6),
                ("RIGHTPADDING", (0, 0), (0, 0), 6),
                ("TOPPADDING", (0, 0), (0, 0), 2.5),
                ("BOTTOMPADDING", (0, 0), (0, 0), 2.5),
                ("VALIGN", (0, 0), (0, 0), "MIDDLE"),
            ]
        )
    )

    company_parts: List[Any] = [
        _FlankedTitleFlowable(
            BRAND_TITLE,
            width=inner_mid_w,
            font_name_str=font_name(True),
            font_size=13.0,
            text_color=INK,
            line_color=BORDER_DARK,
            line_count=5,
        ),
        Spacer(1, 1.5),
        p_esc(tagline_text.upper(), tagline_style),
        Spacer(1, 2),
        banner_table,
    ]

    if has_logo:
        logo_cell = Image(str(lp), width=logo_width, height=logo_height)
        table = Table(
            [[logo_cell, company_parts]],
            colWidths=[logo_col, mid_col],
        )
        cmds = [
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (0, 0), (0, 0), "LEFT"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (0, 0), 12),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
    else:
        table = Table(
            [[company_parts]],
            colWidths=[mid_col],
        )
        cmds = [
            ("VALIGN", (0, 0), (0, 0), "MIDDLE"),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
            ("TOPPADDING", (0, 0), (-1, -1), 1),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]

    table.setStyle(TableStyle(cmds))

    info_rows: List[List[Any]] = []
    formatted_address = _format_header_address(profile.get("address"))
    if formatted_address:
        info_rows.append([p_esc(formatted_address, address_style)])

    tax_items: List[Tuple[str, Any]] = []
    if profile.get("gstin"):
        tax_items.append(("GSTIN", profile["gstin"]))
    if profile.get("pan"):
        tax_items.append(("PAN", profile["pan"]))
    if profile.get("state"):
        tax_items.append(("State", profile["state"]))

    contact_items: List[Tuple[str, Any]] = []
    if profile.get("phone"):
        contact_items.append(("Cell", profile["phone"]))
    if profile.get("email"):
        contact_items.append(("Email", profile["email"]))

    combined_items = tax_items + contact_items
    if combined_items:
        if len(combined_items) <= 3:
            info_rows.append([_format_kv_line(combined_items, sub_center_style)])
        else:
            if tax_items:
                info_rows.append([_format_kv_line(tax_items, sub_center_style)])
            if contact_items:
                info_rows.append([_format_kv_line(contact_items, sub_center_style)])

    flowables: List[Any] = [table]
    if info_rows:
        info_strip = Table(info_rows, colWidths=[CONTENT_WIDTH])
        info_strip.setStyle(
            TableStyle(
                [
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                    ("BOTTOMPADDING", (0, -1), (-1, -1), 3.5),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ]
            )
        )
        flowables.append(info_strip)

    line = HRFlowable(
        width=CONTENT_WIDTH, thickness=1.2, color=BORDER_DARK, spaceBefore=0, spaceAfter=4
    )
    flowables.append(line)
    if doc_title:
        title_style = ParagraphStyle(
            "docTitleBar",
            parent=styles["docTitle"],
            fontSize=8.5,
            leading=10.5,
            characterSpacing=1.0,
            alignment=TA_CENTER,
        )
        title_bar = Table(
            [[p_esc(doc_title, title_style)]],
            colWidths=[CONTENT_WIDTH],
        )
        title_bar.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (0, 0), TABLE_HEADER),
                    ("LINEABOVE", (0, 0), (0, 0), 0.5, BORDER),
                    ("LINEBELOW", (0, 0), (0, 0), 0.75, BORDER_DARK),
                    ("TOPPADDING", (0, 0), (0, 0), 3.5),
                    ("BOTTOMPADDING", (0, 0), (0, 0), 3.5),
                    ("LEFTPADDING", (0, 0), (0, 0), 0),
                    ("RIGHTPADDING", (0, 0), (0, 0), 0),
                    ("VALIGN", (0, 0), (0, 0), "MIDDLE"),
                ]
            )
        )
        flowables.append(title_bar)
        flowables.append(Spacer(1, 5))
    return flowables


def build_continuation_header(
    profile: Dict[str, Any],
    styles: dict[str, ParagraphStyle],
    doc_title: str,
) -> list[Any]:
    """Build a compact single-line header for continuation pages (Page 2+)."""
    company_upper = (profile.get("company_name") or "").strip().upper()
    left_label = f"{BRAND_TITLE}  \u2014  {company_upper}" if company_upper else BRAND_TITLE
    left_style = ParagraphStyle(
        "contHeaderLeft",
        fontName=font_name(True),
        fontSize=7.5,
        textColor=INK,
        leading=9.5,
    )
    right_style = ParagraphStyle(
        "contHeaderRight",
        fontName=font_name(True),
        fontSize=7.5,
        textColor=BORDER_DARK,
        leading=9.5,
        alignment=TA_RIGHT,
    )
    row = Table(
        [[p_esc(left_label, left_style), p_esc(f"{doc_title} (CONT.)", right_style)]],
        colWidths=[CONTENT_WIDTH * 0.68, CONTENT_WIDTH * 0.32],
    )
    row.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    line = HRFlowable(
        width=CONTENT_WIDTH, thickness=0.9, color=BORDER_DARK, spaceBefore=0, spaceAfter=4
    )
    return [row, line]


def build_party_info_table(
    party_heading: str,
    sale: Dict[str, Any],
    meta_rows: Sequence[Tuple[str, str]],
    density: dict,
    styles: dict[str, ParagraphStyle],
) -> Table:
    """Build a framed 2-column party + key-value metadata card aligned to CONTENT_WIDTH."""
    left_stack: List[Any] = [
        Paragraph(party_heading, styles["sectionLabel"]),
        p_esc(sale.get("partyName", ""), styles["infoValueBold"]),
    ]
    if sale.get("partyState"):
        left_stack.append(p_esc(f"State: {sale['partyState']}", styles["infoSmall"]))
    if sale.get("partyGstin"):
        left_stack.append(p_esc(f"GSTIN: {sale['partyGstin']}", styles["infoSmall"]))

    right_col_width = 166
    left_col_width = CONTENT_WIDTH - right_col_width

    meta_table_rows = [
        [p_esc(label, styles["metaLabel"]), p_esc(val, styles["metaValue"])]
        for label, val in meta_rows
    ]
    # Inner padding is 8pt on each side of right cell -> inner width = right_col_width - 16
    inner_w = right_col_width - 16
    meta_table = Table(
        meta_table_rows,
        colWidths=[inner_w * 0.44, inner_w * 0.56],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LINEBELOW", (0, 0), (-1, -2), 0.35, BORDER),
            ]
        )
    )

    info_table = Table(
        [[left_stack, meta_table]],
        colWidths=[left_col_width, right_col_width],
    )
    info_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), SURFACE_SUBTLE),
                ("BOX", (0, 0), (-1, -1), 0.6, BORDER),
                ("LINEBEFORE", (1, 0), (1, 0), 0.6, BORDER),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return info_table


# ---------- Shared two-pass render pipeline ----------
def _measure_header_height(header_flowables: Sequence[Any]) -> float:
    total = 0.0
    for flowable in header_flowables:
        _w, h = flowable.wrap(CONTENT_WIDTH, PAGE_SIZE[1])
        total += h
    return total


def _draw_header(canvas, header_flowables) -> None:
    """Draw the pinned header flowables from the top of the page downwards."""
    y_cursor = PAGE_SIZE[1] - PINNING_SPACE
    for flowable in header_flowables:
        _w, h = flowable.wrap(CONTENT_WIDTH, PAGE_SIZE[1])
        flowable.drawOn(canvas, SIDE_MARGIN, y_cursor - h)
        y_cursor -= h


def render_document(
    build_story,
    build_header,
    footer_text: str,
    total_pages_holder: Optional[Dict[str, int]] = None,
    build_cont_header=None,
    pdf_title: str = "",
    pdf_author: str = "",
) -> bytes:
    """Build a PDF in two passes: first counts pages, second draws footer/paging."""
    register_fonts()
    density = pdf_density()
    styles = make_styles(density)
    header_flowables = build_header(density, styles)
    header_height = _measure_header_height(header_flowables)
    first_top_margin = PINNING_SPACE + header_height + 4

    cont_flowables = (
        build_cont_header(density, styles) if build_cont_header is not None else header_flowables
    )
    cont_height = _measure_header_height(cont_flowables)
    later_top_margin = PINNING_SPACE + cont_height + 4

    def _make_doc(buf: io.BytesIO) -> BaseDocTemplate:
        return BaseDocTemplate(
            buf,
            pagesize=PAGE_SIZE,
            leftMargin=SIDE_MARGIN,
            rightMargin=SIDE_MARGIN,
            topMargin=first_top_margin,
            bottomMargin=BOTTOM_MARGIN,
            title=pdf_title or None,
            author=pdf_author or None,
            pageCompression=1,
        )

    def _make_frame(top_m: float, frame_id: str) -> Frame:
        return Frame(
            SIDE_MARGIN,
            BOTTOM_MARGIN,
            CONTENT_WIDTH,
            PAGE_SIZE[1] - top_m - BOTTOM_MARGIN,
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
            id=frame_id,
        )

    def _story_with_templates() -> list[Any]:
        story = list(build_story(density, styles))
        if build_cont_header is not None:
            story.insert(0, NextPageTemplate("later"))
        return story

    buffer = io.BytesIO()
    doc = _make_doc(buffer)

    def on_first_count(canvas, _doc):
        canvas.saveState()
        _draw_header(canvas, header_flowables)
        canvas.restoreState()

    def on_later_count(canvas, _doc):
        canvas.saveState()
        _draw_header(canvas, cont_flowables)
        canvas.restoreState()

    templates_count = [
        PageTemplate(id="first", frames=[_make_frame(first_top_margin, "first")], onPage=on_first_count),
    ]
    if build_cont_header is not None:
        templates_count.append(
            PageTemplate(id="later", frames=[_make_frame(later_top_margin, "later")], onPage=on_later_count)
        )
    doc.addPageTemplates(templates_count)
    doc.build(_story_with_templates())
    total_pages = doc.page
    if total_pages_holder is not None:
        total_pages_holder["total"] = total_pages

    buffer = io.BytesIO()
    doc = _make_doc(buffer)

    def _draw_footer(canvas, doc_):
        canvas.setStrokeColor(BORDER)
        canvas.setLineWidth(0.5)
        canvas.line(SIDE_MARGIN, 20, PAGE_SIZE[0] - SIDE_MARGIN, 20)
        canvas.setFont(font_name(False), 7)
        canvas.setFillColor(TEXT_MUTED)
        canvas.drawString(SIDE_MARGIN, 8, footer_text)
        canvas.setFont(font_name(False), 6.5)
        page_str = f"Page {doc_.page}"
        if total_pages:
            page_str += f" of {total_pages}"
        canvas.drawRightString(PAGE_SIZE[0] - SIDE_MARGIN, 8, page_str)

    def on_first(canvas, doc_):
        canvas.saveState()
        _draw_header(canvas, header_flowables)
        _draw_footer(canvas, doc_)
        canvas.restoreState()

    def on_later(canvas, doc_):
        canvas.saveState()
        _draw_header(canvas, cont_flowables)
        _draw_footer(canvas, doc_)
        canvas.restoreState()

    templates_final = [
        PageTemplate(id="first", frames=[_make_frame(first_top_margin, "first")], onPage=on_first),
    ]
    if build_cont_header is not None:
        templates_final.append(
            PageTemplate(id="later", frames=[_make_frame(later_top_margin, "later")], onPage=on_later)
        )
    doc.addPageTemplates(templates_final)
    doc.build(_story_with_templates())
    return buffer.getvalue()
