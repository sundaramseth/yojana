from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .. import config, db, encryption, storage
from ..services.browser_worker_client import browser_worker_client
from ..services.ocr_pipeline import get_ocr_status

router = APIRouter(tags=["Health"])


def _razorpay_mode() -> str:
    kid = config.RAZORPAY_KEY_ID or ""
    ksec = config.RAZORPAY_KEY_SECRET or ""
    if not (kid and ksec):
        return "not_configured"
    if kid.startswith("rzp_test_"):
        return "test"
    if kid.startswith("rzp_live_"):
        return "live"
    return "configured_unknown_prefix"


@router.get("/")
def root():
    return {
        "app": config.APP_NAME,
        "version": config.APP_VERSION,
        "status": "running",
        "agent_fee_inr": config.AGENT_ASSIST_FEE_INR,
        "disclaimer_hi": config.DISCLAIMER_HI,
        "disclaimer_en": config.DISCLAIMER_EN,
    }


@router.get("/health")
def health():
    ocr = get_ocr_status()
    return {
        "ok": True,
        "version": config.APP_VERSION,
        "environment": config.ENVIRONMENT,
        "db_mode": "postgresql" if db.is_postgres() else "sqlite",
        "storage_mode": "supabase" if storage._use_supabase_storage() else "local_signed",
        "encryption_enabled": encryption.is_encryption_enabled(),
        "ai_gemini_configured": bool(config.GEMINI_API_KEY),
        "gemini_model": config.GEMINI_MODEL,
        "gemini_model_remapped": config.GEMINI_MODEL_DEPRECATED,
        "razorpay_configured": bool(config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET),
        "razorpay_mode": _razorpay_mode(),
        "tesseract_available": ocr["tesseract_available"],
        "tesseract_languages": ocr["tesseract_languages"],
        "browser_worker_configured": browser_worker_client.is_configured(),
    }


@router.get("/health/live")
def health_live():
    return {"ok": True, "status": "alive"}


@router.get("/health/ready")
def health_ready():
    db_ok = db.ping_db()
    ocr = get_ocr_status()
    status_code = 200 if db_ok else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "ok": db_ok,
            "status": "ready" if db_ok else "degraded",
            "checks": {
                "database": "ok" if db_ok else "unavailable",
                "storage": "supabase" if storage._use_supabase_storage() else "local",
                "encryption": "enabled" if encryption.is_encryption_enabled() else "disabled",
                "ocr_tesseract": "ok" if ocr["tesseract_available"] else "missing",
                "gemini": "configured" if config.GEMINI_API_KEY else "missing",
                "razorpay": _razorpay_mode(),
                "browser_worker": "configured" if browser_worker_client.is_configured() else "not_configured",
            },
        },
    )
