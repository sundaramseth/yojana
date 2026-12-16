import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

_, TEMP_DB = tempfile.mkstemp(suffix=".db")
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_uploads_")

os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["DATABASE_URL"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["DEFAULT_AGENT_PHONE"] = "9999999999"
os.environ["DEFAULT_AGENT_PASSWORD"] = "AdminPass@123"
os.environ["ADMIN_CRON_KEY"] = "test-cron-key"
os.environ["JWT_SECRET"] = "test-jwt-secret-key"

from app import db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import rate_limiter  # noqa: E402


@pytest.fixture(scope="module")
def client():
    db.init_db()
    with TestClient(app) as c:
        yield c
    if os.path.exists(TEMP_DB):
        os.remove(TEMP_DB)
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

    r = client.get("/")
    assert r.status_code == 200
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

    # Filter MP women schemes for 25-year-old female
    elig_res = client.get("/api/schemes?state=MP&category=women&age=25&gender=female&income=150000")
    assert elig_res.status_code == 200
    ids = [s["id"] for s in elig_res.json()]
    assert "mp-ladli-behna" in ids
    assert "mp-kanya-vivah" in ids


def test_multi_agent_jwt_and_admin_onboarding(client):
    # Unauthenticated access blocked
    assert client.get("/api/agent/orders").status_code == 401

    # Login with seeded default admin
    login_res = client.post(
        "/api/agent/login",
        json={"phone": "9999999999", "password": "AdminPass@123"},
    )
    assert login_res.status_code == 200
    admin_token = login_res.json()["access_token"]
    assert login_res.json()["agent"]["role"] == "admin"

    # Admin creates a UP-scoped cyber cafe agent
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

    # New agent logs in
    agent_login = client.post(
        "/api/agent/login",
        json={"phone": "8888888888", "password": "AgentPass@123"},
    )
    assert agent_login.status_code == 200
    agent_token = agent_login.json()["access_token"]

    # Regular agent cannot create other agents (403)
    forbidden = client.post(
        "/api/admin/agents",
        headers={"Authorization": f"Bearer {agent_token}"},
        json={"name": "Test", "phone": "7777777777", "password": "Password123", "role": "agent", "state_scope": "MP"},
    )
    assert forbidden.status_code == 403


def test_full_citizen_agent_signed_url_otp_and_dpdp_cleanup(client):
    # 1. Citizen creates MP order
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

    # 2. Citizen uploads Aadhaar JPG -> gets signed URL
    doc_res = client.post(
        f"/api/applications/{code}/documents",
        data={"doc_type": "आधार कार्ड"},
        files={"file": ("aadhaar.jpg", b"jpeg-data", "image/jpeg")},
    )
    assert doc_res.status_code == 200
    signed_url = doc_res.json()["documents"][0]["signed_url"]
    assert "/api/files/signed?token=" in signed_url
    assert client.get(signed_url).status_code == 200

    # 3. Citizen lookup (phone + tracking_code) & order history
    lookup = client.post("/api/citizen/lookup", json={"phone": "9123456789", "tracking_code": code})
    assert lookup.status_code == 200
    assert lookup.json()["citizen_name"] == "सीता देवी"

    wrong_lookup = client.post("/api/citizen/lookup", json={"phone": "9000000000", "tracking_code": code})
    assert wrong_lookup.status_code == 404

    history = client.get("/api/citizen/orders?phone=9123456789")
    assert history.status_code == 200
    assert len(history.json()) >= 1

    # 4. Citizen submits UTR
    pay_res = client.post(f"/api/applications/{code}/confirm-payment", json={"upi_utr": "412345678901"})
    assert pay_res.status_code == 200

    # 5. Agent logs in, verifies payment, requests OTP via WhatsApp, completes order, uploads receipt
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

    # 6. Simulate 15+ days expiry on citizen doc & trigger DPDP cleanup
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

    # Receipt must still exist after citizen doc cleanup
    after = client.post("/api/citizen/lookup", json={"phone": "9123456789", "tracking_code": code}).json()
    assert len(after["documents"]) == 0
    assert after["receipt"] is not None


def test_rate_limiting_on_login(client):
    for _ in range(10):
        client.post("/api/agent/login", json={"phone": "9999999999", "password": "wrong"})
    res = client.post("/api/agent/login", json={"phone": "9999999999", "password": "wrong"})
    assert res.status_code == 429
