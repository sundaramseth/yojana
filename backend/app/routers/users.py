from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import db
from ..deps import get_current_user, get_optional_user
from ..schemas import (
    ConsentCreateRequest,
    ConsentOut,
    OrderOut,
    UserAuthResponse,
    UserLoginRequest,
    UserMeResponse,
    UserRegisterRequest,
    UserUpdateRequest,
)
from ..security import create_user_token, get_client_ip, hash_ip, rate_limit, verify_password

router = APIRouter(prefix="/api", tags=["Users"])


@router.post(
    "/users/register",
    response_model=UserAuthResponse,
    status_code=201,
    dependencies=[Depends(rate_limit(20, 60))],
)
def user_register(payload: UserRegisterRequest):
    try:
        user = db.create_user(payload.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    token = create_user_token(user["id"], user["phone"], user["name"], token_version=1)
    _, stats = db.get_user_orders_and_stats(user["id"], user["phone"])
    return {"access_token": token, "token_type": "bearer", "user": user, "stats": stats}


@router.post(
    "/users/login",
    response_model=UserAuthResponse,
    dependencies=[Depends(rate_limit(15, 60))],
)
def user_login(payload: UserLoginRequest):
    raw = db.get_user_by_phone(payload.phone)
    if not raw:
        raise HTTPException(status_code=401, detail="मोबाइल नंबर या पिन गलत है।")
    if db.is_user_locked(raw):
        raise HTTPException(
            status_code=423,
            detail="अधिक गलत प्रयासों के कारण खाता अस्थायी रूप से लॉक है। कृपया 15 मिनट बाद प्रयास करें।",
        )
    if not verify_password(payload.pin, raw["pin_hash"]):
        locked = db.record_failed_user_login(str(raw["id"]), raw.get("failed_login_attempts", 0))
        if locked:
            raise HTTPException(
                status_code=423,
                detail="अधिक गलत प्रयासों के कारण खाता 15 मिनट के लिए लॉक किया गया।",
            )
        raise HTTPException(status_code=401, detail="मोबाइल नंबर या पिन गलत है।")

    if raw.get("failed_login_attempts", 0) > 0 or raw.get("locked_until"):
        db.reset_user_login_failures(str(raw["id"]))
    user = db._format_user(raw)
    tv = int(raw.get("token_version") or 1)
    token = create_user_token(user["id"], user["phone"], user["name"], token_version=tv)
    _, stats = db.get_user_orders_and_stats(user["id"], user["phone"])
    return {"access_token": token, "token_type": "bearer", "user": user, "stats": stats}


@router.post("/users/logout")
def user_logout(current: Dict = Depends(get_current_user)):
    db.bump_user_token_version(current["user_id"])
    return {"ok": True}


@router.get("/users/me", response_model=UserMeResponse)
def user_me(current: Dict = Depends(get_current_user)):
    user = db.get_user_by_id(current["user_id"])
    if not user:
        raise HTTPException(status_code=404, detail="यूज़र प्रोफाइल नहीं मिला।")
    _, stats = db.get_user_orders_and_stats(user["id"], user["phone"])
    return {"user": user, "stats": stats}


@router.patch("/users/me", response_model=UserMeResponse)
def user_update(payload: UserUpdateRequest, current: Dict = Depends(get_current_user)):
    user = db.update_user(current["user_id"], payload.model_dump(exclude_unset=True))
    if not user:
        raise HTTPException(status_code=404, detail="यूज़र प्रोफाइल नहीं मिला।")
    _, stats = db.get_user_orders_and_stats(user["id"], user["phone"])
    return {"user": user, "stats": stats}


@router.get("/users/me/orders", response_model=List[OrderOut])
def user_my_orders(current: Dict = Depends(get_current_user)):
    user = db.get_user_by_id(current["user_id"])
    if not user:
        raise HTTPException(status_code=404, detail="यूज़र प्रोफाइल नहीं मिला।")
    orders, _ = db.get_user_orders_and_stats(user["id"], user["phone"])
    return orders


@router.post("/consents", response_model=ConsentOut, status_code=201)
def record_dpdp_consent(
    payload: ConsentCreateRequest,
    request: Request,
    current_user: Dict | None = Depends(get_optional_user),
):
    return db.record_consent(
        purpose=payload.purpose,
        granted=payload.granted,
        user_id=current_user["user_id"] if current_user else None,
        tracking_code=payload.tracking_code,
        policy_version=payload.policy_version,
        ip_hash=hash_ip(get_client_ip(request)),
    )


@router.get("/consents/me", response_model=List[ConsentOut])
def list_my_consents(current: Dict = Depends(get_current_user)):
    return db.list_user_consents(current["user_id"])
