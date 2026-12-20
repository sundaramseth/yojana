# Yojana Sahayak — Phase 5 Report: Cloud Browser Automation Engine

**Status:** Complete  
**Architecture:** Website-only platform — **zero Chrome Extension required**.  
**Core Stack:** FastAPI backend + standalone Playwright (`1.66.1`) / Chromium worker service + React frontend panel + AES-256-GCM encrypted session metadata + Supabase RLS migration `0004`.

---

## 1. Deliverables Summary

| Deliverable | Files | Highlights |
| --- | --- | --- |
| Standalone Browser Worker | `browser_worker/__init__.py`, `browser_worker/config.py`, `browser_worker/security.py`, `browser_worker/manager.py`, `browser_worker/server.py`, `browser_worker/requirements.txt` | Isolated `BrowserContext` per user/application, single-thread serialized `sync_playwright` engine, crash recovery, TTL/idle reaper, SSRF/domain guard, zero stealth plugins, zero exposed CDP ports |
| Database Migration & Schema | `supabase/migrations/0004_cloud_browser_sessions.sql`, `supabase/schema.sql` | 2 new RLS-protected tables (`browser_sessions`, `browser_session_events`); **21/21 total tables** with RLS enabled |
| Backend Worker Client & Adapter | `backend/app/services/browser_worker_client.py`, `backend/app/agents/browser_agent.py` | Implements Phase 4 `BrowserAdapter` protocol; auto-connects when `BROWSER_WORKER_URL` + `BROWSER_WORKER_SECRET` are set |
| Encrypted Session Persistence | `backend/app/services/browser_sessions_db.py` | AES-256-GCM encrypted session URLs (`current_url_encrypted`); append-only lifecycle audit log (never stores cookies, OTPs, CAPTCHA text, or passwords) |
| Backend Session APIs | `backend/app/routers/browser_sessions.py`, `backend/app/config.py`, `backend/app/db.py`, `backend/app/main.py` | Authenticated, owner-isolated endpoints behind `authorize_order_access()` + anti-IDOR checks; `Cache-Control: no-store` PNG screenshots |
| Frontend Browser Interaction UI | `web/src/components/BrowserSessionPanel.jsx`, `web/src/api.js`, `web/src/components/TrackSection.jsx` | Bilingual (HI/EN) live screenshot viewer, accessible form elements, masked OTP/CAPTCHA entry, manual corrections, explicit final-submit approval checkbox, Guided/Manual fallback |
| Docker & Hosting Config | `browser_worker/Dockerfile`, `docker-compose.yml`, `browser_worker/.env.example`, `backend/.env.example` | Non-root worker container, private bridge network (`browser-worker` has **no** public host ports), `shm_size: 512m`, CPU/RAM caps |
| End-to-End Test Suite | `backend/tests/test_browser_worker.py` | Real Playwright + Chromium tests against a local mock government portal HTTP server |

---

## 2. Browser Worker Architecture (`browser_worker/`)

- **Dedicated Lifecycle Thread (`BrowserManager` in `browser_worker/manager.py`):** Uses a single-worker `ThreadPoolExecutor` wrapping `sync_playwright`, preventing greenlet cross-thread failures and serializing browser actions safely.
- **Strict Context Isolation:** Every session creates a fresh `browser.new_context()` (zero shared cookies, localStorage, sessionStorage, or cache; `accept_downloads=False`).
- **Timeouts & Resource Limits (`browser_worker/config.py`):**
  - `BROWSER_MAX_CONCURRENT_SESSIONS` (default `5`; Compose sets `3` for affordable 2 GB hosts).
  - `BROWSER_SESSION_TTL_SECONDS` (default `900` = 15 min).
  - `BROWSER_IDLE_TIMEOUT_SECONDS` (default `300` = 5 min).
  - `BROWSER_REAPER_INTERVAL_SECONDS` (default `15` s) — background daemon thread automatically closes expired/abandoned contexts.
  - `BROWSER_NAV_TIMEOUT_MS` (default `15000`), `BROWSER_ACTION_TIMEOUT_MS` (default `8000`).
  - Compact viewport `1024×720` to keep memory and screenshot payload sizes low.
- **Automatic Crash Recovery:** `_ensure_browser_sync()` detects `not browser.is_connected()`, transitions affected live sessions to `ERROR`, tears down Playwright cleanly, increments `crash_recoveries`, and relaunches Chromium for the next session.
- **No Stealth / No Bypass:** No stealth plugins, no anti-bot evasion, no CAPTCHA solvers, and no OTP interception. Zero `--remote-debugging-port` flags are passed.

---

## 3. Security Controls Implemented

1. **Worker Authentication:** Internal FastAPI server (`browser_worker/server.py`) requires `X-Worker-Secret` verified in constant time (`hmac.compare_digest`). Secret is strictly backend-to-worker.
2. **Domain Allowlist & DNS-Level SSRF Protection (`browser_worker/security.py`):**
   - Production strictly allows **only `https://`** URLs ending in `.gov.in` or `.nic.in` whose resolved IPs are globally routable public addresses.
   - Blocks `file://`, `javascript://`, `ftp://`, `data://` main-frame navigations, embedded URL credentials, direct IP literals, localhost, private RFC1918, loopback, link-local, reserved, multicast, and cloud metadata hosts (`169.254.169.254`, `metadata.google.internal`).
   - `BROWSER_ALLOW_TEST_HOSTS` is **force-ignored** when `ENVIRONMENT=production`.
   - Every `BrowserContext` installs `context.route("**/*", ...)` to block disallowed redirects and subresources at runtime.
3. **Session Authorization & Anti-IDOR:** Every `/api/browser/sessions/{session_id}*` route verifies the caller owns the session's `tracking_code` via `authorize_order_access()` (user JWT, state-scoped agent JWT, or scoped `X-Order-Token`). Cross-user access returns `403`.
4. **Sensitive Data Protection:**
   - Session URLs stored encrypted via AES-256-GCM (`current_url_encrypted`).
   - Inspect responses mask security/OTP/password fields (`••••••`), Aadhaar (`XXXX-XXXX-1234`), and PAN (`XXXXX1234X`).
   - OTP, CAPTCHA, and manual correction values are **never** logged or persisted in `browser_session_events`.
   - Screenshots returned as raw PNG bytes with `Cache-Control: no-store, no-cache, must-revalidate` and `X-Content-Type-Options: nosniff`; frontend loads them via authenticated `fetch` + `URL.createObjectURL` (tokens never appear in query strings).
5. **Explicit Approval Gate:** `click_element()` refuses clicking any submit/final/lock/pay/delete control unless `explicit_user_approval=true`, mirrored by an unchecked approval checkbox in `BrowserSessionPanel.jsx`.
6. **Network Isolation:** `docker-compose.yml` places `browser-worker` on `internal_browser_net` with **no** `ports:` mapping, `no-new-privileges:true`, `cap_drop: [ALL]`, and non-root container user `worker`.

---

## 4. API Endpoints (`backend/app/routers/browser_sessions.py`)

| Method & Path | Auth | Description |
| --- | --- | --- |
| `POST /api/browser/sessions` | Owner / Agent / `X-Order-Token` | Starts isolated cloud browser session (or clean `GUIDED_MANUAL` fallback if worker unconfigured / portal `BLOCKED`) |
| `GET /api/browser/sessions/by-order/{tracking_code}` | Owner / Agent / `X-Order-Token` | Lists sessions for order + `worker_configured` status |
| `GET /api/browser/sessions/{session_id}` | Owner / Agent / `X-Order-Token` | Returns session status, encrypted-at-rest URL (decrypted for owner), pending action, audit events |
| `POST /api/browser/sessions/{session_id}/navigate` | Owner / Agent / `X-Order-Token` | Navigates session to allowlisted URL |
| `GET /api/browser/sessions/{session_id}/inspect` | Owner / Agent / `X-Order-Token` | Returns page title, text preview, accessible form elements, and `requires_user_action` hints |
| `GET /api/browser/sessions/{session_id}/screenshot` | Owner / Agent / `X-Order-Token` | Returns PNG screenshot (`no-store`) |
| `POST /api/browser/sessions/{session_id}/fill-safe` | Owner / Agent / `X-Order-Token` | Fills non-security fields only; skips OTP/CAPTCHA/password/submit |
| `POST /api/browser/sessions/{session_id}/user-input` | Owner / Agent / `X-Order-Token` | Sends user-entered OTP, CAPTCHA, or manual correction directly into isolated session (not stored/logged) |
| `POST /api/browser/sessions/{session_id}/action` | Owner / Agent / `X-Order-Token` | Clicks page button; requires `explicit_user_approval=true` for submit controls |
| `DELETE /api/browser/sessions/{session_id}` | Owner / Agent / `X-Order-Token` | Closes browser context and purges temporary state |
| `GET /api/browser/worker/health` | Admin JWT or `X-Admin-Key` | Checks internal browser worker connectivity & active session count |

---

## 5. Hosting & Infrastructure Requirements

Chromium cannot run reliably on free serverless or 512 MB starter tiers (such as Render Free web plans). Plan hosting for the separate `browser-worker` container accordingly:

| Resource | Minimum (1–2 concurrent sessions) | Recommended Affordable VPS (3–5 concurrent sessions) |
| --- | --- | --- |
| **RAM** | 1 GB (with swap) | **2 GB RAM** (1280 MB limit for worker + 512 MB for API) |
| **`/dev/shm`** | 256 MB (or `--disable-dev-shm-usage`) | **512 MB** (`shm_size: "512m"` configured in `docker-compose.yml`) |
| **CPU** | 1 vCPU shared | **2 vCPU** (1.0 cap on worker, 0.75 on API) |
| **Disk / Storage** | ~2.5 GB (OS + Python + Playwright Chromium binary) | **10+ GB SSD** (image layers + logs) |
| **Network** | Outbound HTTPS (port 443) to `.gov.in` / `.nic.in` only | Private VPC/bridge between `api` and `browser-worker:8090`; Indian egress IP recommended if portals geo-restrict |
| **Estimated Cost Tier** | Affordable single VPS (\$5–\$7/mo, e.g., Hetzner/DO/Lightsail) or keep `GUIDED_MANUAL` mode on zero-cost hosting | \$10–\$15/mo |

*If `BROWSER_WORKER_URL` is left unset (e.g., on zero-cost Render Free), Yojana Sahayak automatically operates in truthful `GUIDED_MANUAL` mode with official `.gov.in` links.*

---

## 6. Verification & Test Results

### Backend & Real Playwright Mock-Portal Tests (Executed)
Command (in `backend/`):
```bash
.venv/bin/python -m pytest -v tests/test_api.py tests/test_document_intelligence.py tests/test_ai_agents.py tests/test_browser_worker.py
```
Result: **`27 passed, 1 warning in 36.85s`** (exit code `0`).

All 5 Phase 5 suites in `backend/tests/test_browser_worker.py` ran against a live local mock government portal HTTP server and real headless Google Chrome via Playwright `1.66.1`:
- `test_navigation_security_ssrf_and_prod_policy` — **PASSED** (blocked `file://`, `javascript:`, `ftp://`, `169.254.169.254`, `metadata.google.internal`, wrong local ports, RFC1918, creds-in-URL, phishing domains, HTTP external gov URLs; allowed HTTPS `.gov.in`/`.nic.in`; verified `ALLOW_TEST_HOSTS` ignored in production)
- `test_worker_auth_and_session_isolation_multiple_users` — **PASSED** (`403` on missing/bad secret; Alice's session cookie invisible to User B; `429` capacity limit; cleanup frees slot)
- `test_otp_captcha_interaction_screenshot_and_explicit_approval` — **PASSED** (PNG magic header + `no-store`; `fill-safe` filled `applicant_name`/`district` and skipped `otp_code`/`captcha_answer`; unapproved final submit blocked `400`; masked OTP inspection `••••••`; approved submit returned `APPLICATION_RECEIVED`)
- `test_session_expiration_cleanup_and_crash_recovery` — **PASSED** (short TTL expired cleanly with `410`; forced Chromium close marked old session `ERROR` and automatically relaunched Chromium with `crash_recoveries >= 1`)
- `test_backend_api_integration_idor_and_encrypted_persistence` — **PASSED** (admin worker health check, encrypted URL stored in DB, cross-user IDOR `403` across all operations, zero plaintext OTP in `browser_session_events`, clean close)

*(All 22 existing Phase 2, Phase 3, and Phase 4 tests also passed with zero regressions. During test authoring, fixed two test-setup items: added `worker_client` fixture to the SSRF test, switched a missing scheme ID to `mp-ladli-behna`, and used unique phone numbers `9600000001`/`9600000002` to avoid `409` collisions with `test_document_intelligence.py` in the shared SQLite test DB.)*

### Frontend Production Build (Executed)
Command (in `web/`): `npm run build`  
Result: **`✓ 1590 modules transformed. built in 5.35s`** (exit code `0`, PWA `dist/sw.js` generated).

### Static Security & RLS Verification (Executed)
- `supabase/migrations/0004_cloud_browser_sessions.sql`: **2/2 tables** with `ENABLE ROW LEVEL SECURITY`.
- `supabase/schema.sql`: **21/21 tables** with `ENABLE ROW LEVEL SECURITY`.
- `docker-compose.yml`: confirmed **no** host `ports:` published for `browser-worker`.
- `browser_worker/`: zero `--remote-debugging-*` flags and zero stealth/evasion dependencies.

---

## 7. Known Limitations & Next Steps

1. **Docker image build not executed in this VM:** `browser_worker/Dockerfile` and `docker-compose.yml` were written and statically reviewed, while live browser verification ran directly in the VM with Playwright + `/usr/bin/google-chrome`.
2. **Legacy `test_api.py` env ordering:** Running `test_browser_worker.py` *before* `test_api.py` in the same pytest process breaks `test_api.py`'s assumed `DEFAULT_AGENT_PASSWORD`/`RAZORPAY_KEY_SECRET` defaults (because `app.config` is imported once per process). Running in suite order or invoking pytest per file passes cleanly.
3. **Interactive visual mode:** Screenshots currently update on start, action, user input, and manual **Refresh Screen** click (lightweight & bandwidth-friendly for mobile networks in India). Optional WebSocket/auto-poll streaming can be added if needed.
4. **Live portal compatibility:** Real `.gov.in`/`.nic.in` portals may vary in DOM structure, rate limits, IP rules, or CAPTCHA flows — test each target portal individually before changing its `automation_policy` from `GUIDED_MANUAL_ONLY` to `PERMITTED_ASSISTED`.
5. **Local uncommitted changes:** Phase 5 files are currently local on `main` (not yet committed/pushed), and migrations `0001`–`0004` still need to be applied to your live Supabase project (via SQL Editor using `supabase/schema.sql` or in a new conversation with Supabase MCP connected).
