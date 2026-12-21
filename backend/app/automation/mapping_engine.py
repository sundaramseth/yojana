"""Phase 6 — Field Mapping Engine.

Maps detected portal form elements (text, dropdown, radio, checkbox, date, file)
STRICTLY to confirmed user profile + confirmed Vault OCR provenance + uploaded Vault docs.

Hard invariants:
- NEVER invents missing values.
- NEVER auto-fills uncertain/low-confidence fields (confidence < 0.80).
- NEVER auto-fills OTP, CAPTCHA, password, or submit controls.
- Normalizes dates, state codes, gender, and dropdown/radio option values cleanly.
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from .portal_configs import PortalConfig

CONFIDENCE_AUTOFILL_THRESHOLD = 0.80

_STATE_MAP = {
    "UP": ("UP", "Uttar Pradesh", "उत्तर प्रदेश"),
    "MP": ("MP", "Madhya Pradesh", "मध्य प्रदेश"),
}

_GENDER_MAP = {
    "male": ("male", "m", "पुरुष"),
    "female": ("female", "f", "महिला"),
    "other": ("other", "transgender", "अन्य"),
}

# Order matters: more specific rules first!
_MAPPING_RULES: List[Tuple[str, Tuple[str, ...], bool, str]] = [
    ("income_certificate_file", ("income cert", "income_cert", "आय प्रमाण"), False, "file"),
    ("caste_certificate_file", ("caste cert", "caste_cert", "जाति प्रमाण"), False, "file"),
    ("domicile_certificate_file", ("domicile", "niwas", "निवास प्रमाण"), False, "file"),
    ("aadhaar_card_file", ("aadhaar upload", "aadhaar file", "aadhaar doc", "आधार अपलोड"), False, "file"),
    ("photo_file", ("photograph", "passport photo", "applicant photo", "photo", "फोटो"), False, "file"),
    ("signature_file", ("signature", "sign upload", "हस्ताक्षर"), False, "file"),
    ("bank_passbook_file", ("passbook", "bank proof", "बैंक पासबुक"), False, "file"),
    ("aadhaar_masked", ("aadhaar", "aadhar", "uid", "आधार"), True, "any"),
    ("pan_masked", ("pan", "permanent account", "पैन"), True, "any"),
    ("ifsc_code", ("ifsc", "आईएफएससी"), False, "any"),
    ("account_masked", ("account no", "account number", "bank account", "खाता संख्या"), True, "any"),
    ("full_name", ("applicant name", "full name", "beneficiary name", "full_name", "applicant_name", "आवेदक का नाम", "पूरा नाम"), False, "any"),
    ("date_of_birth", ("date of birth", "dob", "birth date", "जन्म तिथि"), False, "any"),
    ("mobile", ("mobile", "phone", "contact", "मोबाइल", "दूरभाष"), False, "any"),
    ("pin_code", ("pin_code", "pincode", "pin code", "postal code", "पिन कोड", "पिनकोड"), False, "any"),
    ("district", ("district", "zila", "जनपद", "जिला"), False, "any"),
    ("state", ("state", "राज्य"), False, "any"),
    ("address", ("address", "पता"), False, "any"),
    ("annual_income_inr", ("annual income", "annual_income", "family income", "total income", "income", "वार्षिक आय", "आय"), False, "any"),
    ("occupation", ("occupation", "profession", "पेशा", "व्यवसाय"), False, "any"),
    ("caste_category", ("caste", "category", "जाति", "वर्ग"), False, "any"),
    ("gender", ("gender", "sex", "लिंग"), False, "any"),
    ("certificate_number", ("certificate no", "certificate number", "प्रमाण पत्र संख्या"), False, "any"),
    ("declaration_consent", ("agree", "declaration", "terms", "consent", "सहमति", "घोषणा"), False, "checkbox"),
]

_DOC_CATEGORY_BY_KEY = {
    "income_certificate_file": "income_certificate",
    "caste_certificate_file": "caste_certificate",
    "domicile_certificate_file": "domicile_certificate",
    "aadhaar_card_file": "aadhaar_card",
    "photo_file": "photograph",
    "signature_file": "signature",
    "bank_passbook_file": "bank_passbook",
}


class MappedFieldPlan(BaseModel):
    field_id: str
    selector: str
    label: str
    control_type: str  # text | select | radio | checkbox | date | file | textarea | button
    required: bool = False
    canonical_key: Optional[str] = None
    proposed_value: Optional[Any] = None
    source: str = "missing"  # profile | verified_doc:<cat> | vault_doc | user_required | missing
    source_document: Optional[str] = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    is_sensitive: bool = False
    is_security_field: bool = False
    auto_fill_permitted: bool = False
    status: Literal[
        "READY_AUTOFILL",
        "NEEDS_CONFIRMATION",
        "MISSING_VALUE",
        "MISSING_DOCUMENT",
        "USER_ONLY_SECURITY",
        "UNMAPPED",
    ] = "UNMAPPED"
    note: str = ""
    options: List[Dict[str, str]] = Field(default_factory=list)


def normalize_date_for_target(raw_val: Optional[str], target_format: str = "%Y-%m-%d") -> Optional[str]:
    if not raw_val:
        return None
    s = str(raw_val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.strftime(target_format)
        except ValueError:
            continue
    return None


def _match_option(target_val: str, options: List[Dict[str, str]]) -> Optional[str]:
    """Match a canonical value against portal dropdown/radio options by value or label."""
    if not target_val or not options:
        return None
    low = str(target_val).strip().lower()
    # Expand well-known synonyms
    candidates = [low]
    if low in _STATE_MAP:
        candidates.extend(x.lower() for x in _STATE_MAP[low])
    for code, syns in _STATE_MAP.items():
        if low in [x.lower() for x in syns]:
            candidates.extend([code.lower()] + [x.lower() for x in syns])
    for code, syns in _GENDER_MAP.items():
        if low == code or low in syns:
            candidates.extend([code] + list(syns))

    for opt in options:
        ov = str(opt.get("value", "")).strip()
        ot = str(opt.get("text", "")).strip()
        if not ov and ot.lower().startswith("select"):
            continue
        if ov.lower() in candidates or ot.lower() in candidates:
            return ov
    return None


def _build_confirmed_data_pool(
    user_profile: Dict[str, Any],
    verified_fields: Dict[str, Dict[str, Any]],
) -> Dict[str, Dict[str, Any]]:
    """Combine confirmed profile + user-confirmed Vault OCR fields (OCR wins when confirmed)."""
    pool: Dict[str, Dict[str, Any]] = {}

    profile_map = {
        "full_name": user_profile.get("citizen_name") or user_profile.get("name"),
        "mobile": user_profile.get("citizen_phone") or user_profile.get("phone"),
        "state": user_profile.get("state_code"),
        "district": user_profile.get("district"),
        "address": user_profile.get("address"),
        "pin_code": user_profile.get("pin_code"),
        "date_of_birth": user_profile.get("date_of_birth"),
        "gender": user_profile.get("gender") if user_profile.get("gender") not in (None, "all") else None,
        "occupation": user_profile.get("occupation") if user_profile.get("occupation") not in (None, "all") else None,
        "annual_income_inr": (
            str(user_profile["annual_income_inr"]) if user_profile.get("annual_income_inr") is not None else None
        ),
        "caste_category": user_profile.get("caste_category"),
    }
    for k, v in profile_map.items():
        if v is not None and str(v).strip() != "":
            pool[k] = {
                "value": str(v).strip(),
                "source": "profile",
                "source_document": None,
                "confidence": 0.95,
                "is_sensitive": False,
            }

    # Overlay ONLY user-confirmed/corrected OCR provenance records
    for k, vf in (verified_fields or {}).items():
        val = vf.get("display_value")
        if val is None or str(val).strip() == "":
            continue
        conf = float(vf.get("confidence") or 0.90)
        pool[k] = {
            "value": str(val).strip(),
            "source": f"verified_doc:{vf.get('source_category', 'vault')}",
            "source_document": vf.get("source_filename") or vf.get("source_category"),
            "confidence": conf,
            "is_sensitive": bool(vf.get("is_sensitive", False)),
        }
    return pool


def map_detected_fields(
    *,
    detected_fields: List[Dict[str, Any]],
    user_profile: Dict[str, Any],
    verified_fields: Optional[Dict[str, Dict[str, Any]]] = None,
    vault_docs: Optional[List[Dict[str, Any]]] = None,
    portal_config: Optional[PortalConfig] = None,
) -> Dict[str, Any]:
    """Produce a strict, safe, non-hallucinating field mapping plan."""
    pool = _build_confirmed_data_pool(user_profile or {}, verified_fields or {})
    docs = vault_docs or []
    target_date_fmt = portal_config.default_date_format if portal_config else "%Y-%m-%d"

    # Optional explicit selector/key hints from portal config
    hint_map: Dict[str, Tuple[str, bool, Optional[str]]] = {}
    if portal_config:
        for st in portal_config.steps:
            for fr in st.fields:
                for sh in fr.selector_hints:
                    hint_map[sh.strip()] = (fr.canonical_key, fr.sensitive, fr.date_format)

    mapped: List[MappedFieldPlan] = []
    for f in detected_fields:
        tag = (f.get("tag") or "input").lower()
        itype = (f.get("input_type") or "text").lower()
        if tag == "button" or itype in ("submit", "button", "reset", "image"):
            continue

        fid = str(f.get("field_id") or "")
        sel = str(f.get("selector") or "")
        label = str(f.get("label") or f.get("name") or fid)
        ctrl = f.get("control_type") or (
            "select" if tag == "select"
            else "textarea" if tag == "textarea"
            else itype if itype in ("radio", "checkbox", "date", "file")
            else "text"
        )
        req = bool(f.get("required"))
        opts = list(f.get("options") or [])

        # Hard block on OTP / CAPTCHA / password / security fields
        if f.get("is_security_field"):
            mapped.append(MappedFieldPlan(
                field_id=fid,
                selector=sel,
                label=label,
                control_type=ctrl,
                required=req,
                is_security_field=True,
                auto_fill_permitted=False,
                source="user_required",
                status="USER_ONLY_SECURITY",
                confidence=1.0,
                note="Security field (OTP/CAPTCHA/password) — citizen must enter directly.",
                options=opts,
            ))
            continue

        canon: Optional[str] = None
        is_sens = False
        field_date_fmt = target_date_fmt
        match_conf = 0.0

        if sel in hint_map:
            canon, is_sens, df = hint_map[sel]
            match_conf = 0.98
            if df:
                field_date_fmt = df
        else:
            blob = " ".join([fid, str(f.get("name") or ""), label, str(f.get("placeholder") or "")]).lower()
            for k, keywords, sens, expected_ctrl in _MAPPING_RULES:
                if expected_ctrl != "any" and expected_ctrl != ctrl:
                    continue
                if any(kw in blob for kw in keywords):
                    canon = k
                    is_sens = sens
                    match_conf = 0.90 if f.get("label") else 0.72
                    break

        if not canon:
            mapped.append(MappedFieldPlan(
                field_id=fid,
                selector=sel,
                label=label,
                control_type=ctrl,
                required=req,
                status="UNMAPPED",
                confidence=0.0,
                note="Unrecognized field — skipped for safety (never guessed).",
                options=opts,
            ))
            continue

        # Handle file upload fields separately via Vault documents
        if ctrl == "file":
            want_cat = _DOC_CATEGORY_BY_KEY.get(canon)
            matched_doc = next(
                (
                    d for d in docs
                    if (want_cat and (d.get("category") == want_cat or d.get("doc_type") == want_cat))
                    or canon.replace("_file", "") in str(d.get("doc_type", "")).lower()
                ),
                None,
            )
            if not matched_doc:
                mapped.append(MappedFieldPlan(
                    field_id=fid,
                    selector=sel,
                    label=label,
                    control_type="file",
                    required=req,
                    canonical_key=canon,
                    source="missing",
                    confidence=match_conf,
                    auto_fill_permitted=False,
                    status="MISSING_DOCUMENT",
                    note=f"Required document ({want_cat or canon}) not found in Vault.",
                ))
            else:
                mapped.append(MappedFieldPlan(
                    field_id=fid,
                    selector=sel,
                    label=label,
                    control_type="file",
                    required=req,
                    canonical_key=canon,
                    proposed_value={"vault_doc_id": matched_doc["id"], "filename": matched_doc["filename"]},
                    source="vault_doc",
                    source_document=matched_doc["filename"],
                    confidence=round(min(match_conf, 0.95), 2),
                    auto_fill_permitted=match_conf >= CONFIDENCE_AUTOFILL_THRESHOLD,
                    status="READY_AUTOFILL" if match_conf >= CONFIDENCE_AUTOFILL_THRESHOLD else "NEEDS_CONFIRMATION",
                    note=f"Matched Vault document: {matched_doc['filename']}",
                ))
            continue

        # Checkbox consent/declaration is NEVER auto-checked without explicit confirmation!
        if canon == "declaration_consent" and ctrl == "checkbox":
            mapped.append(MappedFieldPlan(
                field_id=fid,
                selector=sel,
                label=label,
                control_type="checkbox",
                required=req,
                canonical_key=canon,
                proposed_value=False,
                source="user_required",
                confidence=match_conf,
                auto_fill_permitted=False,
                status="NEEDS_CONFIRMATION",
                note="Portal declaration/terms checkbox requires explicit user confirmation.",
            ))
            continue

        entry = pool.get(canon)
        if not entry:
            mapped.append(MappedFieldPlan(
                field_id=fid,
                selector=sel,
                label=label,
                control_type=ctrl,
                required=req,
                canonical_key=canon,
                source="missing",
                confidence=match_conf,
                auto_fill_permitted=False,
                status="MISSING_VALUE",
                note="No confirmed value available — never invented.",
                options=opts,
            ))
            continue

        raw_val = entry["value"]
        eff_conf = round(min(match_conf, float(entry["confidence"])), 2)
        eff_sens = is_sens or bool(entry["is_sensitive"])
        proposed: Any = raw_val
        note = "Mapped from confirmed user data."

        if ctrl == "date":
            norm_dt = normalize_date_for_target(raw_val, field_date_fmt)
            if not norm_dt:
                mapped.append(MappedFieldPlan(
                    field_id=fid,
                    selector=sel,
                    label=label,
                    control_type="date",
                    required=req,
                    canonical_key=canon,
                    proposed_value=raw_val,
                    source=entry["source"],
                    source_document=entry["source_document"],
                    confidence=0.4,
                    is_sensitive=eff_sens,
                    auto_fill_permitted=False,
                    status="NEEDS_CONFIRMATION",
                    note=f"Could not parse date '{raw_val}' into format {field_date_fmt}.",
                ))
                continue
            proposed = norm_dt
        elif ctrl in ("select", "radio") and opts:
            matched_opt = _match_option(raw_val, opts)
            if matched_opt is None:
                mapped.append(MappedFieldPlan(
                    field_id=fid,
                    selector=sel,
                    label=label,
                    control_type=ctrl,
                    required=req,
                    canonical_key=canon,
                    proposed_value=raw_val,
                    source=entry["source"],
                    source_document=entry["source_document"],
                    confidence=0.5,
                    is_sensitive=eff_sens,
                    auto_fill_permitted=False,
                    status="NEEDS_CONFIRMATION",
                    note=f"Value '{raw_val}' did not match any available portal option.",
                    options=opts,
                ))
                continue
            proposed = matched_opt
        elif ctrl == "checkbox":
            proposed = str(raw_val).lower() in ("1", "true", "yes", "checked")

        # Hard invariant: NEVER auto-fill sensitive or low-confidence (<0.80) fields!
        can_autofill = (not eff_sens) and eff_conf >= CONFIDENCE_AUTOFILL_THRESHOLD
        status: Any = "READY_AUTOFILL" if can_autofill else "NEEDS_CONFIRMATION"
        if eff_sens:
            note = "Sensitive identity/bank field — requires explicit user confirmation."
        elif eff_conf < CONFIDENCE_AUTOFILL_THRESHOLD:
            note = f"Low confidence ({eff_conf}) — review required before filling."

        mapped.append(MappedFieldPlan(
            field_id=fid,
            selector=sel,
            label=label,
            control_type=ctrl,
            required=req,
            canonical_key=canon,
            proposed_value=proposed,
            source=entry["source"],
            source_document=entry["source_document"],
            confidence=eff_conf,
            is_sensitive=eff_sens,
            auto_fill_permitted=can_autofill,
            status=status,
            note=note,
            options=opts,
        ))

    return {
        "fields": [m.model_dump() for m in mapped],
        "summary": {
            "total": len(mapped),
            "ready_autofill": sum(1 for m in mapped if m.status == "READY_AUTOFILL"),
            "needs_confirmation": sum(1 for m in mapped if m.status == "NEEDS_CONFIRMATION"),
            "missing_value": sum(1 for m in mapped if m.status == "MISSING_VALUE"),
            "missing_document": sum(1 for m in mapped if m.status == "MISSING_DOCUMENT"),
            "user_only_security": sum(1 for m in mapped if m.status == "USER_ONLY_SECURITY"),
            "unmapped": sum(1 for m in mapped if m.status == "UNMAPPED"),
        },
    }
