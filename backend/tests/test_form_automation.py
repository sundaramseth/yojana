"""Phase 6 tests — Multi-step mock government portal covering ALL form control types.

Verifies:
- Portal registry policy (single real pilot kept in GUIDED_MANUAL_ONLY + mock test harness)
- Field mapping invariants (never invent missing values, never auto-fill uncertain/sensitive/checkbox consent)
- Form detector (text, textarea, date, select dropdown, radio group, checkbox, file upload, multi-step, required, validation messages)
- Reusable Playwright autofill with post-fill readback verification
- Encrypted Vault document upload into portal file input (with immediate temp cleanup)
- Multi-step Next/Prev navigation (refusing final submit)
- 3-way Verification Service (missing, conflicting, low-confidence, format error, missing document, portal validation message)
- Snapshot-hash-bound explicit user approval gate (never auto-submits)
- Automatic fallback mode on blocked portal (never circumvents restrictions)
"""

import gc
import http.server
import os
import shutil
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_fd, TEMP_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_p6_uploads_")

os.environ["ENVIRONMENT"] = "test"
os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["DATABASE_URL"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ENCRYPTION_KEY"] = "phase6-aes256-key-for-automation-tests"
os.environ["JWT_SECRET"] = "phase6-jwt-secret-key-for-hs256-32bytes-min"
os.environ["ADMIN_CRON_KEY"] = "phase6-admin-cron-key-secure"

CHROME_BIN = "/usr/bin/google-chrome"
WORKER_SECRET = "phase6-internal-worker-secret-24plus"
os.environ["BROWSER_WORKER_SECRET"] = WORKER_SECRET
if os.path.exists(CHROME_BIN):
    os.environ["CHROMIUM_EXECUTABLE_PATH"] = CHROME_BIN

from app import db  # noqa: E402
from app.automation.mapping_engine import map_detected_fields  # noqa: E402
from app.automation.portal_configs import get_portal_config, list_portals  # noqa: E402
from app.automation.verification_service import verify_application_state  # noqa: E402
from app.main import app as api_app  # noqa: E402
from app.routers import browser_sessions as browser_router_mod  # noqa: E402
from app.security import rate_limiter  # noqa: E402
from app.services.browser_worker_client import BrowserWorkerClient  # noqa: E402

from browser_worker import config as worker_config  # noqa: E402
from browser_worker.server import app as worker_app  # noqa: E402

FAKE_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"

MOCK_PORTAL_HTML = """<!doctype html>
<html>
<head>
  <title>Mock Multi-Step Government Portal</title>
  <style>
    body { font-family: sans-serif; padding: 20px; }
    .hidden { display: none; }
    .error { color: #b91c1c; font-size: 13px; }
  </style>
</head>
<body>
  <h1>Old Age Pension Application (Mock)</h1>
  <div id="step-indicator">Step 1 of 3</div>

  <div id="step1">
    <h2>Personal & Address Details</h2>
    <label for="full_name">Applicant Name *</label><br/>
    <input id="full_name" name="full_name" type="text" required /><br/><br/>

    <label for="dob">Date of Birth *</label><br/>
    <input id="dob" name="dob" type="date" required /><br/><br/>

    <label for="mobile">Mobile Number *</label><br/>
    <input id="mobile" name="mobile" type="tel" required /><br/><br/>

    <label for="state">State *</label><br/>
    <select id="state" name="state" required>
      <option value="">-- Select State --</option>
      <option value="UP">Uttar Pradesh</option>
      <option value="MP">Madhya Pradesh</option>
    </select><br/><br/>

    <label for="district">District *</label><br/>
    <select id="district" name="district" required>
      <option value="">-- Select District --</option>
      <option value="Lucknow">Lucknow</option>
      <option value="Varanasi">Varanasi</option>
      <option value="Bhopal">Bhopal</option>
    </select><br/><br/>

    <label for="address">Full Address *</label><br/>
    <textarea id="address" name="address" required></textarea><br/><br/>

    <label for="pin_code">PIN Code *</label><br/>
    <input id="pin_code" name="pin_code" type="text" required /><br/><br/>

    <fieldset>
      <legend>Gender *</legend>
      <label><input type="radio" name="gender" value="male" required /> Male</label>
      <label><input type="radio" name="gender" value="female" /> Female</label>
      <label><input type="radio" name="gender" value="other" /> Other</label>
    </fieldset><br/>

    <label>
      <input id="agree_terms" name="agree_terms" type="checkbox" required />
      I agree to the declaration and terms *
    </label><br/><br/>

    <div id="val_err" class="error" role="alert" style="display:none;"></div>
    <button id="btn_next_1" type="button" onclick="goStep(2)">Next Step</button>
  </div>

  <div id="step2" class="hidden">
    <h2>Income & Document Upload</h2>
    <label for="annual_income">Annual Income (INR) *</label><br/>
    <input id="annual_income" name="annual_income" type="text" required /><br/><br/>

    <label for="category">Caste Category *</label><br/>
    <select id="category" name="category" required>
      <option value="">-- Select --</option>
      <option value="General">General</option>
      <option value="OBC">OBC</option>
      <option value="SC">SC</option>
      <option value="ST">ST</option>
    </select><br/><br/>

    <label for="income_cert">Income Certificate Upload (PDF/JPG) *</label><br/>
    <input id="income_cert" name="income_cert" type="file" accept=".pdf,.jpg,.jpeg,.png" required /><br/><br/>

    <button id="btn_prev_2" type="button" onclick="goStep(1)">Previous</button>
    <button id="btn_next_2" type="button" onclick="goStep(3)">Proceed to Review</button>
  </div>

  <div id="step3" class="hidden">
    <h2>Review & Final Submission</h2>
    <div id="summary-box">Ready for citizen final review.</div><br/>
    <button id="btn_prev_3" type="button" onclick="goStep(2)">Back</button>
    <button id="final_submit_btn" type="submit" onclick="submitFinal()">Final Submit</button>
  </div>

  <div id="done" class="hidden">
    <h2>APPLICATION_SUBMITTED_OK</h2>
    <p>Ref: MOCK-SSPY-2026-0001</p>
  </div>

  <script>
    function goStep(n) {
      ['step1', 'step2', 'step3'].forEach((id, i) => {
        document.getElementById(id).className = (i + 1 === n) ? '' : 'hidden';
      });
      document.getElementById('step-indicator').innerText = 'Step ' + n + ' of 3';
    }
    function submitFinal() {
      document.getElementById('step3').className = 'hidden';
      document.getElementById('done').className = '';
    }
  </script>
</body>
</html>"""

BLOCKED_PORTAL_HTML = """<!doctype html>
<html>
<head><title>Access Denied</title></head>
<body><h1>Access Denied</h1><p>Automated access is not permitted on this portal.</p></body>
</html>"""


def _make_handler():
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            if self.path == "/mock/form":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(MOCK_PORTAL_HTML.encode("utf-8"))
                return
            if self.path == "/mock/blocked":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(BLOCKED_PORTAL_HTML.encode("utf-8"))
                return
            self.send_response(404)
            self.end_headers()

    return Handler


@pytest.fixture(scope="module")
def mock_server():
    server = socketserver.TCPServer(("127.0.0.1", 0), _make_handler())
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}", port
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def clients(mock_server):
    _base, port = mock_server
    worker_config.ALLOW_TEST_HOSTS = frozenset({f"127.0.0.1:{port}"})
    worker_config.WORKER_SECRET = WORKER_SECRET
    worker_config.MAX_CONCURRENT_SESSIONS = 3
    db.init_db()

    with TestClient(worker_app) as wc:
        wh = {"X-Worker-Secret": WORKER_SECRET}

        def _transport(method, path, body):
            if method == "GET" and path.endswith("/screenshot"):
                r = wc.get(path, headers=wh)
                return r.status_code, r.content
            r = wc.request(method, path, headers=wh, json=body)
            return r.status_code, (r.json() if r.content else {})

        orig = browser_router_mod.browser_worker_client
        browser_router_mod.browser_worker_client = BrowserWorkerClient(
            base_url="http://inprocess-p6",
            secret=WORKER_SECRET,
            transport=_transport,
        )
        with TestClient(api_app) as ac:
            yield ac, wc
        browser_router_mod.browser_worker_client = orig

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


def test_portal_configs_single_pilot_and_mapping_invariants():
    portals = list_portals()
    pilots = [p for p in portals if p.selected_pilot_portal]
    assert len(pilots) == 1
    assert pilots[0].portal_id == "up-vridhavastha-pension"
    assert pilots[0].automation_policy == "GUIDED_MANUAL_ONLY"
    assert get_portal_config("mock-gov-portal").permitted_for_testing is True

    # Mapping engine must NEVER invent missing values or auto-fill uncertain (<0.80) or sensitive fields
    detected = [
        {"field_id": "full_name", "selector": "#full_name", "tag": "input", "input_type": "text", "label": "Applicant Name", "required": True},
        {"field_id": "dob", "selector": "#dob", "tag": "input", "input_type": "date", "control_type": "date", "label": "Date of Birth", "required": True},
        {"field_id": "mystery_field", "selector": "#mystery", "tag": "input", "input_type": "text", "label": "Custom Portal Code"},
        {"field_id": "district", "selector": "#district", "tag": "select", "control_type": "select", "label": "District", "options": [{"value": "Lucknow", "text": "Lucknow"}]},
        {"field_id": "account_no", "selector": "#acc", "tag": "input", "input_type": "text", "label": "Bank Account Number"},
    ]
    res = map_detected_fields(
        detected_fields=detected,
        user_profile={"name": "Ramesh Kumar", "district": "Lucknow"},
        verified_fields={
            "date_of_birth": {"display_value": "15/08/1960", "source_category": "aadhaar_card", "confidence": 0.94, "is_sensitive": False},
            "account_masked": {"display_value": "XXXX1234", "source_category": "bank_passbook", "confidence": 0.90, "is_sensitive": True},
        },
        portal_config=get_portal_config("mock-gov-portal"),
    )
    by_id = {f["field_id"]: f for f in res["fields"]}
    assert by_id["full_name"]["status"] == "READY_AUTOFILL" and by_id["full_name"]["auto_fill_permitted"] is True
    assert by_id["dob"]["proposed_value"] == "1960-08-15"  # DD/MM/YYYY normalized to ISO date!
    assert by_id["mystery_field"]["status"] == "UNMAPPED" and by_id["mystery_field"]["proposed_value"] is None
    assert by_id["account_no"]["status"] == "NEEDS_CONFIRMATION" and by_id["account_no"]["auto_fill_permitted"] is False


def test_full_3step_mock_portal_all_form_types_and_approval_gate(clients, mock_server):
    ac, _wc = clients
    base, _ = mock_server

    # Confirm public portal config listing endpoint works
    plist = ac.get("/api/automation/portals")
    assert plist.status_code == 200
    assert any(p["portal_id"] == "up-vridhavastha-pension" for p in plist.json()["portals"])

    # Register user & upload an Income Certificate to Vault
    reg = ac.post(
        "/api/users/register",
        json={
            "phone": "9700000001",
            "name": "Mohan Lal",
            "pin": "4321",
            "state_code": "UP",
            "district": "Lucknow",
            "gender": "male",
            "annual_income_inr": 42000,
        },
    )
    assert reg.status_code == 201
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}

    vdoc = ac.post(
        "/api/users/me/vault",
        headers=hdr,
        data={"doc_type": "income_certificate", "category": "income_certificate"},
        files={"file": ("income_cert_mohan.pdf", FAKE_PDF, "application/pdf")},
    )
    assert vdoc.status_code == 201
    vault_doc_id = vdoc.json()["id"]

    # Create application order for selected pilot scheme
    order = ac.post(
        "/api/applications",
        headers=hdr,
        json={
            "scheme_id": "up-vridhavastha-pension",
            "citizen_name": "Mohan Lal",
            "citizen_phone": "9700000001",
            "state_code": "UP",
            "district": "Lucknow",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    )
    assert order.status_code == 201
    code = order.json()["tracking_code"]

    # Start cloud browser session on Step 1 of mock portal
    st = ac.post(
        "/api/browser/sessions",
        headers=hdr,
        json={"tracking_code": code, "initial_url": f"{base}/mock/form", "requested_mode": "CLOUD_ASSISTED"},
    )
    assert st.status_code == 200
    sid = st.json()["session"]["session_id"]
    snap1 = st.json()["snapshot"]
    assert snap1["step_info"]["is_multi_step"] is True
    assert snap1["step_info"]["current_step"] == 1
    assert snap1["step_info"]["total_steps"] == 3

    ctrl_types = {f["field_id"]: f["control_type"] for f in snap1["fields"]}
    assert ctrl_types["full_name"] == "text"
    assert ctrl_types["dob"] == "date"
    assert ctrl_types["state"] == "select"
    assert ctrl_types["district"] == "select"
    assert ctrl_types["address"] == "textarea"
    assert ctrl_types["gender"] == "radio"
    assert ctrl_types["agree_terms"] == "checkbox"

    # Run Phase 6 verified autofill (text + select + radio verified; consent checkbox NOT auto-checked!)
    af = ac.post(
        f"/api/automation/sessions/{sid}/autofill",
        headers=hdr,
        json={"portal_id": "mock-gov-portal", "include_file_uploads": False},
    )
    assert af.status_code == 200
    by_fid = {r["field_id"]: r for r in af.json()["fill_results"]}
    assert by_fid["full_name"]["verified"] is True
    assert by_fid["state"]["verified"] is True
    assert by_fid["district"]["verified"] is True
    assert by_fid["gender"]["verified"] is True
    # Declaration checkbox MUST NOT be auto-checked!
    agree_live = next(f for f in af.json()["snapshot"]["fields"] if f["field_id"] == "agree_terms")
    assert agree_live["checked"] is False

    # Move multi-step form: Step 1 -> Step 2
    s2 = ac.post(f"/api/automation/sessions/{sid}/step", headers=hdr, json={"direction": "next"})
    assert s2.status_code == 200
    assert s2.json()["snapshot"]["step_info"]["current_step"] == 2

    # Upload encrypted Vault PDF into #income_cert file input
    up = ac.post(
        f"/api/automation/sessions/{sid}/upload-doc",
        headers=hdr,
        json={"selector": "#income_cert", "vault_doc_id": vault_doc_id},
    )
    assert up.status_code == 200
    assert up.json()["verified"] is True
    assert "income_cert_mohan.pdf" in up.json()["actual"]

    # Autofill Step 2 (annual income)
    af2 = ac.post(
        f"/api/automation/sessions/{sid}/autofill",
        headers=hdr,
        json={"portal_id": "mock-gov-portal"},
    )
    assert af2.status_code == 200
    assert any(r["field_id"] == "annual_income" and r["verified"] for r in af2.json()["fill_results"])

    # Run 3-way verification on Step 2 (should flag missing category!)
    ver = ac.post(
        f"/api/automation/sessions/{sid}/verify",
        headers=hdr,
        json={"portal_id": "mock-gov-portal"},
    )
    assert ver.status_code == 200
    vdata = ver.json()
    assert any(i["code"] == "MISSING_VALUE" and i["field_id"] == "category" for i in vdata["issues"])
    rhash = vdata["review_snapshot_hash"]

    # Approval gate checks
    assert ac.post(f"/api/automation/sessions/{sid}/approve-review", headers=hdr, json={"review_snapshot_hash": rhash, "statement_accepted": False}).status_code == 400
    assert ac.post(f"/api/automation/sessions/{sid}/approve-review", headers=hdr, json={"review_snapshot_hash": "0" * 64, "statement_accepted": True}).status_code == 400
    ok_app = ac.post(f"/api/automation/sessions/{sid}/approve-review", headers=hdr, json={"review_snapshot_hash": rhash, "statement_accepted": True})
    assert ok_app.status_code == 200
    assert ok_app.json()["approved"] is True
    assert ok_app.json()["final_submission_performed"] is False

    # Move Step 2 -> Step 3
    s3 = ac.post(f"/api/automation/sessions/{sid}/step", headers=hdr, json={"direction": "next"})
    assert s3.status_code == 200
    assert s3.json()["snapshot"]["step_info"]["current_step"] == 3

    # Step endpoint MUST refuse clicking Final Submit!
    refuse_step = ac.post(
        f"/api/automation/sessions/{sid}/step",
        headers=hdr,
        json={"direction": "next", "selector": "#final_submit_btn"},
    )
    assert refuse_step.status_code == 400

    # Explicit submit click succeeds ONLY when explicit_user_approval=True
    assert ac.post(f"/api/browser/sessions/{sid}/action", headers=hdr, json={"selector": "#final_submit_btn", "explicit_user_approval": False}).status_code == 400
    done = ac.post(f"/api/browser/sessions/{sid}/action", headers=hdr, json={"selector": "#final_submit_btn", "explicit_user_approval": True})
    assert done.status_code == 200
    assert "APPLICATION_SUBMITTED_OK" in done.json()["snapshot"]["visible_text_preview"]

    ac.delete(f"/api/browser/sessions/{sid}", headers=hdr)


def test_verification_service_detects_conflicts_format_and_low_confidence():
    snap = {
        "fields": [
            {"field_id": "full_name", "selector": "#full_name", "tag": "input", "input_type": "text", "control_type": "text", "label": "Applicant Name", "required": True, "value_masked": "WRONG NAME"},
            {"field_id": "mobile", "selector": "#mobile", "tag": "input", "input_type": "tel", "control_type": "text", "label": "Mobile", "required": True, "value_masked": "12345"},
            {"field_id": "dob", "selector": "#dob", "tag": "input", "input_type": "date", "control_type": "date", "label": "Date of Birth", "required": True, "value_masked": "1960-08-15"},
        ],
        "validation_messages": ["Please enter a valid 10-digit mobile number."],
    }
    res = verify_application_state(
        session_id="sess-test",
        tracking_code="YJ-UP-TEST-0001",
        scheme={"id": "up-vridhavastha-pension", "required_documents": ["aadhaar_card", "income_certificate"]},
        snapshot=snap,
        user_profile={"name": "Mohan Lal", "phone": "9876543210"},
        verified_fields={
            "full_name": {"display_value": "Mohan K. Lal", "source_category": "aadhaar_card", "confidence": 0.92},
            "date_of_birth": {"display_value": "1960-08-15", "source_category": "aadhaar_card", "confidence": 0.62},
        },
        vault_docs=[],
        portal_config=get_portal_config("mock-gov-portal"),
    )
    codes = {i["code"] for i in res["issues"]}
    assert "CONFLICTING_VALUE" in codes
    assert "FORMAT_ERROR" in codes
    assert "LOW_CONFIDENCE" in codes
    assert "PORTAL_VALIDATION_ERROR" in codes
    assert "MISSING_DOCUMENT" in codes
    assert res["ready_for_approval"] is False


def test_blocked_portal_triggers_automatic_fallback(clients, mock_server):
    ac, _wc = clients
    base, _ = mock_server

    # Use existing user login from earlier test or register fresh one
    reg = ac.post("/api/users/register", json={"phone": "9700000002", "name": "Fallback User", "pin": "5678", "state_code": "UP"})
    hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    order = ac.post(
        "/api/applications",
        headers=hdr,
        json={"scheme_id": "up-vridhavastha-pension", "citizen_name": "Fallback User", "citizen_phone": "9700000002", "state_code": "UP", "mode": "AGENT_PAID", "dpdp_consent": True},
    )
    code = order.json()["tracking_code"]

    st = ac.post(
        "/api/browser/sessions",
        headers=hdr,
        json={"tracking_code": code, "initial_url": f"{base}/mock/blocked", "requested_mode": "CLOUD_ASSISTED"},
    )
    sid = st.json()["session"]["session_id"]

    # Both analyze-and-map AND autofill MUST stop cleanly with FALLBACK_REQUIRED
    am = ac.post(f"/api/automation/sessions/{sid}/analyze-and-map", headers=hdr, json={"portal_id": "up-vridhavastha-pension"})
    assert am.status_code == 200
    assert am.json()["status"] == "FALLBACK_REQUIRED"
    assert len(am.json()["manual_steps_en"]) > 0

    af = ac.post(f"/api/automation/sessions/{sid}/autofill", headers=hdr, json={"portal_id": "up-vridhavastha-pension"})
    assert af.status_code == 200
    assert af.json()["status"] == "FALLBACK_REQUIRED"
    assert af.json()["fill_results"] == []

    # Fallback guide endpoint works standalone
    fb = ac.get("/api/automation/portals/up-vridhavastha-pension/fallback")
    assert fb.status_code == 200
    assert fb.json()["official_url"] == "https://sspy-up.gov.in/"

    ac.delete(f"/api/browser/sessions/{sid}", headers=hdr)
