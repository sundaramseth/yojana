from typing import List, Optional, Literal, Dict, Any
from pydantic import BaseModel, Field


class SchemeOut(BaseModel):
    id: str
    state_code: Literal["UP", "MP", "ALL"]
    category: str
    name_en: str
    name_hi: str
    benefit_en: str
    benefit_hi: str
    description_en: str
    description_hi: str
    official_url: str
    eligibility_rules: Dict[str, Any] = {}
    eligibility_text_hi: str
    eligibility_text_en: str
    required_documents: List[str] = []
    self_fill_steps_hi: List[str] = []
    agent_fee_inr: int = 50
    is_active: bool = True


class EligibilityRequest(BaseModel):
    state: Literal["UP", "MP"]
    age: int = Field(..., ge=0, le=120)
    annual_income_inr: int = Field(..., ge=0)
    gender: Literal["male", "female", "other", "all"] = "all"
    occupation: Optional[str] = None
    category: Optional[str] = None


class OrderCreate(BaseModel):
    scheme_id: str
    citizen_name: str = Field(..., min_length=2, max_length=120)
    citizen_phone: str = Field(..., min_length=10, max_length=15)
    state_code: Literal["UP", "MP", "ALL"] = "UP"
    district: Optional[str] = None
    mode: Literal["SELF_FREE", "AGENT_PAID"]
    notes_hi: Optional[str] = None
    dpdp_consent: bool = Field(..., description="User must consent under DPDP Act")


class CitizenLookupRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=15)
    tracking_code: str = Field(..., min_length=4, max_length=32)


class CitizenOrderSummary(BaseModel):
    tracking_code: str
    scheme_id: str
    scheme_name_hi: Optional[str] = None
    scheme_name_en: Optional[str] = None
    status: str
    mode: str
    payment_status: str
    created_at: str


class PaymentConfirmRequest(BaseModel):
    upi_utr: str = Field(..., min_length=6, max_length=40)


class OrderStatusUpdate(BaseModel):
    status: Literal[
        "SUBMITTED",
        "DOCS_CHECKED",
        "FILLING",
        "OTP_REQUIRED",
        "COMPLETED",
        "REJECTED",
    ]
    message_hi: str


class VerifyPaymentRequest(BaseModel):
    verified: bool = True
    note_hi: Optional[str] = None


class OtpRequestResponse(BaseModel):
    tracking_code: str
    status: str
    whatsapp_url: str
    message_hi: str


class AgentLoginRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=15)
    password: str = Field(..., min_length=4, max_length=128)


class AgentCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    phone: str = Field(..., min_length=10, max_length=15)
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)
    role: Literal["admin", "agent"] = "agent"
    state_scope: Literal["UP", "MP", "ALL"] = "ALL"
    is_active: bool = True


class AgentOut(BaseModel):
    id: str
    name: str
    phone: str
    role: str
    state_scope: str
    is_active: bool
    created_at: str


class AgentLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    agent: AgentOut


class OrderLogOut(BaseModel):
    status: str
    message_hi: str
    created_at: str


class DocumentOut(BaseModel):
    id: str
    doc_type: str
    filename: str
    is_receipt: bool
    signed_url: str
    expires_at: Optional[str] = None
    created_at: str


class OrderOut(BaseModel):
    id: str
    tracking_code: str
    scheme_id: str
    scheme_name_hi: Optional[str] = None
    scheme_name_en: Optional[str] = None
    official_url: Optional[str] = None
    citizen_name: str
    citizen_phone: str
    state_code: str
    district: Optional[str] = None
    mode: str
    fee_inr: int
    payment_status: str
    upi_utr: Optional[str] = None
    upi_intent_url: Optional[str] = None
    status: str
    assigned_agent_id: Optional[str] = None
    notes_hi: Optional[str] = None
    dpdp_consent: bool
    expires_at: Optional[str] = None
    created_at: str
    updated_at: str
    logs: List[OrderLogOut] = []
    documents: List[DocumentOut] = []
    receipt: Optional[DocumentOut] = None
