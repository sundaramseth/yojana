from fastapi import APIRouter
from fastapi.responses import JSONResponse

from .. import config, db, encryption, storage

router = APIRouter(tags=["Health"])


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
    return {
        "ok": True,
        "version": config.APP_VERSION,
        "environment": config.ENVIRONMENT,
        "db_mode": "postgresql" if db.is_postgres() else "sqlite",
        "storage_mode": "supabase" if storage._use_supabase_storage() else "local_signed",
        "encryption_enabled": encryption.is_encryption_enabled(),
        "ai_gemini_configured": bool(config.GEMINI_API_KEY),
        "razorpay_configured": bool(config.RAZORPAY_KEY_ID and config.RAZORPAY_KEY_SECRET),
    }


@router.get("/health/live")
def health_live():
    return {"ok": True, "status": "alive"}


@router.get("/health/ready")
def health_ready():
    db_ok = db.ping_db()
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
            },
        },
    )
