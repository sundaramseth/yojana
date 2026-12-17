import os
from dotenv import load_dotenv

load_dotenv()

APP_NAME = os.getenv("APP_NAME", "Yojana Sahayak API")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")

_raw_origins = os.getenv("ALLOWED_ORIGINS", "*")
ALLOWED_ORIGINS = [o.strip() for o in _raw_origins.split(",") if o.strip()] or ["*"]

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "yojana_local.db")

SUPABASE_URL = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "").strip()
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")

JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-insecure-secret-change-me-in-prod-32bytes")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "10080"))  # 7 days for easy user experience
DEFAULT_AGENT_PHONE = os.getenv("DEFAULT_AGENT_PHONE", "9999999999")
DEFAULT_AGENT_PASSWORD = os.getenv("DEFAULT_AGENT_PASSWORD", "ChangeMe@123")
ADMIN_CRON_KEY = os.getenv("ADMIN_CRON_KEY", "dev-admin-cron-key")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

MERCHANT_UPI_ID = os.getenv("MERCHANT_UPI_ID", "your-upi-id@okicici")
MERCHANT_NAME = os.getenv("MERCHANT_NAME", "Yojana Sahayak")
MERCHANT_QR_URL = os.getenv("MERCHANT_QR_URL", "").strip()
AGENT_ASSIST_FEE_INR = int(os.getenv("AGENT_ASSIST_FEE_INR", "50"))

RAZORPAY_KEY_ID = os.getenv("RAZORPAY_KEY_ID", "").strip()
RAZORPAY_KEY_SECRET = os.getenv("RAZORPAY_KEY_SECRET", "").strip()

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
