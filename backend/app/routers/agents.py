from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from .. import db
from ..deps import get_current_agent, require_admin_or_cron_key
from ..schemas import (
    AgentCreateRequest,
    AgentLoginRequest,
    AgentLoginResponse,
    AgentOut,
    OrderOut,
    OrderStatusUpdate,
    OtpRequestResponse,
    VerifyPaymentRequest,
)
from ..security import create_agent_token, rate_limit, verify_password
from ..validators import resolve_and_validate_upload

router = APIRouter(prefix="/api", tags=["Agent & Admin"])


@router.post(
    "/agent/login",
    response_model=AgentLoginResponse,
    dependencies=[Depends(rate_limit(10, 60))],
)
def agent_login(payload: AgentLoginRequest):
    agent = db.get_agent_by_phone(payload.phone)
    if not agent or not agent["is_active"]:
        raise HTTPException(status_code=401, detail="मोबाइल नंबर या पासवर्ड गलत है।")
    if not verify_password(payload.password, agent["password_hash"]):
        raise HTTPException(status_code=401, detail="मोबाइल नंबर या पासवर्ड गलत है।")

    token = create_agent_token(
        agent_id=str(agent["id"]),
        role=agent["role"],
        state_scope=agent["state_scope"],
        name=agent["name"],
        token_version=int(agent.get("token_version") or 1),
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "agent": {
            "id": str(agent["id"]),
            "name": agent["name"],
            "phone": agent["phone"],
            "role": agent["role"],
            "state_scope": agent["state_scope"],
            "is_active": bool(agent["is_active"]),
            "created_at": str(agent["created_at"]),
        },
    }


@router.get("/agent/orders", response_model=List[OrderOut])
def list_orders_for_agent(
    status: Optional[str] = None,
    agent: Dict = Depends(get_current_agent),
):
    return db.list_agent_orders(status=status, state_scope=agent.get("state_scope", "ALL"))


@router.post("/agent/orders/{tracking_code}/verify-payment", response_model=OrderOut)
def agent_verify_payment(
    tracking_code: str,
    payload: VerifyPaymentRequest,
    agent: Dict = Depends(get_current_agent),
):
    updated = db.verify_order_payment(
        tracking_code=tracking_code,
        agent_id=agent["agent_id"],
        verified=payload.verified,
        note_hi=payload.note_hi,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ऑर्डर नहीं मिला।")
    return updated


@router.post("/agent/orders/{tracking_code}/request-otp", response_model=OtpRequestResponse)
def agent_request_otp(
    tracking_code: str,
    agent: Dict = Depends(get_current_agent),
):
    res = db.request_otp(
        tracking_code=tracking_code,
        agent_id=agent["agent_id"],
        agent_name=agent.get("name", "Admin"),
    )
    if not res:
        raise HTTPException(status_code=404, detail="ऑर्डर नहीं मिला।")
    return res


@router.patch("/agent/orders/{tracking_code}/status", response_model=OrderOut)
def agent_update_status(
    tracking_code: str,
    payload: OrderStatusUpdate,
    agent: Dict = Depends(get_current_agent),
):
    try:
        updated = db.update_order_status(
            tracking_code=tracking_code,
            status=payload.status,
            message_hi=payload.message_hi,
            agent_id=agent["agent_id"],
            agent_name=agent.get("name", "Admin"),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="ऑर्डर नहीं मिला।")
    return updated


@router.post("/agent/orders/{tracking_code}/receipt", response_model=OrderOut)
async def agent_upload_receipt(
    tracking_code: str,
    file: UploadFile = File(...),
    _agent: Dict = Depends(get_current_agent),
):
    content = await file.read()
    safe_name, real_mime = resolve_and_validate_upload(file, content)
    updated = db.add_document(
        tracking_code=tracking_code,
        doc_type="सरकारी रसीद (Receipt)",
        filename=safe_name,
        content=content,
        content_type=real_mime,
        is_receipt=True,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ऑर्डर नहीं मिला।")
    return updated


@router.get("/admin/agents", response_model=List[AgentOut])
def admin_list_agents(_admin: Dict = Depends(require_admin_or_cron_key)):
    return db.list_agents()


@router.post("/admin/agents", response_model=AgentOut)
def admin_upsert_agent(
    payload: AgentCreateRequest,
    admin: Dict = Depends(require_admin_or_cron_key),
):
    try:
        return db.upsert_agent(payload.model_dump(), actor_id=admin.get("agent_id"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/admin/cleanup-expired-docs")
def admin_cleanup_expired_docs(admin: Dict = Depends(require_admin_or_cron_key)):
    deleted_count = db.cleanup_expired_docs(actor_id=admin.get("agent_id"))
    return {"ok": True, "deleted_documents": deleted_count}
