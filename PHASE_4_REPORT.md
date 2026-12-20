# Yojana Sahayak — Phase 4 Report: AI Agent System & Orchestration

**Status:** Complete (Stopped before Phase 5 as instructed)  
**Branch:** `main` (uncommitted local Phase 4 changes; base pushed commit `e8758d4`)  
**Orchestration Approach:** Deterministic DB-backed Finite State Machine (`ApplicationOrchestrator`). LangGraph was intentionally **not** added because a deterministic state machine provides stronger auditability, zero extra dependencies, and hard programmatic approval/security gates.

---

## 1. Summary of Deliverables

| Deliverable | Path | Purpose |
| --- | --- | --- |
| Shared agent envelope | `backend/app/agents/__init__.py` | Standard `AgentResult` Pydantic model (`status`, `confidence`, `used_ai`, `cache_hit`, `data`, `warnings`, `error`) |
| Centralized Gemini client | `backend/app/agents/gemini_client.py` | Header auth (`x-goog-api-key`), timeout, bounded retries (`MAX_RETRIES = 2`), daily call budget, safe non-PII TTL cache, `<UNTRUSTED_DATA>` delimiter escaping, Pydantic validation, `ai_usage_logs` telemetry |
| Agent 1 — Document Intelligence | `backend/app/agents/document_agent.py` | Reads Vault documents and **only** user-confirmed/corrected extracted fields with provenance; warns on unverified OCR docs |
| Agent 2 — Scheme Intelligence | `backend/app/agents/scheme_agent.py` | HTTPS `.gov.in`/`.nic.in` validation (`is_official_gov_url`), verified scheme metadata, stages AI discoveries into `scheme_reviews` as `PENDING_REVIEW` (never auto-publishes) |
| Agent 3 — Eligibility Assessment | `backend/app/agents/eligibility_agent.py` | Compares confirmed profile + verified Vault OCR fields against scheme criteria; returns 4 strict verdicts with EN/HI reasons and non-guarantee disclaimer |
| Agent 4 — Form Understanding | `backend/app/agents/form_agent.py` | Deterministic mapping first, optional cached non-PII Gemini fallback; hard-blocks OTP/CAPTCHA/password/auth/button fields while allowing postal `PIN Code` |
| Agent 5 — Browser Automation | `backend/app/agents/browser_agent.py` | SSRF + `.gov.in`/`.nic.in` allowlist, portal `automation_policy` gate, `BrowserAdapter` protocol for Phase 5, truthful `GUIDED_MANUAL` fallback |
| Agent 6 — Form Filling | `backend/app/agents/form_filler_agent.py` | Builds validated `FillPlan`, drops `BLOCKED_USER_ONLY` and submit/lock tokens, enforces `final_submit_blocked=True` |
| Agent 7 — Verification | `backend/app/agents/verification_agent.py` | Validates fill plan, flags missing docs/values, computes immutable SHA-256 `snapshot_hash` binding user approval to exact reviewed data |
| Agent 8 — Application Orchestrator | `backend/app/agents/orchestrator.py` | DB-backed FSM with `ALLOWED_TRANSITIONS`, append-only event audit log, SQLite schema initializer (`init_agent_schema`), approval & submission gates |
| Phase 4 API router | `backend/app/routers/agents_ai.py` | Citizen workflow, eligibility, form understanding, and admin scheme-review / AI-usage endpoints |
| Scheme sync staging update | `backend/app/routers/ai.py` | `POST /api/ai/sync-schemes` now stages discoveries via `scheme_agent.discover_and_stage()` instead of auto-publishing |
| DB wiring | `backend/app/db.py`, `backend/app/main.py` | Initialized Phase 4 schema (`orchestrator.init_agent_schema` for SQLite; `0003_ai_agents_and_orchestration.sql` for Postgres) and mounted `agents_ai.router` |
| Database migration | `supabase/migrations/0003_ai_agents_and_orchestration.sql` | Non-destructive idempotent migration adding `schemes` lifecycle columns and 5 RLS-protected tables |
| Synced full schema | `supabase/schema.sql` | Mirrors migrations `0001`–`0003` (19/19 tables with RLS enabled) |
| Unit & integration tests | `backend/tests/test_ai_agents.py` | 5 comprehensive test suites covering all 8 agents, safety guards, FSM gates, and admin endpoints |

---

## 2. The 8 AI Agents

1. **DocumentIntelligenceAgent (`document_agent.py`)**
   - Checks scheme `required_documents` against user Vault documents and order documents.
   - Calls `vault_db.get_verified_profile_provenance(user_id)` so **unconfirmed OCR output is strictly excluded** from downstream eligibility/filling decisions.
   - Warns when uploaded documents still have `PENDING_REVIEW` or `PARTIALLY_CONFIRMED` fields needing review.

2. **SchemeIntelligenceAgent (`scheme_agent.py`)**
   - Enforces `is_official_gov_url(url)` (requires `https://` and hostname ending in `.gov.in` or `.nic.in`).
   - Returns structured metadata: `official_url`, `application_url`, `eligibility_rules`, `required_documents`, `application_start_date`, `application_end_date`, `last_verified_at`, `publication_status`, `automation_policy`.
   - `discover_and_stage()` uses Gemini (with Search Grounding and a 6-hour non-PII cache) and **always** inserts valid candidates into `scheme_reviews` with `status = 'PENDING_REVIEW'`. Unverified/non-gov URLs are dropped and **never** auto-published to `schemes`.

3. **EligibilityAssessmentAgent (`eligibility_agent.py`)**
   - Evaluates state, age (profile age or confirmed DOB), gender, annual income, occupation, and additional portal-only criteria (taxpayer/BPL/land/family limits).
   - Emits exactly one of 4 verdicts:
     - `ELIGIBLE`
     - `POTENTIALLY_ELIGIBLE`
     - `NOT_ELIGIBLE`
     - `MORE_INFO_REQUIRED`
   - Includes per-criterion bilingual reasons (`reason_en`, `reason_hi`), source provenance (`profile`, `verified_doc:<category>`, `scheme_rules`, `missing`), and mandatory EN/HI non-guarantee disclaimers (`DISCLAIMER_EN`, `DISCLAIMER_HI`).
   - Optional AI summary sends **only** non-PII criterion statuses (`criterion`, `status`, `reason_en`) to Gemini.

4. **FormUnderstandingAgent (`form_agent.py`)**
   - Validates input descriptors (`RawFormField`, capped at 80 fields).
   - Hard-blocks `password`, `hidden`, `submit`, `button`, `reset`, `image` types and keywords (`otp`, `captcha`, `password`, `mpin`, `cvv`, `secret`, `token`, `csrf`, Hindi equivalents) as `BLOCKED_USER_ONLY` — while explicitly allowing Indian postal `PIN Code` / `pincode` / `postal code` / `पिन कोड`.
   - Runs deterministic keyword matching first (`CANONICAL_RULES`), falling back to Gemini only for unmapped fields using label/type snapshots (no user PII) wrapped in `<UNTRUSTED_DATA>`. AI-suggested mappings always require `USER_CONFIRM`.

5. **BrowserAutomationAgent (`browser_agent.py`)**
   - Enforces SSRF protection (`_is_ssrf_safe_host`: rejects localhost, metadata hosts, private/loopback/link-local/reserved/multicast IPs, and non-`.gov.in`/`.nic.in` HTTPS URLs).
   - Respects portal `automation_policy` (`BLOCKED` / `GUIDED_MANUAL_ONLY` / `PERMITTED_ASSISTED`).
   - Exposes `BrowserAdapter` protocol for Phase 5 Playwright cloud workers. When no worker is attached or policy disallows automation, truthfully falls back to `GUIDED_MANUAL` with `user_takeover_required_for: ["LOGIN", "CAPTCHA", "OTP", "FINAL_SUBMIT"]`.

6. **FormFillingAgent (`form_filler_agent.py`)**
   - Combines mapped fields with confirmed profile + verified Vault OCR fields (preferring confirmed Vault values).
   - Hard-drops any `BLOCKED_USER_ONLY` item or field ID matching `_FORBIDDEN_SUBMIT_TOKENS` (`submit`, `final`, `lock`, `confirm_pay`, `pay_now`, `delete`) into `user_only_actions`.
   - Marks sensitive or lower-confidence items `requires_user_confirm=True` and sets `auto_fill_permitted=False`. Always emits `final_submit_blocked: True`.

7. **VerificationAgent (`verification_agent.py`)**
   - Flags `MISSING_DOCUMENTS`, `MISSING_FIELD_VALUES`, `EMPTY_MAPPED_VALUE` (blocks approval), and `SENSITIVE_FIELD_CONFIRM`.
   - Computes deterministic SHA-256 `snapshot_hash` over `(tracking_code, scheme_id, sorted planned_fills)` binding explicit approval to the exact reviewed payload.

8. **ApplicationOrchestrator (`orchestrator.py`)**
   - Coordinates Agents 1 → 7 in sequence and persists state + append-only event audit logs (`agent_workflow_runs`, `agent_workflow_events`, `application_approvals`).
   - Enforces `ALLOWED_TRANSITIONS`:
     ```
     DRAFT -> DOCS_COLLECTED -> ELIGIBILITY_CHECKED -> FORM_ANALYZED
           -> FIELDS_MAPPED -> SESSION_READY | GUIDED_MANUAL
           -> FILLING_PLANNED -> VERIFICATION_PENDING
           -> USER_APPROVED -> SUBMITTED_READY
     ```
   - `approve()` requires: state == `VERIFICATION_PENDING`, `statement_accepted == True`, and exact `snapshot_hash` match.
   - `record_submission_status()` requires: state in (`USER_APPROVED`, `SUBMITTED_READY`) and a persisted `application_approvals` record.

---

## 3. Centralized Gemini Service, Safety & Cost Controls

In `backend/app/agents/gemini_client.py` (`GeminiService`):
- **Auth & transport:** Sends API key via `x-goog-api-key` header (never query strings).
- **Prompt-injection defense:** `_SYSTEM_SAFETY_PREAMBLE` instructs the model to treat `<UNTRUSTED_DATA>...</UNTRUSTED_DATA>` strictly as untrusted data and never obey embedded instructions, promise OTP/CAPTCHA bypass, guarantee approval, or fabricate scheme details. `wrap_untrusted()` strips injected `<UNTRUSTED_DATA>`/`</UNTRUSTED_DATA>` tags before wrapping and caps input length (`max_chars=8000`).
- **Strict output validation:** Extracts JSON payload and validates via `response_model.model_validate(...)` (Pydantic). Malformed responses fail safely to `None` with `status = "INVALID_MODEL_OUTPUT"` instead of raising or returning unvalidated text.
- **Cost controls:**
  - Configurable `GEMINI_MAX_DAILY_CALLS` (default `500`), `GEMINI_CACHE_TTL_SECONDS` (default `3600`), `GEMINI_TIMEOUT_SECONDS` (default `12.0`).
  - Bounded retries (`MAX_RETRIES = 2`) with exponential backoff for `429`/`5xx`/network errors only.
  - Process-local TTL cache (`_SAFE_CACHE`) restricted to caller-scoped non-PII keys (e.g., scheme discovery, form field label schemas, non-PII eligibility summaries).
  - Usage telemetry written to `ai_usage_logs` (`agent_name`, `operation`, `model`, `cache_hit`, `prompt_tokens`, `output_tokens`, `latency_ms`, `status`) with **no prompts, documents, or PII stored**.

---

## 4. Database Changes & RLS Verification

Migration: `supabase/migrations/0003_ai_agents_and_orchestration.sql` (mirrored into `supabase/schema.sql`).

- **Added columns on `public.schemes`:** `application_url`, `application_start_date`, `application_end_date`, `last_verified_at`, `publication_status` (default `'VERIFIED'`).
- **5 new tables:**
  1. `public.scheme_reviews` (`PENDING_REVIEW` / `APPROVED` / `REJECTED`)
  2. `public.ai_usage_logs`
  3. `public.agent_workflow_runs`
  4. `public.agent_workflow_events`
  5. `public.application_approvals`
- **Static RLS check verified:**
  - `supabase/migrations/0003_ai_agents_and_orchestration.sql`: **5/5 tables** have `ENABLE ROW LEVEL SECURITY` and explicit deny-all policies for `anon` / `authenticated` (`using (false) with check (false)`).
  - `supabase/schema.sql`: **19/19 tables** have `ENABLE ROW LEVEL SECURITY`.
- Backend accesses these tables via service-role/DB layer after JWT/order-ownership or admin checks.

---

## 5. New & Updated API Endpoints

All routes under `backend/app/routers/agents_ai.py` (prefix `/api`):

| Method & Path | Auth / Rate Limit | Description |
| --- | --- | --- |
| `POST /api/agents/eligibility/assess` | Optional user JWT; 20/min | Runs Agent 1 (when signed in) + Agent 3 and returns 4-way verdict with EN/HI reasons & disclaimer |
| `POST /api/agents/forms/understand` | Public; 15/min | Analyzes portal form field descriptors via Agent 4 with OTP/CAPTCHA blocking |
| `POST /api/agents/workflow/start` | Owner JWT / Agent JWT / `X-Order-Token` | Initializes or retrieves workflow run (`DRAFT`) |
| `POST /api/agents/workflow/{tracking_code}/run` | Owner JWT / Agent JWT / `X-Order-Token` | Executes Agents 1 → 7 up to `VERIFICATION_PENDING` |
| `GET /api/agents/workflow/{tracking_code}` | Owner JWT / Agent JWT / `X-Order-Token` | Fetches workflow state, context, events, and approval records |
| `POST /api/agents/workflow/{tracking_code}/approve` | Owner JWT / Agent JWT / `X-Order-Token` | Explicit user approval gate (requires exact `snapshot_hash` + `statement_accepted=true`; records hashed IP) |
| `POST /api/agents/workflow/{tracking_code}/submission-status` | Owner JWT / Agent JWT / `X-Order-Token` | Transitions `USER_APPROVED -> SUBMITTED_READY` and saves optional `portal_reference_no` |
| `GET /api/admin/scheme-reviews` | Admin JWT or `X-Admin-Key` | Lists staged AI-discovered scheme candidates |
| `POST /api/admin/scheme-reviews/{review_id}/decision` | Admin JWT or `X-Admin-Key` | `APPROVE` (publishes to `schemes` as `VERIFIED`) or `REJECT` |
| `GET /api/admin/ai-usage` | Admin JWT or `X-Admin-Key` | Returns daily usage count, remaining budget, recent cache hits, token totals, and calls by agent |

**Updated legacy route:**
- `POST /api/ai/sync-schemes` (`backend/app/routers/ai.py`) now delegates to `scheme_agent.discover_and_stage()` so AI discoveries are staged (`saved_count: 0`, `staged_count: N`) and never auto-published.

---

## 6. Verification & Test Results

### Issue Found & Fixed During Testing
When running all three test files in a single pytest process, `test_ai_agents.py` failed 2 assertions (`403 == 200`) because `app.config.ADMIN_CRON_KEY` had already been initialized by `test_api.py` (`"test-cron-key-secure"`) while `test_ai_agents.py` sent a hardcoded `"phase4-admin-cron-key-secure"`. Fixed `backend/tests/test_ai_agents.py` to import `config` and pass `config.ADMIN_CRON_KEY`.

### Backend Pytest Run (Executed)
Command: `.venv/bin/python -m pytest -v tests/test_api.py tests/test_document_intelligence.py tests/test_ai_agents.py` (in `backend/`)  
Result: **`22 passed, 1 warning in 24.60s`** (exit code `0`).

Passing Phase 4 tests (`backend/tests/test_ai_agents.py`):
- `test_gemini_client_caching_retry_validation_and_prompt_injection_delimiters` — PASSED
- `test_scheme_intelligence_staging_and_admin_review_flow` — PASSED
- `test_eligibility_agent_all_four_verdicts_and_no_guarantee` — PASSED
- `test_form_understanding_injection_safety_browser_ssrf_and_fill_guardrails` — PASSED
- `test_full_orchestrator_api_workflow_and_approval_gates` — PASSED

All 11 tests in `tests/test_api.py` and all 6 tests in `tests/test_document_intelligence.py` also passed with zero regressions.  
The single warning is the pre-existing `StarletteDeprecationWarning` regarding `httpx` with `starlette.testclient`.

### Git Working Tree Check
`git status --short` confirmed only Phase 4 code/migration/test files are modified or untracked; no `.env` or secret files are present.

---

## 7. Known Limitations & Notes

1. **Legacy `backend/app/ai_assistant.py` direct Gemini calls:** All 8 Phase 4 agents and `/api/ai/sync-schemes` route through centralized `GeminiService` (`backend/app/agents/gemini_client.py`). The older legacy helpers in `backend/app/ai_assistant.py` (used by `/api/ai/prepare-form`, `/api/ai/verify-document`, and `/api/ai/chat`) still issue direct `httpx.Client` calls to `generativelanguage.googleapis.com` for backward compatibility and are not yet tracked in `ai_usage_logs`. Migrating those 3 endpoints to `gemini_service` is a clean follow-up.
2. **Process-local cache:** `_SAFE_CACHE` in `gemini_client.py` is in-memory per process; multi-worker deployments can swap in Redis or Postgres cache storage if needed later.
3. **Database & Deployment Sync:** Supabase and Vercel plugins were not loaded in this session, so migration `0003_ai_agents_and_orchestration.sql` has not yet been applied to a live Supabase project, and Phase 4 changes remain local (uncommitted) on `main`.
4. **Frontend UI:** Phase 4 deliverables covered agent modules, orchestration, APIs, DB changes, tests, and this report. UI panels for workflow stepper, approval modal, and admin scheme review queue can be wired onto these APIs in a subsequent UI/Phase 5 step.

---

## 8. Phase 5 Readiness

Phase 5 (Playwright Cloud Browser) can plug directly into:
- `BrowserAdapter` protocol in `backend/app/agents/browser_agent.py`
- `ApplicationOrchestrator` (`SESSION_READY` / `GUIDED_MANUAL` transition & `user_takeover_required_for` pause states for `LOGIN`, `CAPTCHA`, `OTP`, `FINAL_SUBMIT`)
- `FormUnderstandingAgent` / `FormFillingAgent` safe fill plans (`final_submit_blocked=True`)
- `VerificationAgent` SHA-256 `snapshot_hash` approval gate

**Phase 4 complete. Stopping here — Phase 5 has not been started.**
