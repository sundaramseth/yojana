"""API routes for website-controlled isolated cloud browser sessions (Phase 5).

Security invariants:
- No Chrome Extension required.
- Every session operation authenticates the caller via `authorize_order_access()`
  using the session's owning `tracking_code` (strict anti-IDOR isolation).
- Browser worker secret (`X-Worker-Secret`) is strictly backend-to-worker.
- Screenshots are served with `Cache-Control: no-store` behind auth checks.
- OTPs, CAPTCHA answers, and passwords are NEVER logged or saved to DB.
"""

import uuid
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, Field

from .. import config, db
from ..deps import authorize_order_access, bearer_scheme, require_admin_or_cron_key
from ..security import rate_limit
from ..services import browser_sessions_db
from ..services.browser_worker_client import WorkerClientError, browser_worker_client

router = APIRouter(prefix="/api/browser", tags=["Cloud Browser Sessions"])


class StartBrowserSessionBody(BaseModel):
    tracking_code: str = Field(..., min_length=4, max_length=32)
    initial_url: Optional[str] = Field(default=None, max_length=2048)
    requested_mode: Literal["CLOUD_ASSISTED", "GUIDED_MANUAL"] = "CLOUD_ASSISTED"


class NavigateBody(BaseModel):
    url: str = Field(..., min_length=4, max_length=2048)


class SafeFillItem(BaseModel):
    field_id: str = ""
    selector: str = ""
    value: str = Field(..., max_length=500)


class FillSafeBody(BaseModel):
    fields: List[SafeFillItem] = Field(default_factory=list, max_length=50)


class UserInputBody(BaseModel):
    selector: str = Field(..., min_length=1, max_length=200)
    value: str = Field(..., max_length=500)
    input_kind: Literal["OTP", "CAPTCHA", "MANUAL_CORRECTION"] = "MANUAL_CORRECTION"


class ActionBody(BaseModel):
    selector: str = Field(..., min_length=1, max_length=200)
    explicit_user_approval: bool = False


def _authorize_session(
    session_id: str,
    credentials: Optional[HTTPAuthorizationCredentials],
    x_order_token: Optional[str],
) -> Dict[str, Any]:
    raw = browser_sessions_db.get_session_row_raw(session_id)
    if not raw:
        raise HTTPException(status_code=404, detail="ब्राउज़र सेशन नहीं मिला।")
    authorize_order_access(
        raw["tracking_code"],
        credentials=credentials,
        x_order_token=x_order_token,
    )
    return raw


def _sync_from_snapshot(session_id: str, snap: Optional[Dict[str, Any]], event_type: str, summary: str) -> Optional[Dict[str, Any]]:
    if not snap:
        return browser_sessions_db.get_session_record(session_id)
    return browser_sessions_db.update_session_record(
        session_id,
        status=snap.get("status"),
        current_url=snap.get("url"),
        last_title=snap.get("title"),
        pending_action=snap.get("pending_action"),
        clear_pending_action=snap.get("pending_action") is None,
        event_type=event_type,
        event_summary=summary,
        event_meta={"pending_action": snap.get("pending_action")},
    )


@router.get("/worker/health")
def admin_browser_worker_health(_admin: Dict = Depends(require_admin_or_cron_key)):
    if not browser_worker_client.is_configured():
        return {"configured": False, "ok": False, "message": "BROWSER_WORKER_URL is not configured."}
    try:
        return {"configured": True, **browser_worker_client.health()}
    except WorkerClientError as exc:
        return {"configured": True, "ok": False, "error": exc.message}


@router.get("/sessions/by-order/{tracking_code}")
def list_order_browser_sessions(
    tracking_code: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    order = authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    return {
        "tracking_code": order["tracking_code"],
        "worker_configured": browser_worker_client.is_configured(),
        "sessions": browser_sessions_db.list_sessions_for_order(order["tracking_code"]),
    }


@router.post("/sessions", dependencies=[Depends(rate_limit(10, 60))])
def start_browser_session(
    payload: StartBrowserSessionBody,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    order = authorize_order_access(payload.tracking_code, credentials=credentials, x_order_token=x_order_token)
    scheme = db.get_scheme(order["scheme_id"])
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली।")

    target_url = (payload.initial_url or scheme.get("application_url") or scheme.get("official_url") or "").strip()
    policy = scheme.get("automation_policy") or "GUIDED_MANUAL_ONLY"
    sid = f"bsess-{uuid.uuid4().hex[:16]}"

    # Respect portal automation policy & worker availability — clean Guided/Manual fallback
    if payload.requested_mode == "GUIDED_MANUAL" or policy == "BLOCKED":
        rec = browser_sessions_db.create_session_record(
            session_id=sid,
            tracking_code=order["tracking_code"],
            order_id=order.get("id"),
            user_id=order.get("user_id"),
            scheme_id=scheme["id"],
            execution_mode="GUIDED_MANUAL",
            ttl_seconds=config.BROWSER_SESSION_TTL_SECONDS,
            status="GUIDED_MANUAL",
            current_url=target_url,
            last_title=scheme.get("name_en", ""),
            pending_action="MANUAL_PORTAL_SUBMISSION",
            last_error="Portal policy disallows automated browser access." if policy == "BLOCKED" else None,
        )
        return {
            "session": rec,
            "snapshot": None,
            "worker_used": False,
            "official_url": target_url,
            "guided_steps": scheme.get("self_fill_steps_hi") or [],
        }

    if not browser_worker_client.is_configured():
        rec = browser_sessions_db.create_session_record(
            session_id=sid,
            tracking_code=order["tracking_code"],
            order_id=order.get("id"),
            user_id=order.get("user_id"),
            scheme_id=scheme["id"],
            execution_mode="GUIDED_MANUAL",
            ttl_seconds=config.BROWSER_SESSION_TTL_SECONDS,
            status="GUIDED_MANUAL",
            current_url=target_url,
            last_title=scheme.get("name_en", ""),
            pending_action="MANUAL_PORTAL_SUBMISSION",
            last_error="Cloud browser worker is not configured on this server; using Guided/Manual mode.",
        )
        return {
            "session": rec,
            "snapshot": None,
            "worker_used": False,
            "official_url": target_url,
            "guided_steps": scheme.get("self_fill_steps_hi") or [],
        }

    try:
        worker_res = browser_worker_client.start_session(
            owner_ref=order["tracking_code"],
            initial_url=target_url or None,
            ttl_seconds=config.BROWSER_SESSION_TTL_SECONDS,
            session_id=sid,
        )
    except WorkerClientError as exc:
        if exc.status_code in (403, 429):
            raise HTTPException(status_code=exc.status_code, detail=exc.message)
        rec = browser_sessions_db.create_session_record(
            session_id=sid,
            tracking_code=order["tracking_code"],
            order_id=order.get("id"),
            user_id=order.get("user_id"),
            scheme_id=scheme["id"],
            execution_mode="GUIDED_MANUAL",
            ttl_seconds=config.BROWSER_SESSION_TTL_SECONDS,
            status="ERROR",
            current_url=target_url,
            last_error=exc.message,
        )
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    snap = worker_res.get("snapshot")
    rec = browser_sessions_db.create_session_record(
        session_id=sid,
        tracking_code=order["tracking_code"],
        order_id=order.get("id"),
        user_id=order.get("user_id"),
        scheme_id=scheme["id"],
        execution_mode="CLOUD_ASSISTED",
        ttl_seconds=config.BROWSER_SESSION_TTL_SECONDS,
        status=worker_res.get("status", "ACTIVE"),
        worker_session_id=worker_res.get("session_id", sid),
        current_url=(snap or {}).get("url") or target_url,
        last_title=(snap or {}).get("title") or "",
        pending_action=(snap or {}).get("pending_action"),
    )
    return {"session": rec, "snapshot": snap, "worker_used": True}


@router.get("/sessions/{session_id}")
def get_browser_session(
    session_id: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    raw = _authorize_session(session_id, credentials, x_order_token)
    rec = browser_sessions_db.get_session_record(session_id)
    if raw.get("execution_mode") == "CLOUD_ASSISTED" and raw.get("status") not in ("CLOSED", "EXPIRED", "ERROR"):
        if browser_worker_client.is_configured():
            try:
                wst = browser_worker_client.get_status(session_id)
                rec = browser_sessions_db.update_session_record(
                    session_id,
                    status=wst.get("status"),
                    current_url=wst.get("current_url"),
                    last_title=wst.get("title"),
                    pending_action=wst.get("pending_action"),
                    clear_pending_action=wst.get("pending_action") is None,
                    last_error=wst.get("last_error"),
                    closed=wst.get("status") in ("CLOSED", "EXPIRED", "ERROR"),
                )
            except WorkerClientError:
                pass
    return rec


@router.post("/sessions/{session_id}/navigate", dependencies=[Depends(rate_limit(20, 60))])
def navigate_browser_session(
    session_id: str,
    payload: NavigateBody,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    _authorize_session(session_id, credentials, x_order_token)
    try:
        snap = browser_worker_client.navigate(session_id, payload.url)
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    rec = _sync_from_snapshot(session_id, snap, "NAVIGATED", "Navigated to approved portal page.")
    return {"session": rec, "snapshot": snap}


@router.get("/sessions/{session_id}/inspect")
def inspect_browser_session(
    session_id: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    _authorize_session(session_id, credentials, x_order_token)
    try:
        snap = browser_worker_client.inspect(session_id)
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    rec = _sync_from_snapshot(session_id, snap, "INSPECTED", "Inspected accessible page elements.")
    return {"session": rec, "snapshot": snap}


@router.get("/sessions/{session_id}/screenshot")
def screenshot_browser_session(
    session_id: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    _authorize_session(session_id, credentials, x_order_token)
    try:
        png = browser_worker_client.screenshot(session_id)
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    return Response(
        content=png,
        media_type="image/png",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/sessions/{session_id}/fill-safe", dependencies=[Depends(rate_limit(15, 60))])
def fill_safe_browser_session(
    session_id: str,
    payload: FillSafeBody,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    _authorize_session(session_id, credentials, x_order_token)
    try:
        res = browser_worker_client.fill_safe(session_id, [f.model_dump() for f in payload.fields])
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    rec = _sync_from_snapshot(
        session_id,
        res.get("snapshot"),
        "SAFE_FILL",
        f"Filled {len(res.get('filled', []))} non-security field(s); skipped {len(res.get('skipped_security_fields', []))} security field(s).",
    )
    return {"session": rec, **res}


@router.post("/sessions/{session_id}/user-input", dependencies=[Depends(rate_limit(20, 60))])
def submit_browser_user_input(
    session_id: str,
    payload: UserInputBody,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    _authorize_session(session_id, credentials, x_order_token)
    try:
        res = browser_worker_client.submit_user_input(
            session_id,
            selector=payload.selector,
            value=payload.value,
            input_kind=payload.input_kind,
        )
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    # Audit ONLY the input kind — NEVER the secret OTP/CAPTCHA/correction value!
    rec = _sync_from_snapshot(
        session_id,
        res.get("snapshot"),
        "USER_INPUT",
        f"User submitted {payload.input_kind} directly into isolated session.",
    )
    return {"session": rec, "ok": True, "input_kind": payload.input_kind, "snapshot": res.get("snapshot")}


@router.post("/sessions/{session_id}/action", dependencies=[Depends(rate_limit(20, 60))])
def click_browser_session_action(
    session_id: str,
    payload: ActionBody,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    _authorize_session(session_id, credentials, x_order_token)
    try:
        res = browser_worker_client.click(
            session_id,
            selector=payload.selector,
            explicit_user_approval=payload.explicit_user_approval,
        )
    except WorkerClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    rec = _sync_from_snapshot(
        session_id,
        res.get("snapshot"),
        "USER_APPROVED_ACTION" if payload.explicit_user_approval else "USER_CLICK",
        "User triggered approved submit action." if payload.explicit_user_approval else "User clicked page control.",
    )
    return {"session": rec, "ok": True, "snapshot": res.get("snapshot")}


@router.delete("/sessions/{session_id}")
def close_browser_session(
    session_id: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    raw = _authorize_session(session_id, credentials, x_order_token)
    if raw.get("execution_mode") == "CLOUD_ASSISTED" and browser_worker_client.is_configured():
        try:
            browser_worker_client.close_session(session_id)
        except WorkerClientError:
            pass
    rec = browser_sessions_db.update_session_record(
        session_id,
        status="CLOSED",
        clear_pending_action=True,
        closed=True,
        event_type="SESSION_CLOSED",
        event_summary="Browser session closed and isolated context purged.",
    )
    return {"ok": True, "session": rec}
