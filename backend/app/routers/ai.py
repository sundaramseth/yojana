from typing import Dict, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.security import HTTPAuthorizationCredentials

from .. import ai_assistant, db
from ..deps import authorize_order_access, bearer_scheme, require_admin_or_cron_key
from ..schemas import AiChatRequest, AiPrepareFormRequest, AiPrepareFormResponse
from ..security import rate_limit
from ..validators import resolve_and_validate_upload

router = APIRouter(prefix="/api/ai", tags=["AI Assistant"])


@router.post(
    "/prepare-form",
    response_model=AiPrepareFormResponse,
    dependencies=[Depends(rate_limit(20, 60))],
)
def ai_prepare_form(
    payload: AiPrepareFormRequest,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    x_order_token: Optional[str] = Header(default=None),
):
    scheme = db.get_scheme(payload.scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली।")
    profile = payload.model_dump()
    if payload.tracking_code:
        # Enforce ownership before reading PII from an order
        order = authorize_order_access(
            payload.tracking_code,
            credentials=credentials,
            x_order_token=x_order_token,
        )
        profile["citizen_name"] = profile.get("citizen_name") or order["citizen_name"]
        profile["citizen_phone"] = profile.get("citizen_phone") or order["citizen_phone"]
        profile["state_code"] = profile.get("state_code") or order["state_code"]
        profile["district"] = profile.get("district") or order.get("district")
    return ai_assistant.build_form_assistant_plan(scheme, profile, lang=payload.lang)


@router.post(
    "/verify-document",
    dependencies=[Depends(rate_limit(10, 60))],
)
async def ai_verify_document(
    doc_type: str = Form(..., min_length=2, max_length=64),
    ai_consent: bool = Form(default=False),
    file: UploadFile = File(...),
):
    content = await file.read()
    safe_name, real_mime = resolve_and_validate_upload(file, content)
    if not ai_consent:
        raise HTTPException(
            status_code=400,
            detail="AI डॉक्यूमेंट जाँच के लिए आपकी स्पष्ट सहमति (ai_consent) आवश्यक है।",
        )
    res = ai_assistant.verify_document_with_ai(doc_type.strip(), content, real_mime)
    res["filename"] = safe_name
    return res


@router.post(
    "/chat",
    dependencies=[Depends(rate_limit(15, 60))],
)
def ai_chat(payload: AiChatRequest):
    scheme = db.get_scheme(payload.scheme_id)
    if not scheme:
        raise HTTPException(status_code=404, detail="योजना नहीं मिली।")
    return ai_assistant.chat_with_scheme_ai(
        scheme=scheme,
        message=payload.message.strip(),
        missing_docs=payload.missing_docs,
        profile=payload.profile,
        lang=payload.lang,
    )


@router.post("/sync-schemes")
def ai_sync_schemes(
    _save: bool = Query(default=False, deprecated=True),
    _admin: Dict = Depends(require_admin_or_cron_key),
):
    from ..agents.scheme_agent import scheme_agent

    existing_ids = [s["id"] for s in db.list_schemes()]
    res = scheme_agent.discover_and_stage(existing_ids=existing_ids)
    # Backward-compatible keys + truthful staging metadata (never auto-publishes unverified schemes)
    return {
        "ok": res.status in ("OK", "NEEDS_REVIEW"),
        "configured": res.used_ai or res.cache_hit or (res.data.get("status") != "NOT_CONFIGURED"),
        "fetched_count": res.data.get("staged_count", 0),
        "saved_count": 0,
        "staged_count": res.data.get("staged_count", 0),
        "message": res.warnings[0] if res.warnings else "No new schemes found.",
        "suggestions": res.data.get("candidates", []),
    }
