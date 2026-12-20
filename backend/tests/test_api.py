import gc
import hashlib
import hmac
import json
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

_fd, TEMP_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_uploads_")

os.environ["ENVIRONMENT"] = "test"
os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["DATABASE_URL"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ENCRYPTION_KEY"] = "test-aes256-encryption-passphrase-for-ci"
os.environ["DEFAULT_AGENT_PHONE"] = "9999999999"
os.environ["DEFAULT_AGENT_PASSWORD"] = "AdminPass@123"
os.environ["ADMIN_CRON_KEY"] = "test-cron-key-secure"
os.environ["JWT_SECRET"] = "test-jwt-secret-key-for-hs256-32bytes-minimum"
os.environ["RAZORPAY_KEY_ID"] = "rzp_test_mock_id"
os.environ["RAZORPAY_KEY_SECRET"] = "rzp_test_mock_secret"
os.environ["RAZORPAY_WEBHOOK_SECRET"] = "whsec_test_mock_secret"

from app import config, db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import create_signed_file_token, rate_limiter  # noqa: E402

# Valid minimal JPEG & PDF magic bytes for upload validation
FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
FAKE_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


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


def test_health_live_ready_and_disclaimer(client):
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["ok"] is True
    assert h.json()["db_mode"] == "sqlite"
    assert h.json()["ai_gemini_configured"] is False
    assert h.json()["encryption_enabled"] is True

    assert client.get("/health/live").status_code == 200
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"]["database"] == "ok"

    r = client.get("/")
    assert r.status_code == 200
    assert r.json()["version"] == config.APP_VERSION
    assert "सरकारी ऐप" in r.json()["disclaimer_hi"]


def test_20_schemes_up_mp_central_and_filters(client):
    all_res = client.get("/api/schemes")
    assert all_res.status_code == 200
    assert len(all_res.json()) == 20

    up_res = client.get("/api/schemes?state=UP")
    assert up_res.status_code == 200
    assert len(up_res.json()) == 12
    assert all(s["state_code"] in ("UP", "ALL") for s in up_res.json())

    mp_res = client.get("/api/schemes?state=MP")
    assert mp_res.status_code == 200
    assert len(mp_res.json()) == 12
    assert all(s["state_code"] in ("MP", "ALL") for s in mp_res.json())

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

    agent_list = client.get("/api/admin/agents", headers={"Authorization": f"Bearer {admin_token}"})
    assert agent_list.status_code == 200
    assert len(agent_list.json()) >= 2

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
    order_token = order["order_token"]
    assert code.startswith("YJ-MP-")
    assert order_token

    guest_headers = {"X-Order-Token": order_token}

    # Unauthenticated direct access MUST be denied
    assert client.get(f"/api/applications/{code}").status_code == 401

    doc_res = client.post(
        f"/api/applications/{code}/documents",
        headers=guest_headers,
        data={"doc_type": "आधार कार्ड"},
        files={"file": ("aadhaar.jpg", FAKE_JPEG, "image/jpeg")},
    )
    assert doc_res.status_code == 200
    doc = doc_res.json()["documents"][0]
    assert doc["is_encrypted"] is True
    signed_url = doc["signed_url"]
    assert "/api/files/signed?token=" in signed_url

    dl = client.get(signed_url)
    assert dl.status_code == 200
    assert dl.content == FAKE_JPEG  # transparently decrypted!
    assert dl.headers.get("x-content-type-options") == "nosniff"
    assert "no-store" in dl.headers.get("cache-control", "")

    lookup = client.post("/api/citizen/lookup", json={"phone": "9123456789", "tracking_code": code})
    assert lookup.status_code == 200
    assert lookup.json()["citizen_name"] == "सीता देवी"
    assert lookup.json()["order_token"]

    wrong_lookup = client.post("/api/citizen/lookup", json={"phone": "9000000000", "tracking_code": code})
    assert wrong_lookup.status_code == 404

    # Unauthenticated /api/citizen/orders MUST be denied
    assert client.get("/api/citizen/orders?phone=9123456789").status_code == 401

    pay_res = client.post(
        f"/api/applications/{code}/confirm-payment",
        headers=guest_headers,
        json={"upi_utr": "412345678901"},
    )
    assert pay_res.status_code == 200
    assert pay_res.json()["payment_status"] == "VERIFICATION_PENDING"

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
    # Safety check: must NEVER ask citizen to share OTP over WhatsApp
    assert "साझा करें" not in otp_res.json()["message_hi"]
    assert "साझा न करें" in otp_res.json()["whatsapp_url"] or "%E0%A4%A8" in otp_res.json()["whatsapp_url"]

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
        files={"file": ("receipt.pdf", FAKE_PDF, "application/pdf")},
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
        headers={"X-Admin-Key": "test-cron-key-secure"},
    )
    assert clean_res.status_code == 200
    assert clean_res.json()["deleted_documents"] >= 1

    after = client.post("/api/citizen/lookup", json={"phone": "9123456789", "tracking_code": code}).json()
    assert len(after["documents"]) == 0
    assert after["receipt"] is not None


def test_user_profile_register_login_and_order_linking(client):
    guest_order = client.post(
        "/api/applications",
        json={
            "scheme_id": "central-pm-kisan",
            "citizen_name": "अमित वर्मा",
            "citizen_phone": "9811223344",
            "state_code": "ALL",
            "district": "लखनऊ",
            "mode": "SELF_FREE",
            "dpdp_consent": True,
        },
    )
    assert guest_order.status_code == 201
    # Central scheme must not generate YJ-ALL tracking code
    assert guest_order.json()["tracking_code"].startswith("YJ-UP-")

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

    dup = client.post(
        "/api/users/register",
        json={"phone": "9811223344", "name": "अमित वर्मा", "pin": "1234", "state_code": "UP"},
    )
    assert dup.status_code == 409

    bad_login = client.post("/api/users/login", json={"phone": "9811223344", "pin": "9999"})
    assert bad_login.status_code == 401

    login = client.post("/api/users/login", json={"phone": "9811223344", "pin": "1234"})
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {user_token}"}

    # User token must NOT work on agent endpoints
    assert client.get("/api/agent/orders", headers=headers).status_code in (401, 403)

    # Own history works; different phone rejected
    assert client.get("/api/citizen/orders?phone=9811223344", headers=headers).status_code == 200
    assert client.get("/api/citizen/orders?phone=9000000000", headers=headers).status_code == 403

    paid_order = client.post(
        "/api/applications",
        headers=headers,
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
    pay_res = client.post(
        f"/api/applications/{paid_code}/confirm-payment",
        headers=headers,
        json={"upi_utr": "556677889900"},
    )
    assert pay_res.status_code == 200
    assert pay_res.json()["payment_status"] == "VERIFICATION_PENDING"

    upd = client.patch("/api/users/me", headers=headers, json={"district": "कानपुर", "age": 35})
    assert upd.status_code == 200
    assert upd.json()["user"]["district"] == "कानपुर"
    assert upd.json()["stats"]["total_orders"] == 2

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
    assert "CAPTCHA" in data["captcha_otp_note_en"]

    assert client.post("/api/ai/sync-schemes").status_code == 403
    sync = client.post("/api/ai/sync-schemes", headers={"X-Admin-Key": "test-cron-key-secure"})
    assert sync.status_code == 200
    assert sync.json()["configured"] is False


def test_rate_limiting_on_login(client):
    for _ in range(10):
        client.post("/api/agent/login", json={"phone": "9999999999", "password": "wrong"})
    res = client.post("/api/agent/login", json={"phone": "9999999999", "password": "wrong"})
    assert res.status_code == 429


def test_v21_dedup_vault_copy_isolation_and_strict_utr(client):
    reg = client.post(
        "/api/users/register",
        json={"phone": "9700112233", "name": "पूजा शर्मा", "pin": "4321", "state_code": "MP"},
    )
    assert reg.status_code == 201
    headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    pc = client.get("/api/payments/config")
    assert pc.status_code == 200
    assert pc.json()["razorpay_enabled"] is True

    v_up = client.post(
        "/api/users/me/vault",
        headers=headers,
        data={"doc_type": "aadhaar_front"},
        files={"file": ("blob", FAKE_JPEG, "image/jpeg")},
    )
    assert v_up.status_code == 201
    vault_doc_id = v_up.json()["id"]
    assert v_up.json()["filename"].endswith(".jpg")
    assert v_up.json()["is_encrypted"] is True

    o1 = client.post(
        "/api/applications",
        headers=headers,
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

    # Duplicate active order returns existing order
    o2 = client.post(
        "/api/applications",
        headers=headers,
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

    att = client.post(
        f"/api/applications/{code1}/attach-vault-doc",
        headers=headers,
        json={"vault_doc_id": vault_doc_id},
    )
    assert att.status_code == 200
    assert len(att.json()["documents"]) == 1

    # Deleting order docs MUST NOT delete the Vault original (copy-on-attach fix!)
    del_order_docs = client.delete(f"/api/applications/{code1}/documents", headers=headers)
    assert del_order_docs.status_code == 200
    assert len(del_order_docs.json()["documents"]) == 0
    vault_list = client.get("/api/users/me/vault", headers=headers).json()
    assert len(vault_list) == 1
    assert client.get(vault_list[0]["signed_url"]).status_code == 200

    # Strict UTR checks
    assert client.post(f"/api/applications/{code1}/confirm-payment", headers=headers, json={"upi_utr": "abc123"}).status_code in (400, 422)
    assert client.post(f"/api/applications/{code1}/confirm-payment", headers=headers, json={"upi_utr": "123456abcdef"}).status_code == 400
    ok_utr = client.post(f"/api/applications/{code1}/confirm-payment", headers=headers, json={"upi_utr": "998877665544"})
    assert ok_utr.status_code == 200
    assert ok_utr.json()["payment_status"] == "VERIFICATION_PENDING"

    del_v = client.delete(f"/api/users/me/vault/{vault_doc_id}", headers=headers)
    assert del_v.status_code == 200


def test_v22_ai_scheme_sanitizer_and_upsert(client):
    from app import ai_assistant

    assert ai_assistant._sanitize_scheme({
        "id": "fake-scheme",
        "state_code": "UP",
        "official_url": "http://random-spam-site.com",
        "name_en": "Fake",
        "name_hi": "फर्जी",
    }) is None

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
    assert db.upsert_schemes([valid]) == 1

    fetched = client.get("/api/schemes/up-test-ai-sync-scheme")
    assert fetched.status_code == 200
    assert fetched.json()["state_code"] == "UP"

    conn = db._get_conn()
    db._execute(conn, "DELETE FROM schemes WHERE id = ?", ("up-test-ai-sync-scheme",))
    conn.commit()
    conn.close()


def test_v23_ai_verify_consent_gate_and_chat(client):
    # Without explicit AI consent -> MUST reject (400)
    denied = client.post(
        "/api/ai/verify-document",
        data={"doc_type": "aadhaar_front", "ai_consent": "false"},
        files={"file": ("front.jpg", FAKE_JPEG, "image/jpeg")},
    )
    assert denied.status_code == 400

    # With explicit AI consent -> accepted
    vr = client.post(
        "/api/ai/verify-document",
        data={"doc_type": "aadhaar_front", "ai_consent": "true"},
        files={"file": ("front.jpg", FAKE_JPEG, "image/jpeg")},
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


def test_security_token_confusion_idor_razorpay_replay_and_upload_spoof(client):
    # 1. File access token MUST NOT authenticate against /api/agent/*
    file_tok = create_signed_file_token("citizen-docs", "fake/path.jpg", "a.jpg", "image/jpeg")
    assert client.get("/api/agent/orders", headers={"Authorization": f"Bearer {file_tok}"}).status_code in (401, 403)

    # 2. Create two separate users and test strict cross-user isolation
    u1 = client.post("/api/users/register", json={"phone": "9600000001", "name": "User One", "pin": "1111", "state_code": "UP"}).json()
    u2 = client.post("/api/users/register", json={"phone": "9600000002", "name": "User Two", "pin": "2222", "state_code": "MP"}).json()
    h1 = {"Authorization": f"Bearer {u1['access_token']}"}
    h2 = {"Authorization": f"Bearer {u2['access_token']}"}

    o1 = client.post(
        "/api/applications",
        headers=h1,
        json={"scheme_id": "up-ration-card", "citizen_name": "User One", "citizen_phone": "9600000001", "state_code": "UP", "mode": "AGENT_PAID", "dpdp_consent": True},
    ).json()
    o2 = client.post(
        "/api/applications",
        headers=h2,
        json={"scheme_id": "mp-ladli-behna", "citizen_name": "User Two", "citizen_phone": "9600000002", "state_code": "MP", "mode": "AGENT_PAID", "dpdp_consent": True},
    ).json()

    # Cross-user IDOR checks
    assert client.get(f"/api/applications/{o1['tracking_code']}", headers=h2).status_code == 403
    assert client.delete(f"/api/applications/{o1['tracking_code']}/documents", headers=h2).status_code == 403
    assert client.post(f"/api/applications/{o1['tracking_code']}/confirm-payment", headers=h2, json={"upi_utr": "112233445566"}).status_code == 403
    assert client.post("/api/ai/prepare-form", json={"scheme_id": "up-ration-card", "tracking_code": o1["tracking_code"]}).status_code == 401
    assert client.post("/api/ai/prepare-form", headers=h2, json={"scheme_id": "up-ration-card", "tracking_code": o1["tracking_code"]}).status_code == 403

    # Cross-order guest token check
    assert client.get(f"/api/applications/{o1['tracking_code']}", headers={"X-Order-Token": o2["order_token"]}).status_code == 403

    # 3. Vault attachment on another user's order MUST be rejected
    v2 = client.post("/api/users/me/vault", headers=h2, data={"doc_type": "aadhaar_front"}, files={"file": ("a.jpg", FAKE_JPEG, "image/jpeg")}).json()
    assert client.post(f"/api/applications/{o1['tracking_code']}/attach-vault-doc", headers=h2, json={"vault_doc_id": v2["id"]}).status_code == 403

    # 4. Spoofed file upload (plain text disguised as .jpg) MUST be rejected
    spoof = client.post(
        "/api/users/me/vault",
        headers=h1,
        data={"doc_type": "aadhaar_front"},
        files={"file": ("evil.jpg", b"<script>alert(1)</script>", "image/jpeg")},
    )
    assert spoof.status_code == 400
    assert spoof.json()["error"]["code"] == "BAD_REQUEST"

    # 5. Razorpay order binding & replay attack protection
    db.create_payment_transaction(o1["id"], o1["tracking_code"], "razorpay", "order_test_001", 5000, "INR")
    sig = hmac.new(
        b"rzp_test_mock_secret",
        b"order_test_001|pay_test_001",
        hashlib.sha256,
    ).hexdigest()

    # Valid payment marks o1 PAID
    ok_pay = client.post(
        "/api/payments/razorpay/verify",
        headers=h1,
        json={
            "tracking_code": o1["tracking_code"],
            "razorpay_order_id": "order_test_001",
            "razorpay_payment_id": "pay_test_001",
            "razorpay_signature": sig,
        },
    )
    assert ok_pay.status_code == 200
    assert ok_pay.json()["payment_status"] == "PAID"

    # Replaying SAME valid signature against o2 MUST be rejected!
    replay = client.post(
        "/api/payments/razorpay/verify",
        headers=h2,
        json={
            "tracking_code": o2["tracking_code"],
            "razorpay_order_id": "order_test_001",
            "razorpay_payment_id": "pay_test_001",
            "razorpay_signature": sig,
        },
    )
    assert replay.status_code == 400

    # Webhook signature & idempotency
    body = json.dumps({
        "id": "evt_test_1",
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"order_id": "order_test_001", "id": "pay_test_001", "amount": 5000}}},
    }).encode("utf-8")
    wh_sig = hmac.new(b"whsec_test_mock_secret", body, hashlib.sha256).hexdigest()
    assert client.post("/api/payments/razorpay/webhook", content=body, headers={"X-Razorpay-Signature": "bad"}).status_code == 400
    w1 = client.post("/api/payments/razorpay/webhook", content=body, headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_test_1"})
    assert w1.status_code == 200 and w1.json()["ok"] is True
    w2 = client.post("/api/payments/razorpay/webhook", content=body, headers={"X-Razorpay-Signature": wh_sig, "X-Razorpay-Event-Id": "evt_test_1"})
    assert w2.status_code == 200 and w2.json().get("duplicate") is True

    # 6. Logout revokes user token immediately
    assert client.post("/api/users/logout", headers=h1).status_code == 200
    assert client.get("/api/users/me", headers=h1).status_code == 401

    # 7. Consent ledger works
    c_res = client.post("/api/consents", headers=h2, json={"purpose": "AI_DOCUMENT_CHECK", "granted": True})
    assert c_res.status_code == 201
    c_list = client.get("/api/consents/me", headers=h2)
    assert c_list.status_code == 200 and len(c_list.json()) >= 1

    # 8. Account lockout after 5 wrong PIN attempts
    u3 = client.post("/api/users/register", json={"phone": "9600000003", "name": "Lock User", "pin": "5555", "state_code": "UP"})
    assert u3.status_code == 201
    for _ in range(4):
        assert client.post("/api/users/login", json={"phone": "9600000003", "pin": "0000"}).status_code == 401
    assert client.post("/api/users/login", json={"phone": "9600000003", "pin": "0000"}).status_code == 423
    assert client.post("/api/users/login", json={"phone": "9600000003", "pin": "5555"}).status_code == 423
