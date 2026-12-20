"""Agent 4 — Government Form Understanding Agent.

Parses sanitized DOM/accessibility field descriptors from official portals into
canonical profile/verified-OCR field keys. Hard-blocks OTP/CAPTCHA/password/PIN fields.
Treats all website labels/text as untrusted input (prompt-injection safe).
"""

import hashlib
import json
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from . import AgentResult
from .gemini_client import GeminiService, gemini_service

BLOCKED_KEYWORDS = (
    "otp", "captcha", "password", "passwd", "pin_code_auth", "mpin", "cvv",
    "secret", "token", "csrf", "ओटीपी", "कैप्चा", "पासवर्ड", "सुरक्षा कोड",
)

CANONICAL_RULES = [
    ("aadhaar_masked", ("aadhaar", "aadhar", "uid", "आधार"), True),
    ("pan_masked", ("pan", "permanent account", "पैन"), True),
    ("ifsc_code", ("ifsc",), False),
    ("account_masked", ("account no", "account number", "a/c", "bank account", "खाता संख्या"), True),
    ("full_name", ("applicant name", "full name", "beneficiary name", "name of applicant", "student name", "आवेदक", "पूरा नाम", "fullname"), False),
    ("date_of_birth", ("dob", "date of birth", "birth date", "जन्म तिथि"), False),
    ("age", ("age", "उम्र", "आयु"), False),
    ("gender", ("gender", "sex", "लिंग"), False),
    ("mobile", ("mobile", "phone", "contact no", "मोबाइल", "दूरभाष"), False),
    ("pin_code", ("pincode", "pin code", "postal code", "पिन कोड", "पिनकोड"), False),
    ("district", ("district", "zila", "जिला"), False),
    ("state", ("state", "राज्य"), False),
    ("address", ("address", "पता"), False),
    ("annual_income_inr", ("annual income", "family income", "total income", "income", "आय"), False),
    ("occupation", ("occupation", "profession", "पेशा", "व्यवसाय"), False),
    ("caste_category", ("caste", "category", "जाति"), False),
    ("certificate_number", ("certificate no", "certificate number", "cert no", "प्रमाण पत्र संख्या"), False),
    ("ration_card_number", ("ration card", "samagra", "राशन कार्ड", "समग्र"), False),
]


class RawFormField(BaseModel):
    field_id: str = Field(..., min_length=1, max_length=120)
    tag: Literal["input", "select", "textarea"] = "input"
    input_type: str = "text"
    name: str = ""
    label: str = ""
    placeholder: str = ""
    aria_label: str = ""
    required: bool = False
    options: List[str] = Field(default_factory=list, max_length=100)


class MappedFormField(BaseModel):
    field_id: str
    label: str
    tag: str
    input_type: str
    canonical_key: Optional[str] = None
    action: Literal["AUTO_FILL", "USER_CONFIRM", "BLOCKED_USER_ONLY", "UNMAPPED"]
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    required: bool = False
    note: str = ""


class LlmMappingItem(BaseModel):
    field_id: str
    canonical_key: Optional[str] = None
    confidence: float = 0.5


class LlmMappingResponse(BaseModel):
    mappings: List[LlmMappingItem] = Field(default_factory=list, max_length=50)


def _is_blocked_field(f: RawFormField) -> bool:
    if f.input_type.lower() in ("password", "hidden", "submit", "button", "reset", "image"):
        return True
    blob = " ".join([f.field_id, f.name, f.label, f.placeholder, f.aria_label]).lower()
    if any(bk in blob for bk in BLOCKED_KEYWORDS):
        # Allow Indian postal PIN code explicitly (not auth PIN)
        if "pin code" in blob or "pincode" in blob or "postal" in blob or "पिन कोड" in blob:
            return False
        return True
    # Catch standalone auth 'pin' without 'postal'/'code'
    if blob.strip() in ("pin", "enter pin"):
        return True
    return False


def _deterministic_match(f: RawFormField) -> Optional[tuple[str, float, bool]]:
    blob = " ".join([f.field_id, f.name, f.label, f.placeholder, f.aria_label]).lower()
    for canon, keywords, sensitive in CANONICAL_RULES:
        if any(kw in blob for kw in keywords):
            return canon, (0.90 if f.label else 0.78), sensitive
    return None


class FormUnderstandingAgent:
    name = "form_understanding_agent"

    def __init__(self, llm: Optional[GeminiService] = None):
        self._llm = llm or gemini_service

    def analyze(
        self,
        *,
        scheme_id: str,
        form_fields: List[Dict[str, Any]],
        use_ai_fallback: bool = True,
    ) -> AgentResult:
        mapped: List[MappedFormField] = []
        unmapped_for_ai: List[RawFormField] = []
        warnings: List[str] = []

        for raw in form_fields[:80]:
            try:
                ff = RawFormField.model_validate(raw)
            except Exception:
                continue

            if _is_blocked_field(ff):
                mapped.append(MappedFormField(
                    field_id=ff.field_id,
                    label=(ff.label or ff.name or ff.field_id)[:120],
                    tag=ff.tag,
                    input_type=ff.input_type,
                    canonical_key=None,
                    action="BLOCKED_USER_ONLY",
                    confidence=1.0,
                    required=ff.required,
                    note="Security field (OTP/CAPTCHA/password/button) — user must handle directly.",
                ))
                continue

            hit = _deterministic_match(ff)
            if hit:
                canon, conf, sensitive = hit
                mapped.append(MappedFormField(
                    field_id=ff.field_id,
                    label=(ff.label or ff.name or ff.field_id)[:120],
                    tag=ff.tag,
                    input_type=ff.input_type,
                    canonical_key=canon,
                    action="USER_CONFIRM" if sensitive or conf < 0.80 else "AUTO_FILL",
                    confidence=conf,
                    required=ff.required,
                    note="Sensitive field — requires explicit confirmation." if sensitive else "Matched deterministically.",
                ))
            else:
                unmapped_for_ai.append(ff)
                mapped.append(MappedFormField(
                    field_id=ff.field_id,
                    label=(ff.label or ff.name or ff.field_id)[:120],
                    tag=ff.tag,
                    input_type=ff.input_type,
                    canonical_key=None,
                    action="UNMAPPED",
                    confidence=0.0,
                    required=ff.required,
                ))

        used_ai = False
        cache_hit = False
        if unmapped_for_ai and use_ai_fallback and self._llm.is_configured():
            allowed_keys = [r[0] for r in CANONICAL_RULES]
            sanitized_snapshot = [
                {
                    "field_id": u.field_id[:80],
                    "tag": u.tag,
                    "type": u.input_type,
                    "label": u.label[:100],
                    "placeholder": u.placeholder[:80],
                }
                for u in unmapped_for_ai[:25]
            ]
            schema_hash = hashlib.sha256(json.dumps(sanitized_snapshot, sort_keys=True).encode("utf-8")).hexdigest()[:16]
            prompt = (
                "Map these Indian government form fields (labels only, no user data) to canonical keys ONLY from this list: "
                f"{allowed_keys}. Return null if unsure or if a field looks like OTP/CAPTCHA/password. "
                'Return JSON: {"mappings": [{"field_id": "...", "canonical_key": "... or null", "confidence": 0.0-1.0}]}.'
            )
            llm_res, meta = self._llm.generate_structured(
                agent_name=self.name,
                operation="map_form_fields",
                prompt=prompt,
                response_model=LlmMappingResponse,
                untrusted_context=json.dumps(sanitized_snapshot, ensure_ascii=False),
                cache_key=f"{scheme_id}:{schema_hash}",
                cache_ttl=86400,
            )
            used_ai = meta.get("used_ai", False)
            cache_hit = meta.get("cache_hit", False)
            if llm_res:
                allowed_set = set(allowed_keys)
                by_id = {m.field_id: m for m in mapped}
                for item in llm_res.mappings:
                    target = by_id.get(item.field_id)
                    if not target or target.action == "BLOCKED_USER_ONLY":
                        continue
                    if item.canonical_key in allowed_set and item.confidence >= 0.55:
                        target.canonical_key = item.canonical_key
                        target.confidence = round(min(0.90, item.confidence), 2)
                        target.action = "USER_CONFIRM"  # AI-mapped fields always require user confirmation
                        target.note = "AI-suggested mapping — confirm before filling."

        blocked_n = sum(1 for m in mapped if m.action == "BLOCKED_USER_ONLY")
        if blocked_n:
            warnings.append(f"{blocked_n} security field(s) (OTP/CAPTCHA/password) blocked for manual user entry.")

        return AgentResult(
            agent_name=self.name,
            status="OK" if mapped else "NEEDS_REVIEW",
            confidence=round(
                sum(m.confidence for m in mapped if m.action in ("AUTO_FILL", "USER_CONFIRM")) / max(1, sum(1 for m in mapped if m.action != "BLOCKED_USER_ONLY")),
                2,
            ) if mapped else 0.0,
            used_ai=used_ai,
            cache_hit=cache_hit,
            data={
                "scheme_id": scheme_id,
                "fields": [m.model_dump() for m in mapped],
                "mapped_count": sum(1 for m in mapped if m.action in ("AUTO_FILL", "USER_CONFIRM")),
                "blocked_count": blocked_n,
                "unmapped_count": sum(1 for m in mapped if m.action == "UNMAPPED"),
            },
            warnings=warnings,
        )


form_agent = FormUnderstandingAgent()
