"""Canonical Document Vault category catalog (all 11 supported Indian govt document groups)."""

from typing import Dict, List

DOCUMENT_CATEGORIES: List[Dict] = [
    {
        "key": "aadhaar_card",
        "label_hi": "आधार कार्ड (Aadhaar Card)",
        "label_en": "Aadhaar Card",
        "subtypes": ["aadhaar_card", "aadhaar_front", "aadhaar_back"],
        "ocr_supported": True,
        "sensitive": True,
        "default_retention_days": 180,
    },
    {
        "key": "pan_card",
        "label_hi": "पैन कार्ड (PAN Card)",
        "label_en": "PAN Card",
        "subtypes": ["pan_card"],
        "ocr_supported": True,
        "sensitive": True,
        "default_retention_days": 180,
    },
    {
        "key": "income_certificate",
        "label_hi": "आय प्रमाण पत्र (Income Certificate)",
        "label_en": "Income Certificate",
        "subtypes": ["income_certificate"],
        "ocr_supported": True,
        "sensitive": False,
        "default_retention_days": 365,
    },
    {
        "key": "caste_certificate",
        "label_hi": "जाति प्रमाण पत्र (Caste Certificate)",
        "label_en": "Caste Certificate",
        "subtypes": ["caste_certificate"],
        "ocr_supported": True,
        "sensitive": False,
        "default_retention_days": 365,
    },
    {
        "key": "domicile_certificate",
        "label_hi": "निवास प्रमाण पत्र (Domicile Certificate)",
        "label_en": "Domicile Certificate",
        "subtypes": ["domicile_certificate"],
        "ocr_supported": True,
        "sensitive": False,
        "default_retention_days": 365,
    },
    {
        "key": "ration_card",
        "label_hi": "राशन कार्ड (Ration Card)",
        "label_en": "Ration Card",
        "subtypes": ["ration_card", "samagra_id"],
        "ocr_supported": True,
        "sensitive": False,
        "default_retention_days": 365,
    },
    {
        "key": "bank_passbook",
        "label_hi": "बैंक पासबुक (Bank Passbook)",
        "label_en": "Bank Passbook",
        "subtypes": ["bank_passbook"],
        "ocr_supported": True,
        "sensitive": True,
        "default_retention_days": 180,
    },
    {
        "key": "passport_photo",
        "label_hi": "पासपोर्ट साइज़ फोटो (Photograph)",
        "label_en": "Photograph",
        "subtypes": ["passport_photo"],
        "ocr_supported": False,
        "sensitive": False,
        "default_retention_days": 365,
    },
    {
        "key": "signature",
        "label_hi": "हस्ताक्षर (Signature)",
        "label_en": "Signature",
        "subtypes": ["signature"],
        "ocr_supported": False,
        "sensitive": True,
        "default_retention_days": 365,
    },
    {
        "key": "educational_certificate",
        "label_hi": "शैक्षणिक प्रमाण पत्र / मार्कशीट (Education)",
        "label_en": "Educational Certificates",
        "subtypes": ["educational_certificate", "previous_marksheet"],
        "ocr_supported": True,
        "sensitive": False,
        "default_retention_days": 365,
    },
    {
        "key": "other",
        "label_hi": "अन्य सहायक दस्तावेज़ (Other)",
        "label_en": "Other Supporting Documents",
        "subtypes": ["other", "birth_certificate", "marriage_card", "land_khatauni", "age_proof"],
        "ocr_supported": True,
        "sensitive": False,
        "default_retention_days": 180,
    },
]

_SUBTYPE_TO_CATEGORY: Dict[str, str] = {}
for _cat in DOCUMENT_CATEGORIES:
    _SUBTYPE_TO_CATEGORY[_cat["key"]] = _cat["key"]
    for _st in _cat["subtypes"]:
        _SUBTYPE_TO_CATEGORY[_st] = _cat["key"]

_CATEGORY_MAP: Dict[str, Dict] = {c["key"]: c for c in DOCUMENT_CATEGORIES}


def normalize_doc_category(doc_type: str, explicit_category: str | None = None) -> str:
    if explicit_category:
        c = explicit_category.strip().lower()
        if c in _CATEGORY_MAP:
            return c
    dt = (doc_type or "other").strip().lower()
    return _SUBTYPE_TO_CATEGORY.get(dt, "other")


def is_ocr_supported(category: str) -> bool:
    meta = _CATEGORY_MAP.get(category)
    return bool(meta and meta.get("ocr_supported"))


def default_retention_days(category: str) -> int:
    meta = _CATEGORY_MAP.get(category)
    return int(meta["default_retention_days"]) if meta else 180
