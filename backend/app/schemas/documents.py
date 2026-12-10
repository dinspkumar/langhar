"""Pydantic schemas for company billing profile and PDF document generation."""

import re
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field, model_validator

_GSTIN_PATTERN = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]$")
_PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
_EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

DEFAULT_COMPANY_PROFILE = {
    "company_name": "Sri Lakshmi Modern Rice Mill",
    "tagline": "",
    "address": "878, MGR Road, Rattinamangalam, Arni - 632301",
    "state": "",
    "gstin": "33AEWFS6320P1Z9",
    "pan": "",
    "phone": "+91 98947 04173",
    "email": "langhar@gmail.com",
}


class CompanyProfileModel(BaseModel):
    company_name: str = Field(DEFAULT_COMPANY_PROFILE["company_name"])
    tagline: Optional[str] = Field(DEFAULT_COMPANY_PROFILE["tagline"])
    address: str = Field(DEFAULT_COMPANY_PROFILE["address"])
    state: Optional[str] = Field(DEFAULT_COMPANY_PROFILE["state"])
    gstin: str = Field(DEFAULT_COMPANY_PROFILE["gstin"])
    pan: Optional[str] = Field(DEFAULT_COMPANY_PROFILE["pan"])
    phone: Optional[str] = Field(DEFAULT_COMPANY_PROFILE["phone"])
    email: Optional[str] = Field(DEFAULT_COMPANY_PROFILE["email"])
    updated_at: Optional[datetime] = None


class CompanyProfileUpdateModel(BaseModel):
    company_name: str = Field(...)
    tagline: Optional[str] = ""
    address: str = Field(...)
    state: Optional[str] = ""
    gstin: str = Field("")
    pan: Optional[str] = ""
    phone: Optional[str] = ""
    email: Optional[str] = ""

    @model_validator(mode="after")
    def _normalize_and_validate_fields(self) -> "CompanyProfileUpdateModel":
        company_name = (self.company_name or "").strip()
        if not company_name:
            raise ValueError("company_name must not be empty")
        if len(company_name) > 200:
            raise ValueError("company_name must be 200 characters or fewer")
        self.company_name = company_name

        address = (self.address or "").strip()
        if not address:
            raise ValueError("address must not be empty")
        self.address = address

        gstin = re.sub(r"\s+", "", self.gstin or "").upper()
        if gstin and not _GSTIN_PATTERN.fullmatch(gstin):
            raise ValueError(
                "gstin must be empty or a valid 15-character GSTIN such as 33AEWFS6320P1Z9"
            )
        pan = re.sub(r"\s+", "", self.pan or "").upper()
        if pan and not _PAN_PATTERN.fullmatch(pan):
            raise ValueError(
                "pan must be empty or a valid 10-character PAN such as AEWFS6320P"
            )
        email = (self.email or "").strip()
        if email and not _EMAIL_PATTERN.fullmatch(email):
            raise ValueError("email must be empty or a valid email address")

        self.gstin = gstin
        self.pan = pan
        self.email = email
        self.tagline = (self.tagline or "").strip()
        self.state = (self.state or "").strip()
        self.phone = (self.phone or "").strip()
        return self


class SaleItemModel(BaseModel):
    name: str = Field(...)
    quantity: float = Field(0)
    rate: float = Field(0)
    amount: float = Field(0)
    unit: Optional[str] = None
    billed_qty: Optional[str] = None


class SaleRecordModel(BaseModel):
    voucherNumber: str = Field("N/A")
    voucherType: Optional[str] = None
    dateISO: str = Field(...)
    partyName: str = Field(...)
    partyState: Optional[str] = None
    partyGstin: Optional[str] = None
    narration: Optional[str] = None
    truckNumber: Optional[str] = None
    items: List[SaleItemModel] = Field(default_factory=list)
    totalAmount: float = Field(0)
    totalGst: Optional[float] = None
    reference: Optional[str] = None
    invoiceNumber: Optional[str] = None
