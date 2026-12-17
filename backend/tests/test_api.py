import gc
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

_fd, TEMP_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_uploads_")

os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["DATABASE_URL"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["DEFAULT_AGENT_PHONE"] = "9999999999"
os.environ["DEFAULT_AGENT_PASSWORD"] = "AdminPass@123"
os.environ["ADMIN_CRON_KEY"] = "test-cron-key"
os.environ["JWT_SECRET"] = "test-jwt-secret-key-for-hs256-32bytes"

from app import db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import rate_limiter  # noqa: E402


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
def reset_rate_limiter():
    rate_limiter.reset()
    yield


def test_health_and_disclaimer(client):
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["ok"] is True
    assert h.json()["db_mode"] == "sqlite"
    assert h.json()["ai_gemini_configured"] is False

    r = client.get("/")
    assert r.status_code == 200
    assert r.json()["version"] == "2.3.0"
    assert "सरकारी ऐप" in r.json()["disclaimer_hi"]


def test_20_schemes_up_mp_central_and_filters(client):
    all_res = client.get("/api/schemes")
    assert all_res.status_code == 200
    assert len(all_res.json()) == 20

    up_res = client.get("/api/schemes?state=UP")
    assert up_res.status_code == 200
    up_items = up_res.json()
    assert len(up_items) == 12  # 8 UP + 4 ALL
    assert all(s["state_code"] in ("UP", "ALL") for s in up_items)

    mp_res = client.get("/api/schemes?state=MP")
    assert mp_res.status_code == 200
    mp_items = mp_res.json()
    assert len(mp_items) == 12  # 8 MP + 4 ALL
    assert all(s["state_code"] in ("MP", "ALL") for s in mp_items)

    elig_res = client.get("/api/schemes?state=MP&category=women&age=25&gender=female&income=150000")
    assert elig_res.status_code == 200
    ids = [s["id"] for s in elig_res.json()]
    assert "mp-ladli-behna" in ids
    assert "mp-kanya-vivah" in ids


def test_multi_agent_jwt_and_admin_onboarding(client):
    assert client.get("/api/agent/orders").status_code == 401

    login_res = client.post(
        "/api/agent/login",
        json={"phone": "9999999999", "password": "AdminPass@123"},
    )
    assert login_res.status_code == 200
    admin_token = login_res.json()["access_token"]
    assert login_res.json()["agent"]["role"] == "admin"

    create_res = client.post(
        "/api/admin/agents",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={
            "name": "राहुल साइबर कैफे",
            "phone": "8888888888",
            "password": "AgentPass@123",
            "role": "agent",
            "state_scope": "UP",
            "is_active": True,
        },
    )
    assert create_res.status_code == 200
    assert create_res.json()["state_scope"] == "UP"

    agent_login = client.post(
        "/api/agent/login",
        json={"phone": "8888888888", "password": "AgentPass@123"},
    )
    assert agent_login.status_code == 200
    agent_token = agent_login.json()["access_token"]

    forbidden = client.post(
        "/api/admin/agents",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"name": "Test", "phone": "7777777777", "password": "Password123", "role": "agent", "state_scope": "MP"},
    )
    assert forbidden.status_code == 403


def test_full_citizen_agent_signed_url_otp_and_dpdp_cleanup(client):
    create_res = client.post(
        "/api/applications",
        json={
            "scheme_id": "mp-ladli-behna",
            "citizen_name": "सीता देवी",
            "citizen_phone": "9123456789",
            "state_code": "MP",
            "district": "भोपाल",
            "mode": "AGENT_PAID",
            "notes_hi": "समग्र e-KYC हो चुका है",
            "dpdp_consent": True,
        },
    )
    assert create_res.status_code == 201
    order = create_res.json()
    code = order["tracking_code"]
    assert code.startswith("YJ-MP-")

    doc_res = client.post(
        f"/api/applications/{code}/documents",
        data={"doc_type": "आधार कार्ड"},
        files={"file": ("aadhaar.jpg", b"jpeg-data", "image/jpeg")},
    )
    assert doc_res.status_code == 200
    signed_url = doc_res.json()["documents"][0]["signed_url"]
    assert "/api/files/signed?token=" in signed_url
    assert client.get(signed_url).status_code == 200

    lookup = client.post("/api/citizen/lookup", json={"phone": "9123456789", "tracking_code": code})
    assert lookup.status_code == 200
    assert lookup.json()["citizen_name"] == "सीता देवी"

    wrong_lookup = client.post("/api/citizen/lookup", json={"phone": "9000000000", "tracking_code": code})
    assert wrong_lookup.status_code == 404

    history = client.get("/api/citizen/orders?phone=9123456789")
    assert history.status_code == 200
    assert len(history.json()) >= 1

    pay_res = client.post(f"/api/applications/{code}/confirm-payment", json={"upi_utr": "412345678901"})
    assert pay_res.status_code == 200
    assert pay_res.json()["payment_status"] == "VERIFICATION_PENDING"
    assert pay_res.json()["status"] == "SUBMITTED"

    login_res = client.post("/api/agent/login", json={"phone": "9999999999", "password": "AdminPass@123"})
    headers = {"Authorization": f"Bearer {login_res.json()['access_token']}"}

    ver_res = client.post(
        f"/api/agent/orders/{code}/verify-payment",
        headers=headers,
        json={"verified": True},
    )
    assert ver_res.status_code == 200
    assert ver_res.json()["assigned_agent_id"] is not None

    otp_res = client.post(f"/api/agent/orders/{code}/request-otp", headers=headers)
    assert otp_res.status_code == 200
    assert otp_res.json()["status"] == "OTP_REQUIRED"
    assert otp_res.json()["whatsapp_url"].startswith("https://wa.me/919123456789?text=")

    comp_res = client.patch(
        f"/api/agent/orders/{code}/status",
        headers=headers,
        json={"status": "COMPLETED", "message_hi": "लाड़ली बहना फॉर्म सबमिट हो गया।"},
    )
    assert comp_res.status_code == 200
    assert comp_res.json()["status"] == "COMPLETED"

    rec_res = client.post(
        f"/api/agent/orders/{code}/receipt",
        headers=headers,
        files={"file": ("receipt.pdf", b"%PDF-1.4 receipt", "application/pdf")},
    )
    assert rec_res.status_code == 200
    assert rec_res.json()["receipt"] is not None

    past_iso = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    conn = db._get_conn()
    db._execute(conn, "UPDATE documents SET expires_at = ? WHERE is_receipt = 0", (past_iso,))
    conn.commit()
    conn.close()

    clean_res = client.post(
        "/api/admin/cleanup-expired-docs",
        headers={"X-Admin-Key": "test-cron-key"},
    )
    assert clean_res.status_code == 200
    assert clean_res.json()["deleted_documents"] >= 1

    after = client.post("/api/citizen/lookup", json={"phone": "9123456789", "tracking_code": code}).json()
    assert len(after["documents"]) == 0
    assert after["receipt"] is not None


def test_user_profile_register_login_and_order_linking(client):
    # Create a guest manual order before registering
    guest_order = client.post(
        "/api/applications",
        json={
            "scheme_id": "central-pm-kisan",
            "citizen_name": "अमित वर्मा",
            "citizen_phone": "9811223344",
            "state_code": "UP",
            "district": "लखनऊ",
            "mode": "SELF_FREE",
            "dpdp_consent": True,
        },
    )
    assert guest_order.status_code == 201

    # Register user with same phone -> should auto-link prior order
    reg = client.post(
        "/api/users/register",
        json={
            "phone": "9811223344",
            "name": "अमित वर्मा",
            "pin": "1234",
            "state_code": "UP",
            "district": "लखनऊ",
            "age": 34,
            "gender": "male",
            "occupation": "farmer",
            "annual_income_inr": 120000,
        },
    )
    assert reg.status_code == 201
    reg_data = reg.json()
    user_token = reg_data["access_token"]
    assert reg_data["stats"]["total_orders"] == 1
    assert reg_data["stats"]["manual_count"] == 1

    # Duplicate phone returns 409
    dup = client.post(
        "/api/users/register",
        json={"phone": "9811223344", "name": "अमित वर्मा", "pin": "1234", "state_code": "UP"},
    )
    assert dup.status_code == 409

    # Login with wrong PIN fails
    bad_login = client.post("/api/users/login", json={"phone": "9811223344", "pin": "9999"})
    assert bad_login.status_code == 401

    # Login with valid PIN succeeds
    login = client.post("/api/users/login", json={"phone": "9811223344", "pin": "1234"})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {user_token}"}

    # User token must NOT work on agent endpoints
    assert client.get("/api/agent/orders", headers=headers).status_code in (401, 403)

    # Create a paid order and confirm payment -> stats reflect both
    paid_order = client.post(
        "/api/applications",
        json={
            "scheme_id": "up-ration-card",
            "citizen_name": "अमित वर्मा",
            "citizen_phone": "9811223344",
            "state_code": "UP",
            "district": "लखनऊ",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    )
    assert paid_order.status_code == 201
    paid_code = paid_order.json()["tracking_code"]
    pay_res = client.post(f"/api/applications/{paid_code}/confirm-payment", json={"upi_utr": "556677889900"})
    assert pay_res.status_code == 200
    assert pay_res.json()["payment_status"] == "VERIFICATION_PENDING"

    # Update profile
    upd = client.patch("/api/users/me", headers=headers, json={"district": "कानपुर", "age": 35})
    assert upd.status_code == 200
    assert upd.json()["user"]["district"] == "कानपुर"
    assert upd.json()["stats"]["total_orders"] == 2
    assert upd.json()["stats"]["manual_count"] == 1
    assert upd.json()["stats"]["ai_assisted_count"] == 1
    assert upd.json()["stats"]["paid_total_inr"] == 0

    orders = client.get("/api/users/me/orders", headers=headers)
    assert orders.status_code == 200
    assert len(orders.json()) == 2


def test_ai_form_assistant_and_sync_endpoint(client):
    plan = client.post(
        "/api/ai/prepare-form",
        json={
            "scheme_id": "mp-ladli-behna",
            "citizen_name": "रेखा पटेल",
            "citizen_phone": "9876543210",
            "state_code": "MP",
            "district": "इंदौर",
            "age": 29,
            "gender": "female",
            "annual_income_inr": 150000,
            "lang": "hi",
        },
    )
    assert plan.status_code == 200
    data = plan.json()
    assert data["scheme_id"] == "mp-ladli-behna"
    assert data["official_url"].startswith("http")
    assert len(data["prepared_fields"]) >= 3
    assert len(data["document_checklist"]) >= 1
    assert len(data["guided_steps"]) >= 1
    assert "CAPTCHA" in data["captcha_otp_note_en"]

    # Sync endpoint requires admin/cron key
    assert client.post("/api/ai/sync-schemes").status_code == 403
    sync = client.post("/api/ai/sync-schemes", headers={"X-Admin-Key": "test-cron-key"})
    assert sync.status_code == 200
    assert sync.json()["configured"] is False


def test_rate_limiting_on_login(client):
    for _ in range(10):
        client.post("/api/agent/login", json={"phone": "9999999999", "password": "wrong"})
    res = client.post("/api/agent/login", json={"phone": "9999999999", "password": "wrong"})
    assert res.status_code == 429


def test_v21_dedup_vault_mime_upload_and_strict_utr(client):
    # Register user
    reg = client.post(
        "/api/users/register",
        json={"phone": "9700112233", "name": "पूजा शर्मा", "pin": "4321", "state_code": "MP"},
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Payment config endpoint works
    pc = client.get("/api/payments/config")
    assert pc.status_code == 200
    assert pc.json()["razorpay_enabled"] is False

    # Upload a compressed JPEG blob with NO filename extension into Vault
    v_up = client.post(
        "/api/users/me/vault",
        headers=headers,
        data={"doc_type": "aadhaar_card"},
        files={"file": ("blob", b"\xff\xd8\xff\xe0fakejpeg", "image/jpeg")},
    )
    assert v_up.status_code == 201
    vault_doc_id = v_up.json()["id"]
    assert v_up.json()["filename"].endswith(".jpg")

    v_list = client.get("/api/users/me/vault", headers=headers)
    assert v_list.status_code == 200
    assert len(v_list.json()) == 1

    # First order
    o1 = client.post(
        "/api/applications",
        json={
            "scheme_id": "mp-ladli-behna",
            "citizen_name": "पूजा शर्मा",
            "citizen_phone": "9700112233",
            "state_code": "MP",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    )
    assert o1.status_code == 201
    code1 = o1.json()["tracking_code"]

    # Duplicate active order for SAME phone + scheme returns existing order (no duplicate!)
    o2 = client.post(
        "/api/applications",
        json={
            "scheme_id": "mp-ladli-behna",
            "citizen_name": "पूजा शर्मा",
            "citizen_phone": "9700112233",
            "state_code": "MP",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    )
    assert o2.status_code == 201
    assert o2.json()["tracking_code"] == code1
    assert o2.json()["duplicate_reused"] is True

    # Attach Vault doc to order
    att = client.post(
        f"/api/applications/{code1}/attach-vault-doc",
        headers=headers,
        json={"vault_doc_id": vault_doc_id},
    )
    assert att.status_code == 200
    assert len(att.json()["documents"]) == 1

    # Fake/non-numeric UTR rejected with 400 or 422
    bad_utr = client.post(f"/api/applications/{code1}/confirm-payment", json={"upi_utr": "abc123"})
    assert bad_utr.status_code in (400, 422)

    bad_utr2 = client.post(f"/api/applications/{code1}/confirm-payment", json={"upi_utr": "123456abcdef"})
    assert bad_utr2.status_code == 400

    # Valid 12-digit UTR sets VERIFICATION_PENDING (NOT fake PAID)
    ok_utr = client.post(f"/api/applications/{code1}/confirm-payment", json={"upi_utr": "998877665544"})
    assert ok_utr.status_code == 200
    assert ok_utr.json()["payment_status"] == "VERIFICATION_PENDING"

    # Delete vault doc
    del_v = client.delete(f"/api/users/me/vault/{vault_doc_id}", headers=headers)
    assert del_v.status_code == 200


def test_v22_ai_scheme_sanitizer_and_upsert(client):
    from app import ai_assistant

    # Reject non-.gov.in / non-https URLs
    assert ai_assistant._sanitize_scheme({
        "id": "fake-scheme",
        "state_code": "UP",
        "official_url": "http://random-spam-site.com",
        "name_en": "Fake",
        "name_hi": "फर्जी",
    }) is None

    # Accept valid .gov.in scheme and upsert into DB
    valid = ai_assistant._sanitize_scheme({
        "id": "up-test-ai-sync-scheme",
        "state_code": "UP",
        "category": "student",
        "name_en": "UP AI Test Scheme",
        "name_hi": "यूपी AI टेस्ट योजना",
        "benefit_en": "₹10,000 Scholarship",
        "benefit_hi": "₹10,000 छात्रवृत्ति",
        "official_url": "https://scholarship.up.gov.in",
        "required_documents": ["aadhaar_card", "previous_marksheet"],
    })
    assert valid is not None
    saved = db.upsert_schemes([valid])
    assert saved == 1

    fetched = client.get("/api/schemes/up-test-ai-sync-scheme")
    assert fetched.status_code == 200
    assert fetched.json()["state_code"] == "UP"

    # Clean up test scheme so 20-scheme count stays consistent for re-runs
    conn = db._get_conn()
    db._execute(conn, "DELETE FROM schemes WHERE id = ?", ("up-test-ai-sync-scheme",))
    conn.commit()
    conn.close()


def test_v23_ai_verify_document_and_chat(client):
    vr = client.post(
        "/api/ai/verify-document",
        data={"doc_type": "aadhaar_front"},
        files={"file": ("front.jpg", b"\xff\xd8\xff\xe0fakejpeg", "image/jpeg")},
    )
    assert vr.status_code == 200
    assert "message_hi" in vr.json()

    ch = client.post(
        "/api/ai/chat",
        json={
            "scheme_id": "mp-ladli-behna",
            "message": "कौन से कागज़ चाहिए?",
            "missing_docs": ["aadhaar_front", "aadhaar_back"],
            "lang": "hi",
        },
    )
    assert ch.status_code == 200
    assert "reply" in ch.json() and len(ch.json()["reply"]) > 5
