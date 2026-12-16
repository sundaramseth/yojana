import os
from contextlib import asynccontextmanager
from typing import List, Optional
from fastapi import FastAPI, HTTPException, Query, UploadFile, File, Form, Header, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .config import APP_NAME, DISCLAIMER_HI, DISCLAIMER_EN, AGENT_ASSIST_FEE_INR, AGENT_PIN
from .models import (
    SchemeOut,
    EligibilityRequest,
    ApplicationCreate,
    ApplicationOut,
    ApplicationStatusUpdate,
    PaymentConfirmRequest,
)
from . import db

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf", ".webp"}
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


def verify_agent_pin(x_agent_pin: Optional[str] = Header(default=None)):
    if x_agent_pin != AGENT_PIN:
        raise HTTPException(status_code=401, detail="अमान्य एजेंट पिन (Invalid Agent PIN)")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(
    title=APP_NAME,
    version="0.2.0",
    description="Zero-Cost MVP API for Yojana Sahayak (UP + Maharashtra Schemes)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def root():
    return {
        "app": APP_NAME,
        "status": "running",
        "agent_fee_inr": AGENT_ASSIST_FEE_INR,
        "disclaimer_hi": DISCLAIMER_HI,
        "disclaimer_en": DISCLAIMER_EN,
    }


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/api/schemes", response_model=List[SchemeOut])
def get_schemes(state: Optional[str] = Query(default=None, pattern="^(UP|MH)$")):
    return db.list_schemes(state=state)


@app.get("/api/schemes/{scheme_id}", response_model=SchemeOut)
def get_scheme_detail(scheme_id: str):
    scheme = db.get_scheme(scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली (Scheme not found)")
    return scheme


@app.post("/api/eligibility", response_model=List[SchemeOut])
def check_scheme_eligibility(payload: EligibilityRequest):
    return db.check_eligibility(
        state=payload.state,
        age=payload.age,
        annual_income_inr=payload.annual_income_inr,
        gender=payload.gender,
        occupation=payload.occupation,
    )


@app.post("/api/applications", response_model=ApplicationOut, status_code=201)
def create_application(payload: ApplicationCreate):
    if not payload.dpdp_consent:
        raise HTTPException(
            status_code=400,
            detail="आवेदन के लिए DPDP डेटा सहमति (Consent) आवश्यक है।",
        )
    scheme = db.get_scheme(payload.scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="चयनित योजना नहीं मिली।")
    return db.create_application(payload.model_dump())


@app.get("/api/applications/{tracking_code}", response_model=ApplicationOut)
def track_application(tracking_code: str):
    app_data = db.get_application_by_tracking(tracking_code)
    if not app_data:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return app_data


@app.post("/api/applications/{tracking_code}/documents", response_model=ApplicationOut)
async def upload_citizen_document(
    tracking_code: str,
    doc_type: str = Form(...),
    file: UploadFile = File(...),
):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="केवल JPG, PNG, WEBP या PDF फाइल ही अपलोड करें।",
        )
    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="फाइल का आकार 5 MB से कम होना चाहिए।")

    updated = db.add_document(
        tracking_code=tracking_code,
        doc_type=doc_type,
        filename=file.filename or "document.pdf",
        content=content,
        is_receipt=False,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@app.get("/api/applications/{tracking_code}/documents/{doc_id}")
def download_document(tracking_code: str, doc_id: str):
    doc = db.get_document_record(tracking_code, doc_id)
    if not doc or not os.path.exists(doc["stored_path"]):
        raise HTTPException(status_code=404, detail="डॉक्यूमेंट नहीं मिला।")
    return FileResponse(path=doc["stored_path"], filename=doc["filename"])


@app.delete("/api/applications/{tracking_code}/documents", response_model=ApplicationOut)
def delete_citizen_documents(tracking_code: str):
    updated = db.delete_citizen_documents(tracking_code)
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@app.post("/api/applications/{tracking_code}/confirm-payment", response_model=ApplicationOut)
def confirm_upi_payment(tracking_code: str, payload: PaymentConfirmRequest):
    updated = db.confirm_payment(tracking_code, payload.upi_utr)
    if not updated:
        raise HTTPException(status_code=404, detail="यह ट्रैकिंग कोड नहीं मिला।")
    return updated


@app.get("/api/agent/orders", response_model=List[ApplicationOut], dependencies=[Depends(verify_agent_pin)])
def list_orders_for_agent(status: Optional[str] = None):
    return db.list_agent_orders(status=status)


@app.patch("/api/agent/orders/{tracking_code}/status", response_model=ApplicationOut, dependencies=[Depends(verify_agent_pin)])
def agent_update_status(tracking_code: str, payload: ApplicationStatusUpdate):
    updated = db.update_application_status(
        tracking_code=tracking_code,
        status=payload.status,
        message_hi=payload.message_hi,
        agent_name=payload.agent_name,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ऑर्डर नहीं मिला।")
    return updated


@app.post("/api/agent/orders/{tracking_code}/receipt", response_model=ApplicationOut, dependencies=[Depends(verify_agent_pin)])
async def agent_upload_receipt(
    tracking_code: str,
    file: UploadFile = File(...),
):
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="रसीद केवल PDF या JPG/PNG में अपलोड करें।")
    content = await file.read()
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="रसीद 5 MB से कम होनी चाहिए।")

    updated = db.add_document(
        tracking_code=tracking_code,
        doc_type="सरकारी रसीद (Receipt)",
        filename=file.filename or "receipt.pdf",
        content=content,
        is_receipt=True,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="ऑर्डर नहीं मिला।")
    return updated
