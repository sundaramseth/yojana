# Yojana Sahayak — Phase 6 Report: Government Application Form Automation

**Status:** Complete (Stopped before Phase 7 as instructed)  
**Pilot Policy:** Single selected real portal (`up-vridhavastha-pension` on `sspy-up.gov.in`) kept safely in `GUIDED_MANUAL_ONLY` until explicit portal permission & live compatibility review. All form control types verified end-to-end against `mock-gov-portal` (3-step mock government scheme portal).

---

## 1. Deliverables Summary

| Deliverable | Files | Highlights |
| --- | --- | --- |
| Portal-Specific Configuration | `backend/app/automation/portal_configs.py` | Declarative `PortalConfig` / `PortalStepConfig` / `PortalFieldRule` registry with `mock-gov-portal` (`MOCK_TEST_PERMITTED`) and 1 selected pilot real portal (`up-vridhavastha-pension`, `GUIDED_MANUAL_ONLY`) |
| Form Detector & Reusable Autofill Helpers | `browser_worker/form_engine.py`, `browser_worker/manager.py`, `browser_worker/server.py`, `browser_worker/Dockerfile` | Detects text, textarea, select, grouped radio, checkbox, date, file upload, multi-step metadata, required fields, validation messages, and portal block fallbacks; reusable post-fill-verified Playwright functions |
| Field Mapping Engine | `backend/app/automation/mapping_engine.py` | Maps strictly to confirmed user profile + confirmed Vault OCR provenance + Vault docs; never invents missing values; never auto-fills sensitive, consent-checkbox, or low-confidence (`< 0.80`) fields |
| Autofill Engine | `backend/app/automation/autofill_engine.py` | Orchestrates verified autofill on active cloud browser session; decrypts Vault files in-memory for permitted uploads (worker purges temp file immediately); stops cleanly on `fallback_required` |
| 3-Way Verification Service | `backend/app/automation/verification_service.py` | Compares **Source Document** vs **Confirmed User Profile** vs **Live Form Value**; flags `MISSING_VALUE`, `CONFLICTING_VALUE`, `LOW_CONFIDENCE`, `FORMAT_ERROR`, `MISSING_DOCUMENT`, `PORTAL_VALIDATION_ERROR`; computes SHA-256 `review_snapshot_hash` |
| Phase 6 API Router | `backend/app/routers/form_automation.py`, `backend/app/services/browser_worker_client.py`, `backend/app/main.py` | Authenticated, owner-isolated endpoints for portal listing, fallback guide, analyze-and-map, autofill, Vault doc upload, multi-step navigation, 3-way verification, and snapshot-bound review approval |
| Application Review UI | `web/src/components/ApplicationReviewModal.jsx`, `web/src/components/BrowserSessionPanel.jsx`, `web/src/api.js` | Bilingual (HI/EN) 3-way review modal, mismatch/format/confidence badges, unchecked explicit approval checkbox, autofill & next-step controls |
| End-to-End Mock Portal Tests | `backend/tests/test_form_automation.py` | 4 suites testing all form types on a 3-step mock portal, Vault PDF upload, 3-way verification, approval gates, and blocked-portal fallback |

---

## 2. Core Components & Safety Invariants

### Form Detector (`browser_worker/form_engine.py`)
- Inspects visible controls across `text`, `tel`, `email`, `number`, `textarea`, `select`, grouped `radio` buttons (by `name`), `checkbox`, `date`, and `file` inputs.
- Extracts `required` flags (`required`, `aria-required="true"`, `*` label markers), live validation errors (`[role="alert"]`, `.error`, `.invalid-feedback`, `validationMessage`, `aria-invalid`), and multi-step metadata (`Step X of Y`, heading, `next_buttons`, `prev_buttons`).
- Ancestor-aware `isVisible()` (`checkVisibility()` with parent-element style walk fallback) ensures controls inside hidden inactive steps are ignored.
- Automatic fallback detector (`detect_fallback_required()`) flags anti-bot / access-denied / restricted portal pages and halts automation without circumvention.

### Reusable Verified Playwright Functions (`browser_worker/form_engine.py`)
- `fill_text_field` — fills text/textarea and reads back value to verify match.
- `select_dropdown` — selects by option value or visible label and verifies selection.
- `select_radio` — locates matching radio option in group and verifies `.is_checked()`.
- `set_checkbox` — checks/unchecks and verifies final state.
- `fill_date_field` — fills ISO/portal-formatted date and reads back value to verify.
- `upload_document_file` — writes validated bytes to an isolated temp directory, calls `set_input_files()`, verifies filename on input element, and **immediately deletes** the temp file/dir in `finally:`.
- `navigate_step` (`browser_worker/manager.py`) — clicks safe Next/Previous controls and strictly refuses clicking final submit controls.

### Field Mapping Engine (`backend/app/automation/mapping_engine.py`)
- Normalizes dates (`DD/MM/YYYY` ↔ `YYYY-MM-DD`), states (`UP` ↔ `Uttar Pradesh`), and genders (`male`/`female`/`other`).
- **Never invents** missing values (`MISSING_VALUE` / `UNMAPPED`).
- **Never auto-fills** uncertain/low-confidence fields (`confidence < 0.80`), sensitive identity/bank fields, or portal declaration checkboxes (`NEEDS_CONFIRMATION`).
- Hard-blocks OTP, CAPTCHA, password, and submit controls (`USER_ONLY_SECURITY`).

### 3-Way Verification & Explicit User Approval Gate
- `verify_application_state()` compares source document (confirmed Vault OCR), confirmed user profile, and live form value read back from Playwright.
- Generates deterministic SHA-256 `review_snapshot_hash`.
- `POST /api/automation/sessions/{session_id}/approve-review` requires:
  - `statement_accepted == true`
  - Exact matching `review_snapshot_hash`
- Returns `final_submission_performed: false`. Final submit still requires an explicit user click with `explicit_user_approval=true`.

---

## 3. Issues Found & Fixed During Phase 6 Testing

1. **Executor Restart Bug (`browser_worker/manager.py`):** When `BrowserManager.start()` was called after a previous `shutdown()` in the same process, submitting work failed with `RuntimeError: cannot schedule new futures after shutdown`. Fixed `start()`/`_run()` to recreate the single-thread `ThreadPoolExecutor` cleanly when `None` or shut down.
2. **Vault Storage Bucket Key Mismatch (`backend/app/automation/autofill_engine.py`, `backend/app/routers/form_automation.py`):** Vault rows store the bucket under `storage_bucket` (`"citizen-docs"`), not `bucket_name` (`"yojana-vault"`). Fixed both files so real Vault document uploads decrypt and transfer correctly.
3. **Hidden Multi-Step Container Bug (`browser_worker/form_engine.py`):** `isVisible()` originally checked `display`/`visibility` only on the element itself, not parent step containers (`<div id="step1" class="hidden">`). Autofill on Step 2 stalled waiting for hidden Step 1 inputs. Updated `isVisible()` to check ancestor visibility via `checkVisibility()` with a parent-walk fallback.

---

## 4. API Endpoints (`backend/app/routers/form_automation.py`)

| Method & Path | Auth | Description |
| --- | --- | --- |
| `GET /api/automation/portals` | Public | Lists configured portals & pilot policy |
| `GET /api/automation/portals/{portal_id}/fallback` | Public | Returns guided manual fallback steps & official `.gov.in` URL |
| `POST /api/automation/sessions/{session_id}/analyze-and-map` | Owner / Agent / `X-Order-Token` | Detects form controls & builds strict non-hallucinating field map (or returns `FALLBACK_REQUIRED`) |
| `POST /api/automation/sessions/{session_id}/autofill` | Owner / Agent / `X-Order-Token` | Executes verified autofill for permitted fields + optional Vault file upload |
| `POST /api/automation/sessions/{session_id}/upload-doc` | Owner / Agent / `X-Order-Token` | Decrypts owned Vault document in-memory & uploads to portal `file` input |
| `POST /api/automation/sessions/{session_id}/step` | Owner / Agent / `X-Order-Token` | Moves multi-step form (`next`/`prev`); refuses final submit controls |
| `POST /api/automation/sessions/{session_id}/verify` | Owner / Agent / `X-Order-Token` | Runs 3-way verification & returns `review_snapshot_hash` |
| `POST /api/automation/sessions/{session_id}/approve-review` | Owner / Agent / `X-Order-Token` | Records explicit approval bound to exact `review_snapshot_hash` (never auto-submits) |

---

## 5. Verification & Test Results

### Backend & Real Playwright Mock-Portal Tests (Executed)
Command (in `backend/`):
```bash
.venv/bin/python -m pytest -v tests/test_api.py tests/test_document_intelligence.py tests/test_ai_agents.py tests/test_browser_worker.py tests/test_form_automation.py
```
Result: **`31 passed, 1 warning in 40.36s`** (exit code `0`).

All 4 Phase 6 suites in `backend/tests/test_form_automation.py` passed:
- `test_portal_configs_single_pilot_and_mapping_invariants` — **PASSED**
- `test_full_3step_mock_portal_all_form_types_and_approval_gate` — **PASSED** (text, textarea, date, state/district dropdown, gender radio, unchecked consent checkbox, Step 1→2→3 navigation, real encrypted Vault PDF upload, 3-way verification, snapshot-bound approval gate, explicit final submit)
- `test_verification_service_detects_conflicts_format_and_low_confidence` — **PASSED**
- `test_blocked_portal_triggers_automatic_fallback` — **PASSED**

All 27 existing Phase 2–5 tests also passed with zero regressions.

### Frontend Production Build (Executed)
Command (in `web/`): `npm run build`  
Result: **`✓ 1591 modules transformed. built in 4.00s`** (exit code `0`, PWA `dist/sw.js` generated).

---

## 6. Next Step Boundary

- **Stopped at the end of Phase 6** — Phase 7 has **not** been started automatically.
- Before switching `up-vridhavastha-pension` (`https://sspy-up.gov.in/`) from `GUIDED_MANUAL_ONLY` to `PERMITTED_ASSISTED`, explicitly verify the portal's automation permissions and test against the live portal DOM.
