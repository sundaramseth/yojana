# Yojana Sahayak — Production Readiness & Phase 8 Report

**Overall Verdict:** **CONDITIONALLY READY FOR STAGING / CONTROLLED PILOT — NOT YET CLEARED FOR UNRESTRICTED LIVE PRODUCTION**

All automated application code, security controls, payment verification logic, OCR pipeline, AI agent orchestration, isolated Playwright browser worker, 3-way form verification, RBAC admin dashboard, observability hooks, and **35/35 automated tests** (including the full 17-step synthetic E2E journey) pass cleanly. Live public production launch remains gated on the external infrastructure, credential, and legal/portal-permission blockers listed in **Section 6**.

---

## 1. Security Audit Summary (15 Reviewed Controls)

| # | Area | Status | Findings / Evidence |
| --- | --- | --- | --- |
| 1 | Authentication | PASS (code) | Domain-separated JWTs (`user`, `agent`, `guest_order`, `file`), 600k PBKDF2 password hashing, `token_version` revocation, login lockout after repeated failures |
| 2 | Authorization & RBAC | PASS (tested) | `authorize_order_access()` enforces owner/state-scoped-agent/order-token checks; `require_admin_or_cron_key` strictly rejects anonymous (`403`), citizen JWT (`403`), and non-admin `agent` JWT (`403`) on all `/api/admin/*` routes |
| 3 | Supabase RLS | PASS (static) | **24/24 tables** in `supabase/schema.sql` and migrations `0001`–`0005` have `ENABLE ROW LEVEL SECURITY` with deny-all policies for `anon`/`authenticated` (live DB verification pending — Blocker #1) |
| 4 | Document Storage | PASS (code) | Private buckets (`citizen-docs`, `official-receipts`), signed URLs, magic-byte file type validation, filename sanitization, owner-isolated Vault copy/delete |
| 5 | Sensitive Data Encryption | PASS (tested) | AES-256-GCM at-rest encryption for stored files, Vault extracted fields, and browser session URLs (`current_url_encrypted`) |
| 6 | API Security & Headers | PASS (code) | API middleware & `web/vercel.json` enforce `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, and production `HSTS` |
| 7 | Rate Limiting | PASS (single-worker) | Per-route rate limits active (`login`, `applications`, `payments`, `vault`, `ai`, `browser`, `support`). Note: process-local memory store — swap to Redis before multi-worker scaling (Blocker #6) |
| 8 | CSRF & XSS Protection | PASS (fixed) | Bearer-header JWT auth (no ambient session cookies). Fixed the last static `innerHTML` finding in legacy `extension/autofill.js` (now safe DOM `textContent`); zero `dangerouslySetInnerHTML`/`eval` hits in `web/src/` |
| 9 | SQL Injection Risks | PASS (static) | All value bindings parameterized (`?`/`%s`). Only hardcoded internal column names are concatenated in dynamic `UPDATE` clauses |
| 10 | Secret Management | PASS (static) | Zero tracked `.env` files (`git ls-files` shows only `.env.example`), zero hardcoded live keys/private keys. Production config validator enforces strong `JWT_SECRET`, `ADMIN_CRON_KEY`, `DEFAULT_AGENT_PASSWORD`, `ALLOWED_ORIGINS`, and `BROWSER_WORKER_SECRET` (`>= 24` chars when worker URL is set) |
| 11 | Browser Session Isolation | PASS (tested) | Separate `browser_worker/` service creates a fresh `BrowserContext` per user/application (zero shared cookies/storage); zero stealth plugins; zero `--remote-debugging-port` flags; worker port `8090` private in `docker-compose.yml` |
| 12 | SSRF Protection | PASS (tested) | Production allows only HTTPS `.gov.in`/`.nic.in` resolving to public IPs; blocks `file://`, `javascript://`, `ftp://`, metadata IPs (`169.254.169.254`, `metadata.google.internal`), RFC1918, loopback, and raw IPs; `BROWSER_ALLOW_TEST_HOSTS` force-ignored in production |
| 13 | Payment Verification | PASS (tested) | Backend Razorpay order creation with idempotent reuse, constant-time HMAC-SHA256 verification, order-binding & amount check, replay prevention, webhook signature verification, duplicate webhook deduplication, stale-failure protection, refund workflow |
| 14 | Audit Logging & Observability | PASS (added) | Structured JSON logs with PII redaction on both API (`logging_config.py`) and Browser Worker (`browser_worker/server.py`); immutable `audit_logs`, `order_logs`, `agent_workflow_events`, `browser_session_events`; admin-only `GET /api/admin/metrics` with automated alert evaluation |
| 15 | Data Retention & Deletion | PASS (code) | DPDP consent records, Vault retention controls (`VAULT_RETENTION_DAYS=180`), completed-order expiry (`ORDER_DOC_RETENTION_DAYS=15`), cascade delete, daily cleanup endpoint `POST /api/admin/cleanup-expired-docs` |

---

## 2. Automated Test Results (Executed — Synthetic Data Only)

No real Aadhaar, PAN, or bank documents were used anywhere during testing.

### Backend, OCR, AI Agents, Real Playwright & 17-Step E2E Suite
Command (in `backend/`):
```bash
.venv/bin/python -m pytest -v \
  tests/test_api.py \
  tests/test_document_intelligence.py \
  tests/test_ai_agents.py \
  tests/test_browser_worker.py \
  tests/test_form_automation.py \
  tests/test_phase7_payments_admin.py \
  tests/test_phase8_e2e_acceptance.py
```
Result: **`35 passed, 1 warning in 48.43s`** (exit code `0`).

Coverage breakdown:
- `test_api.py` (11 tests) — health, 20 schemes, auth/lockout, signed URLs, Vault dedup/isolation, AI consent gate, Razorpay replay, upload spoof — **11/11 PASSED**
- `test_document_intelligence.py` (6 tests) — PII masking/Verhoeff, 11 categories, upload validation, real Tesseract `eng+hin` OCR on synthetic Aadhaar/PAN/passbook/PDF — **6/6 PASSED**
- `test_ai_agents.py` (5 tests) — centralized Gemini client (retries, cache, prompt-injection delimiters, validation), scheme staging/review, 4-way eligibility, form safety/SSRF, orchestrator FSM & approval gate — **5/5 PASSED**
- `test_browser_worker.py` (5 tests) — SSRF/domain policy, worker auth, multi-user cookie isolation, capacity limit `429`, OTP/CAPTCHA user takeover + PNG screenshot + explicit approval, TTL expiry, real Chromium crash recovery, encrypted DB persistence & IDOR `403` — **5/5 PASSED**
- `test_form_automation.py` (4 tests) — single pilot config, mapping invariants, 3-step mock portal (text, textarea, date, select, radio, unchecked consent checkbox, Vault PDF upload, 3-way verification, approval gate, final submit), conflict/format/low-confidence checks, blocked-portal fallback — **4/4 PASSED**
- `test_phase7_payments_admin.py` (3 tests) — ₹50 Razorpay idempotency/receipt/invalid signature, failed & duplicate webhooks, refund lifecycle, strict admin RBAC, 12-status workflow + `SUBMITTED` portal-confirmation guard, support tickets, scheme/portal admin, audit logs — **3/3 PASSED**
- `test_phase8_e2e_acceptance.py` (1 full journey) — all **17 citizen steps** end-to-end (register → login → discover → eligibility → upload → Tesseract OCR → confirm → create order → pay → browser session → form map → autofill + PDF upload → 3-way review → explicit approval → submit → portal-confirmed `SUBMITTED` → track) + Guided Manual fallback + `/api/admin/metrics` — **1/1 PASSED**

*(The single warning is the pre-existing `StarletteDeprecationWarning` for `httpx` with `starlette.testclient`.)*

### Frontend Production Build
Command (in `web/`): `npm run build`  
Result: **`✓ 1593 modules transformed. built in 4.96s`** (exit code `0`)
- `dist/index.html`: `1.21 kB` (`0.66 kB` gzip)
- `dist/assets/index-BvvGQy8L.css`: `24.65 kB` (`5.12 kB` gzip)
- `dist/assets/index-DdVCeza2.js`: `399.88 kB` (`121.05 kB` gzip)
- PWA precache: `6 entries (429.29 KiB)`, `dist/sw.js` generated.

*(Note: Frontend has no dedicated Vitest/Jest unit test suite configured yet — see Blocker #7.)*

---

## 3. Measured Performance & Resource Limits

Measured live in this VM (SQLite + in-process `TestClient`, 15 iterations per endpoint):

| Endpoint / Metric | Measured Result |
| --- | --- |
| `GET /health/live` | `p50 = 7.35 ms`, `max = 20.19 ms` |
| `GET /health/ready` | `p50 = 4.43 ms`, `max = 21.48 ms` |
| `GET /api/schemes?state=UP` | `p50 = 6.00 ms`, `max = 12.03 ms` |
| FastAPI Process Peak RSS | `80,476 KB` (`~78.6 MB`) |

Conservative initial production limits configured:
- **Backend API (`render.yaml`):** `512 MB` RAM / `0.75` CPU cap in Compose; `GEMINI_MAX_DAILY_CALLS=500`, `GEMINI_TIMEOUT_SECONDS=12`, `GEMINI_CACHE_TTL_SECONDS=3600`.
- **Browser Worker (`docker-compose.yml`):** `1280 MB` RAM limit, `shm_size: 512m`, `1.0` CPU cap, `BROWSER_MAX_CONCURRENT_SESSIONS=3`, `BROWSER_SESSION_TTL_SECONDS=900`, `BROWSER_IDLE_TIMEOUT_SECONDS=300`, `BROWSER_NAV_TIMEOUT_MS=15000`, `BROWSER_ACTION_TIMEOUT_MS=8000`, viewport `1024×720`.

---

## 4. Phase 8 Hardening & Observability Added

- `backend/app/observability.py` — thread-safe aggregate metrics store & alert evaluator (`DATABASE_UNAVAILABLE`, `HIGH_5XX_RATE`, `PAYMENT_WEBHOOK_ERRORS`, `FAILED_PAYMENTS_SPIKE`, `PENDING_REFUNDS`, `SUPPORT_QUEUE_GROWING`).
- `GET /api/admin/metrics` (`backend/app/routers/admin_ops.py`) — strict-RBAC observability snapshot (DB health, HTTP latency/5xx%, webhook errors, payment KPIs, AI usage, browser worker health, active alerts).
- `browser_worker/server.py` — structured JSON HTTP request logging middleware (zero bodies/cookies/OTPs/screenshots logged).
- `backend/app/config.py` — production check requiring strong `BROWSER_WORKER_SECRET` (`>= 24` chars) when `BROWSER_WORKER_URL` is configured.
- `backend/app/main.py` — added `Permissions-Policy` header and metrics recording middleware.
- `backend/app/routers/payments.py` — removed unused inline import and tracked invalid webhook signature errors.
- `extension/autofill.js` — replaced `banner.innerHTML` with safe DOM `textContent` construction.
- `web/vercel.json` — added strict HTTP security headers alongside SPA rewrite.
- `render.yaml` — added Phase 5–7 AI cost-control & browser-worker environment variables.

---

## 5. Operational Documentation Deliverables

- [docs/DEPLOYMENT_GUIDE.md](file:///home/antigravity/yojana/docs/DEPLOYMENT_GUIDE.md) — Supabase, Render, Vercel, separate Browser Worker VPS, admin setup, uptime monitoring, DPDP cleanup cron.
- [docs/ROLLBACK_AND_INCIDENT_GUIDE.md](file:///home/antigravity/yojana/docs/ROLLBACK_AND_INCIDENT_GUIDE.md) — rollback procedures, kill-switch, backup strategy, and 5 incident response playbooks.
- [docs/ENV_VARS.md](file:///home/antigravity/yojana/docs/ENV_VARS.md) — full environment variable matrix for `web/`, `backend/`, and `browser_worker/` (zero real secrets).

---

## 6. Remaining Blockers Before Live Public Launch

Do **not** open Yojana Sahayak to real public citizens with live payments or identity documents until these blockers are closed:

1. **Live Supabase migrations & storage verification (CRITICAL):** Migrations `0001`–`0005` (`supabase/schema.sql`) have **not** been executed against the live Supabase PostgreSQL instance from this session (Supabase plugin was not loaded). Must run migrations, verify `24/24` RLS policies live, and confirm `citizen-docs` & `official-receipts` buckets are Private.
2. **Live deployment & smoke test (CRITICAL):** Render backend, Vercel frontend, and (optionally) the separate Browser Worker VPS have not yet been deployed or smoke-tested with production HTTPS env vars and exact `ALLOWED_ORIGINS`.
3. **Live Razorpay credentials & payout refund call (CRITICAL for paid mode):** Live `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, and `RAZORPAY_WEBHOOK_SECRET` must be set and sandbox-tested end-to-end against Razorpay Dashboard webhooks. Calling Razorpay's outbound refund API (`POST /v1/payments/{id}/refund`) is not yet wired (admin approval currently updates DB state + processes `refund.*` webhooks).
4. **Real government portal permission & DOM validation (CRITICAL for cloud automation):** `up-vridhavastha-pension` (`https://sspy-up.gov.in/`) remains safely in `GUIDED_MANUAL_ONLY`. Automated access must **not** be enabled until portal terms/permission are explicitly confirmed and live DOM compatibility is tested.
5. **Privacy / legal sign-off on identity data & AI providers:** Confirm DPDP Act privacy notice, terms of service, retention policy, and formal review before allowing any real Aadhaar/PAN documents or enabling optional Gemini document checks.
6. **Multi-worker / distributed state (SCALING):** Rate limiter, Gemini safe response cache, and HTTP metrics store are process-local in-memory. Before scaling beyond 1 API worker, migrate rate limiting/cache to Redis or Postgres. Legacy `backend/app/ai_assistant.py` helpers for `/api/ai/prepare-form`, `/verify-document`, and `/chat` should also be unified behind `backend/app/agents/gemini_client.py`.
7. **Container build & frontend automated tests (RECOMMENDED):** Run `docker build` for `backend/Dockerfile` and `browser_worker/Dockerfile` on your target host/CI, and add automated frontend component tests (e.g., Vitest + Playwright E2E against the built React app).
8. **PostgreSQL integration test run:** All 35 automated tests ran against SQLite in-VM; execute the test suite or smoke tests against a live Supabase staging PostgreSQL database before public launch.
