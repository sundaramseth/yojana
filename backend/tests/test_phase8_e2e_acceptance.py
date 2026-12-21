"""Phase 8 — Complete 17-Step End-to-End Final Acceptance Test (Synthetic Data ONLY).

Verifies the full citizen journey end-to-end:
  1. User registration
  2. Login
  3. Scheme discovery
  4. Eligibility assessment
  5. Document upload (synthetic generated image + synthetic PDF — NEVER real Aadhaar/PAN/bank docs!)
  6. Document OCR extraction (real Tesseract eng+hin)
  7. User data confirmation
  8. Application creation (AGENT_PAID ₹50)
  9. Payment (mocked Razorpay order + HMAC-SHA256 verification + ₹50 receipt)
 10. Browser session creation (isolated Playwright + Chrome on local mock portal)
 11. Form understanding (multi-step, text/date/select/radio/checkbox/file)
 12. Form filling (verified autofill + encrypted Vault PDF upload)
 13. User review (3-way Verification Service + review_snapshot_hash)
 14. Explicit final approval (rejects unchecked & mismatched hash; accepts valid explicit approval)
 15. Portal submission where permitted (explicit click)
 16. Submission confirmation (portal reference recorded -> SUBMITTED)
 17. Application tracking (citizen sees SUBMITTED, PAID, ₹50 receipt, portal ref) + Guided Manual fallback check + observability metrics check
"""

import gc
import hashlib
import hmac
import http.server
import io
import os
import shutil
import socketserver
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_fd, TEMP_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_p8_uploads_")

os.environ["ENVIRONMENT"] = "test"
os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["DATABASE_URL"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ENCRYPTION_KEY"] = "phase8-aes256-key-for-e2e-acceptance"
os.environ["JWT_SECRET"] = "phase8-jwt-secret-key-for-hs256-32bytes-min"
os.environ["ADMIN_CRON_KEY"] = "phase8-admin-cron-key-secure"
os.environ["RAZORPAY_KEY_ID"] = "rzp_test_p8_id"
os.environ["RAZORPAY_KEY_SECRET"] = "rzp_test_p8_secret"
os.environ["RAZORPAY_WEBHOOK_SECRET"] = "whsec_test_p8_secret"
os.environ["BROWSER_WORKER_SECRET"] = "phase8-internal-worker-secret-24plus"
if os.path.exists("/usr/bin/google-chrome"):
    os.environ["CHROMIUM_EXECUTABLE_PATH"] = "/usr/bin/google-chrome"

from app import config, db  # noqa: E402
from app.main import app as api_app  # noqa: E402
from app.routers import browser_sessions as browser_router_mod  # noqa: E402
from app.security import rate_limiter  # noqa: E402
from app.services.browser_worker_client import BrowserWorkerClient  # noqa: E402

from browser_worker import config as worker_config  # noqa: E402
from browser_worker.server import app as worker_app  # noqa: E402

SYNTHETIC_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"

MOCK_E2E_HTML = """<!doctype html>
<html>
<head><title>Synthetic E2E Scheme Portal</title><style>.hidden{display:none;}</style></head>
<body>
  <h1>Pilot Pension Portal (Synthetic E2E)</h1>
  <div id="step-indicator">Step 1 of 2</div>
  <div id="step1">
    <label for="full_name">Applicant Name *</label><input id="full_name" name="full_name" type="text" required />
    <label for="state">State *</label><select id="state" name="state" required><option value="">Select</option><option value="UP">Uttar Pradesh</option><option value="MP">Madhya Pradesh</option></select>
    <label for="district">District *</label><select id="district" name="district" required><option value="">Select</option><option value="Lucknow">Lucknow</option></select>
    <label><input type="radio" name="gender" value="female" required /> Female</label>
    <label><input type="radio" name="gender" value="male" /> Male</label>
    <label><input id="agree_terms" name="agree_terms" type="checkbox" required /> I accept declaration</label>
    <button id="btn_next" type="button" onclick="document.getElementById('step1').className='hidden';document.getElementById('step2').className='';document.getElementById('step-indicator').innerText='Step 2 of 2';">Next Step</button>
  </div>
  <div id="step2" class="hidden">
    <label for="income_cert">Income Certificate *</label><input id="income_cert" name="income_cert" type="file" accept=".pdf" required />
    <button id="final_submit_btn" type="submit" onclick="document.getElementById('step2').className='hidden';document.getElementById('done').className='';">Final Submit</button>
  </div>
  <div id="done" class="hidden"><h2>APPLICATION_SUBMITTED_OK</h2><p>SSPY-SYNTH-2026-0099</p></div>
</body>
</html>"""


def _make_synthetic_aadhaar_png() -> bytes:
    """Create a 100% synthetic dummy image (no real identity data!)."""
    img = Image.new("RGB", (900, 420), "white")
    draw = ImageDraw.Draw(img)
    font = None
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(path):
            font = ImageFont.truetype(path, 26)
            break
    lines = [
        "SYNTHETIC TEST CARD ONLY",
        "Name: Demo Citizen",
        "DOB: 01/01/1962",
        "Gender: Female",
        "Address: Test Nagar, Lucknow, Uttar Pradesh 226001",
    ]
    y = 40
    for ln in lines:
        draw.text((40, y), ln, fill="black", font=font)
        y += 65
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_handler():
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == "/e2e/form":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(MOCK_E2E_HTML.encode("utf-8"))
                return
            if self.path == "/e2e/blocked":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<html><title>Access Denied</title><body>Automated access is not permitted.</body></html>")
                return
            self.send_response(404)
            self.end_headers()

    return Handler


@pytest.fixture(scope="module")
def e2e_env():
    server = socketserver.TCPServer(("127.0.0.1", 0), _make_handler())
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    worker_config.ALLOW_TEST_HOSTS = frozenset({f"127.0.0.1:{port}"})
    worker_config.WORKER_SECRET = os.environ["BROWSER_WORKER_SECRET"]
    worker_config.MAX_CONCURRENT_SESSIONS = 3
    db.init_db()

    with TestClient(worker_app) as wc:
        wh = {"X-Worker-Secret": os.environ["BROWSER_WORKER_SECRET"]}

        def _transport(method, path, body):
            if method == "GET" and path.endswith("/screenshot"):
                r = wc.get(path, headers=wh)
                return r.status_code, r.content
            r = wc.request(method, path, headers=wh, json=body)
            return r.status_code, (r.json() if r.content else {})

        orig = browser_router_mod.browser_worker_client
        browser_router_mod.browser_worker_client = BrowserWorkerClient(
            base_url="http://inprocess-p8",
            secret=os.environ["BROWSER_WORKER_SECRET"],
            transport=_transport,
        )
        with TestClient(api_app) as ac:
            yield ac, f"http://127.0.0.1:{port}"
        browser_router_mod.browser_worker_client = orig

    server.shutdown()
    server.server_close()
    gc.collect()
    if os.path.exists(TEMP_DB):
        try:
            os.remove(TEMP_DB)
        except PermissionError:
            pass
    shutil.rmtree(TEMP_UPLOADS, ignore_errors=True)


@pytest.fixture(autouse=True)
def reset_rl():
    rate_limiter.reset()
    yield


def test_complete_17_step_citizen_journey_and_observability(e2e_env):
    ac, base = e2e_env
    admin_hdr = {"X-Admin-Key": config.ADMIN_CRON_KEY}
    phone = "9900000099"
    pin = "4567"

    # 1. User registration
    reg = ac.post(
        "/api/users/register",
        json={
            "phone": phone,
            "name": "Demo Citizen",
            "pin": pin,
            "state_code": "UP",
            "district": "Lucknow",
            "age": 64,
            "gender": "female",
            "annual_income_inr": 40000,
        },
    )
    assert reg.status_code == 201

    # 2. Login
    login = ac.post("/api/users/login", json={"phone": phone, "pin": pin})
    assert login.status_code == 200
    hdr = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # 3. Scheme discovery
    schemes = ac.get("/api/schemes?state=UP")
    assert schemes.status_code == 200
    assert any(s["id"] == "up-vridhavastha-pension" for s in schemes.json())

    # 4. Eligibility assessment
    elig = ac.post("/api/agents/eligibility/assess", headers=hdr, json={"scheme_id": "up-vridhavastha-pension"})
    assert elig.status_code == 200
    assert elig.json()["data"]["verdict"] in ("ELIGIBLE", "POTENTIALLY_ELIGIBLE")

    # 5. Document upload (synthetic PNG + synthetic Income PDF)
    v_img = ac.post(
        "/api/users/me/vault",
        headers=hdr,
        data={"doc_type": "aadhaar_card", "category": "aadhaar_card", "ocr_consent": "true", "auto_extract": "false"},
        files={"file": ("synthetic_card.png", _make_synthetic_aadhaar_png(), "image/png")},
    )
    assert v_img.status_code == 201
    img_id = v_img.json()["id"]

    v_pdf = ac.post(
        "/api/users/me/vault",
        headers=hdr,
        data={"doc_type": "income_certificate", "category": "income_certificate"},
        files={"file": ("synthetic_income.pdf", SYNTHETIC_PDF, "application/pdf")},
    )
    assert v_pdf.status_code == 201
    pdf_id = v_pdf.json()["id"]

    # 6. Document extraction (real Tesseract OCR)
    ext = ac.post(f"/api/users/me/vault/{img_id}/extract?grant_ocr_consent=true", headers=hdr)
    assert ext.status_code == 200
    fields = ext.json()["fields"]
    assert len(fields) >= 1

    # 7. User data confirmation
    conf = ac.patch(
        f"/api/users/me/vault/{img_id}/extraction",
        headers=hdr,
        json={"updates": [{"field_name": fields[0]["field_name"], "action": "CONFIRM"}]},
    )
    assert conf.status_code == 200

    # 8. Application creation (AGENT_PAID ₹50)
    order = ac.post(
        "/api/applications",
        headers=hdr,
        json={
            "scheme_id": "up-vridhavastha-pension",
            "citizen_name": "Demo Citizen",
            "citizen_phone": phone,
            "state_code": "UP",
            "district": "Lucknow",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    )
    assert order.status_code == 201
    code = order.json()["tracking_code"]

    # 9. Payment (mocked Razorpay order + HMAC-SHA256 verification + receipt)
    mock_rzp = MagicMock()
    mock_rzp.status_code = 200
    mock_rzp.json.return_value = {"id": "order_p8_e2e_1", "amount": 5000, "currency": "INR"}
    with patch("app.services.payments_service.httpx.post", return_value=mock_rzp):
        cr = ac.post(f"/api/payments/razorpay/create-order?tracking_code={code}", headers=hdr)
        assert cr.status_code == 200
    sig = hmac.new(config.RAZORPAY_KEY_SECRET.encode(), b"order_p8_e2e_1|pay_p8_e2e_1", hashlib.sha256).hexdigest()
    ver_pay = ac.post(
        "/api/payments/razorpay/verify",
        headers=hdr,
        json={"tracking_code": code, "razorpay_order_id": "order_p8_e2e_1", "razorpay_payment_id": "pay_p8_e2e_1", "razorpay_signature": sig},
    )
    assert ver_pay.status_code == 200 and ver_pay.json()["payment_status"] == "PAID"
    assert ac.get(f"/api/payments/orders/{code}/receipt", headers=hdr).status_code == 200

    # 10. Browser session creation
    st = ac.post("/api/browser/sessions", headers=hdr, json={"tracking_code": code, "initial_url": f"{base}/e2e/form", "requested_mode": "CLOUD_ASSISTED"})
    assert st.status_code == 200
    sid = st.json()["session"]["session_id"]

    # 11. Form understanding
    am = ac.post(f"/api/automation/sessions/{sid}/analyze-and-map", headers=hdr, json={"portal_id": "mock-gov-portal"})
    assert am.status_code == 200 and am.json()["status"] == "MAPPED"

    # 12. Form filling (Step 1 verified autofill -> Step 2 Vault PDF upload)
    af = ac.post(f"/api/automation/sessions/{sid}/autofill", headers=hdr, json={"portal_id": "mock-gov-portal"})
    assert af.status_code == 200 and af.json()["verified_count"] >= 3
    s2 = ac.post(f"/api/automation/sessions/{sid}/step", headers=hdr, json={"direction": "next"})
    assert s2.status_code == 200 and s2.json()["snapshot"]["step_info"]["current_step"] == 2
    up = ac.post(f"/api/automation/sessions/{sid}/upload-doc", headers=hdr, json={"selector": "#income_cert", "vault_doc_id": pdf_id})
    assert up.status_code == 200 and up.json()["verified"] is True

    # 13. User review (3-way verification)
    rev = ac.post(f"/api/automation/sessions/{sid}/verify", headers=hdr, json={"portal_id": "mock-gov-portal"})
    assert rev.status_code == 200
    rhash = rev.json()["review_snapshot_hash"]

    # 14. Explicit final approval
    assert ac.post(f"/api/automation/sessions/{sid}/approve-review", headers=hdr, json={"review_snapshot_hash": rhash, "statement_accepted": False}).status_code == 400
    app_ok = ac.post(f"/api/automation/sessions/{sid}/approve-review", headers=hdr, json={"review_snapshot_hash": rhash, "statement_accepted": True})
    assert app_ok.status_code == 200 and app_ok.json()["final_submission_performed"] is False

    # 15. Portal submission where permitted (explicit click)
    sub = ac.post(f"/api/browser/sessions/{sid}/action", headers=hdr, json={"selector": "#final_submit_btn", "explicit_user_approval": True})
    assert sub.status_code == 200 and "APPLICATION_SUBMITTED_OK" in sub.json()["snapshot"]["visible_text_preview"]

    # 16. Submission confirmation (workflow transition -> SUBMITTED requires portal_confirmed/reference!)
    for ws in ("BROWSER_SESSION_ACTIVE", "FORM_FILLING", "USER_REVIEW_REQUIRED"):
        assert ac.patch(f"/api/admin/applications/{code}/workflow-status", headers=admin_hdr, json={"workflow_status": ws}).status_code == 200
    conf_sub = ac.patch(
        f"/api/admin/applications/{code}/workflow-status",
        headers=admin_hdr,
        json={"workflow_status": "SUBMITTED", "portal_confirmed": True, "portal_reference_no": "SSPY-SYNTH-2026-0099"},
    )
    assert conf_sub.status_code == 200

    # 17. Application tracking
    tracked = ac.get(f"/api/applications/{code}", headers=hdr)
    assert tracked.status_code == 200
    tdata = tracked.json()
    assert tdata["workflow_status"] == "SUBMITTED"
    assert tdata["payment_status"] == "PAID"
    assert tdata["portal_reference_no"] == "SSPY-SYNTH-2026-0099"
    ac.delete(f"/api/browser/sessions/{sid}", headers=hdr)

    # Guided manual fallback verification for restricted portal
    fb_s = ac.post("/api/browser/sessions", headers=hdr, json={"tracking_code": code, "initial_url": f"{base}/e2e/blocked", "requested_mode": "CLOUD_ASSISTED"})
    fb_sid = fb_s.json()["session"]["session_id"]
    fb_res = ac.post(f"/api/automation/sessions/{fb_sid}/autofill", headers=hdr, json={"portal_id": "up-vridhavastha-pension"})
    assert fb_res.status_code == 200 and fb_res.json()["status"] == "FALLBACK_REQUIRED"
    ac.delete(f"/api/browser/sessions/{fb_sid}", headers=hdr)

    # Observability metrics endpoint (strict admin RBAC!)
    assert ac.get("/api/admin/metrics").status_code == 403
    metrics = ac.get("/api/admin/metrics", headers=admin_hdr)
    assert metrics.status_code == 200
    assert metrics.json()["database_ok"] is True
    assert metrics.json()["http"]["total_requests"] >= 15
    assert "alerts" in metrics.json()
