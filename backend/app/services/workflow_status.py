"""Phase 7 — Granular Application Workflow Status Machine & Pending Actions.

Key invariants:
- Preserves legacy `orders.status` for backward compatibility.
- Enforces strict allowed transitions across all 12 Phase 7 workflow statuses.
- `SUBMITTED` is STRICTLY forbidden unless the portal actually confirmed submission
  (`portal_confirmed=True` or non-empty `portal_reference_no`).
"""

from typing import Any, Dict, List, Optional, Set

WORKFLOW_STATUSES: tuple[str, ...] = (
    "DRAFT",
    "DOCUMENTS_PENDING",
    "ELIGIBILITY_REVIEW",
    "READY_FOR_APPLICATION",
    "PAYMENT_PENDING",
    "PAYMENT_SUCCESSFUL",
    "BROWSER_SESSION_ACTIVE",
    "FORM_FILLING",
    "USER_REVIEW_REQUIRED",
    "SUBMITTED",
    "SUBMISSION_FAILED",
    "MANUAL_ASSISTANCE_REQUIRED",
)

ALLOWED_WORKFLOW_TRANSITIONS: Dict[str, Set[str]] = {
    "DRAFT": {"DRAFT", "DOCUMENTS_PENDING", "ELIGIBILITY_REVIEW", "READY_FOR_APPLICATION", "PAYMENT_PENDING", "MANUAL_ASSISTANCE_REQUIRED"},
    "DOCUMENTS_PENDING": {"DOCUMENTS_PENDING", "ELIGIBILITY_REVIEW", "READY_FOR_APPLICATION", "PAYMENT_PENDING", "MANUAL_ASSISTANCE_REQUIRED"},
    "ELIGIBILITY_REVIEW": {"ELIGIBILITY_REVIEW", "DOCUMENTS_PENDING", "READY_FOR_APPLICATION", "PAYMENT_PENDING", "MANUAL_ASSISTANCE_REQUIRED"},
    "READY_FOR_APPLICATION": {"READY_FOR_APPLICATION", "PAYMENT_PENDING", "PAYMENT_SUCCESSFUL", "BROWSER_SESSION_ACTIVE", "MANUAL_ASSISTANCE_REQUIRED"},
    "PAYMENT_PENDING": {"PAYMENT_PENDING", "PAYMENT_SUCCESSFUL", "MANUAL_ASSISTANCE_REQUIRED"},
    "PAYMENT_SUCCESSFUL": {"PAYMENT_SUCCESSFUL", "BROWSER_SESSION_ACTIVE", "FORM_FILLING", "USER_REVIEW_REQUIRED", "MANUAL_ASSISTANCE_REQUIRED"},
    "BROWSER_SESSION_ACTIVE": {"BROWSER_SESSION_ACTIVE", "FORM_FILLING", "USER_REVIEW_REQUIRED", "SUBMISSION_FAILED", "MANUAL_ASSISTANCE_REQUIRED"},
    "FORM_FILLING": {"FORM_FILLING", "USER_REVIEW_REQUIRED", "SUBMISSION_FAILED", "MANUAL_ASSISTANCE_REQUIRED"},
    "USER_REVIEW_REQUIRED": {"USER_REVIEW_REQUIRED", "FORM_FILLING", "SUBMITTED", "SUBMISSION_FAILED", "MANUAL_ASSISTANCE_REQUIRED"},
    "SUBMITTED": {"SUBMITTED"},
    "SUBMISSION_FAILED": {"SUBMISSION_FAILED", "BROWSER_SESSION_ACTIVE", "FORM_FILLING", "MANUAL_ASSISTANCE_REQUIRED", "USER_REVIEW_REQUIRED"},
    "MANUAL_ASSISTANCE_REQUIRED": {"MANUAL_ASSISTANCE_REQUIRED", "BROWSER_SESSION_ACTIVE", "FORM_FILLING", "USER_REVIEW_REQUIRED", "SUBMITTED", "SUBMISSION_FAILED"},
}


def validate_workflow_transition(
    current_status: str,
    target_status: str,
    *,
    portal_reference_no: Optional[str] = None,
    portal_confirmed: bool = False,
) -> None:
    cur = (current_status or "DRAFT").upper()
    tgt = (target_status or "").upper()
    if tgt not in WORKFLOW_STATUSES:
        raise ValueError(f"Unsupported workflow status: '{tgt}'.")
    allowed = ALLOWED_WORKFLOW_TRANSITIONS.get(cur, set())
    if tgt not in allowed:
        raise ValueError(f"Illegal workflow transition: '{cur}' -> '{tgt}'.")
    if tgt == "SUBMITTED" and not (portal_confirmed or (portal_reference_no and portal_reference_no.strip())):
        raise ValueError(
            "Cannot mark application as SUBMITTED without actual portal confirmation (portal_reference_no or portal_confirmed=true)."
        )


def compute_pending_actions(order: Dict[str, Any]) -> List[Dict[str, str]]:
    actions: List[Dict[str, str]] = []
    ws = (order.get("workflow_status") or "").upper()
    ps = (order.get("payment_status") or "").upper()
    docs = order.get("documents") or []

    if not docs:
        actions.append({
            "code": "UPLOAD_DOCUMENTS",
            "label_en": "Upload required documents",
            "label_hi": "आवश्यक दस्तावेज़ अपलोड करें",
        })
    if order.get("mode") == "AGENT_PAID" and ps in ("PENDING", "FAILED"):
        actions.append({
            "code": "COMPLETE_PAYMENT",
            "label_en": f"Complete ₹{order.get('fee_inr', 50)} assistance fee payment",
            "label_hi": f"₹{order.get('fee_inr', 50)} सहायता शुल्क का भुगतान पूरा करें",
        })
    if ps == "VERIFICATION_PENDING":
        actions.append({
            "code": "PAYMENT_UNDER_REVIEW",
            "label_en": "UPI payment verification in progress",
            "label_hi": "UPI पेमेंट की जाँच चल रही है",
        })
    if ws == "USER_REVIEW_REQUIRED" or order.get("status") == "OTP_REQUIRED":
        actions.append({
            "code": "USER_REVIEW_OR_OTP",
            "label_en": "Review form / complete OTP & CAPTCHA in your session",
            "label_hi": "फ़ॉर्म समीक्षा / OTP व CAPTCHA पूरा करें",
        })
    if ws == "SUBMISSION_FAILED":
        actions.append({
            "code": "RETRY_OR_SUPPORT",
            "label_en": "Submission failed — retry or request support",
            "label_hi": "सबमिशन विफल — पुनः प्रयास करें या सहायता माँगें",
        })
    if ws == "MANUAL_ASSISTANCE_REQUIRED":
        actions.append({
            "code": "MANUAL_ASSISTANCE",
            "label_en": "Manual assistance required — check support notes",
            "label_hi": "मैनुअल सहायता आवश्यक है — सपोर्ट नोट देखें",
        })
    return actions
