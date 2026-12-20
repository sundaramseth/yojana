from typing import Dict, Optional

from fastapi import Depends, Header, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config, db
from .security import (
    constant_time_equals,
    decode_agent_token,
    decode_guest_order_token,
    decode_user_token,
)

bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="कृपया पहले अपने प्रोफाइल में लॉगिन करें।")
    payload = decode_user_token(credentials.credentials)
    raw = db.get_user_raw_by_id(payload["user_id"])
    if not raw:
        raise HTTPException(status_code=401, detail="यूज़र खाता नहीं मिला।")
    if int(payload.get("tv", 1)) != int(raw.get("token_version") or 1):
        raise HTTPException(status_code=401, detail="सेशन लॉगआउट हो चुका है, कृपया फिर से लॉगिन करें।")
    return payload


def get_optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Optional[Dict]:
    if not credentials or credentials.scheme.lower() != "bearer":
        return None
    try:
        payload = decode_user_token(credentials.credentials)
        raw = db.get_user_raw_by_id(payload["user_id"])
        if raw and int(payload.get("tv", 1)) == int(raw.get("token_version") or 1):
            return payload
    except HTTPException:
        return None
    return None


def get_current_agent(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="एडमिन/एजेंट लॉगिन टोकन आवश्यक है।")
    payload = decode_agent_token(credentials.credentials)
    agent = db.get_agent_by_id(payload["agent_id"])
    if not agent or not agent["is_active"]:
        raise HTTPException(status_code=401, detail="एजेंट खाता निष्क्रिय या अनुपलब्ध है।")
    if int(payload.get("tv", 1)) != int(agent.get("token_version") or 1):
        raise HTTPException(status_code=401, detail="एजेंट सेशन समाप्त हो गया है, कृपया फिर से लॉगिन करें।")
    return payload


def require_admin_or_cron_key(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_admin_key: Optional[str] = Header(default=None),
) -> Dict:
    if x_admin_key and constant_time_equals(x_admin_key, config.ADMIN_CRON_KEY):
        return {"agent_id": "admin-cron", "role": "admin", "state_scope": "ALL"}
    if credentials and credentials.scheme.lower() == "bearer":
        payload = decode_agent_token(credentials.credentials)
        if payload.get("role") == "admin":
            return payload
    raise HTTPException(status_code=403, detail="केवल एडमिन के लिए अनुमति है।")


def authorize_order_access(
    tracking_code: str,
    credentials: Optional[HTTPAuthorizationCredentials] = None,
    x_order_token: Optional[str] = None,
) -> Dict:
    """Enforce ownership for any order-scoped endpoint.

    Accepts any ONE of:
      1. Authenticated owner user JWT (`order.user_id == user_id` or legacy unlinked order with matching phone)
      2. Active admin/agent JWT (scoped to state)
      3. Scoped `guest_order` JWT passed via `X-Order-Token` header matching `tracking_code`
    """
    code = (tracking_code or "").strip().upper()
    order = db.get_order_by_tracking(code)
    if not order:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")

    # 1. Check Bearer JWT (user or agent)
    if credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
        # Try user token first
        try:
            u = decode_user_token(token)
            raw = db.get_user_raw_by_id(u["user_id"])
            if not raw or int(u.get("tv", 1)) != int(raw.get("token_version") or 1):
                raise HTTPException(status_code=401, detail="सेशन समाप्त हो गया है।")
            owns_by_id = bool(order.get("user_id") and str(order["user_id"]) == str(u["user_id"]))
            owns_legacy_phone = (
                order.get("user_id") is None
                and db._normalize_phone(order["citizen_phone"]) == db._normalize_phone(u.get("phone", ""))
            )
            if owns_by_id or owns_legacy_phone:
                return order
            raise HTTPException(status_code=403, detail="आपको इस आवेदन को देखने/बदलने की अनुमति नहीं है।")
        except HTTPException as user_err:
            if user_err.status_code == 403 and "यूज़र लॉगिन टोकन" not in str(user_err.detail):
                raise
            # Fallback: try agent token
            try:
                ag = decode_agent_token(token)
                agent_row = db.get_agent_by_id(ag["agent_id"])
                if agent_row and agent_row["is_active"]:
                    scope = ag.get("state_scope", "ALL")
                    if scope == "ALL" or order["state_code"] in (scope, "ALL"):
                        return order
                    raise HTTPException(status_code=403, detail="यह आवेदन आपके राज्य क्षेत्र के बाहर है।")
            except HTTPException:
                pass

    # 2. Check X-Order-Token (guest order scoped token)
    if x_order_token:
        gt = decode_guest_order_token(x_order_token)
        if (
            gt.get("tracking_code") == code
            and db._normalize_phone(gt.get("phone", "")) == db._normalize_phone(order["citizen_phone"])
        ):
            return order
        raise HTTPException(status_code=403, detail="आवेदन एक्सेस टोकन इस ट्रैकिंग कोड से मेल नहीं खाता।")

    raise HTTPException(status_code=401, detail="इस आवेदन के लिए लॉगिन या वैध ट्रैकिंग सेशन आवश्यक है।")
