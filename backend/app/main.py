import hashlib
import hmac
import os
from contextlib import asynccontextmanager
from typing import Dict, List, Optional

import httpx
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import ai_assistant, config, db, storage
from .models import (
    AgentCreateRequest,
    AgentLoginRequest,
    AgentLoginResponse,
    AgentOut,
    AiPrepareFormRequest,
    AiPrepareFormResponse,
    AttachVaultDocRequest,
    CitizenLookupRequest,
    CitizenOrderSummary,
    EligibilityRequest,
    OrderCreate,
    OrderOut,
    OrderStatusUpdate,
    OtpRequestResponse,
    PaymentConfigOut,
    PaymentConfirmRequest,
    RazorpayOrderOut,
    RazorpayVerifyRequest,
    SchemeOut,
    UserAuthResponse,
    UserLoginRequest,
    UserMeResponse,
    UserRegisterRequest,
    UserUpdateRequest,
    VaultDocOut,
    VerifyPaymentRequest,
)
from .security import (
    create_agent_token,
    create_user_token,
    decode_agent_token,
    decode_user_token,
    rate_limit,
    verify_password,
    verify_signed_file_token,
)

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf", ".webp"}
MIME_TO_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB

bearer_scheme = HTTPBearer(auto_error=False)


def _resolve_upload_file(file: UploadFile) -> tuple[str, str]:
    """Validate JPG/PNG/WEBP/PDF using filename extension OR MIME type (handles compressed blobs)."""
    orig_name = os.path.basename(file.filename or "")
    ext = os.path.splitext(orig_name)[1].lower()
    ctype = (file.content_type or "").lower().split(";")[0].strip()

    if ext not in ALLOWED_EXTENSIONS:
        inferred = MIME_TO_EXT.get(ctype)
        if not inferred:
            raise HTTPException(
                status_code=400,
                detail="केवल JPG, PNG, WEBP या PDF फाइल ही अपलोड करें।",
            )
        ext = inferred
        base = os.path.splitext(orig_name)[0] or "document"
        orig_name = f"{base}{ext}"

    if not ctype or ctype == "application/octet-stream":
        ctype = next((m for m, e in MIME_TO_EXT.items() if e == ext), "application/octet-stream")
    return orig_name, ctype


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="कृपया पहले अपने प्रोफाइल में लॉगिन करें।")
    return decode_user_token(credentials.credentials)


def get_current_agent(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> Dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="एडमिन/एजेंट लॉगिन टोकन आवश्यक है।")
    return decode_agent_token(credentials.credentials)


def require_admin_or_cron_key(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_admin_key: Optional[str] = Header(default=None),
) -> Dict:
    if x_admin_key and x_admin_key == config.ADMIN_CRON_KEY:
        return {"agent_id": "admin-cron", "role": "admin", "state_scope": "ALL"}
    if credentials and credentials.scheme.lower() == "bearer":
        payload = decode_agent_token(credentials.credentials)
        if payload.get("role") == "admin":
            return payload
    raise HTTPException(status_code=403, detail="केवल एडमिन के लिए अनुमति है।")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(
    title=config.APP_NAME,
    version="2.3.0",
    description="End-User Production API for Yojana Sahayak (Document Vault, Dedup, Payment Verification, AI Assistant)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=config.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root():
    return {
        "app": config.APP_NAME,
        "version": "2.3.0",
        "status": "running",
        "agent_fee_inr": config.AGENT_ASSIST_FEE_INR,
        "disclaimer_hi": config.DISCLAIMER_HI,
        "disclaimer_en": config.DISCLAIMER_EN,
    }


@app.get("/health")
def health():
    return {
        "ok": True,
        "db_mode": "postgresql" if db.is_postgres() else "sqlite",
        "storage_mode": "supabase" if storage._use_supabase_storage() else "local_signed",
        "ai_gemini_configured": bool(config.GEMINI_API_KEY),
        "razorpay_configured": bool(config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET),
    }


# ================= PAYMENTS CONFIG & RAZORPAY AUTO-VERIFY =================
@app.get("/api/payments/config", response_model=PaymentConfigOut)
def get_payment_config():
    return {
        "razorpay_enabled": bool(config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET),
        "razorpay_key_id": config.RAZORPAY_KEY_ID or None,
        "upi_id": config.MERCHANT_UPI_ID,
        "merchant_name": config.MERCHANT_NAME,
        "merchant_qr_url": config.MERCHANT_QR_URL or None,
        "fee_inr": config.AGENT_ASSIST_FEE_INR,
    }


@app.post("/api/payments/razorpay/create-order", response_model=RazorpayOrderOut)
def razorpay_create_order(tracking_code: str = Query(...)):
    if not (config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET):
        raise HTTPException(
            status_code=503,
            detail="Razorpay ऑटो-पेमेंट अभी कॉन्फ़िगर नहीं है। Render में RAZORPAY_KEY_ID और RAZORPAY_KEY_SECRET जोड़ें।",
        )
    order = db.get_order_by_tracking(tracking_code)
    if not order:
        raise HTTPException(status_code=404, detail="आवेदन नहीं मिला।")
    amount_paise = int(order["fee_inr"]) * 100
    resp = httpx.post(
        "https://api.razorpay.com/v1/orders",
        auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET),
        json={
            "amount": amount_paise,
            "currency": "INR",
            "receipt": order["tracking_code"],
        },
        timeout=15,
    )
    if resp.status_code not in (200, 201):
        raise HTTPException(status_code=502, detail="Razorpay ऑर्डर बनाने में समस्या आई।")
    data = resp.json()
    return {
        "order_id": data["id"],
        "amount_paise": amount_paise,
        "currency": "INR",
        "key_id": config.RAZORPAY_KEY_ID,
        "tracking_code": order["tracking_code"],
    }


@app.post("/api/payments/razorpay/verify", response_model=OrderOut)
def razorpay_verify_payment(payload: RazorpayVerifyRequest):
    if not config.RAZORPAY_KEY_SECRET:
        raise HTTPException(status_code=503, detail="Razorpay कॉन्फ़िगर नहीं है।")
    body = f"{payload.razorpay_order_id}|{payload.razorpay_payment_id}".encode("utf-8")
    expected = hmac.new(config.RAZORPAY_KEY_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, payload.razorpay_signature):
        raise HTTPException(status_code=400, detail="पेमेंट सिग्नेचर अमान्य है — पेमेंट रिजेक्ट किया गया।")
    updated = db.mark_payment_verified_gateway(payload.tracking_code, payload.razorpay_payment_id)
    if not updated:
        raise HTTPException(status_code=404, detail="आवेदन नहीं मिला।")
    return updated


# ================= USER PROFILES & DOCUMENT VAULT =================
@app.post(
    "/api/users/register",
    response_model=UserAuthResponse,
    status_code=201,
    dependencies=[Depends(rate_limit(20, 60))],
)
def user_register(payload: UserRegisterRequest):
    try:
        user = db.create_user(payload.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    token = create_user_token(user["id"], user["phone"], user["name"])
    _, stats = db.get_user_orders_and_stats(user["phone"])
    return {"access_token": token, "token_type": "bearer", "user": user, "stats": stats}


@app.post(
    "/api/users/login",
    response_model=UserAuthResponse,
    dependencies=[Depends(rate_limit(15, 60))],
)
def user_login(payload: UserLoginRequest):
    raw = db.get_user_by_phone(payload.phone)
    if not raw or not verify_password(payload.pin, raw["pin_hash"]):
        raise HTTPException(status_code=401, detail="मोबाइल नंबर या पिन गलत है।")
    user = db._format_user(raw)
    token = create_user_token(user["id"], user["phone"], user["name"])
    _, stats = db.get_user_orders_and_stats(user["phone"])
    return {"access_token": token, "token_type": "bearer", "user": user, "stats": stats}


@app.get("/api/users/me", response_model=UserMeResponse)
def user_me(current: Dict = Depends(get_current_user)):
    user = db.get_user_by_id(current["user_id"])
    if not user:
        raise HTTPException(status_code=404, detail="यूज़र प्रोफाइल नहीं मिला।")
    _, stats = db.get_user_orders_and_stats(user["phone"])
    return {"user": user, "stats": stats}


@app.patch("/api/users/me", response_model=UserMeResponse)
def user_update(payload: UserUpdateRequest, current: Dict = Depends(get_current_user)):
    user = db.update_user(current["user_id"], payload.model_dump(exclude_unset=True))
    if not user:
        raise HTTPException(status_code=404, detail="यूज़र प्रोफाइल नहीं मिला।")
    _, stats = db.get_user_orders_and_stats(user["phone"])
    return {"user": user, "stats": stats}


@app.get("/api/users/me/orders", response_model=List[OrderOut])
def user_my_orders(current: Dict = Depends(get_current_user)):
    user = db.get_user_by_id(current["user_id"])
    if not user:
        raise HTTPException(status_code=404, detail="यूज़र प्रोफाइल नहीं मिला।")
    orders, _ = db.get_user_orders_and_stats(user["phone"])
    return orders


@app.get("/api/users/me/vault", response_model=List[VaultDocOut])
def user_list_vault(current: Dict = Depends(get_current_user)):
    return db.list_vault_documents(current["user_id"])


@app.post("/api/users/me/vault", response_model=VaultDocOut, status_code=201)
async def user_upload_vault_doc(
    doc_type: str = Form(...),
    file: UploadFile = File(...),
    current: Dict = Depends(get_current_user),
):
    safe_name, ctype = _resolve_upload_file(file)
    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="फाइल का आकार 5 MB से कम होना चाहिए।")
    return db.add_vault_document(
        user_id=current["user_id"],
        doc_type=doc_type,
        filename=safe_name,
        content=content,
        content_type=ctype,
    )


@app.delete("/api/users/me/vault/{doc_id}")
def user_delete_vault_doc(doc_id: str, current: Dict = Depends(get_current_user)):
    ok = db.delete_vault_document(current["user_id"], doc_id)
    if not ok:
        raise HTTPException(status_code=404, detail="वॉल्ट डॉक्यूमेंट नहीं मिला।")
    return {"ok": True}


# ================= AI ASSISTANT =================
@app.post("/api/ai/prepare-form", response_model=AiPrepareFormResponse)
def ai_prepare_form(payload: AiPrepareFormRequest):
    scheme = db.get_scheme(payload.scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली।")
    profile = payload.model_dump()
    if payload.tracking_code:
        order = db.get_order_by_tracking(payload.tracking_code)
        if order:
            profile["citizen_name"] = profile.get("citizen_name") or order["citizen_name"]
            profile["citizen_phone"] = profile.get("citizen_phone") or order["citizen_phone"]
            profile["state_code"] = profile.get("state_code") or order["state_code"]
            profile["district"] = profile.get("district") or order.get("district")
    return ai_assistant.build_form_assistant_plan(scheme, profile, lang=payload.lang)




@app.post("/api/ai/verify-document")
async def ai_verify_document(
    doc_type: str = Form(...),
    file: UploadFile = File(...),
):
    safe_name, ctype = _resolve_upload_file(file)
    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="फाइल का आकार 5 MB से कम होना चाहिए।")
    res = ai_assistant.verify_document_with_ai(doc_type, content, ctype)
    res["filename"] = safe_name
    return res


@app.post("/api/ai/chat")
def ai_chat(payload: dict):
    scheme_id = str(payload.get("scheme_id") or "")
    message = str(payload.get("message") or "").strip()
    if not scheme_id or not message:
        raise HTTPException(status_code=400, detail="scheme_id और message आवश्यक हैं।")
    scheme = db.get_scheme(scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली।")
    return ai_assistant.chat_with_scheme_ai(
        scheme=scheme,
        message=message,
        missing_docs=payload.get("missing_docs") or [],
        profile=payload.get("profile") or {},
        lang=str(payload.get("lang") or "hi"),
    )


@app.post("/api/ai/sync-schemes")
def ai_sync_schemes(
    save: bool = Query(default=True),
    admin: Dict = Depends(require_admin_or_cron_key),
):
    existing_ids = [s["id"] for s in db.list_schemes()]
    result = ai_assistant.check_live_scheme_updates(existing_ids=existing_ids)
    if save and result.get("ok") and result.get("suggestions"):
        saved_count = db.upsert_schemes(result["suggestions"])
        result["saved_count"] = saved_count
    return result


# ================= SCHEMES & ELIGIBILITY =================
@app.get("/api/schemes", response_model=List[SchemeOut])
def get_schemes(
    state: Optional[str] = Query(default=None, pattern="^(UP|MP|ALL)$"),
    category: Optional[str] = None,
    age: Optional[int] = Query(default=None, ge=0, le=120),
    gender: Optional[str] = None,
    income: Optional[int] = Query(default=None, ge=0),
    occupation: Optional[str] = None,
):
    return db.list_schemes(
        state=state,
        category=category,
        age=age,
        gender=gender,
        income=income,
        occupation=occupation,
    )


@app.get("/api/schemes/{scheme_id}", response_model=SchemeOut)
def get_scheme_detail(scheme_id: str):
    scheme = db.get_scheme(scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली (Scheme not found)")
    return scheme


@app.post("/api/eligibility", response_model=List[SchemeOut])
def check_scheme_eligibility(payload: EligibilityRequest):
    return db.list_schemes(
        state=payload.state,
        category=payload.category,
        age=payload.age,
        gender=payload.gender,
        income=payload.annual_income_inr,
        occupation=payload.occupation,
    )


# ================= CITIZEN ORDERS, LOOKUP & DOCUMENTS =================
@app.post(
    "/api/applications",
    response_model=OrderOut,
    status_code=201,
    dependencies=[Depends(rate_limit(20, 60))],
)
def create_order(payload: OrderCreate):
    if not payload.dpdp_consent:
        raise HTTPException(
            status_code=400,
            detail="आवेदन के लिए DPDP डेटा सहमति (Consent) आवश्यक है।",
        )
    scheme = db.get_scheme(payload.scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="चयनित योजना नहीं मिली।")
    return db.create_order(payload.model_dump())


@app.post("/api/citizen/lookup", response_model=OrderOut)
def citizen_lookup(payload: CitizenLookupRequest):
    order = db.citizen_lookup(payload.phone, payload.tracking_code)
    if not order:
        raise HTTPException(status_code=404, detail="मोबाइल नंबर और ट्रैकिंग कोड मेल नहीं खाते।")
    return order


@app.get("/api/citizen/orders", response_model=List[CitizenOrderSummary])
def get_citizen_order_history(phone: str = Query(..., min_length=10, max_length=15)):
    return db.list_citizen_orders(phone)


@app.get("/api/applications/{tracking_code}", response_model=OrderOut)
def track_application(tracking_code: str):
    order = db.get_order_by_tracking(tracking_code)
    if not order:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return order


@app.post(
    "/api/applications/{tracking_code}/documents",
    response_model=OrderOut,
    dependencies=[Depends(rate_limit(30, 60))],
)
async def upload_citizen_document(
    tracking_code: str,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
):
    safe_name, ctype = _resolve_upload_file(file)
    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="फाइल का आकार 5 MB से कम होना चाहिए।")

    updated = db.add_document(
        tracking_code=tracking_code,
        doc_type=doc_type,
        filename=safe_name,
        content=content,
        content_type=ctype,
        is_receipt=False,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@app.post("/api/applications/{tracking_code}/attach-vault-doc", response_model=OrderOut)
def attach_vault_doc(
    tracking_code: str,
    payload: AttachVaultDocRequest,
    current: Dict = Depends(get_current_user),
):
    try:
        updated = db.attach_vault_doc_to_order(current["user_id"], tracking_code, payload.vault_doc_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@app.delete("/api/applications/{tracking_code}/documents", response_model=OrderOut)
def delete_citizen_documents(tracking_code: str):
    updated = db.delete_citizen_documents(tracking_code)
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@app.post("/api/applications/{tracking_code}/confirm-payment", response_model=OrderOut)
def confirm_upi_payment(tracking_code: str, payload: PaymentConfirmRequest):
    try:
        updated = db.confirm_payment(tracking_code, payload.upi_utr)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@app.get("/api/files/signed")
def access_signed_file(token: str = Query(...)):
    data = verify_signed_file_token(token)
    local_path = storage.get_local_file_path(data["bucket"], data["storage_path"])
    if not local_path:
        raise HTTPException(status_code=404, detail="फाइल नहीं मिली या डिलीट हो चुकी है।")
    return FileResponse(path=local_path, filename=data["filename"])


# ================= BACKGROUND OPS / ADMIN ENDPOINTS =================
@app.post(
    "/api/agent/login",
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


@app.get("/api/agent/orders", response_model=List[OrderOut])
def list_orders_for_agent(
    status: Optional[str] = None,
    agent: Dict = Depends(get_current_agent),
):
    return db.list_agent_orders(status=status, state_scope=agent.get("state_scope", "ALL"))


@app.post("/api/agent/orders/{tracking_code}/verify-payment", response_model=OrderOut)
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


@app.post("/api/agent/orders/{tracking_code}/request-otp", response_model=OtpRequestResponse)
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


@app.patch("/api/agent/orders/{tracking_code}/status", response_model=OrderOut)
def agent_update_status(
    tracking_code: str,
    payload: OrderStatusUpdate,
    agent: Dict = Depends(get_current_agent),
):
    updated = db.update_order_status(
        tracking_code=tracking_code,
        status=payload.status,
        message_hi=payload.message_hi,
        agent_id=agent["agent_id"],
        agent_name=agent.get("name", "Admin"),
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ऑर्डर नहीं मिला।")
    return updated


@app.post("/api/agent/orders/{tracking_code}/receipt", response_model=OrderOut)
async def agent_upload_receipt(
    tracking_code: str,
    file: UploadFile = File(...),
    agent: Dict = Depends(get_current_agent),
):
    safe_name, ctype = _resolve_upload_file(file)
    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="रसीद 5 MB से कम होनी चाहिए।")

    updated = db.add_document(
        tracking_code=tracking_code,
        doc_type="सरकारी रसीद (Receipt)",
        filename=safe_name,
        content=content,
        content_type=ctype,
        is_receipt=True,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ऑर्डर नहीं मिला।")
    return updated


@app.post("/api/admin/agents", response_model=AgentOut)
def admin_upsert_agent(
    payload: AgentCreateRequest,
    admin: Dict = Depends(require_admin_or_cron_key),
):
    try:
        return db.upsert_agent(payload.model_dump(), actor_id=admin.get("agent_id"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/admin/cleanup-expired-docs")
def admin_cleanup_expired_docs(admin: Dict = Depends(require_admin_or_cron_key)):
    deleted_count = db.cleanup_expired_docs(actor_id=admin.get("agent_id"))
    return {"ok": True, "deleted_documents": deleted_count}
