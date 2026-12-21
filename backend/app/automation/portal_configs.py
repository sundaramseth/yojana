"""Portal-specific declarative configuration registry (Phase 6).

Policy rule:
- Do NOT attempt to automate every government portal immediately.
- Start with ONE explicitly selected real portal candidate (`up-vridhavastha-pension`
  on sspy-up.gov.in), kept strictly in `GUIDED_MANUAL_ONLY` until live portal
  permission is explicitly confirmed, PLUS the `mock-gov-portal` test target
  (`MOCK_TEST_PERMITTED`) covering all HTML form control types.
"""

from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

PortalPolicy = Literal[
    "MOCK_TEST_PERMITTED",
    "GUIDED_MANUAL_ONLY",
    "PERMITTED_ASSISTED",
    "BLOCKED",
]


class PortalFieldRule(BaseModel):
    canonical_key: str
    control_type: Literal["text", "select", "radio", "checkbox", "date", "file", "textarea"] = "text"
    selector_hints: List[str] = Field(default_factory=list)
    label_hints: List[str] = Field(default_factory=list)
    required: bool = False
    sensitive: bool = False
    date_format: Optional[str] = None  # e.g. "%Y-%m-%d" or "%d/%m/%Y"
    accepted_doc_categories: List[str] = Field(default_factory=list)


class PortalStepConfig(BaseModel):
    step_number: int
    title_en: str
    title_hi: str
    next_button_hints: List[str] = Field(default_factory=list)
    fields: List[PortalFieldRule] = Field(default_factory=list)


class PortalConfig(BaseModel):
    portal_id: str
    scheme_id: str
    name_en: str
    name_hi: str
    official_url: str
    automation_policy: PortalPolicy = "GUIDED_MANUAL_ONLY"
    permitted_for_testing: bool = False
    selected_pilot_portal: bool = False
    default_date_format: str = "%Y-%m-%d"
    max_upload_mb: float = 2.0
    allowed_upload_mimes: List[str] = Field(default_factory=lambda: ["application/pdf", "image/jpeg", "image/png"])
    selection_note: str = ""
    steps: List[PortalStepConfig] = Field(default_factory=list)
    manual_steps_en: List[str] = Field(default_factory=list)
    manual_steps_hi: List[str] = Field(default_factory=list)


PORTAL_REGISTRY: Dict[str, PortalConfig] = {
    "mock-gov-portal": PortalConfig(
        portal_id="mock-gov-portal",
        scheme_id="up-vridhavastha-pension",
        name_en="Mock Government Scheme Portal (Phase 6 Test Harness)",
        name_hi="मॉक सरकारी योजना पोर्टल (फेज 6 परीक्षण)",
        official_url="http://127.0.0.1",
        automation_policy="MOCK_TEST_PERMITTED",
        permitted_for_testing=True,
        selected_pilot_portal=False,
        default_date_format="%Y-%m-%d",
        max_upload_mb=2.0,
        selection_note="Local mock portal used to verify all form types (text, dropdown, radio, checkbox, date, file upload, multi-step, validation, OTP/CAPTCHA, fallback) before any real portal automation.",
        steps=[
            PortalStepConfig(
                step_number=1,
                title_en="Personal & Address Details",
                title_hi="व्यक्तिगत व पता विवरण",
                next_button_hints=["Next Step", "Continue"],
                fields=[
                    PortalFieldRule(canonical_key="full_name", control_type="text", selector_hints=["#full_name"], required=True),
                    PortalFieldRule(canonical_key="date_of_birth", control_type="date", selector_hints=["#dob"], date_format="%Y-%m-%d", required=True),
                    PortalFieldRule(canonical_key="mobile", control_type="text", selector_hints=["#mobile"], required=True),
                    PortalFieldRule(canonical_key="state", control_type="select", selector_hints=["#state"], required=True),
                    PortalFieldRule(canonical_key="district", control_type="select", selector_hints=["#district"], required=True),
                    PortalFieldRule(canonical_key="address", control_type="textarea", selector_hints=["#address"], required=True),
                    PortalFieldRule(canonical_key="pin_code", control_type="text", selector_hints=["#pin_code"], required=True),
                    PortalFieldRule(canonical_key="gender", control_type="radio", selector_hints=['input[name="gender"]'], required=True),
                    PortalFieldRule(canonical_key="declaration_consent", control_type="checkbox", selector_hints=["#agree_terms"], required=True),
                ],
            ),
            PortalStepConfig(
                step_number=2,
                title_en="Income & Document Upload",
                title_hi="आय व दस्तावेज़ अपलोड",
                next_button_hints=["Proceed to Review", "Next"],
                fields=[
                    PortalFieldRule(canonical_key="annual_income_inr", control_type="text", selector_hints=["#annual_income"], required=True),
                    PortalFieldRule(canonical_key="caste_category", control_type="select", selector_hints=["#category"], required=True),
                    PortalFieldRule(
                        canonical_key="income_certificate_file",
                        control_type="file",
                        selector_hints=["#income_cert"],
                        accepted_doc_categories=["income_certificate"],
                        required=True,
                    ),
                ],
            ),
            PortalStepConfig(
                step_number=3,
                title_en="Review & Explicit Final Submission",
                title_hi="समीक्षा व अंतिम सबमिशन",
                fields=[],
            ),
        ],
        manual_steps_en=[
            "Verify every personal, address, and income field against your official documents.",
            "Upload Income Certificate (PDF/JPG/PNG under 2 MB).",
            "Enter OTP and CAPTCHA directly and submit only after reviewing the summary.",
        ],
        manual_steps_hi=[
            "अपने सभी व्यक्तिगत, पता व आय विवरण का दस्तावेज़ों से मिलान करें।",
            "आय प्रमाण पत्र (PDF/JPG/PNG, 2 MB से कम) अपलोड करें।",
            "OTP और CAPTCHA सीधे दर्ज करें और अंतिम समीक्षा के बाद ही सबमिट करें।",
        ],
    ),
    "up-vridhavastha-pension": PortalConfig(
        portal_id="up-vridhavastha-pension",
        scheme_id="up-vridhavastha-pension",
        name_en="UP Old Age Pension (SSPY UP) — Selected Pilot Portal",
        name_hi="यूपी वृद्धावस्था पेंशन (SSPY UP) — चयनित पायलट पोर्टल",
        official_url="https://sspy-up.gov.in/",
        automation_policy="GUIDED_MANUAL_ONLY",
        permitted_for_testing=False,
        selected_pilot_portal=True,
        default_date_format="%d/%m/%Y",
        max_upload_mb=0.5,
        allowed_upload_mimes=["application/pdf", "image/jpeg"],
        selection_note=(
            "Explicitly selected as the single pilot real-portal configuration. Kept safely in "
            "GUIDED_MANUAL_ONLY until explicit portal terms/permission review confirms automated "
            "assisted access is allowed. Zero circumvention of OTP, CAPTCHA, or portal rules."
        ),
        steps=[
            PortalStepConfig(
                step_number=1,
                title_en="District & Personal Details",
                title_hi="जनपद व व्यक्तिगत विवरण",
                fields=[
                    PortalFieldRule(canonical_key="district", control_type="select", label_hints=["District", "जनपद"], required=True),
                    PortalFieldRule(canonical_key="full_name", control_type="text", label_hints=["Applicant Name", "आवेदक का नाम"], required=True),
                    PortalFieldRule(canonical_key="gender", control_type="select", label_hints=["Gender", "लिंग"], required=True),
                    PortalFieldRule(canonical_key="date_of_birth", control_type="date", label_hints=["Date of Birth", "जन्म तिथि"], date_format="%d/%m/%Y", required=True),
                    PortalFieldRule(canonical_key="mobile", control_type="text", label_hints=["Mobile Number", "मोबाइल नंबर"], required=True),
                    PortalFieldRule(canonical_key="address", control_type="textarea", label_hints=["Address", "पूरा पता"], required=True),
                ],
            ),
            PortalStepConfig(
                step_number=2,
                title_en="Bank & Income Details",
                title_hi="बैंक व आय विवरण",
                fields=[
                    PortalFieldRule(canonical_key="ifsc_code", control_type="text", label_hints=["IFSC", "आईएफएससी"], required=True),
                    PortalFieldRule(canonical_key="account_masked", control_type="text", label_hints=["Account Number", "खाता संख्या"], sensitive=True, required=True),
                    PortalFieldRule(canonical_key="annual_income_inr", control_type="text", label_hints=["Annual Income", "वार्षिक आय"], required=True),
                    PortalFieldRule(canonical_key="income_certificate_file", control_type="file", label_hints=["Income Certificate", "आय प्रमाण पत्र"], accepted_doc_categories=["income_certificate"], required=True),
                    PortalFieldRule(canonical_key="aadhaar_card_file", control_type="file", label_hints=["Photo", "रंगीन फोटो"], accepted_doc_categories=["photograph"], required=True),
                ],
            ),
        ],
        manual_steps_en=[
            "Open the official portal https://sspy-up.gov.in/ directly in your browser.",
            "Select 'Old Age Pension' (वृद्धावस्था पेंशन) -> 'Online Application'.",
            "Fill district, name, date of birth, mobile number, and full address exactly as on Aadhaar.",
            "Enter bank IFSC, account number, and Income Certificate details.",
            "Upload your photograph and age/income proof documents within portal size limits.",
            "Complete Aadhaar e-KYC / OTP and CAPTCHA yourself, review carefully, and submit.",
        ],
        manual_steps_hi=[
            "अपने ब्राउज़र में आधिकारिक पोर्टल https://sspy-up.gov.in/ खोलें।",
            "'वृद्धावस्था पेंशन' -> 'ऑनलाइन आवेदन करें' चुनें।",
            "जनपद, नाम, जन्म तिथि, मोबाइल नंबर और पता आधार के अनुसार सही-सही भरें।",
            "बैंक IFSC, खाता संख्या और आय प्रमाण पत्र विवरण दर्ज करें।",
            "निर्धारित साइज सीमा में अपनी फोटो और आयु/आय प्रमाण पत्र अपलोड करें।",
            "आधार e-KYC / OTP और CAPTCHA स्वयं पूरा करें, जाँचें और अंतिम सबमिट करें।",
        ],
    ),
}


def list_portals() -> List[PortalConfig]:
    return list(PORTAL_REGISTRY.values())


def get_portal_config(portal_id: Optional[str]) -> Optional[PortalConfig]:
    if not portal_id:
        return None
    return PORTAL_REGISTRY.get(portal_id.strip().lower())


def get_portal_for_scheme(scheme_id: str) -> Optional[PortalConfig]:
    cfg = PORTAL_REGISTRY.get((scheme_id or "").strip().lower())
    if cfg:
        return cfg
    return None
