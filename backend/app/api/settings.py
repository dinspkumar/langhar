"""Company billing profile endpoints for invoice & delivery-note PDFs."""

from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.meta_db import get_db_session
from app.models.meta import CompanyProfileRecord
from app.schemas import (
    DEFAULT_COMPANY_PROFILE,
    CompanyProfileModel,
    CompanyProfileUpdateModel,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])

DbSession = Annotated[Session, Depends(get_db_session)]


def resolve_company_profile(session: Session) -> dict:
    """Return the saved billing profile, falling back to DEFAULT_COMPANY_PROFILE."""
    row = session.get(CompanyProfileRecord, 1)
    if row is None:
        return dict(DEFAULT_COMPANY_PROFILE, updated_at=None)
    return {
        "company_name": row.company_name,
        "tagline": row.tagline,
        "address": row.address,
        "state": row.state,
        "gstin": row.gstin,
        "pan": row.pan,
        "phone": row.phone,
        "email": row.email,
        "updated_at": row.updated_at,
    }


@router.get("/company", response_model=CompanyProfileModel)
def get_company_profile(session: DbSession) -> CompanyProfileModel:
    return CompanyProfileModel(**resolve_company_profile(session))


@router.put("/company", response_model=CompanyProfileModel)
def update_company_profile(
    payload: CompanyProfileUpdateModel,
    session: DbSession,
) -> CompanyProfileModel:
    row = session.get(CompanyProfileRecord, 1)
    if row is None:
        row = CompanyProfileRecord(id=1, company_name=payload.company_name)
        session.add(row)
    row.company_name = payload.company_name
    row.tagline = payload.tagline or ""
    row.address = payload.address
    row.state = payload.state or ""
    row.gstin = payload.gstin
    row.pan = payload.pan or ""
    row.phone = payload.phone or ""
    row.email = payload.email or ""
    session.commit()
    session.refresh(row)
    return CompanyProfileModel(**resolve_company_profile(session))
