"""PDF document generation endpoints (invoice & delivery note)."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.settings import resolve_company_profile
from app.core.meta_db import get_db_session
from app.documents.delivery_note import build_delivery_note_pdf
from app.documents.invoice import build_invoice_pdf
from app.schemas import SaleRecordModel

router = APIRouter(prefix="/api/documents", tags=["documents"])

DbSession = Annotated[Session, Depends(get_db_session)]

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(prefix: str, voucher_number: str | None, fallback: str) -> str:
    raw = (voucher_number or "").strip()
    cleaned = _SAFE_FILENAME_RE.sub("-", raw).strip("-.")
    return f"{prefix}-{cleaned or fallback}.pdf"


@router.post("/invoice.pdf")
def generate_invoice_pdf(payload: SaleRecordModel, session: DbSession) -> Response:
    profile = resolve_company_profile(session)
    try:
        pdf_bytes = build_invoice_pdf(payload.model_dump(), profile)
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=500, detail=f"Could not generate invoice PDF: {error}"
        ) from error
    filename = _safe_filename("invoice", payload.voucherNumber, "invoice")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.post("/delivery-note.pdf")
def generate_delivery_note_pdf(payload: SaleRecordModel, session: DbSession) -> Response:
    profile = resolve_company_profile(session)
    try:
        pdf_bytes = build_delivery_note_pdf(payload.model_dump(), profile)
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=500, detail=f"Could not generate delivery note PDF: {error}"
        ) from error
    filename = _safe_filename("delivery-note", payload.voucherNumber, "challan")
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )
