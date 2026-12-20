"""Normalized structured field extraction from in-memory OCR text.

Privacy rule: Raw OCR text is processed purely in memory and NEVER returned,
persisted, or logged. Sensitive IDs (Aadhaar, PAN, bank account) are masked
immediately upon detection.
"""

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from .pii_masking import (
    is_sensitive_field,
    is_valid_aadhaar_verhoeff,
    mask_aadhaar,
    mask_bank_account,
    mask_pan,
)

INDIAN_STATES = [
    "Uttar Pradesh", "Madhya Pradesh", "Maharashtra", "Bihar", "Rajasthan",
    "Gujarat", "Karnataka", "Tamil Nadu", "West Bengal", "Telangana",
    "Andhra Pradesh", "Kerala", "Punjab", "Haryana", "Jharkhand",
    "Chhattisgarh", "Odisha", "Assam", "Uttarakhand", "Himachal Pradesh",
    "Goa", "Tripura", "Meghalaya", "Manipur", "Nagaland", "Mizoram",
    "Arunachal Pradesh", "Sikkim", "Delhi", "Jammu and Kashmir", "Ladakh",
    "Chandigarh", "Puducherry",
]

_STATE_ALIASES = {
    "उत्तर प्रदेश": "Uttar Pradesh",
    "मध्य प्रदेश": "Madhya Pradesh",
    "महाराष्ट्र": "Maharashtra",
    "बिहार": "Bihar",
    "राजस्थान": "Rajasthan",
    "नई दिल्ली": "Delhi",
    "दिल्ली": "Delhi",
}

_DATE_RE = re.compile(r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4})\b")
_PIN_RE = re.compile(r"(?<!\d)([1-9]\d{5})(?!\d)")
_AADHAAR_RE = re.compile(r"(?<!\d)([2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4})(?!\d)")
_PAN_RE = re.compile(r"\b([A-Z]{5}\d{4}[A-Z])\b")
_IFSC_RE = re.compile(r"\b([A-Z]{4}0[A-Z0-9]{6})\b")

# Labels that indicate a noisy/non-name line
_NON_NAME_WORDS = (
    "government", "india", "uidai", "income tax", "department", "unique",
    "identification", "authority", "certificate", "republic", "dob", "date",
    "birth", "father", "address", "valid", "issue", "expiry", "male", "female",
    "permanent", "account", "number", "card", "passbook", "भारत", "सरकार",
)


@dataclass
class ExtractedFieldCandidate:
    field_name: str
    value: str
    masked_value: str
    is_sensitive: bool
    confidence: float
    needs_review: bool


def _clamp(val: float) -> float:
    return round(max(0.05, min(0.99, val)), 2)


def _norm_date(raw: str) -> str:
    return re.sub(r"[.\-]", "/", raw.strip())


def _clean_val(raw: str, max_len: int = 200) -> str:
    return re.sub(r"\s+", " ", (raw or "").strip(" :;,-|\t")).strip()[:max_len]


def _add_candidate(
    out: Dict[str, ExtractedFieldCandidate],
    field_name: str,
    value: str,
    confidence: float,
    force_review: bool = False,
) -> None:
    val = _clean_val(value)
    if not val:
        return
    sens = is_sensitive_field(field_name)
    masked = val
    if field_name == "aadhaar_masked":
        masked = mask_aadhaar(val)
        val = masked  # Never retain full 12-digit Aadhaar in extraction store!
    elif field_name == "pan_masked":
        masked = mask_pan(val)
    elif field_name == "account_masked":
        masked = mask_bank_account(val)

    conf = _clamp(confidence)
    needs_rev = force_review or sens or conf < 0.75
    existing = out.get(field_name)
    if existing is None or conf > existing.confidence:
        out[field_name] = ExtractedFieldCandidate(
            field_name=field_name,
            value=val,
            masked_value=masked,
            is_sensitive=sens,
            confidence=conf,
            needs_review=needs_rev,
        )


def _extract_after_label(text: str, patterns: List[str], max_len: int = 120) -> Optional[str]:
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE | re.MULTILINE)
        if m:
            val = _clean_val(m.group(1), max_len=max_len)
            if val:
                return val
    return None


def extract_structured_fields(
    raw_text: str,
    category: str,
    base_confidence: float = 0.75,
) -> List[ExtractedFieldCandidate]:
    """Extract normalized structured fields from raw OCR text without inventing absent values."""
    text = (raw_text or "").replace("\r", "\n")
    if not text.strip():
        return []

    out: Dict[str, ExtractedFieldCandidate] = {}
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    base = max(0.30, min(0.95, float(base_confidence or 0.75)))

    # ---- Full Name ----
    name_val = _extract_after_label(
        text,
        [
            r"(?:applicant\s*name|full\s*name|holder\s*name|account\s*holder|student\s*name|name)\s*[:\-]\s*([A-Za-z][A-Za-z .]{2,60})",
            r"(?:नाम|आवेदक\s*का\s*नाम)\s*[:\-]\s*([^\n\d]{2,60})",
        ],
        max_len=80,
    )
    if not name_val and category in ("aadhaar_card", "pan_card"):
        # Fallback heuristic: first clean title-case alphabetic line not matching boilerplate
        for ln in lines[:8]:
            low = ln.lower()
            if any(w in low for w in _NON_NAME_WORDS):
                continue
            if re.fullmatch(r"[A-Za-z][A-Za-z .]{3,50}", ln):
                name_val = ln
                break
        if name_val:
            _add_candidate(out, "full_name", name_val, base * 0.80, force_review=True)
    elif name_val:
        _add_candidate(out, "full_name", name_val, base * 0.96)

    # ---- Date of Birth ----
    dob_raw = _extract_after_label(
        text,
        [
            r"(?:d\.?o\.?b\.?|date\s*of\s*birth|birth\s*date|जन्म\s*तिथि)\s*[:\-]?\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4})",
        ],
        max_len=20,
    )
    if dob_raw:
        _add_candidate(out, "date_of_birth", _norm_date(dob_raw), base * 0.98)

    # ---- Gender ----
    if re.search(r"\b(?:female|महिला|स्त्री)\b", text, re.IGNORECASE):
        _add_candidate(out, "gender", "Female", base * 0.95)
    elif re.search(r"\b(?:male|पुरुष)\b", text, re.IGNORECASE):
        _add_candidate(out, "gender", "Male", base * 0.95)
    elif re.search(r"\b(?:transgender|other|अन्य)\b", text, re.IGNORECASE):
        _add_candidate(out, "gender", "Other", base * 0.85)

    # ---- Issue Date & Expiry Date ----
    issue_raw = _extract_after_label(
        text,
        [
            r"(?:issue\s*date|date\s*of\s*issue|issued\s*on|जारी\s*दिनांक|जारी\s*तिथि)\s*[:\-]?\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4})",
        ],
        max_len=20,
    )
    if issue_raw:
        _add_candidate(out, "issue_date", _norm_date(issue_raw), base * 0.95)

    expiry_raw = _extract_after_label(
        text,
        [
            r"(?:expiry\s*date|valid\s*(?:upto|up\s*to|till|until)|validity|वैधता|समाप्ति\s*तिथि)\s*[:\-]?\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4})",
        ],
        max_len=20,
    )
    if expiry_raw:
        _add_candidate(out, "expiry_date", _norm_date(expiry_raw), base * 0.94)

    # ---- Certificate Number ----
    cert_no = _extract_after_label(
        text,
        [
            r"(?:certificate\s*(?:no\.?|number)|cert\.?\s*no\.?|application\s*no\.?|प्रमाण\s*पत्र\s*(?:संख्या|क्र\.?))\s*[:\-]?\s*([A-Z0-9/\-]{4,32})",
        ],
        max_len=36,
    )
    if cert_no:
        _add_candidate(out, "certificate_number", cert_no, base * 0.93)

    # ---- Ration Card Number ----
    ration_no = _extract_after_label(
        text,
        [
            r"(?:ration\s*card\s*(?:no\.?|number)|card\s*no\.?|राशन\s*कार्ड\s*संख्या)\s*[:\-]?\s*([A-Z0-9\-]{6,24})",
        ],
        max_len=28,
    )
    if ration_no and category in ("ration_card", "other"):
        _add_candidate(out, "ration_card_number", ration_no, base * 0.92)

    # ---- Annual Income ----
    income_raw = _extract_after_label(
        text,
        [
            r"(?:annual\s*income|family\s*income|total\s*income|वार्षिक\s*आय)\s*[:\-]?\s*(?:rs\.?|inr|₹)?\s*([\d,]{3,10})",
        ],
        max_len=20,
    )
    if income_raw:
        cleaned_inc = income_raw.replace(",", "")
        if cleaned_inc.isdigit():
            _add_candidate(out, "annual_income_inr", cleaned_inc, base * 0.94)

    # ---- Caste Category ----
    caste_raw = _extract_after_label(
        text,
        [
            r"(?:caste|category|जाति)\s*[:\-]\s*([A-Za-zअ-ह ()/\-]{2,32})",
        ],
        max_len=32,
    )
    if caste_raw and category in ("caste_certificate", "educational_certificate", "other"):
        _add_candidate(out, "caste_category", caste_raw, base * 0.88)

    # ---- Address ----
    addr_val = _extract_after_label(
        text,
        [
            r"(?:address|पता)\s*[:\-]\s*([^\n]{6,140}(?:\n[^\n]{3,80})?)",
        ],
        max_len=200,
    )
    if addr_val:
        # Trim trailing label lines if captured across newline
        addr_val = re.split(r"\b(?:issue\s*date|expiry|valid\s*upto|cert|ifsc|account|pan)\b", addr_val, flags=re.I)[0]
        _add_candidate(out, "address", addr_val, base * 0.88)

    # ---- District ----
    dist_val = _extract_after_label(
        text,
        [
            r"(?:district|dist\.?|जिला)\s*[:\-]\s*([A-Za-zअ-ह ]{2,40})",
        ],
        max_len=40,
    )
    if dist_val:
        _add_candidate(out, "district", dist_val, base * 0.92)

    # ---- State ----
    detected_state: Optional[str] = None
    explicit_state = _extract_after_label(
        text,
        [r"(?:state|राज्य)\s*[:\-]\s*([A-Za-zअ-ह ]{2,40})"],
        max_len=40,
    )
    if explicit_state:
        low_es = explicit_state.lower()
        for st in INDIAN_STATES:
            if st.lower() in low_es:
                detected_state = st
                break
        if not detected_state:
            for hi_name, en_name in _STATE_ALIASES.items():
                if hi_name in explicit_state:
                    detected_state = en_name
                    break
        if not detected_state:
            detected_state = explicit_state
    else:
        for st in INDIAN_STATES:
            if re.search(rf"\b{re.escape(st)}\b", text, re.IGNORECASE):
                detected_state = st
                break
        if not detected_state:
            for hi_name, en_name in _STATE_ALIASES.items():
                if hi_name in text:
                    detected_state = en_name
                    break
    if detected_state:
        _add_candidate(out, "state", detected_state, base * 0.94)

    # ---- PIN Code ----
    pin_match = re.search(r"(?:pin(?:\s*code)?|pincode|पिन(?:\s*कोड)?)\s*[:\-]?\s*([1-9]\d{5})", text, re.I)
    if pin_match:
        _add_candidate(out, "pin_code", pin_match.group(1), base * 0.97)
    else:
        # Fallback: standalone 6-digit PIN near end of address/lines (avoid matching amounts/certificate numbers)
        for m in _PIN_RE.finditer(text):
            ctx = text[max(0, m.start() - 12) : m.end() + 4].lower()
            if any(k in ctx for k in ("rs", "inr", "₹", "income", "a/c", "acc", "no.")):
                continue
            _add_candidate(out, "pin_code", m.group(1), base * 0.72, force_review=True)
            break

    # ---- Aadhaar (IMMEDIATELY MASKED, Verhoeff-aware) ----
    if category in ("aadhaar_card", "other") or "aadhaar" in text.lower() or "आधार" in text:
        for m in _AADHAAR_RE.finditer(text):
            digits = re.sub(r"\D", "", m.group(1))
            if is_valid_aadhaar_verhoeff(digits):
                _add_candidate(out, "aadhaar_masked", digits, min(0.99, base * 1.02), force_review=True)
                break
            elif category == "aadhaar_card":
                _add_candidate(out, "aadhaar_masked", digits, base * 0.65, force_review=True)
                break

    # ---- PAN (MASKED in UI, encrypted at rest) ----
    if category in ("pan_card", "income_certificate", "other") or "permanent account" in text.lower() or "pan" in text.lower():
        pm = _PAN_RE.search(text)
        if pm:
            _add_candidate(out, "pan_masked", pm.group(1), base * 0.96, force_review=True)

    # ---- Bank Passbook IFSC & Account Number ----
    im = _IFSC_RE.search(text)
    if im:
        _add_candidate(out, "ifsc_code", im.group(1), base * 0.97)
    else:
        lbl_ifsc = re.search(r"(?:ifsc(?:\s*code)?)\s*[:\-]?\s*([A-Z]{4}[0Oo][A-Z0-9]{6})\b", text, re.I)
        if lbl_ifsc:
            raw_ifsc = lbl_ifsc.group(1).upper()
            norm_ifsc = raw_ifsc[:4] + "0" + raw_ifsc[5:]
            _add_candidate(out, "ifsc_code", norm_ifsc, base * 0.78, force_review=True)

    acc_val = _extract_after_label(
        text,
        [
            r"(?:account\s*(?:no\.?|number)|a/c\s*(?:no\.?)?|खाता\s*संख्या)\s*[:\-]?\s*([0-9][0-9\s\-]{7,20})",
        ],
        max_len=24,
    )
    if acc_val:
        acc_digits = re.sub(r"\D", "", acc_val)
        if 8 <= len(acc_digits) <= 18:
            _add_candidate(out, "account_masked", acc_digits, base * 0.93, force_review=True)

    # Suppress unused warning while keeping pattern available for future date fallback
    _ = _DATE_RE

    return list(out.values())
