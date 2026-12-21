"""Phase 7 tests — Payments (₹50 Razorpay), Webhooks, Refunds, Workflow Statuses, Support & Strict Admin RBAC."""

import gc
import hashlib
import hmac
import json
import os
import shutil
import tempfile
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

_fd, TEMP_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_p7_uploads_")

os.environ["ENVIRONMENT"] = "test"
os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["DATABASE_URL"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ENCRYPTION_KEY"] = "phase7-aes256-key-for-payment-tests"
os.environ["JWT_SECRET"] = "phase7-jwt-secret-key-for-hs256-32bytes-min"
os.environ["ADMIN_CRON_KEY"] = "phase7-admin-cron-key-secure"
os.environ["RAZORPAY_KEY_ID"] = "rzp_test_p7_id"
os.environ["RAZORPAY_KEY_SECRET"] = "rzp_test_p7_secret"
os.environ["RAZORPAY_WEBHOOK_SECRET"] = "whsec_test_p7_secret"

from app import config, db  # noqa: E402
from app.main import app  # noqa: E402
from app.security import create_agent_token, rate_limiter  # noqa: E402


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
    shutil.rmtree(TEMP_UPLOADS, ignore_errors=True)


@pytest.fixture(autouse=True)
def reset_limits():
    rate_limiter.reset()
    yield


def _sign_razorpay_payment(order_id: str, payment_id: str) -> str:
    body = f"{order_id}|{payment_id}".encode("utf-8")
    return hmac.new(config.RAZORPAY_KEY_SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _sign_webhook(raw_body: bytes) -> str:
    return hmac.new(config.RAZORPAY_WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def test_successful_payment_idempotency_invalid_sig_and_receipt(client):
    reg = client.post(
        "/api/users/register",
        json={"phone": "9800000001", "name": "Priya Sharma", "pin": "1234", "state_code": "MP"},
    )
    assert reg.status_code == 201
    h_user = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    order = client.post(
        "/api/applications",
        headers=h_user,
        json={
            "scheme_id": "mp-ladli-behna",
            "citizen_name": "Priya Sharma",
            "citizen_phone": "9800000001",
            "state_code": "MP",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    )
    assert order.status_code == 201
    code = order.json()["tracking_code"]
    assert order.json()["fee_inr"] == 50

    # Mock Razorpay order creation API — calling twice MUST reuse same order_id (no duplicate orders!)
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": "order_p7_001", "amount": 5000, "currency": "INR"}
    with patch("app.services.payments_service.httpx.post", return_value=mock_resp) as m_post:
        r1 = client.post(f"/api/payments/razorpay/create-order?tracking_code={code}", headers=h_user)
        r2 = client.post(f"/api/payments/razorpay/create-order?tracking_code={code}", headers=h_user)
        assert r1.status_code == 200 and r2.status_code == 200
        assert r1.json()["order_id"] == r2.json()["order_id"] == "order_p7_001"
        assert m_post.call_count == 1  # idempotent reuse!

    # Invalid signature MUST be rejected (never trust frontend success!)
    bad_verify = client.post(
        "/api/payments/razorpay/verify",
        headers=h_user,
        json={
            "tracking_code": code,
            "razorpay_order_id": "order_p7_001",
            "razorpay_payment_id": "pay_p7_001",
            "razorpay_signature": "deadbeef" * 8,
        },
    )
    assert bad_verify.status_code == 400
    assert client.get(f"/api/applications/{code}", headers=h_user).json()["payment_status"] == "PENDING"

    # Receipt unavailable while unpaid
    assert client.get(f"/api/payments/orders/{code}/receipt", headers=h_user).status_code == 400

    # Valid signature marks PAID & PAYMENT_SUCCESSFUL
    sig = _sign_razorpay_payment("order_p7_001", "pay_p7_001")
    ok_verify = client.post(
        "/api/payments/razorpay/verify",
        headers=h_user,
        json={
            "tracking_code": code,
            "razorpay_order_id": "order_p7_001",
            "razorpay_payment_id": "pay_p7_001",
            "razorpay_signature": sig,
        },
    )
    assert ok_verify.status_code == 200
    assert ok_verify.json()["payment_status"] == "PAID"
    assert ok_verify.json()["workflow_status"] == "PAYMENT_SUCCESSFUL"

    # Creating another Razorpay order after PAID MUST return 409
    assert client.post(f"/api/payments/razorpay/create-order?tracking_code={code}", headers=h_user).status_code == 409

    # Receipt endpoint returns verified ₹50 receipt
    rcpt = client.get(f"/api/payments/orders/{code}/receipt", headers=h_user)
    assert rcpt.status_code == 200
    assert rcpt.json()["amount_inr"] == 50
    assert rcpt.json()["payment_ref"] == "pay_p7_001"


def test_failed_payment_duplicate_webhooks_and_refund_workflow(client):
    admin_hdr = {"X-Admin-Key": config.ADMIN_CRON_KEY}
    reg = client.post(
        "/api/users/register",
        json={"phone": "9800000002", "name": "Sohan Yadav", "pin": "5678", "state_code": "UP"},
    )
    h_user = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    o = client.post(
        "/api/applications",
        headers=h_user,
        json={
            "scheme_id": "up-vridhavastha-pension",
            "citizen_name": "Sohan Yadav",
            "citizen_phone": "9800000002",
            "state_code": "UP",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    ).json()
    code = o["tracking_code"]
    db.create_payment_transaction(o["id"], code, "razorpay", "order_p7_fail_01", 5000, "INR")

    # 1. Invalid webhook signature rejected
    bad_wh = client.post(
        "/api/payments/razorpay/webhook",
        content=b'{"event":"payment.failed"}',
        headers={"X-Razorpay-Signature": "invalid", "Content-Type": "application/json"},
    )
    assert bad_wh.status_code == 400

    # 2. Failed payment webhook sets FAILED (never PAID)
    fail_payload = json.dumps({
        "id": "evt_p7_fail_1",
        "event": "payment.failed",
        "payload": {"payment": {"entity": {"id": "pay_fail_1", "order_id": "order_p7_fail_01", "error_description": "Bank declined"}}},
    }).encode("utf-8")
    r_fail = client.post(
        "/api/payments/razorpay/webhook",
        content=fail_payload,
        headers={"X-Razorpay-Signature": _sign_webhook(fail_payload), "X-Razorpay-Event-Id": "evt_p7_fail_1", "Content-Type": "application/json"},
    )
    assert r_fail.status_code == 200
    assert client.get(f"/api/applications/{code}", headers=h_user).json()["payment_status"] == "FAILED"

    # 3. Duplicate webhook delivery returns duplicate=true (idempotent)
    r_dup = client.post(
        "/api/payments/razorpay/webhook",
        content=fail_payload,
        headers={"X-Razorpay-Signature": _sign_webhook(fail_payload), "X-Razorpay-Event-Id": "evt_p7_fail_1", "Content-Type": "application/json"},
    )
    assert r_dup.status_code == 200 and r_dup.json().get("duplicate") is True

    # 4. Now capture payment via valid webhook
    cap_payload = json.dumps({
        "id": "evt_p7_cap_1",
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"id": "pay_cap_1", "order_id": "order_p7_fail_01", "amount": 5000}}},
    }).encode("utf-8")
    r_cap = client.post(
        "/api/payments/razorpay/webhook",
        content=cap_payload,
        headers={"X-Razorpay-Signature": _sign_webhook(cap_payload), "X-Razorpay-Event-Id": "evt_p7_cap_1", "Content-Type": "application/json"},
    )
    assert r_cap.status_code == 200
    assert client.get(f"/api/applications/{code}", headers=h_user).json()["payment_status"] == "PAID"

    # 5. Stale failure webhook MUST NOT downgrade already-PAID order
    stale_fail = json.dumps({
        "id": "evt_p7_fail_stale",
        "event": "payment.failed",
        "payload": {"payment": {"entity": {"id": "pay_fail_stale", "order_id": "order_p7_fail_01"}}},
    }).encode("utf-8")
    assert client.post(
        "/api/payments/razorpay/webhook",
        content=stale_fail,
        headers={"X-Razorpay-Signature": _sign_webhook(stale_fail), "X-Razorpay-Event-Id": "evt_p7_fail_stale", "Content-Type": "application/json"},
    ).status_code == 200
    assert client.get(f"/api/applications/{code}", headers=h_user).json()["payment_status"] == "PAID"

    # 6. Refund workflow: user requests refund, duplicate rejected, non-admin denied, admin processes!
    ref_req = client.post(f"/api/payments/orders/{code}/refund-request", headers=h_user, json={"reason": "Applied directly on portal"})
    assert ref_req.status_code == 200
    ref_id = ref_req.json()["id"]
    assert ref_req.json()["status"] == "REQUESTED"
    assert client.post(f"/api/payments/orders/{code}/refund-request", headers=h_user, json={"reason": "Dup"}).status_code == 400
    assert client.post(f"/api/admin/payments/refunds/{ref_id}/process", headers=h_user, json={"status": "PROCESSED"}).status_code in (401, 403)

    ok_ref = client.post(
        f"/api/admin/payments/refunds/{ref_id}/process",
        headers=admin_hdr,
        json={"status": "PROCESSED", "provider_refund_id": "rfnd_p7_001", "admin_note": "Approved"},
    )
    assert ok_ref.status_code == 200
    after = client.get(f"/api/applications/{code}", headers=h_user).json()
    assert after["payment_status"] == "REFUNDED"
    assert after["refund_status"] == "REFUNDED"


def test_rbac_strict_admin_only_workflow_transitions_support_and_audit(client):
    admin_hdr = {"X-Admin-Key": config.ADMIN_CRON_KEY}
    # Create citizen JWT + non-admin AGENT role JWT
    reg = client.post("/api/users/register", json={"phone": "9800000003", "name": "Anita Devi", "pin": "9876", "state_code": "UP"})
    h_user = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    agent_tok = create_agent_token(agent_id="ag-non-admin", role="agent", state_scope="UP", name="UP Agent")
    h_agent = {"Authorization": f"Bearer {agent_tok}"}

    # Strict RBAC: anonymous, citizen, AND non-admin agent MUST be blocked from /api/admin/*
    for path in (
        "/api/admin/overview",
        "/api/admin/payments",
        "/api/admin/applications/failed",
        "/api/admin/schemes",
        "/api/admin/portals",
        "/api/admin/support",
        "/api/admin/audit-logs",
    ):
        assert client.get(path).status_code == 403, f"anon allowed on {path}"
        assert client.get(path, headers=h_user).status_code in (401, 403), f"citizen allowed on {path}"
        assert client.get(path, headers=h_agent).status_code == 403, f"non-admin agent allowed on {path}"
        assert client.get(path, headers=admin_hdr).status_code == 200, f"admin denied on {path}"

    # Create order & test strict workflow status transitions
    o = client.post(
        "/api/applications",
        headers=h_user,
        json={
            "scheme_id": "up-vridhavastha-pension",
            "citizen_name": "Anita Devi",
            "citizen_phone": "9800000003",
            "state_code": "UP",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    ).json()
    code = o["tracking_code"]

    # Illegal jump DRAFT -> SUBMITTED MUST fail
    assert client.patch(
        f"/api/admin/applications/{code}/workflow-status",
        headers=admin_hdr,
        json={"workflow_status": "SUBMITTED", "portal_confirmed": True},
    ).status_code == 400

    # Walk valid transitions up to USER_REVIEW_REQUIRED
    for next_st in ("PAYMENT_PENDING", "PAYMENT_SUCCESSFUL", "BROWSER_SESSION_ACTIVE", "FORM_FILLING", "USER_REVIEW_REQUIRED"):
        r = client.patch(f"/api/admin/applications/{code}/workflow-status", headers=admin_hdr, json={"workflow_status": next_st})
        assert r.status_code == 200 and r.json()["workflow_status"] == next_st

    # CRITICAL: Marking SUBMITTED WITHOUT portal confirmation or reference MUST be rejected (400)!
    assert client.patch(
        f"/api/admin/applications/{code}/workflow-status",
        headers=admin_hdr,
        json={"workflow_status": "SUBMITTED"},
    ).status_code == 400

    # Marking SUBMITTED WITH portal confirmation & reference succeeds!
    ok_sub = client.patch(
        f"/api/admin/applications/{code}/workflow-status",
        headers=admin_hdr,
        json={"workflow_status": "SUBMITTED", "portal_confirmed": True, "portal_reference_no": "SSPY-2026-7788"},
    )
    assert ok_sub.status_code == 200
    assert ok_sub.json()["workflow_status"] == "SUBMITTED"
    assert ok_sub.json()["portal_reference_no"] == "SSPY-2026-7788"

    # Scheme & Portal management via admin RBAC
    assert client.patch("/api/admin/schemes/up-vridhavastha-pension", headers=admin_hdr, json={"official_url": "https://evil.example.com/"}).status_code == 400
    assert client.patch("/api/admin/schemes/up-vridhavastha-pension", headers=admin_hdr, json={"automation_policy": "GUIDED_MANUAL_ONLY"}).status_code == 200
    assert client.patch("/api/admin/portals/up-vridhavastha-pension", headers=admin_hdr, json={"automation_policy": "GUIDED_MANUAL_ONLY", "enabled": True, "notes": "Pilot hold"}).status_code == 200

    # Support request flow (citizen create -> citizen /my -> admin resolve)
    tk = client.post(
        "/api/support",
        headers=h_user,
        json={"tracking_code": code, "citizen_name": "Anita Devi", "citizen_phone": "9800000003", "category": "APPLICATION", "subject": "Need receipt copy", "message": "Please share acknowledgement copy."},
    )
    assert tk.status_code == 201
    tid = tk.json()["id"]
    assert any(t["id"] == tid for t in client.get("/api/support/my", headers=h_user).json())
    assert client.patch(f"/api/admin/support/{tid}", headers=admin_hdr, json={"status": "RESOLVED", "admin_note": "Shared receipt."}).status_code == 200

    # Overview & Audit logs populated
    ov = client.get("/api/admin/overview", headers=admin_hdr).json()
    assert ov["applications_total"] >= 1
    logs = client.get("/api/admin/audit-logs", headers=admin_hdr).json()
    assert any(l["action"] == "WORKFLOW_STATUS_UPDATED" for l in logs)
    assert any(l["action"] == "SUPPORT_TICKET_UPDATED" for l in logs)
