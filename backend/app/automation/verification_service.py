"""Phase 6 — Three-Way Application Verification Service.

Compares:
  1. Source document (confirmed Vault OCR provenance + confidence)
  2. Confirmed user profile (users table / order record)
  3. Live form field value (read back from Playwright worker)

Highlights:
- MISSING_VALUE
- CONFLICTING_VALUE
- LOW_CONFIDENCE
- FORMAT_ERROR
- MISSING_DOCUMENT
- PORTAL_VALIDATION_ERROR

Computes an immutable SHA-256 `review_snapshot_hash` binding explicit user
approval strictly to the exact reviewed application state.
"""

import hashlib
import json
import re
from typing import Any, Dict, List, Optional

from .mapping_engine import CONFIDENCE_AUTOFILL_THRESHOLD, _build_confirmed_data_pool, map_detected_fields, normalize_date_for_target
from .portal_configs import PortalConfig

_STATE_CANON = {
    "up": "uttar pradesh",
    "uttar pradesh": "uttar pradesh",
    "उत्तर प्रदेश": "uttar pradesh",
    "mp": "madhya pradesh",
    "madhya pradesh": "madhya pradesh",
    "मध्य प्रदेश": "madhya pradesh",
}

_GENDER_CANON = {
    "m": "male",
    "male": "male",
    "पुरुष": "male",
    "f": "female",
    "female": "female",
    "महिला": "female",
    "other": "other",
    "अन्य": "other",
}


def _canonical_compare(key: Optional[str], val: Any) -> str:
    s = re.sub(r"\s+", " ", str(val or "")).strip().lower()
    if not s:
        return ""
    if key == "state":
        return _STATE_CANON.get(s, s)
    if key == "gender":
        return _GENDER_CANON.get(s, s)
    if key == "date_of_birth":
        norm = normalize_date_for_target(s, "%Y-%m-%d")
        return norm or s
    if key in ("mobile", "pin_code", "annual_income_inr"):
        return re.sub(r"[^0-9]", "", s)
    return s


def _validate_format(key: Optional[str], val: Any) -> Optional[str]:
    if val is None or str(val).strip() == "":
        return None
    s = str(val).strip()
    if key == "mobile":
        digits = re.sub(r"[^0-9]", "", s)
        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        if len(digits) != 10 or digits[0] not in "6789":
            return f"Mobile number '{s}' must be a valid 10-digit Indian number."
    elif key == "pin_code":
        if not re.fullmatch(r"[1-9][0-9]{5}", s):
            return f"PIN code '{s}' must be 6 digits."
    elif key == "date_of_birth":
        if not normalize_date_for_target(s, "%Y-%m-%d"):
            return f"Date of birth '{s}' could not be parsed as a valid date."
    elif key == "annual_income_inr":
        cleaned = s.replace(",", "").replace("₹", "").strip()
        if not cleaned.isdigit():
            return f"Annual income '{s}' must be numeric."
    return None


def compute_review_snapshot_hash(
    *,
    session_id: str,
    tracking_code: str,
    rows: List[Dict[str, Any]],
) -> str:
    canonical = {
        "session_id": session_id,
        "tracking_code": tracking_code.strip().upper(),
        "fields": sorted(
            [
                {
                    "field_id": r["field_id"],
                    "canonical_key": r.get("canonical_key") or "",
                    "form_value": str(r.get("form_value") or ""),
                    "source_doc": str(r.get("source_document_value") or ""),
                }
                for r in rows
            ],
            key=lambda x: x["field_id"],
        ),
    }
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def verify_application_state(
    *,
    session_id: str,
    tracking_code: str,
    scheme: Dict[str, Any],
    snapshot: Dict[str, Any],
    user_profile: Dict[str, Any],
    verified_fields: Optional[Dict[str, Dict[str, Any]]] = None,
    vault_docs: Optional[List[Dict[str, Any]]] = None,
    portal_config: Optional[PortalConfig] = None,
) -> Dict[str, Any]:
    vf = verified_fields or {}
    docs = vault_docs or []
    detected = snapshot.get("fields", [])
    mapping = map_detected_fields(
        detected_fields=detected,
        user_profile=user_profile,
        verified_fields=vf,
        vault_docs=docs,
        portal_config=portal_config,
    )

    by_sel = {f["selector"]: f for f in detected}
    profile_only = _build_confirmed_data_pool(user_profile, {})

    issues: List[Dict[str, Any]] = []
    comparison_rows: List[Dict[str, Any]] = []

    # 1. Surface live portal validation messages
    for vm in snapshot.get("validation_messages") or []:
        issues.append({
            "severity": "ERROR",
            "code": "PORTAL_VALIDATION_ERROR",
            "field_id": None,
            "message": f"Portal validation error: {vm}",
        })

    # 2. Field-by-field 3-way comparison
    for mf in mapping["fields"]:
        fid = mf["field_id"]
        canon = mf.get("canonical_key")
        live = by_sel.get(mf["selector"]) or {}
        ctrl = mf["control_type"]

        doc_entry = vf.get(canon) if canon else None
        prof_entry = profile_only.get(canon) if canon else None

        doc_val = doc_entry.get("display_value") if doc_entry else None
        prof_val = prof_entry.get("value") if prof_entry else None
        if ctrl == "file":
            form_val = ", ".join(live.get("file_names") or [])
        elif ctrl == "checkbox":
            form_val = "checked" if live.get("checked") else ""
        else:
            form_val = live.get("value_masked") or ""

        row_flags: List[str] = []

        if mf["status"] == "USER_ONLY_SECURITY":
            comparison_rows.append({
                "field_id": fid,
                "label": mf["label"],
                "control_type": ctrl,
                "canonical_key": canon,
                "source_document_value": None,
                "source_document_name": None,
                "profile_value": None,
                "form_value": form_val,
                "confidence": 1.0,
                "status": "USER_ONLY_SECURITY",
                "flags": ["USER_ONLY"],
            })
            continue

        if mf["status"] == "MISSING_DOCUMENT":
            row_flags.append("MISSING_DOCUMENT")
            issues.append({
                "severity": "ERROR" if mf["required"] else "WARNING",
                "code": "MISSING_DOCUMENT",
                "field_id": fid,
                "message": f"Required document missing for '{mf['label']}'.",
            })

        # Format check on live form value (or proposed value if empty)
        if not mf["is_security_field"] and ctrl not in ("file", "checkbox"):
            fmt_err = _validate_format(canon, form_val or mf.get("proposed_value"))
            if fmt_err:
                row_flags.append("FORMAT_ERROR")
                issues.append({
                    "severity": "ERROR",
                    "code": "FORMAT_ERROR",
                    "field_id": fid,
                    "message": fmt_err,
                })

        # Missing required value
        if mf["required"] and not form_val:
            row_flags.append("MISSING_VALUE")
            issues.append({
                "severity": "WARNING" if ctrl == "checkbox" else "ERROR",
                "code": "MISSING_VALUE",
                "field_id": fid,
                "message": f"Required field '{mf['label']}' is currently empty on the form.",
            })

        # Low confidence check
        if canon and 0 < float(mf.get("confidence", 0)) < CONFIDENCE_AUTOFILL_THRESHOLD:
            row_flags.append("LOW_CONFIDENCE")
            issues.append({
                "severity": "WARNING",
                "code": "LOW_CONFIDENCE",
                "field_id": fid,
                "message": f"Low-confidence mapping/extraction ({mf['confidence']}) on '{mf['label']}' — verify manually.",
            })

        # 3-way conflict detection (skip masked/sensitive values where live view is intentionally masked)
        if canon and ctrl not in ("file", "checkbox") and not mf.get("is_sensitive"):
            c_doc = _canonical_compare(canon, doc_val)
            c_prof = _canonical_compare(canon, prof_val)
            c_form = _canonical_compare(canon, form_val)

            if c_doc and c_prof and c_doc != c_prof:
                row_flags.append("CONFLICTING_VALUE")
                issues.append({
                    "severity": "WARNING",
                    "code": "CONFLICTING_VALUE",
                    "field_id": fid,
                    "message": f"Mismatch on '{mf['label']}': document has '{doc_val}' vs profile has '{prof_val}'.",
                })
            elif c_form and c_doc and c_form != c_doc:
                row_flags.append("CONFLICTING_VALUE")
                issues.append({
                    "severity": "WARNING",
                    "code": "CONFLICTING_VALUE",
                    "field_id": fid,
                    "message": f"Form value '{form_val}' differs from source document '{doc_val}' on '{mf['label']}'.",
                })
            elif c_form and c_prof and not c_doc and c_form != c_prof:
                row_flags.append("CONFLICTING_VALUE")
                issues.append({
                    "severity": "WARNING",
                    "code": "CONFLICTING_VALUE",
                    "field_id": fid,
                    "message": f"Form value '{form_val}' differs from profile '{prof_val}' on '{mf['label']}'.",
                })

        if live.get("is_invalid") or live.get("validation_message"):
            row_flags.append("PORTAL_VALIDATION_ERROR")
            issues.append({
                "severity": "ERROR",
                "code": "PORTAL_VALIDATION_ERROR",
                "field_id": fid,
                "message": f"Portal field error on '{mf['label']}': {live.get('validation_message') or 'Invalid value'}",
            })

        comparison_rows.append({
            "field_id": fid,
            "label": mf["label"],
            "control_type": ctrl,
            "canonical_key": canon,
            "required": mf["required"],
            "source_document_value": doc_val,
            "source_document_name": (doc_entry or {}).get("source_filename") or (doc_entry or {}).get("source_category"),
            "profile_value": prof_val,
            "form_value": form_val,
            "confidence": mf["confidence"],
            "status": mf["status"],
            "flags": sorted(set(row_flags)),
        })

    # 3. Check scheme-level required documents against Vault
    req_docs = list(scheme.get("required_documents") or [])
    avail_cats = {str(d.get("category") or "").lower() for d in docs} | {str(d.get("doc_type") or "").lower() for d in docs}
    missing_scheme_docs = [
        rd for rd in req_docs
        if rd != "mobile_number" and rd.lower() not in avail_cats and not (rd.startswith("aadhaar") and "aadhaar_card" in avail_cats)
    ]
    for msd in missing_scheme_docs:
        issues.append({
            "severity": "WARNING",
            "code": "MISSING_DOCUMENT",
            "field_id": None,
            "message": f"Scheme recommends document '{msd}' which is not yet in your Vault.",
        })

    error_count = sum(1 for i in issues if i["severity"] == "ERROR")
    warning_count = sum(1 for i in issues if i["severity"] == "WARNING")
    review_hash = compute_review_snapshot_hash(
        session_id=session_id,
        tracking_code=tracking_code,
        rows=comparison_rows,
    )

    return {
        "session_id": session_id,
        "tracking_code": tracking_code,
        "scheme_id": scheme["id"],
        "review_snapshot_hash": review_hash,
        "ready_for_approval": error_count == 0,
        "error_count": error_count,
        "warning_count": warning_count,
        "issues": issues,
        "comparison_rows": comparison_rows,
        "missing_scheme_documents": missing_scheme_docs,
        "fallback_required": bool(snapshot.get("fallback_required")),
        "fallback_reason": snapshot.get("fallback_reason"),
        "step_info": snapshot.get("step_info") or {},
        "approval_statement_en": "I have reviewed all source document values, profile values, live form values, and warnings, and explicitly authorize proceeding.",
        "approval_statement_hi": "मैंने दस्तावेज़, प्रोफाइल, लाइव फ़ॉर्म मान और सभी चेतावनियों की समीक्षा कर ली है और आगे बढ़ने की स्पष्ट अनुमति देता/देती हूँ।",
    }
