import os
from dotenv import load_dotenv

load_dotenv()

APP_NAME = os.getenv("APP_NAME", "Yojana Sahayak API")
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "yojana_local.db")
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
AGENT_PIN = os.getenv("AGENT_PIN", "1234")
SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_SERVICE_KEY = os.getenv("SUPABASE_SERVICE_KEY", "")

MERCHANT_UPI_ID = os.getenv("MERCHANT_UPI_ID", "your-upi-id@okicici")
MERCHANT_NAME = os.getenv("MERCHANT_NAME", "Yojana Sahayak")
AGENT_ASSIST_FEE_INR = int(os.getenv("AGENT_ASSIST_FEE_INR", "50"))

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
