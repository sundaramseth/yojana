import os
from typing import List
from dotenv import load_dotenv

load_dotenv()

APP_NAME = os.getenv("APP_NAME", "Yojana Sahayak API").strip()
APP_VERSION = "2.4.0"
ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").strip().upper()
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "true").strip().lower() in ("1", "true", "yes")

_raw_origins = os.getenv("ALLOWED_ORIGINS", "")
if _raw_origins.strip():
    ALLOWED_ORIGINS: List[str] = [o.strip() for o in _raw_origins.split(",") if o.strip()]
elif ENVIRONMENT == "production":
    ALLOWED_ORIGINS = []
else:
    ALLOWED_ORIGINS = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ]

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "yojana_local.db").strip()

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads").strip()

_DEFAULT_DEV_JWT_SECRET = "dev-only-insecure-secret-change-me-in-prod-32bytes"
_DEFAULT_DEV_CRON_KEY = "dev-admin-cron-key"
_DEFAULT_DEV_AGENT_PASS = "ChangeMe@123"

JWT_SECRET = os.getenv("JWT_SECRET", _DEFAULT_DEV_JWT_SECRET).strip()
# Allow optional separate signing keys per token class; default derives domain-separated keys from JWT_SECRET
FILE_TOKEN_SECRET = os.getenv("FILE_TOKEN_SECRET", "").strip()
GUEST_TOKEN_SECRET = os.getenv("GUEST_TOKEN_SECRET", "").strip()
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "720"))  # 12 hours default
GUEST_ORDER_TOKEN_EXPIRE_MINUTES = int(os.getenv("GUEST_ORDER_TOKEN_EXPIRE_MINUTES", "120"))  # 2 hours

DEFAULT_AGENT_PHONE = os.getenv("DEFAULT_AGENT_PHONE", "9999999999").strip()
DEFAULT_AGENT_PASSWORD = os.getenv("DEFAULT_AGENT_PASSWORD", _DEFAULT_DEV_AGENT_PASS).strip()
ADMIN_CRON_KEY = os.getenv("ADMIN_CRON_KEY", _DEFAULT_DEV_CRON_KEY).strip()

def _clean_env(name: str, default: str = "") -> str:
    """Read env var and strip whitespace plus accidental wrapping quotes from dashboards."""
    val = os.getenv(name, default).strip()
    if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
        val = val[1:-1].strip()
    return val


_RETIRED_GEMINI_MODELS = {
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-001": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-lite": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-lite-001": "gemini-3.5-flash-lite",
}
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"

# Optional base64 32-byte key (or passphrase derived via SHA-256) for AES-256-GCM at-rest file encryption
ENCRYPTION_KEY = _clean_env("ENCRYPTION_KEY", "")

GEMINI_API_KEY = _clean_env("GEMINI_API_KEY", "")
GEMINI_MODEL_CONFIGURED = _clean_env("GEMINI_MODEL", DEFAULT_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL
GEMINI_MODEL_DEPRECATED = GEMINI_MODEL_CONFIGURED in _RETIRED_GEMINI_MODELS
GEMINI_MODEL = _RETIRED_GEMINI_MODELS.get(GEMINI_MODEL_CONFIGURED, GEMINI_MODEL_CONFIGURED)

MERCHANT_UPI_ID = _clean_env("MERCHANT_UPI_ID", "your-upi-id@okicici")
MERCHANT_NAME = _clean_env("MERCHANT_NAME", "Yojana Sahayak")
MERCHANT_QR_URL = _clean_env("MERCHANT_QR_URL", "")
AGENT_ASSIST_FEE_INR = int(os.getenv("AGENT_ASSIST_FEE_INR", "50"))

RAZORPAY_KEY_ID = _clean_env("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = _clean_env("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = _clean_env("RAZORPAY_WEBHOOK_SECRET", "")

VAULT_RETENTION_DAYS = int(os.getenv("VAULT_RETENTION_DAYS", "180"))
ORDER_DOC_RETENTION_DAYS = int(os.getenv("ORDER_DOC_RETENTION_DAYS", "15"))

# Phase 5: Separate isolated Playwright Cloud Browser Worker service
BROWSER_WORKER_URL = _clean_env("BROWSER_WORKER_URL", "").rstrip("/")
BROWSER_WORKER_SECRET = _clean_env("BROWSER_WORKER_SECRET", "")
BROWSER_SESSION_TTL_SECONDS = int(os.getenv("BROWSER_SESSION_TTL_SECONDS", "900"))
BROWSER_WORKER_TIMEOUT_SECONDS = float(os.getenv("BROWSER_WORKER_TIMEOUT_SECONDS", "30.0"))

MAX_LOGIN_ATTEMPTS = int(os.getenv("MAX_LOGIN_ATTEMPTS", "5"))
LOGIN_LOCKOUT_MINUTES = int(os.getenv("LOGIN_LOCKOUT_MINUTES", "15"))
ENABLE_DOCS = os.getenv("ENABLE_DOCS", "true" if ENVIRONMENT != "production" else "false").strip().lower() in (
    "1",
    "true",
    "yes",
)

DISCLAIMER_HI = (
    "अस्वीकरण: यह कोई सरकारी ऐप या वेबसाइट नहीं है। यह एक प्राइवेट सुविधा (facilitation) "
    "प्लेटफॉर्म है जो नागरिकों को सरकारी योजनाओं की जानकारी और फॉर्म भरने में मदद करता है। "
    "सभी आधिकारिक लिंक .gov.in सरकारी पोर्टल पर जाते हैं।"
)

DISCLAIMER_EN = (
    "Disclaimer: This is NOT a government app or website. It is a private facilitation "
    "platform helping citizens discover schemes and fill forms. All official links point "
    "to .gov.in government portals."
)


def is_production() -> bool:
    return ENVIRONMENT == "production"


def validate_runtime_config() -> List[str]:
    """Validate environment configuration. Raises RuntimeError on critical production misconfiguration."""
    warnings: List[str] = []
    errors: List[str] = []

    if JWT_EXPIRE_MINUTES < 5 or JWT_EXPIRE_MINUTES > 10080:
        errors.append("JWT_EXPIRE_MINUTES must be between 5 and 10080.")
    if AGENT_ASSIST_FEE_INR < 0 or AGENT_ASSIST_FEE_INR > 10000:
        errors.append("AGENT_ASSIST_FEE_INR must be between 0 and 10000.")

    if is_production():
        if JWT_SECRET == _DEFAULT_DEV_JWT_SECRET or len(JWT_SECRET) < 32:
            errors.append("JWT_SECRET must be a strong random secret (>= 32 chars) in production.")
        if ADMIN_CRON_KEY == _DEFAULT_DEV_CRON_KEY or len(ADMIN_CRON_KEY) < 16:
            errors.append("ADMIN_CRON_KEY must be changed from default (>= 16 chars) in production.")
        if DEFAULT_AGENT_PASSWORD == _DEFAULT_DEV_AGENT_PASS or len(DEFAULT_AGENT_PASSWORD) < 10:
            errors.append("DEFAULT_AGENT_PASSWORD must be changed from default (>= 10 chars) in production.")
        if not ALLOWED_ORIGINS or "*" in ALLOWED_ORIGINS:
            errors.append("ALLOWED_ORIGINS must specify explicit frontend origin(s) in production (not '*').")
        if not DATABASE_URL:
            warnings.append("DATABASE_URL is not set in production; falling back to local SQLite.")
        if not (SUPABASE_URL and SUPABASE_SERVICE_KEY):
            warnings.append("Supabase Storage is not configured in production; falling back to local disk.")
        if not ENCRYPTION_KEY:
            warnings.append("ENCRYPTION_KEY is not set; app-level AES-256-GCM file encryption is disabled.")
        if RAZORPAY_KEY_ID and not RAZORPAY_KEY_SECRET:
            errors.append("RAZORPAY_KEY_SECRET is required when RAZORPAY_KEY_ID is set.")
        if BROWSER_WORKER_URL and len(BROWSER_WORKER_SECRET) < 24:
            errors.append("BROWSER_WORKER_SECRET (>= 24 chars) is required when BROWSER_WORKER_URL is configured in production.")
    else:
        if JWT_SECRET == _DEFAULT_DEV_JWT_SECRET:
            warnings.append("Using development JWT_SECRET default.")

    if errors:
        raise RuntimeError("Invalid runtime configuration: " + " | ".join(errors))
    return warnings
