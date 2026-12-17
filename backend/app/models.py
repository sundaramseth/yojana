from typing import Any, Dict, List, Optional, Literal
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


# ================= USER PROFILE & VAULT MODELS =================
class UserRegisterRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=15)
    name: str = Field(..., min_length=2, max_length=100)
    pin: str = Field(..., min_length=4, max_length=32)
    state_code: Literal["UP", "MP"] = "UP"
    district: Optional[str] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Literal["male", "female", "other", "all"] = "all"
    occupation: Optional[str] = "all"
    annual_income_inr: Optional[int] = Field(default=None, ge=0)
    preferred_language: Literal["hi", "en"] = "hi"


class UserLoginRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=15)
    pin: str = Field(..., min_length=4, max_length=32)


class UserUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    state_code: Optional[Literal["UP", "MP"]] = None
    district: Optional[str] = None
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[Literal["male", "female", "other", "all"]] = None
    occupation: Optional[str] = None
    annual_income_inr: Optional[int] = Field(default=None, ge=0)
    preferred_language: Optional[Literal["hi", "en"]] = None


class UserOut(BaseModel):
    id: str
    phone: str
    name: str
    state_code: str
    district: Optional[str] = None
    age: Optional[int] = None
    gender: str = "all"
    occupation: Optional[str] = "all"
    annual_income_inr: Optional[int] = None
    preferred_language: str = "hi"
    created_at: str
    updated_at: Optional[str] = None


class UserStatsOut(BaseModel):
    total_orders: int = 0
    manual_count: int = 0
    ai_assisted_count: int = 0
    completed_count: int = 0
    paid_total_inr: int = 0


class UserAuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    stats: UserStatsOut


class UserMeResponse(BaseModel):
    user: UserOut
    stats: UserStatsOut


class VaultDocOut(BaseModel):
    id: str
    doc_type: str
    filename: str
    content_type: str
    file_size_kb: int
    signed_url: str
    created_at: str


class AttachVaultDocRequest(BaseModel):
    vault_doc_id: str


# ================= PAYMENT MODELS =================
class PaymentConfigOut(BaseModel):
    razorpay_enabled: bool
    razorpay_key_id: Optional[str] = None
    upi_id: str
    merchant_name: str
    merchant_qr_url: Optional[str] = None
    fee_inr: int


class RazorpayOrderOut(BaseModel):
    order_id: str
    amount_paise: int
    currency: str = "INR"
    key_id: str
    tracking_code: str


class RazorpayVerifyRequest(BaseModel):
    tracking_code: str
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


# ================= AI ASSISTANT MODELS =================
class AiPrepareFormRequest(BaseModel):
    scheme_id: str
    tracking_code: Optional[str] = None
    citizen_name: Optional[str] = None
    citizen_phone: Optional[str] = None
    state_code: Optional[str] = None
    district: Optional[str] = None
    age: Optional[int] = None
    gender: Optional[str] = None
    annual_income_inr: Optional[int] = None
    occupation: Optional[str] = None
    lang: Literal["hi", "en"] = "hi"


class AiPreparedField(BaseModel):
    label: str
    value: str
    hint: str


class AiPrepareFormResponse(BaseModel):
    scheme_id: str
    scheme_name: str
    official_url: str
    prepared_fields: List[AiPreparedField]
    document_checklist: List[str]
    guided_steps: List[str]
    voice_script_hi: str
    captcha_otp_note_hi: str
    captcha_otp_note_en: str
    powered_by: str


# ================= ORDER & ADMIN MODELS =================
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
    upi_utr: str = Field(..., min_length=12, max_length=12, description="Exact 12-digit numeric UPI UTR/RRN")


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
    duplicate_reused: bool = False
