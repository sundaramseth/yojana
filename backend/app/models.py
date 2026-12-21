from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


class ApiErrorDetail(BaseModel):
    code: str
    message: str
    status_code: int
    request_id: str = "-"
    details: Optional[Any] = None


class ApiErrorResponse(BaseModel):
    ok: bool = False
    detail: str
    error: ApiErrorDetail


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
    automation_policy: Literal["PERMITTED_ASSISTED", "GUIDED_MANUAL_ONLY", "BLOCKED"] = "GUIDED_MANUAL_ONLY"
    is_active: bool = True


class EligibilityRequest(BaseModel):
    state: Literal["UP", "MP", "ALL"] = "ALL"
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
    district: Optional[str] = Field(default=None, max_length=100)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Literal["male", "female", "other", "all"] = "all"
    occupation: Optional[str] = Field(default="all", max_length=60)
    annual_income_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    preferred_language: Literal["hi", "en"] = "hi"

    @field_validator("phone")
    @classmethod
    def check_phone(cls, v: str) -> str:
        digits = "".join(ch for ch in v if ch.isdigit())
        if len(digits) < 10:
            raise ValueError("सही 10-अंक का मोबाइल नंबर दर्ज करें।")
        return digits[-10:]


class UserLoginRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=15)
    pin: str = Field(..., min_length=4, max_length=32)


class UserUpdateRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    state_code: Optional[Literal["UP", "MP"]] = None
    district: Optional[str] = Field(default=None, max_length=100)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[Literal["male", "female", "other", "all"]] = None
    occupation: Optional[str] = Field(default=None, max_length=60)
    annual_income_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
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


class ExtractionSummaryOut(BaseModel):
    extraction_id: str
    engine: str
    status: str
    overall_confidence: float = 0.0
    field_count: int = 0
    confirmed_count: int = 0
    needs_review_count: int = 0
    extracted_at: str


class DocumentCategoryOut(BaseModel):
    key: str
    label_hi: str
    label_en: str
    subtypes: List[str] = []
    ocr_supported: bool = True
    sensitive: bool = False
    default_retention_days: int = 180


class FieldCorrectionItem(BaseModel):
    id: str
    field_name: str
    previous_masked: Optional[str] = None
    new_masked: Optional[str] = None
    changed_at: str


class ExtractedFieldOut(BaseModel):
    id: str
    extraction_id: str
    source_document_id: str
    source_filename: str
    field_name: str
    display_value: str
    masked_value: str
    is_sensitive: bool = False
    confidence: float = 0.0
    verification_status: Literal["UNVERIFIED", "USER_CONFIRMED", "USER_CORRECTED"]
    needs_review: bool = True
    corrected_at: Optional[str] = None
    correction_history: List[FieldCorrectionItem] = []


class DocumentExtractionOut(BaseModel):
    extraction_id: str
    document_id: str
    document_filename: str
    document_category: str
    engine: str
    status: str
    overall_confidence: float = 0.0
    warnings: List[str] = []
    extracted_at: str
    confirmed_at: Optional[str] = None
    fields: List[ExtractedFieldOut] = []


class FieldUpdateItem(BaseModel):
    field_name: str = Field(..., min_length=2, max_length=64)
    value: Optional[str] = Field(default=None, max_length=200)
    confirm: bool = True


class ExtractionReviewRequest(BaseModel):
    fields: List[FieldUpdateItem] = Field(default_factory=list, max_length=40)
    confirm_all: bool = False


class RetentionUpdateRequest(BaseModel):
    retention_days: int = Field(..., ge=1, le=3650)


class VerifiedProfileFieldOut(BaseModel):
    field_name: str
    display_value: str
    masked_value: str
    is_sensitive: bool = False
    verification_status: str
    confidence: float = 0.0
    source_document_id: str
    source_filename: str
    source_category: str
    updated_at: str


class VaultDocOut(BaseModel):
    id: str
    doc_type: str
    category: str = "other"
    filename: str
    content_type: str
    file_size_kb: int
    is_encrypted: bool = False
    upload_status: str = "READY"
    retention_days: int = 180
    ocr_consent: bool = False
    sha256_prefix: Optional[str] = None
    expires_at: Optional[str] = None
    signed_url: str
    extraction_summary: Optional[ExtractionSummaryOut] = None
    created_at: str


class AttachVaultDocRequest(BaseModel):
    vault_doc_id: str = Field(..., min_length=8, max_length=64)


# ================= CONSENT MODELS (DPDP) =================
ConsentPurpose = Literal[
    "APPLICATION_STORAGE",
    "VAULT_STORAGE",
    "AI_DOCUMENT_CHECK",
    "AI_OCR",
    "BROWSER_AUTOMATION",
]


class ConsentCreateRequest(BaseModel):
    purpose: ConsentPurpose
    granted: bool
    tracking_code: Optional[str] = Field(default=None, max_length=32)
    policy_version: str = Field(default="v1.0", max_length=16)


class ConsentOut(BaseModel):
    id: str
    user_id: Optional[str] = None
    tracking_code: Optional[str] = None
    purpose: str
    policy_version: str
    granted: bool
    created_at: str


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
    tracking_code: str = Field(..., min_length=4, max_length=32)
    razorpay_order_id: str = Field(..., min_length=4, max_length=64)
    razorpay_payment_id: str = Field(..., min_length=4, max_length=64)
    razorpay_signature: str = Field(..., min_length=16, max_length=256)


# ================= AI ASSISTANT MODELS =================
class AiPrepareFormRequest(BaseModel):
    scheme_id: str = Field(..., min_length=2, max_length=64)
    tracking_code: Optional[str] = Field(default=None, max_length=32)
    citizen_name: Optional[str] = Field(default=None, max_length=120)
    citizen_phone: Optional[str] = Field(default=None, max_length=15)
    state_code: Optional[Literal["UP", "MP", "ALL"]] = None
    district: Optional[str] = Field(default=None, max_length=100)
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[Literal["male", "female", "other", "all"]] = None
    annual_income_inr: Optional[int] = Field(default=None, ge=0, le=100_000_000)
    occupation: Optional[str] = Field(default=None, max_length=60)
    lang: Literal["hi", "en"] = "hi"


class AiChatRequest(BaseModel):
    scheme_id: str = Field(..., min_length=2, max_length=64)
    message: str = Field(..., min_length=1, max_length=1000)
    missing_docs: List[str] = Field(default_factory=list, max_length=20)
    profile: Dict[str, Any] = Field(default_factory=dict)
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
    scheme_id: str = Field(..., min_length=2, max_length=64)
    citizen_name: str = Field(..., min_length=2, max_length=120)
    citizen_phone: str = Field(..., min_length=10, max_length=15)
    state_code: Literal["UP", "MP", "ALL"] = "UP"
    district: Optional[str] = Field(default=None, max_length=100)
    mode: Literal["SELF_FREE", "AGENT_PAID"]
    application_channel: Literal["GUIDED_MANUAL", "CLOUD_ASSISTED"] = "GUIDED_MANUAL"
    notes_hi: Optional[str] = Field(default=None, max_length=1000)
    dpdp_consent: bool = Field(..., description="User must consent under DPDP Act")

    @field_validator("citizen_phone")
    @classmethod
    def check_citizen_phone(cls, v: str) -> str:
        digits = "".join(ch for ch in v if ch.isdigit())
        if len(digits) < 10:
            raise ValueError("सही 10-अंक का मोबाइल नंबर दर्ज करें।")
        return digits[-10:]


class CitizenLookupRequest(BaseModel):
    phone: str = Field(..., min_length=10, max_length=15)
    tracking_code: str = Field(..., min_length=4, max_length=32)


class CitizenOrderSummary(BaseModel):
    tracking_code: str
    scheme_id: str
    scheme_name_hi: Optional[str] = None
    scheme_name_en: Optional[str] = None
    status: str
    workflow_status: str = "DRAFT"
    mode: str
    payment_status: str
    refund_status: str = "NONE"
    portal_reference_no: Optional[str] = None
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
    message_hi: str = Field(..., min_length=1, max_length=500)


class VerifyPaymentRequest(BaseModel):
    verified: bool = True
    note_hi: Optional[str] = Field(default=None, max_length=500)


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
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)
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
    is_encrypted: bool = False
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
    user_id: Optional[str] = None
    citizen_name: str
    citizen_phone: str
    state_code: str
    district: Optional[str] = None
    mode: str
    application_channel: str = "GUIDED_MANUAL"
    fee_inr: int
    payment_status: str
    upi_utr: Optional[str] = None
    upi_intent_url: Optional[str] = None
    status: str
    workflow_status: str = "DRAFT"
    refund_status: str = "NONE"
    portal_confirmed: bool = False
    pending_actions: List[Dict[str, str]] = []
    assigned_agent_id: Optional[str] = None
    notes_hi: Optional[str] = None
    portal_reference_no: Optional[str] = None
    dpdp_consent: bool
    expires_at: Optional[str] = None
    created_at: str
    updated_at: str
    logs: List[OrderLogOut] = []
    documents: List[DocumentOut] = []
    receipt: Optional[DocumentOut] = None
    duplicate_reused: bool = False
    order_token: Optional[str] = None
