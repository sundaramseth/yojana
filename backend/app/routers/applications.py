from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.security import HTTPAuthorizationCredentials

from .. import db
from ..deps import authorize_order_access, bearer_scheme, get_current_user, get_optional_user
from ..schemas import (
    AttachVaultDocRequest,
    CitizenLookupRequest,
    CitizenOrderSummary,
    OrderCreate,
    OrderOut,
    PaymentConfirmRequest,
)
from ..security import create_guest_order_token, rate_limit
from ..validators import resolve_and_validate_upload

router = APIRouter(prefix="/api", tags=["Applications"])


@router.post(
    "/applications",
    response_model=OrderOut,
    status_code=201,
    dependencies=[Depends(rate_limit(20, 60))],
)
def create_order(
    payload: OrderCreate,
    current_user: Optional[Dict] = Depends(get_optional_user),
):
    if not payload.dpdp_consent:
        raise HTTPException(
            status_code=400,
            detail="आवेदन के लिए DPDP डेटा सहमति (Consent) आवश्यक है।",
        )
    scheme = db.get_scheme(payload.scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="चयनित योजना नहीं मिली।")

    # Never assign 'ALL' as citizen order state code; fall back to user profile state or UP
    data = payload.model_dump()
    if data.get("state_code") == "ALL":
        if current_user:
            u = db.get_user_by_id(current_user["user_id"])
            data["state_code"] = (u or {}).get("state_code") or "UP"
        else:
            data["state_code"] = "UP"

    order = db.create_order(
        data,
        authenticated_user_id=current_user["user_id"] if current_user else None,
    )
    order["order_token"] = create_guest_order_token(order["tracking_code"], order["citizen_phone"])
    return order


@router.post(
    "/citizen/lookup",
    response_model=OrderOut,
    dependencies=[Depends(rate_limit(15, 60))],
)
def citizen_lookup(payload: CitizenLookupRequest):
    order = db.citizen_lookup(payload.phone, payload.tracking_code)
    if not order:
        raise HTTPException(status_code=404, detail="मोबाइल नंबर और ट्रैकिंग कोड मेल नहीं खाते।")
    order["order_token"] = create_guest_order_token(order["tracking_code"], order["citizen_phone"])
    return order


@router.get("/citizen/orders", response_model=List[CitizenOrderSummary])
def get_citizen_order_history(
    phone: Optional[str] = Query(default=None, min_length=10, max_length=15),
    current: Dict = Depends(get_current_user),
):
    """Require authenticated citizen JWT and return only orders belonging to that user."""
    user = db.get_user_by_id(current["user_id"])
    if not user:
        raise HTTPException(status_code=404, detail="यूज़र प्रोफाइल नहीं मिला।")
    if phone and db._normalize_phone(phone) != db._normalize_phone(user["phone"]):
        raise HTTPException(status_code=403, detail="आप केवल अपने ही आवेदन देख सकते हैं।")
    return db.list_citizen_orders(user["phone"], user_id=user["id"])


@router.get("/applications/{tracking_code}", response_model=OrderOut)
def track_application(
    tracking_code: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    return authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)


@router.post(
    "/applications/{tracking_code}/documents",
    response_model=OrderOut,
    dependencies=[Depends(rate_limit(30, 60))],
)
async def upload_citizen_document(
    tracking_code: str,
    doc_type: str = Form(..., min_length=2, max_length=64),
    file: UploadFile = File(...),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    content = await file.read()
    safe_name, real_mime = resolve_and_validate_upload(file, content)
    updated = db.add_document(
        tracking_code=tracking_code,
        doc_type=doc_type.strip(),
        filename=safe_name,
        content=content,
        content_type=real_mime,
        is_receipt=False,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@router.post("/applications/{tracking_code}/attach-vault-doc", response_model=OrderOut)
def attach_vault_doc(
    tracking_code: str,
    payload: AttachVaultDocRequest,
    current: Dict = Depends(get_current_user),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
):
    authorize_order_access(tracking_code, credentials=credentials)
    try:
        updated = db.attach_vault_doc_to_order(current["user_id"], tracking_code, payload.vault_doc_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@router.delete("/applications/{tracking_code}/documents", response_model=OrderOut)
def delete_citizen_documents(
    tracking_code: str,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    updated = db.delete_citizen_documents(tracking_code)
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@router.post(
    "/applications/{tracking_code}/confirm-payment",
    response_model=OrderOut,
    dependencies=[Depends(rate_limit(15, 60))],
)
def confirm_upi_payment(
    tracking_code: str,
    payload: PaymentConfirmRequest,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    authorize_order_access(tracking_code, credentials=credentials, x_order_token=x_order_token)
    try:
        updated = db.confirm_payment(tracking_code, payload.upi_utr)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated
