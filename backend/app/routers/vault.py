from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse

from ..deps import get_current_user
from ..schemas import (
    DocumentCategoryOut,
    DocumentExtractionOut,
    ExtractionReviewRequest,
    RetentionUpdateRequest,
    VaultDocOut,
    VerifiedProfileFieldOut,
)
from ..security import rate_limit
from ..services import doc_catalog, vault_db
from ..validators import resolve_and_validate_upload

router = APIRouter(prefix="/api", tags=["Document Vault & Intelligence"])


@router.get("/vault/categories", response_model=List[DocumentCategoryOut])
def get_vault_categories():
    return doc_catalog.DOCUMENT_CATEGORIES


@router.get("/users/me/vault", response_model=List[VaultDocOut])
def user_list_vault(
    category: Optional[str] = Query(default=None),
    current: Dict = Depends(get_current_user),
):
    return vault_db.list_vault_documents_v2(current["user_id"], category=category)


@router.post(
    "/users/me/vault",
    response_model=VaultDocOut,
    status_code=201,
    dependencies=[Depends(rate_limit(30, 60))],
)
async def user_upload_vault_doc(
    doc_type: str = Form(..., min_length=2, max_length=64),
    category: Optional[str] = Form(default=None),
    retention_days: Optional[int] = Form(default=None),
    ocr_consent: bool = Form(default=False),
    auto_extract: bool = Form(default=False),
    allow_duplicate: bool = Form(default=False),
    file: UploadFile = File(...),
    current: Dict = Depends(get_current_user),
):
    content = await file.read()
    safe_name, real_mime = resolve_and_validate_upload(file, content)
    try:
        doc = vault_db.add_vault_document_v2(
            user_id=current["user_id"],
            doc_type=doc_type.strip(),
            filename=safe_name,
            content=content,
            content_type=real_mime,
            category=category,
            retention_days=retention_days,
            ocr_consent=ocr_consent,
            allow_duplicate=allow_duplicate,
        )
    except FileExistsError as exc:
        import json

        info = json.loads(str(exc))
        return JSONResponse(
            status_code=409,
            content={
                "ok": False,
                "detail": info["message"],
                "duplicate_doc_id": info["duplicate_doc_id"],
                "duplicate_filename": info["duplicate_filename"],
                "error": {
                    "code": "DUPLICATE_DOCUMENT",
                    "message": info["message"],
                    "status_code": 409,
                },
            },
        )

    # Local OCR only runs when user explicitly opted in with ocr_consent=true
    if auto_extract and ocr_consent:
        try:
            ext = vault_db.run_and_store_extraction(current["user_id"], doc["id"], grant_ocr_consent=False)
            if ext:
                doc["upload_status"] = "EXTRACTED" if ext["status"] == "PENDING_REVIEW" else doc["upload_status"]
                doc["extraction_summary"] = {
                    "extraction_id": ext["extraction_id"],
                    "engine": ext["engine"],
                    "status": ext["status"],
                    "overall_confidence": ext["overall_confidence"],
                    "field_count": len(ext["fields"]),
                    "confirmed_count": 0,
                    "needs_review_count": sum(1 for f in ext["fields"] if f["needs_review"]),
                    "extracted_at": ext["extracted_at"],
                }
        except Exception:
            pass
    return doc


@router.get("/users/me/vault/{doc_id}/preview")
def user_preview_vault_doc(doc_id: str, current: Dict = Depends(get_current_user)):
    docs = vault_db.list_vault_documents_v2(current["user_id"])
    match = next((d for d in docs if d["id"] == doc_id), None)
    if not match:
        raise HTTPException(status_code=404, detail="वॉल्ट डॉक्यूमेंट नहीं मिला।")
    return {
        "id": match["id"],
        "filename": match["filename"],
        "content_type": match["content_type"],
        "signed_url": match["signed_url"],
        "expires_in_seconds": 300,
    }


@router.patch("/users/me/vault/{doc_id}/retention", response_model=VaultDocOut)
def user_update_vault_retention(
    doc_id: str,
    payload: RetentionUpdateRequest,
    current: Dict = Depends(get_current_user),
):
    updated = vault_db.update_vault_doc_retention(current["user_id"], doc_id, payload.retention_days)
    if not updated:
        raise HTTPException(status_code=404, detail="वॉल्ट डॉक्यूमेंट नहीं मिला।")
    return updated


@router.delete("/users/me/vault/{doc_id}")
def user_delete_vault_doc(doc_id: str, current: Dict = Depends(get_current_user)):
    ok = vault_db.delete_vault_document_v2(current["user_id"], doc_id)
    if not ok:
        raise HTTPException(status_code=404, detail="वॉल्ट डॉक्यूमेंट नहीं मिला।")
    return {"ok": True}


@router.post(
    "/users/me/vault/{doc_id}/extract",
    response_model=DocumentExtractionOut,
    dependencies=[Depends(rate_limit(15, 60))],
)
def user_extract_vault_doc(
    doc_id: str,
    grant_ocr_consent: bool = Query(default=False),
    current: Dict = Depends(get_current_user),
):
    try:
        ext = vault_db.run_and_store_extraction(current["user_id"], doc_id, grant_ocr_consent=grant_ocr_consent)
    except PermissionError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if not ext:
        raise HTTPException(status_code=404, detail="वॉल्ट डॉक्यूमेंट नहीं मिला।")
    return ext


@router.get("/users/me/vault/{doc_id}/extraction", response_model=DocumentExtractionOut)
def user_get_vault_extraction(doc_id: str, current: Dict = Depends(get_current_user)):
    ext = vault_db.get_latest_extraction(current["user_id"], doc_id)
    if not ext:
        raise HTTPException(status_code=404, detail="इस डॉक्यूमेंट के लिए अभी कोई OCR एक्सट्रैक्शन नहीं हुआ है।")
    return ext


@router.patch("/users/me/vault/{doc_id}/extraction", response_model=DocumentExtractionOut)
def user_review_vault_extraction(
    doc_id: str,
    payload: ExtractionReviewRequest,
    current: Dict = Depends(get_current_user),
):
    ext = vault_db.apply_extraction_review(
        user_id=current["user_id"],
        doc_id=doc_id,
        updates=[u.model_dump() for u in payload.fields],
        confirm_all=payload.confirm_all,
    )
    if not ext:
        raise HTTPException(status_code=404, detail="वॉल्ट डॉक्यूमेंट नहीं मिला।")
    return ext


@router.get("/users/me/verified-profile", response_model=List[VerifiedProfileFieldOut])
def user_verified_profile(current: Dict = Depends(get_current_user)):
    return vault_db.get_verified_profile_provenance(current["user_id"])
