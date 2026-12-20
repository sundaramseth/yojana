import os
import re
import secrets
from typing import Tuple

from fastapi import HTTPException, UploadFile

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf", ".webp"}
MIME_TO_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
}
EXT_TO_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
}
MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB

# Crockford-like readable alphabet without ambiguous characters (0/O, 1/I)
_TRACKING_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_FILENAME_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")


def normalize_phone(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def validate_indian_phone(phone: str) -> str:
    norm = normalize_phone(phone)
    if not re.fullmatch(r"\d{10}", norm):
        raise ValueError("कृपया सही 10-अंक का मोबाइल नंबर दर्ज करें।")
    return norm


def sanitize_filename(filename: str, fallback_ext: str = ".bin") -> str:
    raw = (filename or "").replace("\\", "/")
    base = os.path.basename(raw).strip()
    stem, ext = os.path.splitext(base)
    ext = ext.lower()
    if ext not in ALLOWED_EXTENSIONS:
        ext = fallback_ext
    stem = _FILENAME_SAFE_RE.sub("_", stem).strip("._-") or "document"
    return f"{stem[:80]}{ext}"


def detect_magic_mime(content: bytes) -> str | None:
    """Detect genuine file type via magic bytes (prevents spoofed extension/MIME uploads)."""
    if not content:
        return None
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def resolve_and_validate_upload(file: UploadFile, content: bytes) -> Tuple[str, str]:
    """Validate uploaded JPG/PNG/WEBP/PDF using size limits AND magic-byte inspection."""
    if not content:
        raise HTTPException(status_code=400, detail="खाली फाइल अपलोड नहीं की जा सकती।")
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="फाइल का आकार 5 MB से कम होना चाहिए।")

    orig_name = (file.filename or "").replace("\\", "/")
    ext = os.path.splitext(os.path.basename(orig_name))[1].lower()
    declared_ctype = (file.content_type or "").lower().split(";")[0].strip()

    real_mime = detect_magic_mime(content)
    if real_mime is None:
        raise HTTPException(
            status_code=400,
            detail="अमान्य फाइल फॉर्मेट। केवल असली JPG, PNG, WEBP या PDF फाइल अपलोड करें।",
        )

    if ext in ALLOWED_EXTENSIONS and EXT_TO_MIME.get(ext) != real_mime:
        # Handle JPEG declared as .jpg/.jpeg; otherwise reject spoofed extension
        if not (real_mime == "image/jpeg" and ext in (".jpg", ".jpeg")):
            raise HTTPException(
                status_code=400,
                detail="फाइल एक्सटेंशन और फाइल की वास्तविक सामग्री मेल नहीं खाती।",
            )

    inferred_ext = MIME_TO_EXT[real_mime]
    safe_name = sanitize_filename(orig_name, fallback_ext=inferred_ext)
    # Keep normalized extension matching magic bytes
    stem = os.path.splitext(safe_name)[0]
    safe_name = f"{stem}{ext if ext in ALLOWED_EXTENSIONS and EXT_TO_MIME.get(ext) == real_mime else inferred_ext}"
    _ = declared_ctype  # Never trust client-declared MIME type over magic bytes
    return safe_name, real_mime


def generate_tracking_code(state_code: str) -> str:
    """Generate a high-entropy unguessable tracking code (32^8 ≈ 1.1T combinations/state)."""
    st = state_code.upper() if state_code in ("UP", "MP") else "IN"
    part1 = "".join(secrets.choice(_TRACKING_ALPHABET) for _ in range(4))
    part2 = "".join(secrets.choice(_TRACKING_ALPHABET) for _ in range(4))
    return f"YJ-{st}-{part1}-{part2}"


def validate_utr(upi_utr: str) -> str:
    clean = "".join(ch for ch in (upi_utr or "") if ch.isdigit())
    if not re.fullmatch(r"\d{12}", clean):
        raise ValueError("सही 12-अंक का numeric UPI UTR / RRN नंबर डालें (उदाहरण: 412345678901)।")
    return clean
