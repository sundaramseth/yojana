"""Privacy-first PII detection, Verhoeff Aadhaar validation, and masking helpers."""

import re
from typing import Set

# Sensitive extracted field keys (always masked in UI responses, correction history & logs)
SENSITIVE_FIELDS: Set[str] = {
    "aadhaar_masked",
    "aadhaar_number",
    "pan_masked",
    "pan_number",
    "account_masked",
    "account_number",
}

# Verhoeff tables for Indian Aadhaar 12-digit checksum validation
_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)
_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def is_valid_aadhaar_verhoeff(digits: str) -> bool:
    clean = re.sub(r"\D", "", digits or "")
    if len(clean) != 12 or clean[0] in ("0", "1"):
        return False
    c = 0
    for i, ch in enumerate(reversed(clean)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def mask_aadhaar(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) < 4:
        return "XXXX-XXXX-XXXX"
    return f"XXXX-XXXX-{digits[-4:]}"


def mask_pan(raw: str) -> str:
    clean = re.sub(r"[^A-Za-z0-9]", "", (raw or "").upper())
    if len(clean) != 10:
        return "XXXXX*****"
    # Show only last 4 characters (never expose full PAN)
    return f"XXXXXX{clean[-4:]}"


def mask_bank_account(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) < 4:
        return "XXXXXX"
    return ("X" * max(4, len(digits) - 4)) + digits[-4:]


def mask_field_value(field_name: str, value: str | None) -> str:
    if value is None:
        return ""
    fn = (field_name or "").lower()
    if "aadhaar" in fn:
        return mask_aadhaar(value)
    if "pan" in fn:
        return mask_pan(value)
    if "account" in fn:
        return mask_bank_account(value)
    return str(value)


def is_sensitive_field(field_name: str) -> bool:
    fn = (field_name or "").lower()
    return fn in SENSITIVE_FIELDS or any(k in fn for k in ("aadhaar", "pan", "account"))
