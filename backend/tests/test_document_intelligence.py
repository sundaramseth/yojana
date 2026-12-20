import gc
import io
import os
import shutil
import tempfile

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

_fd, TEMP_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_di_uploads_")

os.environ["ENVIRONMENT"] = "test"
os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["DATABASE_URL"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ENCRYPTION_KEY"] = "phase3-test-encryption-key-aes256-gcm"
os.environ["JWT_SECRET"] = "phase3-jwt-secret-key-for-hs256-32bytes-min"
os.environ["ADMIN_CRON_KEY"] = "phase3-admin-cron-key-secure"

from app import db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import rate_limiter  # noqa: E402
from app.services.pii_masking import is_valid_aadhaar_verhoeff, mask_aadhaar, mask_pan  # noqa: E402


def _make_verhoeff_aadhaar(prefix_11: str) -> str:
    """Compute a valid 12-digit Verhoeff check digit for a synthetic test Aadhaar."""
    for d in "0123456789":
        cand = prefix_11 + d
        if is_valid_aadhaar_verhoeff(cand):
            return cand
    raise RuntimeError("Could not build valid Verhoeff number")


SYNTHETIC_AADHAAR = _make_verhoeff_aadhaar("23456789012")
SYNTHETIC_AADHAAR_FMT = f"{SYNTHETIC_AADHAAR[:4]} {SYNTHETIC_AADHAAR[4:8]} {SYNTHETIC_AADHAAR[8:]}"
SYNTHETIC_PAN = "ABCDE1234F"


def _load_font(size: int = 26):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for p in candidates:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def _render_doc_png(lines) -> bytes:
    img = Image.new("RGB", (1000, 560), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    font = _load_font(28)
    y = 40
    for ln in lines:
        draw.text((40, y), ln, fill=(10, 10, 10), font=font)
        y += 58
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _build_text_pdf(lines) -> bytes:
    """Create a valid minimal single-page PDF with embedded ASCII text (no external PDF writer dep)."""
    content_ops = ["BT", "/F1 14 Tf", "50 750 Td", "20 TL"]
    for ln in lines:
        esc = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        content_ops.append(f"({esc}) Tj T*")
    content_ops.append("ET")
    stream = "\n".join(content_ops).encode("latin-1")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("ascii") + stream + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer << /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    return bytes(out)


@pytest.fixture(scope="module")
def client():
    db.init_db()
    with TestClient(app) as c:
        yield c
    gc.collect()
    if os.path.exists(TEMP_DB):
        try:
            os.remove(TEMP_DB)
        except PermissionError:
            pass
    if os.path.exists(TEMP_UPLOADS):
        shutil.rmtree(TEMP_UPLOADS, ignore_errors=True)


@pytest.fixture(autouse=True)
def reset_rl():
    rate_limiter.reset()
    yield


def _register(client, phone: str, name: str):
    r = client.post(
        "/api/users/register",
        json={"phone": phone, "name": name, "pin": "4321", "state_code": "UP"},
    )
    assert r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_pii_masking_and_verhoeff_helpers():
    assert is_valid_aadhaar_verhoeff(SYNTHETIC_AADHAAR) is True
    assert is_valid_aadhaar_verhoeff("123456789012") is False
    assert mask_aadhaar(SYNTHETIC_AADHAAR) == f"XXXX-XXXX-{SYNTHETIC_AADHAAR[-4:]}"
    assert mask_pan(SYNTHETIC_PAN) == "XXXXXX234F"


def test_11_document_categories_catalog(client):
    r = client.get("/api/vault/categories")
    assert r.status_code == 200
    keys = {c["key"] for c in r.json()}
    expected = {
        "aadhaar_card",
        "pan_card",
        "income_certificate",
        "caste_certificate",
        "domicile_certificate",
        "ration_card",
        "bank_passbook",
        "passport_photo",
        "signature",
        "educational_certificate",
        "other",
    }
    assert expected.issubset(keys)
    assert len(keys) == 11


def test_upload_validation_duplicate_detection_and_cross_user_isolation(client):
    # Unauthenticated access rejected
    assert client.get("/api/users/me/vault").status_code == 401
    assert client.get("/api/users/me/verified-profile").status_code == 401

    h1 = _register(client, "9500000001", "Asha Devi")
    h2 = _register(client, "9500000002", "Ravi Kumar")

    # Wrong file type rejected
    bad_type = client.post(
        "/api/users/me/vault",
        headers=h1,
        data={"doc_type": "pan_card"},
        files={"file": ("script.exe", b"MZfakebinary", "application/octet-stream")},
    )
    assert bad_type.status_code == 400

    # Oversized upload (> 5 MB) rejected
    big_pdf = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 100))
    too_big = client.post(
        "/api/users/me/vault",
        headers=h1,
        data={"doc_type": "income_certificate"},
        files={"file": ("huge.pdf", big_pdf, "application/pdf")},
    )
    assert too_big.status_code == 400

    # Valid upload succeeds with encryption & metadata
    img_bytes = _render_doc_png(["Passport Photo Test"])
    up1 = client.post(
        "/api/users/me/vault",
        headers=h1,
        data={"doc_type": "passport_photo", "retention_days": "90"},
        files={"file": ("photo.png", img_bytes, "image/png")},
    )
    assert up1.status_code == 201
    d1 = up1.json()
    assert d1["category"] == "passport_photo"
    assert d1["retention_days"] == 90
    assert d1["is_encrypted"] is True
    assert d1["sha256_prefix"] is not None

    # Duplicate upload detected (409 DUPLICATE_DOCUMENT)
    dup = client.post(
        "/api/users/me/vault",
        headers=h1,
        data={"doc_type": "passport_photo"},
        files={"file": ("photo_copy.png", img_bytes, "image/png")},
    )
    assert dup.status_code == 409
    assert dup.json()["duplicate_doc_id"] == d1["id"]

    # Explicit override allows duplicate
    dup_ok = client.post(
        "/api/users/me/vault",
        headers=h1,
        data={"doc_type": "passport_photo", "allow_duplicate": "true"},
        files={"file": ("photo_copy.png", img_bytes, "image/png")},
    )
    assert dup_ok.status_code == 201

    # Inline preview & download
    prev = client.get(f"/api/users/me/vault/{d1['id']}/preview", headers=h1)
    assert prev.status_code == 200
    inline_res = client.get(prev.json()["signed_url"] + "&inline=1")
    assert inline_res.status_code == 200
    assert "inline" in inline_res.headers.get("content-disposition", "")
    assert inline_res.headers.get("x-content-type-options") == "nosniff"

    # Cross-user isolation checks (h2 cannot access h1's doc)
    assert client.get(f"/api/users/me/vault/{d1['id']}/preview", headers=h2).status_code == 404
    assert client.patch(f"/api/users/me/vault/{d1['id']}/retention", headers=h2, json={"retention_days": 30}).status_code == 404
    assert client.post(f"/api/users/me/vault/{d1['id']}/extract?grant_ocr_consent=true", headers=h2).status_code == 404
    assert client.get(f"/api/users/me/vault/{d1['id']}/extraction", headers=h2).status_code == 404
    assert client.delete(f"/api/users/me/vault/{d1['id']}", headers=h2).status_code == 404


def test_real_tesseract_ocr_aadhaar_masking_and_review_history(client):
    h = _register(client, "9500000003", "Suresh Patel")

    aadhaar_png = _render_doc_png([
        "Government of India",
        "Name: Suresh Patel",
        "DOB: 15/08/1992",
        "Gender: Male",
        "Address: 12 Civil Lines, Lucknow",
        "District: Lucknow",
        "State: Uttar Pradesh",
        "PIN: 226001",
        f"Aadhaar: {SYNTHETIC_AADHAAR_FMT}",
    ])

    # Upload without ocr_consent first -> /extract MUST refuse (400)
    up = client.post(
        "/api/users/me/vault",
        headers=h,
        data={"doc_type": "aadhaar_front", "ocr_consent": "false"},
        files={"file": ("aadhaar.png", aadhaar_png, "image/png")},
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]
    assert up.json()["category"] == "aadhaar_card"

    assert client.post(f"/api/users/me/vault/{doc_id}/extract", headers=h).status_code == 400

    # Grant explicit local OCR consent -> run Tesseract OCR!
    ext_res = client.post(f"/api/users/me/vault/{doc_id}/extract?grant_ocr_consent=true", headers=h)
    assert ext_res.status_code == 200
    ext = ext_res.json()
    assert ext["engine"].startswith("tesseract_local")
    assert ext["status"] == "PENDING_REVIEW"

    fields_map = {f["field_name"]: f for f in ext["fields"]}
    assert "full_name" in fields_map and "Suresh" in fields_map["full_name"]["display_value"]
    assert "date_of_birth" in fields_map and "15/08/1992" in fields_map["date_of_birth"]["display_value"]
    assert "gender" in fields_map and fields_map["gender"]["display_value"] == "Male"
    assert "state" in fields_map and fields_map["state"]["display_value"] == "Uttar Pradesh"
    assert "pin_code" in fields_map and fields_map["pin_code"]["display_value"] == "226001"
    # CRITICAL PRIVACY CHECK: Aadhaar MUST be masked in API response AND raw number MUST NOT exist anywhere in DB
    assert "aadhaar_masked" in fields_map
    assert fields_map["aadhaar_masked"]["display_value"] == f"XXXX-XXXX-{SYNTHETIC_AADHAAR[-4:]}"
    assert SYNTHETIC_AADHAAR not in str(ext)

    conn = db._get_conn()
    raw_db_dump = str(db._query_all(conn, "SELECT value_encrypted, masked_value FROM document_extracted_fields WHERE document_id = ?", (doc_id,)))
    conn.close()
    assert SYNTHETIC_AADHAAR not in raw_db_dump

    # Before confirmation, verified-profile MUST NOT include unverified OCR fields!
    vp_before = client.get("/api/users/me/verified-profile", headers=h).json()
    assert vp_before == []

    # Correct full_name & confirm all
    rev = client.patch(
        f"/api/users/me/vault/{doc_id}/extraction",
        headers=h,
        json={
            "fields": [{"field_name": "full_name", "value": "Suresh Kumar Patel", "confirm": True}],
            "confirm_all": True,
        },
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "CONFIRMED"
    name_f = next(f for f in rev.json()["fields"] if f["field_name"] == "full_name")
    assert name_f["verification_status"] == "USER_CORRECTED"
    assert name_f["display_value"] == "Suresh Kumar Patel"
    assert len(name_f["correction_history"]) == 1
    assert name_f["correction_history"][0]["new_masked"] == "Suresh Kumar Patel"

    # Verified profile now includes confirmed fields WITH source document provenance!
    vp_after = client.get("/api/users/me/verified-profile", headers=h).json()
    assert len(vp_after) >= 5
    vp_map = {v["field_name"]: v for v in vp_after}
    assert vp_map["full_name"]["source_document_id"] == doc_id
    assert vp_map["full_name"]["verification_status"] == "USER_CORRECTED"
    assert vp_map["aadhaar_masked"]["display_value"] == f"XXXX-XXXX-{SYNTHETIC_AADHAAR[-4:]}"


def test_real_tesseract_pan_and_bank_passbook_masking(client):
    h = _register(client, "9500000004", "Meena Verma")

    pan_png = _render_doc_png([
        "Income Tax Department",
        "Permanent Account Number Card",
        "Name: Meena Verma",
        "DOB: 04/03/1990",
        f"PAN: {SYNTHETIC_PAN}",
    ])
    up_pan = client.post(
        "/api/users/me/vault",
        headers=h,
        data={"doc_type": "pan_card", "ocr_consent": "true", "auto_extract": "true"},
        files={"file": ("pan.png", pan_png, "image/png")},
    )
    assert up_pan.status_code == 201
    pan_ext = client.get(f"/api/users/me/vault/{up_pan.json()['id']}/extraction", headers=h).json()
    pan_map = {f["field_name"]: f for f in pan_ext["fields"]}
    assert "pan_masked" in pan_map
    assert pan_map["pan_masked"]["display_value"] == "XXXXXX234F"
    assert SYNTHETIC_PAN not in str(pan_ext)

    bank_png = _render_doc_png([
        "State Bank of India Passbook",
        "Name: Meena Verma",
        "Account Number: 12345678901234",
        "IFSC: SBIN0001234",
    ])
    up_bank = client.post(
        "/api/users/me/vault",
        headers=h,
        data={"doc_type": "bank_passbook", "ocr_consent": "true", "auto_extract": "true"},
        files={"file": ("passbook.png", bank_png, "image/png")},
    )
    assert up_bank.status_code == 201
    bank_ext = client.get(f"/api/users/me/vault/{up_bank.json()['id']}/extraction", headers=h).json()
    bmap = {f["field_name"]: f for f in bank_ext["fields"]}
    assert "ifsc_code" in bmap and bmap["ifsc_code"]["display_value"] == "SBIN0001234"
    assert "account_masked" in bmap and bmap["account_masked"]["display_value"].endswith("1234")
    assert "12345678901234" not in str(bank_ext)


def test_pdf_income_certificate_extraction_and_cascade_delete(client):
    h = _register(client, "9500000005", "Deepak Yadav")
    pdf_bytes = _build_text_pdf([
        "Government of Madhya Pradesh",
        "Income Certificate",
        "Certificate No: MP/INC/2026/004512",
        "Name: Deepak Yadav",
        "District: Bhopal",
        "State: Madhya Pradesh",
        "Annual Income: Rs. 120000",
        "Issue Date: 10/01/2026",
        "Valid Upto: 09/01/2029",
    ])
    up = client.post(
        "/api/users/me/vault",
        headers=h,
        data={"doc_type": "income_certificate", "ocr_consent": "true", "auto_extract": "true"},
        files={"file": ("income.pdf", pdf_bytes, "application/pdf")},
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]
    ext = client.get(f"/api/users/me/vault/{doc_id}/extraction", headers=h).json()
    assert ext["engine"] == "pdf_text_local"
    fmap = {f["field_name"]: f for f in ext["fields"]}
    assert fmap["certificate_number"]["display_value"] == "MP/INC/2026/004512"
    assert fmap["annual_income_inr"]["display_value"] == "120000"
    assert fmap["issue_date"]["display_value"] == "10/01/2026"
    assert fmap["expiry_date"]["display_value"] == "09/01/2029"
    assert fmap["district"]["display_value"] == "Bhopal"
    assert fmap["state"]["display_value"] == "Madhya Pradesh"

    # Non-OCR category (signature) returns NOT_APPLICABLE gracefully
    sig_png = _render_doc_png(["Sign"])
    up_sig = client.post(
        "/api/users/me/vault",
        headers=h,
        data={"doc_type": "signature", "ocr_consent": "true", "auto_extract": "true"},
        files={"file": ("sig.png", sig_png, "image/png")},
    )
    assert up_sig.status_code == 201
    sig_ext = client.get(f"/api/users/me/vault/{up_sig.json()['id']}/extraction", headers=h).json()
    assert sig_ext["status"] == "NOT_APPLICABLE"

    # Delete cascades extraction rows cleanly
    assert client.delete(f"/api/users/me/vault/{doc_id}", headers=h).status_code == 200
    conn = db._get_conn()
    left = db._query_all(conn, "SELECT id FROM document_extractions WHERE document_id = ?", (doc_id,))
    conn.close()
    assert left == []
