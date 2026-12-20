"""Phase 5 tests — Real Playwright + Chromium isolated browser worker & backend integration.

Spins up a local mock government scheme portal HTTP server (with session cookies,
personal fields, OTP, CAPTCHA, and confirmation screen) to test:
- SSRF / domain allowlist / production policy enforcement
- Worker authentication (`X-Worker-Secret`)
- Strict per-user BrowserContext cookie/storage isolation & concurrent users
- Real OTP & CAPTCHA user-takeover flow + PNG screenshots + safe fill exclusions
- Explicit approval gate on final submit
- Capacity limits, TTL expiration, reaper cleanup
- Real Chromium crash detection & automatic recovery
- Full FastAPI backend integration, anti-IDOR 403s, encrypted URLs, zero OTP leakage in logs/DB
"""

import gc
import http.server
import os
import shutil
import socketserver
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_fd, TEMP_DB = tempfile.mkstemp(suffix=".db")
os.close(_fd)
TEMP_UPLOADS = tempfile.mkdtemp(prefix="yojana_p5_uploads_")

os.environ["ENVIRONMENT"] = "test"
os.environ["SQLITE_DB_PATH"] = TEMP_DB
os.environ["UPLOAD_DIR"] = TEMP_UPLOADS
os.environ["DATABASE_URL"] = ""
os.environ["SUPABASE_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ENCRYPTION_KEY"] = "phase5-aes256-key-for-browser-tests"
os.environ["JWT_SECRET"] = "phase5-jwt-secret-key-for-hs256-32bytes-min"
os.environ["ADMIN_CRON_KEY"] = "phase5-admin-cron-key-secure"

CHROME_BIN = "/usr/bin/google-chrome"
WORKER_SECRET = "phase5-internal-worker-secret-24plus"
os.environ["BROWSER_WORKER_SECRET"] = WORKER_SECRET
os.environ["BROWSER_MAX_CONCURRENT_SESSIONS"] = "2"
os.environ["BROWSER_REAPER_INTERVAL_SECONDS"] = "2"
if os.path.exists(CHROME_BIN):
    os.environ["CHROMIUM_EXECUTABLE_PATH"] = CHROME_BIN

from app import config as app_config, db  # noqa: E402
from app.main import app as api_app  # noqa: E402
from app.security import rate_limiter  # noqa: E402
from app.services import browser_sessions_db  # noqa: E402
from app.services.browser_worker_client import BrowserWorkerClient  # noqa: E402
import app.routers.browser_sessions as browser_router_mod  # noqa: E402

from browser_worker import config as worker_config  # noqa: E402
from browser_worker import security as worker_sec  # noqa: E402
from browser_worker.manager import browser_manager  # noqa: E402
from browser_worker.server import app as worker_app  # noqa: E402

MOCK_OTP = "482910"
MOCK_CAPTCHA = "7K9P"


def _make_mock_portal_handler():
    class MockPortalHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # silence test stderr
            pass

        def _read_cookie(self, key: str) -> str:
            raw = self.headers.get("Cookie", "")
            for part in raw.split(";"):
                if "=" in part:
                    k, v = part.strip().split("=", 1)
                    if k == key:
                        return v
            return ""

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path == "/set-cookie":
                val = qs.get("user", ["anon"])[0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Set-Cookie", f"portal_user={val}; Path=/; HttpOnly")
                self.end_headers()
                self.wfile.write(f"<html><title>Cookie Set</title><body><h1 id='who'>{val}</h1></body></html>".encode())
                return
            if parsed.path == "/whoami":
                who = self._read_cookie("portal_user") or "NONE"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    f"<html><title>WhoAmI</title><body><div id='whoami'>USER={who}</div></body></html>".encode()
                )
                return
            if parsed.path == "/portal/apply":
                html = f"""<!doctype html>
<html>
<head><title>Mock UP Welfare Portal</title></head>
<body style="font-family:sans-serif;padding:24px;">
  <h1>Mock Government Scheme Application</h1>
  <form method="POST" action="/portal/submit">
    <label for="applicant_name">Applicant Full Name</label><br/>
    <input id="applicant_name" name="applicant_name" type="text" required /><br/><br/>
    <label for="district">District</label><br/>
    <input id="district" name="district" type="text" required /><br/><br/>
    <label for="otp_code">Aadhaar OTP</label><br/>
    <input id="otp_code" name="otp_code" type="text" placeholder="Enter OTP" required /><br/><br/>
    <div>Captcha Challenge: <strong>{MOCK_CAPTCHA}</strong></div>
    <label for="captcha_answer">Enter CAPTCHA</label><br/>
    <input id="captcha_answer" name="captcha_answer" type="text" required /><br/><br/>
    <button id="final_submit_btn" type="submit">Final Submit Application</button>
  </form>
</body>
</html>"""
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(html.encode("utf-8"))
                return

            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path == "/portal/submit":
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8")
                data = urllib.parse.parse_qs(body)
                otp = data.get("otp_code", [""])[0]
                cap = data.get("captcha_answer", [""])[0]
                name = data.get("applicant_name", [""])[0]
                if otp == MOCK_OTP and cap == MOCK_CAPTCHA and name:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(
                        f"<html><title>Submitted OK</title><body><h1 id='status'>APPLICATION_RECEIVED</h1><p>ACK-MOCK-2026</p><p>{name}</p></body></html>".encode()
                    )
                else:
                    self.send_response(400)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.end_headers()
                    self.wfile.write(
                        b"<html><title>Invalid OTP/CAPTCHA</title><body><h1>VERIFICATION_FAILED</h1></body></html>"
                    )
                return
            self.send_response(404)
            self.end_headers()

    return MockPortalHandler


@pytest.fixture(scope="module")
def mock_portal():
    server = socketserver.TCPServer(("127.0.0.1", 0), _make_mock_portal_handler())
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}", port
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def worker_client(mock_portal):
    _base, port = mock_portal
    # Explicitly allow ONLY this local mock portal port in test mode
    worker_config.ALLOW_TEST_HOSTS = frozenset({f"127.0.0.1:{port}"})
    worker_config.WORKER_SECRET = WORKER_SECRET
    worker_config.MAX_CONCURRENT_SESSIONS = 2
    worker_config.REAPER_INTERVAL_SECONDS = 1
    with TestClient(worker_app) as c:
        yield c


@pytest.fixture(scope="module")
def api_client(worker_client):
    db.init_db()
    wh = {"X-Worker-Secret": WORKER_SECRET}

    def _inprocess_transport(method, path, body):
        if method == "GET" and path.endswith("/screenshot"):
            r = worker_client.get(path, headers=wh)
            return r.status_code, r.content
        r = worker_client.request(method, path, headers=wh, json=body)
        return r.status_code, (r.json() if r.content else {})

    mock_client = BrowserWorkerClient(
        base_url="http://inprocess-worker",
        secret=WORKER_SECRET,
        transport=_inprocess_transport,
    )
    orig = browser_router_mod.browser_worker_client
    browser_router_mod.browser_worker_client = mock_client
    with TestClient(api_app) as c:
        yield c
    browser_router_mod.browser_worker_client = orig
    gc.collect()
    for p in (TEMP_DB,):
        if os.path.exists(p):
            try:
                os.remove(p)
            except PermissionError:
                pass
    shutil.rmtree(TEMP_UPLOADS, ignore_errors=True)


@pytest.fixture(autouse=True)
def reset_limits():
    rate_limiter.reset()
    yield


def test_navigation_security_ssrf_and_prod_policy(worker_client, mock_portal):
    base, _port = mock_portal
    # Explicitly blocked schemes, metadata IPs, private hosts, phishing domains
    for bad_url in (
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.gov.in/file",
        "http://169.254.169.254/latest/meta-data/",
        "https://metadata.google.internal/computeMetadata/v1/",
        "http://127.0.0.1:9999/internal",  # wrong port not in allowlist!
        "http://10.0.0.1/admin",
        "https://user:pass@up.gov.in/",
        "https://evil-phish.example.com/gov.in",
        "http://sspy-up.gov.in/",  # HTTP disallowed for external gov portals
        "https://127.0.0.1/",
    ):
        ok, _ = worker_sec.validate_navigation_url(bad_url, resolve_dns=False)
        assert ok is False, f"Expected blocked URL: {bad_url}"

    # Valid official HTTPS .gov.in/.nic.in URL passes domain policy
    assert worker_sec.validate_navigation_url("https://sspy-up.gov.in/", resolve_dns=False)[0] is True
    assert worker_sec.validate_navigation_url("https://pmkisan.gov.in/", resolve_dns=False)[0] is True
    assert worker_sec.validate_navigation_url("https://up.nic.in/", resolve_dns=False)[0] is True

    # Explicit test portal allowed in non-production
    assert worker_sec.validate_navigation_url(f"{base}/portal/apply", resolve_dns=False)[0] is True

    # In production mode, test host allowlist MUST be ignored
    orig_env = worker_config.ENVIRONMENT
    try:
        worker_config.ENVIRONMENT = "production"
        assert worker_sec.validate_navigation_url(f"{base}/portal/apply", resolve_dns=False)[0] is False
    finally:
        worker_config.ENVIRONMENT = orig_env


def test_worker_auth_and_session_isolation_multiple_users(worker_client, mock_portal):
    base, _ = mock_portal
    # Missing / wrong secret rejected
    assert worker_client.get("/health").status_code == 403
    assert worker_client.get("/health", headers={"X-Worker-Secret": "wrong"}).status_code == 403
    hdr = {"X-Worker-Secret": WORKER_SECRET}

    # Start 2 isolated sessions (User A & User B)
    s_a = worker_client.post("/sessions", headers=hdr, json={"owner_ref": "user-a", "initial_url": f"{base}/set-cookie?user=ALICE"})
    s_b = worker_client.post("/sessions", headers=hdr, json={"owner_ref": "user-b", "initial_url": f"{base}/whoami"})
    assert s_a.status_code == 200 and s_b.status_code == 200
    sid_a = s_a.json()["session_id"]
    sid_b = s_b.json()["session_id"]

    # Confirm Alice's cookie persists in session A
    insp_a = worker_client.post(f"/sessions/{sid_a}/navigate", headers=hdr, json={"url": f"{base}/whoami"})
    assert insp_a.status_code == 200
    assert "USER=ALICE" in insp_a.json()["visible_text_preview"]

    # Confirm Session B does NOT see Alice's cookie (strict BrowserContext isolation!)
    insp_b = worker_client.get(f"/sessions/{sid_b}/inspect", headers=hdr)
    assert insp_b.status_code == 200
    assert "USER=NONE" in insp_b.json()["visible_text_preview"]

    # Confirm capacity limit (MAX_CONCURRENT_SESSIONS = 2) returns 429
    s_c = worker_client.post("/sessions", headers=hdr, json={"owner_ref": "user-c"})
    assert s_c.status_code == 429

    # Cleanup both sessions and verify slot freed
    assert worker_client.delete(f"/sessions/{sid_a}", headers=hdr).status_code == 200
    assert worker_client.delete(f"/sessions/{sid_b}", headers=hdr).status_code == 200
    assert worker_client.get("/health", headers=hdr).json()["active_sessions"] == 0


def test_otp_captcha_interaction_screenshot_and_explicit_approval(worker_client, mock_portal):
    base, _ = mock_portal
    hdr = {"X-Worker-Secret": WORKER_SECRET}

    # Blocked navigation refused cleanly
    blocked = worker_client.post("/sessions", headers=hdr, json={"owner_ref": "u1", "initial_url": "http://169.254.169.254/"})
    assert blocked.status_code == 403

    res = worker_client.post("/sessions", headers=hdr, json={"owner_ref": "u1", "initial_url": f"{base}/portal/apply"})
    assert res.status_code == 200
    sid = res.json()["session_id"]
    snap = res.json()["snapshot"]
    assert snap["status"] == "PAUSED_FOR_OTP"
    assert snap["requires_user_action"]["otp"] is True
    assert snap["requires_user_action"]["captcha"] is True

    # Real PNG screenshot returned with no-store
    shot = worker_client.get(f"/sessions/{sid}/screenshot", headers=hdr)
    assert shot.status_code == 200
    assert shot.content.startswith(b"\x89PNG")
    assert "no-store" in shot.headers.get("cache-control", "")

    # Safe auto-fill fills ONLY non-security fields and SKIPS otp_code & captcha_answer
    fill = worker_client.post(
        f"/sessions/{sid}/fill-safe",
        headers=hdr,
        json={
            "fields": [
                {"selector": "#applicant_name", "value": "Sunita Devi"},
                {"selector": "#district", "value": "Lucknow"},
                {"selector": "#otp_code", "value": "SHOULD_BE_SKIPPED"},
                {"selector": "#captcha_answer", "value": "SHOULD_BE_SKIPPED"},
            ]
        },
    )
    assert fill.status_code == 200
    fdata = fill.json()
    assert "applicant_name" in fdata["filled"] and "district" in fdata["filled"]
    assert "otp_code" in fdata["skipped_security_fields"]
    assert "captcha_answer" in fdata["skipped_security_fields"]

    # Final submit button MUST be blocked without explicit_user_approval=True
    unapproved = worker_client.post(
        f"/sessions/{sid}/click",
        headers=hdr,
        json={"selector": "#final_submit_btn", "explicit_user_approval": False},
    )
    assert unapproved.status_code == 400

    # User explicitly submits OTP & CAPTCHA into isolated session (masked on inspect!)
    r_otp = worker_client.post(
        f"/sessions/{sid}/user-input",
        headers=hdr,
        json={"selector": "#otp_code", "value": MOCK_OTP, "input_kind": "OTP"},
    )
    assert r_otp.status_code == 200
    otp_field = next(f for f in r_otp.json()["snapshot"]["fields"] if f["field_id"] == "otp_code")
    assert otp_field["value_masked"] == "••••••"

    r_cap = worker_client.post(
        f"/sessions/{sid}/user-input",
        headers=hdr,
        json={"selector": "#captcha_answer", "value": MOCK_CAPTCHA, "input_kind": "CAPTCHA"},
    )
    assert r_cap.status_code == 200

    # Now user explicitly approves final submit
    submitted = worker_client.post(
        f"/sessions/{sid}/click",
        headers=hdr,
        json={"selector": "#final_submit_btn", "explicit_user_approval": True},
    )
    assert submitted.status_code == 200
    assert "APPLICATION_RECEIVED" in submitted.json()["snapshot"]["visible_text_preview"]

    assert worker_client.delete(f"/sessions/{sid}", headers=hdr).status_code == 200


def test_session_expiration_cleanup_and_crash_recovery(worker_client, mock_portal):
    base, _ = mock_portal
    hdr = {"X-Worker-Secret": WORKER_SECRET}

    # Short TTL expiration test
    res = worker_client.post("/sessions", headers=hdr, json={"owner_ref": "ttl-user", "ttl_seconds": 5})
    assert res.status_code == 200
    sid = res.json()["session_id"]
    time.sleep(6.2)
    assert worker_client.get(f"/sessions/{sid}/inspect", headers=hdr).status_code == 410
    assert worker_client.get(f"/sessions/{sid}", headers=hdr).json()["status"] == "EXPIRED"

    # Real Chromium crash & automatic recovery test
    s1 = worker_client.post("/sessions", headers=hdr, json={"owner_ref": "crash-user", "initial_url": f"{base}/whoami"})
    assert s1.status_code == 200
    sid1 = s1.json()["session_id"]

    # Force-close underlying Chromium process
    browser_manager.simulate_browser_crash_for_test()

    # Next session creation MUST detect disconnect, mark old session ERROR, and relaunch Chromium!
    s2 = worker_client.post("/sessions", headers=hdr, json={"owner_ref": "recovered-user", "initial_url": f"{base}/whoami"})
    assert s2.status_code == 200
    sid2 = s2.json()["session_id"]
    assert "USER=NONE" in s2.json()["snapshot"]["visible_text_preview"]
    assert worker_client.get(f"/sessions/{sid1}", headers=hdr).json()["status"] == "ERROR"
    assert worker_client.get("/health", headers=hdr).json()["crash_recoveries"] >= 1
    assert worker_client.delete(f"/sessions/{sid2}", headers=hdr).status_code == 200


def test_backend_api_integration_idor_and_encrypted_persistence(api_client, mock_portal):
    base, _ = mock_portal

    # Register two separate citizens
    u1 = api_client.post("/api/users/register", json={"phone": "9600000001", "name": "Asha Verma", "pin": "1122", "state_code": "UP"})
    u2 = api_client.post("/api/users/register", json={"phone": "9600000002", "name": "Ravi Kumar", "pin": "3344", "state_code": "UP"})
    h1 = {"Authorization": f"Bearer {u1.json()['access_token']}"}
    h2 = {"Authorization": f"Bearer {u2.json()['access_token']}"}

    order = api_client.post(
        "/api/applications",
        headers=h1,
        json={
            "scheme_id": "mp-ladli-behna",
            "citizen_name": "Asha Verma",
            "citizen_phone": "9600000001",
            "state_code": "MP",
            "mode": "AGENT_PAID",
            "dpdp_consent": True,
        },
    )
    assert order.status_code == 201
    code = order.json()["tracking_code"]

    # Admin worker health rejects unauthenticated and works for admin
    assert api_client.get("/api/browser/worker/health").status_code == 403
    wh = api_client.get("/api/browser/worker/health", headers={"X-Admin-Key": app_config.ADMIN_CRON_KEY})
    assert wh.status_code == 200 and wh.json()["ok"] is True

    # Start cloud browser session via main FastAPI backend
    st = api_client.post(
        "/api/browser/sessions",
        headers=h1,
        json={"tracking_code": code, "initial_url": f"{base}/portal/apply", "requested_mode": "CLOUD_ASSISTED"},
    )
    assert st.status_code == 200
    assert st.json()["worker_used"] is True
    sid = st.json()["session"]["session_id"]

    # Verify DB stores ENCRYPTED URL (not plaintext mock server URL)
    raw_row = browser_sessions_db.get_session_row_raw(sid)
    assert raw_row is not None
    assert "127.0.0.1" not in (raw_row.get("current_url_encrypted") or "")
    assert st.json()["session"]["current_url"] == f"{base}/portal/apply"

    # Cross-user IDOR strictly blocked across every operation!
    assert api_client.get(f"/api/browser/sessions/{sid}", headers=h2).status_code == 403
    assert api_client.get(f"/api/browser/sessions/{sid}/inspect", headers=h2).status_code == 403
    assert api_client.get(f"/api/browser/sessions/{sid}/screenshot", headers=h2).status_code == 403
    assert api_client.post(
        f"/api/browser/sessions/{sid}/user-input",
        headers=h2,
        json={"selector": "#otp_code", "value": "000000", "input_kind": "OTP"},
    ).status_code == 403
    assert api_client.delete(f"/api/browser/sessions/{sid}", headers=h2).status_code == 403

    # Owner submits OTP and fetches screenshot
    otp_res = api_client.post(
        f"/api/browser/sessions/{sid}/user-input",
        headers=h1,
        json={"selector": "#otp_code", "value": MOCK_OTP, "input_kind": "OTP"},
    )
    assert otp_res.status_code == 200
    shot = api_client.get(f"/api/browser/sessions/{sid}/screenshot", headers=h1)
    assert shot.status_code == 200 and shot.content.startswith(b"\x89PNG")

    # Verify OTP plaintext value is NEVER recorded in DB events!
    rec = browser_sessions_db.get_session_record(sid)
    assert MOCK_OTP not in str(rec["events"])

    # Owner closes session cleanly
    assert api_client.delete(f"/api/browser/sessions/{sid}", headers=h1).status_code == 200
    assert browser_sessions_db.get_session_record(sid)["status"] == "CLOSED"
