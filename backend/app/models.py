from typing import List, Optional, Literal
from pydantic import BaseModel, Field


class SchemeOut(BaseModel):
    id: str
    state: Literal["UP", "MH", "ALL"]
    title_hi: str
    title_en: str
    category: str
    short_desc_hi: str
    eligibility_hi: List[str]
    required_docs_hi: List[str]
    official_url: str
    self_guide_steps_hi: List[str]
    agent_fee_inr: int = 50
    min_age: int = 0
    max_age: int = 120
    max_annual_income: Optional[int] = None
    target_gender: str = "ALL"


class EligibilityRequest(BaseModel):
    state: Literal["UP", "MH"]
    age: int = Field(..., ge=0, le=120)
    annual_income_inr: int = Field(..., ge=0)
    gender: Literal["MALE", "FEMALE", "OTHER"] = "MALE"
    occupation: Literal["FARMER", "STUDENT", "WOMAN_HOMEMAKER", "SENIOR_CITIZEN", "WORKER", "OTHER"] = "OTHER"


class ApplicationCreate(BaseModel):
    scheme_id: str
    citizen_name: str = Field(..., min_length=2, max_length=120)
    citizen_phone: str = Field(..., min_length=10, max_length=15)
    state: Literal["UP", "MH"]
    district: Optional[str] = None
    mode: Literal["SELF_FREE", "AGENT_PAID"]
    notes_hi: Optional[str] = None
    dpdp_consent: bool = Field(..., description="User must consent under DPDP Act")


class ApplicationStatusUpdate(BaseModel):
    status: Literal[
        "SUBMITTED",
        "DOCS_CHECKED",
        "FORM_IN_PROGRESS",
        "OTP_REQUIRED",
        "COMPLETED",
        "REJECTED",
    ]
    message_hi: str
    agent_name: Optional[str] = None


class PaymentConfirmRequest(BaseModel):
    upi_utr: str = Field(..., min_length=6, max_length=40)


class ApplicationLogOut(BaseModel):
    status: str
    message_hi: str
    created_at: str


class DocumentOut(BaseModel):
    id: str
    doc_type: str
    filename: str
    is_receipt: bool
    download_url: str
    created_at: str


class ApplicationOut(BaseModel):
    id: str
    tracking_code: str
    scheme_id: str
    scheme_title_hi: Optional[str] = None
    official_url: Optional[str] = None
    citizen_name: str
    citizen_phone: str
    state: str
    district: Optional[str] = None
    mode: str
    fee_inr: int
    payment_status: str
    upi_utr: Optional[str] = None
    upi_intent_url: Optional[str] = None
    status: str
    notes_hi: Optional[str] = None
    dpdp_consent: bool
    auto_delete_docs_at: Optional[str] = None
    created_at: str
    updated_at: str
    logs: List[ApplicationLogOut] = []
    documents: List[DocumentOut] = []
    receipt: Optional[DocumentOut] = None
