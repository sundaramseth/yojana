"""Phase 7 — Citizen Support Requests API."""

from typing import Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import db
from ..deps import get_current_user, get_optional_user
from ..security import rate_limit
from ..services import phase7_db

router = APIRouter(prefix="/api/support", tags=["Support Requests"])


class SupportRequestCreate(BaseModel):
    tracking_code: Optional[str] = Field(default=None, max_length=32)
    citizen_name: str = Field(..., min_length=2, max_length=100)
    citizen_phone: str = Field(..., min_length=10, max_length=15)
    category: Literal["PAYMENT", "APPLICATION", "DOCUMENT", "PORTAL", "OTHER"] = "OTHER"
    subject: str = Field(..., min_length=3, max_length=160)
    message: str = Field(..., min_length=5, max_length=1500)


@router.post("", status_code=201, dependencies=[Depends(rate_limit(10, 60))])
def create_support_ticket(
    payload: SupportRequestCreate,
    current_user: Optional[Dict] = Depends(get_optional_user),
):
    if payload.tracking_code:
        order = db.get_order_by_tracking(payload.tracking_code)
        if not order:
            raise HTTPException(status_code=404, detail="आवेदन ट्रैकिंग कोड नहीं मिला।")
    return phase7_db.create_support_request(
        tracking_code=payload.tracking_code,
        user_id=current_user["user_id"] if current_user else None,
        citizen_name=payload.citizen_name.strip(),
        citizen_phone=payload.citizen_phone.strip(),
        category=payload.category,
        subject=payload.subject.strip(),
        message=payload.message.strip(),
    )


@router.get("/my")
def list_my_support_tickets(current_user: Dict = Depends(get_current_user)):
    return phase7_db.list_user_support_requests(current_user["user_id"])
