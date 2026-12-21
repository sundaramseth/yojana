"""Phase 6 API routes — Form Understanding, Mapping, Autofill, 3-Way Verification & Review Approval.

Security invariants:
- Every session-scoped route enforces `authorize_order_access()` against the owning `tracking_code`.
- Final submission is NEVER performed automatically by the agent.
- Approval binds strictly to exact `review_snapshot_hash` + `statement_accepted=true`.
- When a portal blocks automation, routes return `FALLBACK_REQUIRED` with guided manual steps.
"""

import base64
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from .. import db, storage
from ..automation.autofill_engine import execute_verified_autofill
from ..automation.mapping_engine import map_detected_fields
from ..automation.portal_configs import get_portal_config, get_portal_for_scheme, list_portals
from ..automation.verification_service import verify_application_state
from ..deps import authorize_order_access, bearer_scheme
from ..routers import browser_sessions as browser_router_mod
from ..security import get_client_ip, hash_ip, rate_limit
from ..services import browser_sessions_db, vault_db
from ..services.browser_worker_client import WorkerClientError

router = APIRouter(prefix="/api/automation", tags=["Form Automation (Phase 6)"])


class AutofillRequest(BaseModel):
    portal_id: Optional[str] = Field(default=None, max_length=64)
    include_file_uploads: bool = False


class UploadVaultDocRequest(BaseModel):
    selector: str = Field(..., min_length=1, max_length=200)
    vault_doc_id: str = Field(..., min_length=1, max_length=120)


class StepNavRequest(BaseModel):
    direction: Literal["next", "prev"] = "next"
    selector: Optional[str] = Field(default=None, max_length=200)


class ReviewApproveRequest(BaseModel):
    review_snapshot_hash: str = Field(..., min_length=16, max_length=128)
    statement_accepted: bool = False


def _load_session_context(
    session_id: str,
    credentials: Optional[HTTPAuthorizationCredentials],
    x_order_token: Optional[str],
    portal_id: Optional[str] = None,
) -> Dict[str, Any]:
    raw = browser_sessions_db.get_session_row_raw(session_id)
    if not raw:
        raise HTTPException(status_code=404, detail="ब्राउज़र सेशन नहीं मिला।")
    order = authorize_order_access(raw["tracking_code"], credentials=credentials, x_order_token=x_order_token)
    scheme = db.get_scheme(order["scheme_id"])
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली।")

    user_id = order.get("user_id")
    profile: Dict[str, Any] = {
        "citizen_name": order.get("citizen_name"),
        "citizen_phone": order.get("citizen_phone"),
        "state_code": order.get("state_code"),
        "district": order.get("district"),
    }
    verified_fields: Dict[str, Dict[str, Any]] = {}
    vault_docs = []
    if user_id:
        u = db.get_user_by_id(user_id) or {}
        for k in ("name", "phone", "state_code", "district", "age", "gender", "occupation", "annual_income_inr"):
            if u.get(k) is not None and not profile.get(k):
                profile[k] = u[k]
        for vf in vault_db.get_verified_profile_provenance(user_id):
            verified_fields[vf["field_name"]] = vf
        vault_docs = vault_db.list_vault_documents_v2(user_id)

    pcfg = get_portal_config(portal_id) or get_portal_for_scheme(scheme["id"])
    return {
        "raw": raw,
        "order": order,
        "scheme": scheme,
        "user_id": user_id,
        "profile": profile,
        "verified_fields": verified_fields,
        "vault_docs": vault_docs,
        "portal_config": pcfg,
    }


@router.get("/portals")
def get_configured_portals():
    return {
        "portals": [p.model_dump() for p in list_portals()],
        "pilot_policy": "Start with ONE explicitly selected real portal kept in GUIDED_MANUAL_ONLY until permission is confirmed; test all form types on mock-gov-portal first.",
    }


@router.get("/portals/{portal_id}/fallback")
def get_portal_fallback_guide(portal_id: str):
    cfg = get_portal_config(portal_id)
    if not cfg:
        raise HTTPException(status_code=404, detail="Portal configuration not found.")
    return {
        "portal_id": cfg.portal_id,
        "official_url": cfg.official_url,
        "automation_policy": cfg.automation_policy,
        "fallback_mode": "GUIDED_MANUAL",
        "manual_steps_en": cfg.manual_steps_en,
        "manual_steps_hi": cfg.manual_steps_hi,
        "selection_note": cfg.selection_note,
    }


@router.post("/sessions/{session_id}/analyze-and-map", dependencies=[Depends(rate_limit(20, 60))])
def analyze_and_map_session_form(
    session_id: str,
    payload: AutofillRequest = AutofillRequest(),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    ctx = _load_session_context(session_id, credentials, x_order_token, payload.portal_id)
    worker = browser_router_mod.browser_worker_client
    try:
        snap = worker.inspect(session_id)
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    if snap.get("fallback_required"):
        pcfg = ctx["portal_config"]
        return {
            "status": "FALLBACK_REQUIRED",
            "fallback_required": True,
            "fallback_reason": snap.get("fallback_reason"),
            "manual_steps_en": pcfg.manual_steps_en if pcfg else [],
            "manual_steps_hi": pcfg.manual_steps_hi if pcfg else [],
            "official_url": pcfg.official_url if pcfg else ctx["scheme"]["official_url"],
            "snapshot": snap,
        }

    mapping = map_detected_fields(
        detected_fields=snap.get("fields", []),
        user_profile=ctx["profile"],
        verified_fields=ctx["verified_fields"],
        vault_docs=ctx["vault_docs"],
        portal_config=ctx["portal_config"],
    )
    return {
        "status": "MAPPED",
        "fallback_required": False,
        "portal_id": ctx["portal_config"].portal_id if ctx["portal_config"] else None,
        "mapping": mapping,
        "snapshot": snap,
    }


@router.post("/sessions/{session_id}/autofill", dependencies=[Depends(rate_limit(15, 60))])
def autofill_session_form(
    session_id: str,
    payload: AutofillRequest = AutofillRequest(),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    ctx = _load_session_context(session_id, credentials, x_order_token, payload.portal_id)
    worker = browser_router_mod.browser_worker_client
    try:
        res = execute_verified_autofill(
            worker_client=worker,
            session_id=session_id,
            user_id=ctx["user_id"],
            user_profile=ctx["profile"],
            verified_fields=ctx["verified_fields"],
            vault_docs=ctx["vault_docs"],
            portal_config=ctx["portal_config"],
            include_file_uploads=payload.include_file_uploads,
        )
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    browser_sessions_db.update_session_record(
        session_id,
        status=res.get("snapshot", {}).get("status"),
        current_url=res.get("snapshot", {}).get("url"),
        last_title=res.get("snapshot", {}).get("title"),
        pending_action=res.get("snapshot", {}).get("pending_action"),
        event_type="FALLBACK_TRIGGERED" if res.get("fallback_required") else "AUTOFILL_EXECUTED",
        event_summary=(
            "Portal blocked automation — switched to Guided Manual Mode."
            if res.get("fallback_required")
            else f"Verified autofill: {res.get('verified_count', 0)} filled, {res.get('failed_count', 0)} failed."
        ),
    )
    return res


@router.post("/sessions/{session_id}/upload-doc", dependencies=[Depends(rate_limit(10, 60))])
def upload_vault_document_to_form(
    session_id: str,
    payload: UploadVaultDocRequest,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    ctx = _load_session_context(session_id, credentials, x_order_token)
    if not ctx["user_id"]:
        raise HTTPException(status_code=401, detail="Vault document upload requires a logged-in account.")
    vdoc = vault_db.get_vault_doc_for_user(ctx["user_id"], payload.vault_doc_id)
    if not vdoc:
        raise HTTPException(status_code=404, detail="Vault document not found or access denied.")
    bucket = vdoc.get("storage_bucket") or "citizen-docs"
    raw_bytes = storage.download_file_bytes(bucket, vdoc["storage_path"])
    if not raw_bytes:
        raise HTTPException(status_code=404, detail="Document file bytes could not be loaded.")
    worker = browser_router_mod.browser_worker_client
    try:
        res = worker.upload_file(
            session_id,
            selector=payload.selector,
            filename=vdoc["filename"],
            content_base64=base64.b64encode(raw_bytes).decode("ascii"),
        )
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    browser_sessions_db.update_session_record(
        session_id,
        event_type="DOC_UPLOADED_TO_FORM",
        event_summary=f"Uploaded Vault document '{vdoc['filename']}' (verified={bool(res.get('verified'))}).",
    )
    return res


@router.post("/sessions/{session_id}/step", dependencies=[Depends(rate_limit(20, 60))])
def step_session_form(
    session_id: str,
    payload: StepNavRequest,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    _load_session_context(session_id, credentials, x_order_token)
    worker = browser_router_mod.browser_worker_client
    try:
        res = worker.step(session_id, direction=payload.direction, selector=payload.selector)
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    snap = res.get("snapshot") or {}
    browser_sessions_db.update_session_record(
        session_id,
        status=snap.get("status"),
        current_url=snap.get("url"),
        last_title=snap.get("title"),
        pending_action=snap.get("pending_action"),
        event_type="STEP_NAVIGATED",
        event_summary=f"Moved multi-step form ({payload.direction}).",
    )
    return res


@router.post("/sessions/{session_id}/verify")
def verify_session_application(
    session_id: str,
    payload: AutofillRequest = AutofillRequest(),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    ctx = _load_session_context(session_id, credentials, x_order_token, payload.portal_id)
    worker = browser_router_mod.browser_worker_client
    try:
        snap = worker.inspect(session_id)
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    return verify_application_state(
        session_id=session_id,
        tracking_code=ctx["order"]["tracking_code"],
        scheme=ctx["scheme"],
        snapshot=snap,
        user_profile=ctx["profile"],
        verified_fields=ctx["verified_fields"],
        vault_docs=ctx["vault_docs"],
        portal_config=ctx["portal_config"],
    )


@router.post("/sessions/{session_id}/approve-review")
def approve_reviewed_application(
    session_id: str,
    payload: ReviewApproveRequest,
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    if not payload.statement_accepted:
        raise HTTPException(status_code=400, detail="Explicit user confirmation checkbox is required before approving.")
    ctx = _load_session_context(session_id, credentials, x_order_token)
    worker = browser_router_mod.browser_worker_client
    try:
        snap = worker.inspect(session_id)
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    ver = verify_application_state(
        session_id=session_id,
        tracking_code=ctx["order"]["tracking_code"],
        scheme=ctx["scheme"],
        snapshot=snap,
        user_profile=ctx["profile"],
        verified_fields=ctx["verified_fields"],
        vault_docs=ctx["vault_docs"],
        portal_config=ctx["portal_config"],
    )
    if ver["review_snapshot_hash"] != payload.review_snapshot_hash.strip():
        raise HTTPException(
            status_code=400,
            detail="Form data changed since your last review. Please re-run verification before approving.",
        )

    rec = browser_sessions_db.update_session_record(
        session_id,
        status="APPROVED",
        clear_pending_action=True,
        event_type="REVIEW_APPROVED",
        event_summary="User explicitly approved verified 3-way application review.",
        event_meta={
            "review_snapshot_hash": payload.review_snapshot_hash[:12],
            "warning_count": ver["warning_count"],
            "ip_hash": hash_ip(get_client_ip(request)),
        },
    )
    return {
        "ok": True,
        "approved": True,
        "review_snapshot_hash": ver["review_snapshot_hash"],
        "final_submission_performed": False,
        "message": "Approval recorded. Final submission still requires your explicit click on the portal submit control.",
        "session": rec,
    }
