# PHASE 2 REPORT — Stabilization & Website-Only Platform Foundation

**Repository:** `/home/antigravity/yojana` (base commit `8cfe251`)  
**API Version:** `2.4.0` (upgraded from `2.3.0`)  
**Completion Date:** December 20, 2026  
**Status:** Complete — **Stopped before Phase 3 (Document Intelligence / OCR) as requested.**

---

## 1. Summary of Objectives Completed

Stabilized the existing **Yojana Sahayak** MVP (`React + Vite`, `Python + FastAPI`, `Supabase PostgreSQL/Storage`, `Gemini API`, `Razorpay`) without deleting existing features or introducing paid infrastructure, fixed all Critical/High audit findings, refactored the monolithic backend into modular routers/services/schemas, added complete idempotent Supabase migrations with RLS, and verified both backend tests and frontend production build.

---

## 2. New Backend Architecture

`app.main:app` remains the entrypoint (`backend/Dockerfile` and local `uvicorn app.main:app` continue working unchanged):

```text
backend/app/
├── main.py                      # App factory, CORS, request ID, security headers, router registration
├── config.py                    # Validated env config + production fail-fast startup guards
├── logging_config.py            # Structured JSON logging + automatic PII/secret redaction
├── errors.py                    # AppError + standardized envelope (backward-compatible `detail` + `error`)
├── security.py                  # Domain-separated allowlist JWTs, 600k PBKDF2, guest order tokens, proxy-aware rate limit
├── encryption.py                # AES-256-GCM envelope encryption (backward-compatible plaintext read fallback)
├── validators.py                # Magic-byte upload validation, filename sanitization, high-entropy tracking codes
├── deps.py                      # Centralized auth/RBAC & ownership dependencies (`authorize_order_access`)
├── storage.py                   # Supabase Storage REST + local fallback + transparent encryption + copy_file()
├── db.py                        # SQLite + optional psycopg_pool, batch hydration (fixes N+1), safe copy-on-attach
├── ai_assistant.py              # x-goog-api-key header, configurable GEMINI_MODEL, minimized PII, sanitized errors
├── models.py                    # Validated Pydantic v2 models (adds AiChatRequest, Consent schemas, order_token)
├── seed_data.py                 # Retained (not deleted); marked deprecated in docstring
├── schemas/__init__.py          # Clean schema package re-exports
├── services/
│   ├── __init__.py
│   └── payments_service.py      # Razorpay order persistence, signature + order binding + replay + webhook verification
└── routers/
    ├── __init__.py
    ├── health.py                # /, /health, /health/live, /health/ready
    ├── schemes.py               # /api/schemes, /api/schemes/{id}, /api/eligibility
    ├── users.py                 # /api/users/* (incl. lockout + logout), /api/consents*
    ├── applications.py          # /api/applications/*, /api/citizen/* (ownership + X-Order-Token enforced)
    ├── payments.py              # /api/payments/config, /razorpay/create-order, /verify, /webhook
    ├── ai.py                    # /api/ai/* (consent gate, ownership check, strict schemas, rate limits)
    ├── files.py                 # /api/files/signed (decrypt-on-read, nosniff, attachment, no-store)
    └── agents.py                # /api/agent/*, /api/admin/* (incl. GET /api/admin/agents)
```

---

## 3. Critical Security & Bug Fixes

| Audit ID / Bug | Fix Applied | Files |
|---|---|---|
| **S1** Token confusion (`file_access` accepted on `/api/agent/*`) | Strict allowlist `purpose == "agent"` + domain-separated HMAC signing keys per token class (`user`, `agent`, `guest_order`, `file_access`) + `token_version` revocation check. | `security.py`, `deps.py` |
| **S2** Unauthenticated IDOR on orders/docs/payments/history | Enforced `authorize_order_access()` across `GET/POST/DELETE /api/applications/{code}*`, `confirm-payment`, `razorpay/*`, and `ai/prepare-form` (when `tracking_code` given). Guest workflow preserved via scoped 2-hour `X-Order-Token` returned by `POST /api/applications` and `POST /api/citizen/lookup`. Upgraded tracking codes to 8-char cryptographic tokens (`YJ-UP-XXXX-XXXX`). | `deps.py`, `validators.py`, `routers/applications.py`, `routers/payments.py`, `routers/ai.py` |
| **S3** Razorpay replay / amount / cross-order bypass | Added `payment_transactions` & `razorpay_webhook_events` tables; bound `provider_order_id` to `tracking_code`, verified `amount_paise == fee_inr * 100`, rejected reused `provider_payment_id`, added signature-verified idempotent `POST /api/payments/razorpay/webhook`. | `db.py`, `services/payments_service.py`, `routers/payments.py` |
| **S4** Raw Aadhaar sent to Gemini before DPDP consent | Backend `/api/ai/verify-document` now requires `ai_consent=true` (returns `400` otherwise). Frontend `ApplyWizardModal.jsx` added an explicit unchecked opt-in consent checkbox and no longer auto-uploads on file selection. | `routers/ai.py`, `ApplyWizardModal.jsx` |
| **S5** WhatsApp OTP sharing anti-pattern | Replaced agent OTP prompt message with a safe notification reminding citizens **never** to share OTPs over WhatsApp/phone and to enter OTPs directly on the official portal. | `db.py`, `AgentDashboard.jsx` |
| **S6** Shared Vault deletion bug | `attach_vault_doc_to_order()` now copies the Vault file to an isolated `orders/{tracking_code}/...` path (`storage.copy_file()`). Deletion/cleanup also skips legacy `vault/` paths. | `storage.py`, `db.py` |
| **S7** Encryption & Vault retention | Added AES-256-GCM envelope encryption (`encryption.py`) transparently wired into `storage.py` and `/api/files/signed` when `ENCRYPTION_KEY` is configured. Added `expires_at` (`VAULT_RETENTION_DAYS`, default 180) to `user_documents` and included them in `cleanup_expired_docs()`. Updated UI copy to be accurate. | `encryption.py`, `storage.py`, `routers/files.py`, `db.py`, `i18n/*.json` |
| **S8** Insecure prod defaults & timing-unsafe key check | Added `config.validate_runtime_config()` failing fast when `ENVIRONMENT=production` uses weak/default secrets or wildcard CORS. Replaced `==` with `hmac.compare_digest` (`constant_time_equals`). Aligned `JWT_EXPIRE_MINUTES=720`. | `config.py`, `security.py`, `deps.py`, `backend/.env.example`, `render.yaml` |
| **S9** Unauthenticated AI abuse & raw dict body | Replaced raw `dict` on `/api/ai/chat` with `AiChatRequest` Pydantic model; added rate limits to all AI routes; minimized PII sent to Gemini; moved API key from URL `?key=` to `x-goog-api-key` header. | `models.py`, `routers/ai.py`, `ai_assistant.py` |
| **S10** Cross-order Vault attachment | Added `authorize_order_access()` check inside `POST /api/applications/{code}/attach-vault-doc`. | `routers/applications.py` |
| **S11** Legacy extension DOM XSS | Replaced `innerHTML` interpolation with safe `document.createElement` / `textContent` in `extension/popup.js`. | `extension/popup.js` |
| **S12** Weak auth & no lockout/revocation | Upgraded PBKDF2-SHA256 to 600,000 iterations (backward-compatible verification of 100k hashes), added `failed_login_attempts`/`locked_until` lockout (423 Locked after 5 failures), added `POST /api/users/logout` bumping `token_version`, proxy-aware rate limiter. | `security.py`, `db.py`, `routers/users.py` |
| **S13** File upload spoofing | Added magic-byte inspection (`JPEG`, `PNG`, `WEBP`, `PDF`), extension-content mismatch rejection, path traversal protection, filename sanitization, `X-Content-Type-Options: nosniff`, `Content-Disposition: attachment`, `Cache-Control: no-store`. | `validators.py`, `storage.py`, `routers/files.py` |
| **N+1 DB storm** | Implemented `_hydrate_orders_batch()` loading logs & documents in 2 queries per list instead of per-order connections; added optional `psycopg_pool`. | `db.py`, `requirements.txt` |
| **Logging & Errors** | Added structured JSON logging with automatic redaction (`Aadhaar`, `PAN`, `phone`, `JWT`, `API keys`, `PIN`, `OTP`, `UTR`, `Authorization`, `Cookie`) and standardized error envelope keeping backward-compatible `detail` field. | `logging_config.py`, `errors.py`, `main.py` |
| **Broken `AgentDashboard` & Frontend bugs** | Added all 6 missing agent API methods to `api.js`; mounted `AgentDashboard` on `/admin`; added missing i18n keys (`agentLoginTitle`, `agentLoginBtn`), `ALL`/`REJECTED` tabs, and Reject Payment button; fixed `stateFilter === 'ALL'` eligibility bug; fixed central scheme `'ALL'` order state; fixed `TrackSection` default `docType` (`aadhaar_front`); added `aadhaar_front`/`aadhaar_back` to Vault types; added `occupation`/`annual_income_inr` to Profile editor; added Vault image compression; prevented duplicate Vault uploads; revoked blob preview URLs; extracted shared `web/src/utils/razorpay.js`; removed Chrome Extension promo banner from `AiAssistantPanel.jsx`. | `web/src/*` |

---

## 4. Database Migrations & Supabase RLS

- Created **`supabase/migrations/0001_baseline_schema.sql`** (idempotent, non-destructive `CREATE TABLE IF NOT EXISTS` / `ADD COLUMN IF NOT EXISTS`).
- Synced **`supabase/schema.sql`** with the full baseline schema covering all **11 tables**:
  `schemes`, `users`, `agents`, `orders`, `order_logs`, `documents`, `user_documents`, `payment_transactions`, `razorpay_webhook_events`, `consent_records`, `audit_logs`.
- Added constraints & indexes:
  - Partial `UNIQUE` index `idx_orders_unique_upi_utr` on `orders(upi_utr) WHERE upi_utr IS NOT NULL`.
  - `UNIQUE` constraints on `payment_transactions(provider_order_id)` and `payment_transactions(provider_payment_id)`.
  - Indexes on `orders(user_id)`, `orders(citizen_phone)`, `orders(status, state_code)`, `documents(expires_at)`, `user_documents(expires_at)`.
  - `automation_policy` column on `schemes` and `application_channel` / `portal_reference_no` on `orders` (ready for website-only cloud browser phase).
- **Row Level Security (RLS):** Enabled on **all 11 tables**.
  - `schemes`: read-only `SELECT` policy for active rows (`anon`, `authenticated`).
  - All 10 PII/payment/ops tables: explicit `FOR ALL TO anon, authenticated USING (false) WITH CHECK (false)` deny-all policies. Server-side FastAPI accesses Supabase via `SUPABASE_SERVICE_KEY` after enforcing JWT + ownership verification.

---

## 5. Verification Results (Actual Executions)

### 5.1 Backend Test Suite (`backend/.venv/bin/python -m pytest -v tests/test_api.py`)
- **Result:** **`11 passed, 1 warning in 15.87s`** (warning is upstream Starlette `httpx`/`httpx2` deprecation notice).
- Verified:
  - `/health`, `/health/live`, `/health/ready`, version `2.4.0`, disclaimer, encryption enabled.
  - 20 UP/MP/ALL schemes & eligibility filtering.
  - Multi-agent JWT login, admin onboarding, `GET /api/admin/agents`, agent 403 on admin routes.
  - Full citizen/guest order lifecycle with `X-Order-Token`, unauthenticated 401 checks, AES-256-GCM encryption + transparent decryption on `/api/files/signed`, `nosniff`/`no-store` headers, safe OTP notification wording, DPDP cleanup.
  - User registration, central-scheme state fallback (`YJ-UP-...`), duplicate 409, login, cross-phone 403, profile update, order stats.
  - Rate limiting (429 on login brute force).
  - Deduplication, Vault **copy-on-attach isolation** (deleting order docs leaves Vault original intact), strict UTR checks.
  - AI scheme URL sanitizer & upsert.
  - Explicit AI consent gate (400 when `ai_consent=false`), AI chat validation.
  - **Security suite:** `file_access` token rejected on `/api/agent/orders`, cross-user IDOR 403 across read/delete/pay/ai/vault-attach, cross-order guest token 403, spoofed `.jpg` magic-byte rejection (400), Razorpay order binding + replay attack rejection (400), webhook signature check + duplicate event idempotency, logout `token_version` revocation (401), DPDP consent ledger, 5-strike account lockout (423).

### 5.2 Frontend Production Build (`npm ci --no-audit --no-fund && npm run build` in `web/`)
- **Result:** **Exit code 0** — `1587 modules transformed`, built in `4.17s`.
- Outputs: `dist/assets/index-BGVtkdWC.css` (`20.27 kB`), `dist/assets/index-BwNLhCR9.js` (`328.59 kB`), PWA `dist/sw.js` generated.

### 5.3 Static & Security Verification
- Missing `api.*` methods across `web/src`: **`[]`** (0 missing).
- i18n key parity (`en.json` vs `hi.json`) & missing `t()` keys: **0 diffs, 0 missing**.
- Supabase migration RLS coverage: **11/11 tables** have `ENABLE ROW LEVEL SECURITY`.
- `node --check extension/popup.js extension/autofill.js`: **OK**.
- Structured log PII redaction test (Aadhaar, PAN, phone, JWT, API key, auth headers, PIN, UTR): **Passed**.
- Production config guard test (`ENVIRONMENT=production` with default secret / `*` CORS): **Correctly raised `RuntimeError`**.
- `git status`: No `.env` files, no local `.db` files, no credentials staged.

---

## 6. Known Limitations (Addressed in Later Phases)

1. **In-memory rate limiter:** Single-process only; migrate to Redis if running multiple backend workers/replicas.
2. **PostgreSQL live execution:** Migration SQL and RLS policies were statically audited and verified for completeness, but live execution against a real Supabase PostgreSQL instance was not run in this local sandbox (SQLite tests ran end-to-end).
3. **Auth factor strength:** User accounts still use phone + PIN (now with 600k PBKDF2, rate limiting, 5-strike lockout, and logout revocation). SMS/email OTP verification is deferred to avoid adding paid dependencies now.
4. **OCR / Extraction & Playwright Cloud Browser:** Not started — intentionally deferred per phase boundary.
5. **Admin scheme review staging:** `POST /api/ai/sync-schemes` still requires admin/cron key and saves directly; human review staging table belongs to the AI Orchestration phase.
6. **PWA Icons & Router:** Full `react-router-dom` routing and PNG PWA icons can be added with the website-only workspace phase.

---

## 7. Ready for Phase 3

The codebase now has a clean, modular, secure, and tested foundation ready for **Phase 3 (Document Intelligence: Local OCR, Aadhaar/PAN Masking & Structured Extraction)** upon your approval.

*Stopped here per instructions. Phase 3 has NOT been started.*
