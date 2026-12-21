"""Phase 7 — Full Admin Dashboard APIs with Strict Role-Based Access Control (RBAC).

Every endpoint requires `require_admin_or_cron_key` (admin JWT or X-Admin-Key).
Citizen JWTs, agent-role JWTs, and unauthenticated requests are strictly denied (401/403).
"""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .. import db
from ..agents.scheme_agent import is_official_gov_url
from ..automation.portal_configs import get_portal_config, list_portals
from ..deps import require_admin_or_cron_key
from ..services import phase7_db

router = APIRouter(prefix="/api/admin", tags=["Admin Dashboard (RBAC)"])


class RefundDecisionBody(BaseModel):
    status: Literal["PROCESSED", "FAILED"]
    provider_refund_id: Optional[str] = Field(default=None, max_length=80)
    admin_note: Optional[str] = Field(default=None, max_length=400)


class WorkflowStatusBody(BaseModel):
    workflow_status: Literal[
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
    ]
    portal_reference_no: Optional[str] = Field(default=None, max_length=64)
    portal_confirmed: bool = False
    note_hi: Optional[str] = Field(default=None, max_length=400)


class AdminSchemePatchBody(BaseModel):
    is_active: Optional[bool] = None
    automation_policy: Optional[Literal["PERMITTED_ASSISTED", "GUIDED_MANUAL_ONLY", "BLOCKED"]] = None
    official_url: Optional[str] = Field(default=None, max_length=500)
    agent_fee_inr: Optional[int] = Field(default=None, ge=0, le=5000)


class AdminPortalPatchBody(BaseModel):
    automation_policy: Literal["MOCK_TEST_PERMITTED", "GUIDED_MANUAL_ONLY", "PERMITTED_ASSISTED", "BLOCKED"]
    enabled: bool = True
    notes: Optional[str] = Field(default=None, max_length=500)


class AdminSupportPatchBody(BaseModel):
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED", "CLOSED"]
    admin_note: Optional[str] = Field(default=None, max_length=500)


@router.get("/overview")
def admin_overview(_admin: Dict = Depends(require_admin_or_cron_key)):
    return phase7_db.get_admin_overview()


@router.get("/payments")
def admin_list_payments(
    status: Optional[str] = Query(default=None),
    _admin: Dict = Depends(require_admin_or_cron_key),
):
    return phase7_db.list_all_payments_and_refunds(status=status)


@router.post("/payments/refunds/{refund_id}/process")
def admin_process_refund(
    refund_id: str,
    payload: RefundDecisionBody,
    admin: Dict = Depends(require_admin_or_cron_key),
):
    try:
        res = phase7_db.process_refund_decision(
            refund_id=refund_id,
            new_status=payload.status,
            admin_id=str(admin.get("agent_id") or "admin"),
            provider_refund_id=payload.provider_refund_id,
            admin_note=payload.admin_note,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not res:
        raise HTTPException(status_code=404, detail="Refund request not found.")
    return res


@router.get("/applications/failed")
def admin_list_failed_applications(_admin: Dict = Depends(require_admin_or_cron_key)):
    orders = db.list_agent_orders(status="ALL", state_scope="ALL")
    return [
        o for o in orders
        if (o.get("workflow_status") in ("SUBMISSION_FAILED", "MANUAL_ASSISTANCE_REQUIRED"))
        or (o.get("payment_status") == "FAILED")
        or (o.get("status") == "REJECTED")
    ]


@router.patch("/applications/{tracking_code}/workflow-status")
def admin_update_workflow_status(
    tracking_code: str,
    payload: WorkflowStatusBody,
    admin: Dict = Depends(require_admin_or_cron_key),
):
    try:
        updated = phase7_db.update_order_workflow_status(
            tracking_code=tracking_code,
            target_status=payload.workflow_status,
            actor_id=str(admin.get("agent_id") or "admin"),
            actor_role="admin",
            portal_reference_no=payload.portal_reference_no,
            portal_confirmed=payload.portal_confirmed,
            note_hi=payload.note_hi,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="Application not found.")
    return updated


@router.get("/schemes")
def admin_list_schemes(_admin: Dict = Depends(require_admin_or_cron_key)):
    with db._ConnCtx() as conn:
        rows = db._query_all(conn, "SELECT * FROM schemes ORDER BY state_code, id")
    return [
        {
            "id": r["id"],
            "state_code": r["state_code"],
            "category": r["category"],
            "name_en": r["name_en"],
            "name_hi": r["name_hi"],
            "official_url": r["official_url"],
            "agent_fee_inr": int(r.get("agent_fee_inr") or 50),
            "automation_policy": r.get("automation_policy") or "GUIDED_MANUAL_ONLY",
            "is_active": bool(r.get("is_active", True)),
        }
        for r in rows
    ]


@router.patch("/schemes/{scheme_id}")
def admin_update_scheme(
    scheme_id: str,
    payload: AdminSchemePatchBody,
    admin: Dict = Depends(require_admin_or_cron_key),
):
    if payload.official_url is not None and not is_official_gov_url(payload.official_url):
        raise HTTPException(status_code=400, detail="official_url must be a valid HTTPS .gov.in or .nic.in URL.")
    now = db._now_iso()
    with db._ConnCtx() as conn:
        existing = db._query_one(conn, "SELECT * FROM schemes WHERE id = ?", (scheme_id,))
        if not existing:
            raise HTTPException(status_code=404, detail="Scheme not found.")
        sets = ["updated_at = ?"]
        params: List[Any] = [now]
        if payload.is_active is not None:
            sets.append("is_active = ?")
            params.append(db._bool_val(payload.is_active))
        if payload.automation_policy is not None:
            sets.append("automation_policy = ?")
            params.append(payload.automation_policy)
        if payload.official_url is not None:
            sets.append("official_url = ?")
            params.append(payload.official_url.strip())
        if payload.agent_fee_inr is not None:
            sets.append("agent_fee_inr = ?")
            params.append(int(payload.agent_fee_inr))
        params.append(scheme_id)
        db._execute(conn, f"UPDATE schemes SET {', '.join(sets)} WHERE id = ?", tuple(params))
        db._log_audit(conn, "admin", str(admin.get("agent_id") or "admin"), "SCHEME_UPDATED", scheme_id, payload.model_dump(exclude_none=True))
        conn.commit()
    return {"ok": True, "scheme_id": scheme_id, **payload.model_dump(exclude_none=True)}


@router.get("/portals")
def admin_list_portals(_admin: Dict = Depends(require_admin_or_cron_key)):
    overrides = phase7_db.get_portal_runtime_overrides()
    out = []
    for p in list_portals():
        ov = overrides.get(p.portal_id) or {}
        out.append({
            "portal_id": p.portal_id,
            "scheme_id": p.scheme_id,
            "name_en": p.name_en,
            "official_url": p.official_url,
            "selected_pilot_portal": p.selected_pilot_portal,
            "automation_policy": ov.get("automation_policy") or p.automation_policy,
            "enabled": ov.get("enabled", True),
            "notes": ov.get("notes") or p.selection_note,
            "updated_at": ov.get("updated_at"),
        })
    return out


@router.patch("/portals/{portal_id}")
def admin_update_portal_config(
    portal_id: str,
    payload: AdminPortalPatchBody,
    admin: Dict = Depends(require_admin_or_cron_key),
):
    if not get_portal_config(portal_id):
        raise HTTPException(status_code=404, detail="Portal configuration not found.")
    return phase7_db.upsert_portal_runtime_config(
        portal_id=portal_id,
        automation_policy=payload.automation_policy,
        enabled=payload.enabled,
        notes=payload.notes,
        admin_id=str(admin.get("agent_id") or "admin"),
    )


@router.get("/support")
def admin_list_support(
    status: Optional[str] = Query(default=None),
    _admin: Dict = Depends(require_admin_or_cron_key),
):
    return phase7_db.admin_list_support_requests(status=status)


@router.patch("/support/{ticket_id}")
def admin_update_support(
    ticket_id: str,
    payload: AdminSupportPatchBody,
    admin: Dict = Depends(require_admin_or_cron_key),
):
    res = phase7_db.admin_update_support_request(
        ticket_id=ticket_id,
        status=payload.status,
        admin_note=payload.admin_note,
        admin_id=str(admin.get("agent_id") or "admin"),
    )
    if not res:
        raise HTTPException(status_code=404, detail="Support request not found.")
    return res


@router.get("/audit-logs")
def admin_audit_logs(
    limit: int = Query(default=100, ge=1, le=200),
    _admin: Dict = Depends(require_admin_or_cron_key),
):
    return phase7_db.list_audit_logs(limit=limit)


@router.get("/metrics")
def admin_metrics(_admin: Dict = Depends(require_admin_or_cron_key)):
    from ..agents import gemini_client
    from ..observability import evaluate_alerts, metrics_store
    from ..routers import browser_sessions as browser_router_mod
    from ..services.browser_worker_client import WorkerClientError

    db_ok = db.ping_db()
    m = metrics_store.snapshot()
    ov = phase7_db.get_admin_overview()
    ai_usage = gemini_client.get_usage_summary()

    worker_info: Dict[str, Any] = {"configured": browser_router_mod.browser_worker_client.is_configured(), "ok": False}
    if worker_info["configured"]:
        try:
            worker_info.update(browser_router_mod.browser_worker_client.health())
        except WorkerClientError as exc:
            worker_info["error"] = exc.message

    alerts = evaluate_alerts(
        db_ok=db_ok,
        metrics=m,
        failed_payments=int(ov["payments"]["failed_count"]),
        pending_refunds=int(ov["payments"]["pending_refund_requests"]),
        open_tickets=int(ov["open_support_requests"]),
    )
    return {
        "ok": db_ok and not any(a["severity"] == "CRITICAL" for a in alerts),
        "database_ok": db_ok,
        "http": m,
        "payments": ov["payments"],
        "ai_usage": ai_usage,
        "browser_worker": worker_info,
        "alerts": alerts,
    }
