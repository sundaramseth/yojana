import json
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials

from .. import db
from ..deps import authorize_order_access, bearer_scheme
from ..logging_config import get_logger
from ..schemas import PaymentConfigOut, RazorpayOrderOut, RazorpayVerifyRequest
from ..security import rate_limit
from ..services import payments_service

logger = get_logger("payments")
router = APIRouter(prefix="/api/payments", tags=["Payments"])


@router.get("/config", response_model=PaymentConfigOut)
def get_payment_config():
    return payments_service.get_payment_config()


@router.post(
    "/razorpay/create-order",
    response_model=RazorpayOrderOut,
    dependencies=[Depends(rate_limit(15, 60))],
)
def razorpay_create_order(
    tracking_code: str = Query(..., min_length=4, max_length=32),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    order = authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    return payments_service.create_razorpay_order_for_application(order)


@router.post(
    "/razorpay/verify",
    dependencies=[Depends(rate_limit(20, 60))],
)
def razorpay_verify_payment(
    payload: RazorpayVerifyRequest,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    authorize_order_access(payload.tracking_code, credentials=credentials, x_order_token=x_order_token)
    return payments_service.verify_and_complete_razorpay_payment(
        tracking_code=payload.tracking_code,
        razorpay_order_id=payload.razorpay_order_id,
        razorpay_payment_id=payload.razorpay_payment_id,
        razorpay_signature=payload.razorpay_signature,
    )


@router.post("/razorpay/webhook")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: Optional[str] = Header(default=None),
    x_razorpay_event_id: Optional[str] = Header(default=None),
):
    raw_body = await request.body()
    if not payments_service.verify_webhook_signature(raw_body, x_razorpay_signature or ""):
        raise HTTPException(status_code=400, detail="Invalid Razorpay webhook signature.")

    try:
        event = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid webhook JSON payload.")

    event_type = str(event.get("event") or "")
    event_id = x_razorpay_event_id or str(event.get("id") or "")
    if event_id and not db.mark_webhook_event_processed(event_id, event_type):
        return {"ok": True, "duplicate": True}

    if event_type in ("payment.captured", "order.paid"):
        entity = event.get("payload", {}).get("payment", {}).get("entity", {})
        rzp_order_id = entity.get("order_id")
        rzp_payment_id = entity.get("id")
        amount_paise = entity.get("amount")
        if rzp_order_id and rzp_payment_id:
            tx = db.get_payment_transaction_by_order_id(rzp_order_id)
            if tx:
                try:
                    db.mark_payment_verified_gateway(
                        tracking_code=tx["tracking_code"],
                        payment_ref=rzp_payment_id,
                        provider_order_id=rzp_order_id,
                        amount_paise=int(amount_paise) if amount_paise is not None else None,
                    )
                except ValueError as e:
                    logger.warning(
                        "Webhook payment rejected validation",
                        extra={"extra_fields": {"tracking_code": tx["tracking_code"], "reason": str(e)}},
                    )
    return {"ok": True}
