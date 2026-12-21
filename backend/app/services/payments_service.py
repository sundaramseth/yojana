import hashlib
import hmac
from typing import Any, Dict

import httpx
from fastapi import HTTPException

from .. import config, db
from ..logging_config import get_logger

logger = get_logger("payments")


def get_payment_config() -> Dict[str, Any]:
    return {
        "razorpay_enabled": bool(config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET),
        "razorpay_key_id": config.RAZORPAY_KEY_ID or None,
        "upi_id": config.MERCHANT_UPI_ID,
        "merchant_name": config.MERCHANT_NAME,
        "merchant_qr_url": config.MERCHANT_QR_URL or None,
        "fee_inr": config.AGENT_ASSIST_FEE_INR,
    }


def create_razorpay_order_for_application(order: Dict[str, Any]) -> Dict[str, Any]:
    if not (config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET):
        raise HTTPException(
            status_code=503,
            detail="Razorpay ऑटो-पेमेंट अभी कॉन्फ़िगर नहीं है। RAZORPAY_KEY_ID और RAZORPAY_KEY_SECRET जोड़ें।",
        )
    if order["mode"] != "AGENT_PAID" or int(order["fee_inr"]) <= 0:
        raise HTTPException(status_code=400, detail="इस आवेदन के लिए ऑनलाइन भुगतान आवश्यक नहीं है।")
    if order["payment_status"] == "PAID":
        raise HTTPException(status_code=409, detail="इस आवेदन का भुगतान पहले ही पूरा हो चुका है।")

    amount_paise = int(order["fee_inr"]) * 100
    from . import phase7_db
    reusable = phase7_db.find_reusable_created_transaction(order["tracking_code"], amount_paise)
    if reusable and reusable.get("provider_order_id"):
        return {
            "order_id": reusable["provider_order_id"],
            "amount_paise": amount_paise,
            "currency": "INR",
            "key_id": config.RAZORPAY_KEY_ID,
            "tracking_code": order["tracking_code"],
        }

    try:
        resp = httpx.post(
            "https://api.razorpay.com/v1/orders",
            auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET),
            json={
                "amount": amount_paise,
                "currency": "INR",
                "receipt": order["tracking_code"],
                "notes": {"tracking_code": order["tracking_code"]},
            },
            timeout=15.0,
        )
    except httpx.HTTPError:
        logger.error("Razorpay order creation network error", extra={"extra_fields": {"tracking_code": order["tracking_code"]}})
        raise HTTPException(status_code=502, detail="पेमेंट गेटवे से संपर्क नहीं हो सका।")

    if resp.status_code not in (200, 201):
        err_code = ""
        err_desc = ""
        try:
            err_body = resp.json().get("error") or {}
            if isinstance(err_body, dict):
                err_code = str(err_body.get("code") or "")[:64]
                err_desc = str(err_body.get("description") or "")[:200]
        except Exception:
            err_desc = ""
        # Never log or leak API keys or raw secrets
        logger.error(
            "Razorpay order creation failed",
            extra={
                "extra_fields": {
                    "status_code": resp.status_code,
                    "error_code": err_code,
                    "error_description": err_desc,
                    "tracking_code": order["tracking_code"],
                }
            },
        )
        if resp.status_code == 401:
            detail = (
                "Razorpay authentication failed (HTTP 401). "
                "Please verify RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in Render match "
                "(no extra quotes/spaces, same test/live mode)."
            )
            if err_desc:
                detail = f"{detail} ({err_desc})"
            raise HTTPException(status_code=502, detail=detail)
        detail = f"Razorpay ऑर्डर बनाने में समस्या आई (HTTP {resp.status_code})"
        if err_desc:
            detail = f"{detail}: {err_desc}"
        raise HTTPException(status_code=502, detail=detail)

    data = resp.json()
    db.create_payment_transaction(
        order_id=order["id"],
        tracking_code=order["tracking_code"],
        provider="razorpay",
        provider_order_id=data["id"],
        amount_paise=amount_paise,
        currency="INR",
    )
    return {
        "order_id": data["id"],
        "amount_paise": amount_paise,
        "currency": "INR",
        "key_id": config.RAZORPAY_KEY_ID,
        "tracking_code": order["tracking_code"],
    }


def verify_razorpay_signature(order_id: str, payment_id: str, signature: str) -> bool:
    if not config.RAZORPAY_KEY_SECRET:
        raise HTTPException(status_code=503, detail="Razorpay कॉन्फ़िगर नहीं है।")
    body = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(config.RAZORPAY_KEY_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_and_complete_razorpay_payment(
    tracking_code: str,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
) -> Dict[str, Any]:
    if not verify_razorpay_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature):
        raise HTTPException(status_code=400, detail="पेमेंट सिग्नेचर अमान्य है — पेमेंट रिजेक्ट किया गया।")
    try:
        updated = db.mark_payment_verified_gateway(
            tracking_code=tracking_code,
            payment_ref=razorpay_payment_id,
            provider_order_id=razorpay_order_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="आवेदन नहीं मिला।")
    return updated


def verify_webhook_signature(raw_body: bytes, signature: str) -> bool:
    if not config.RAZORPAY_WEBHOOK_SECRET or not signature:
        return False
    expected = hmac.new(config.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)
