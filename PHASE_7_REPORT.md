# Yojana Sahayak — Phase 7 Report: Payments, Application Tracking & Admin Dashboard

**Status:** Complete (Stopped before Phase 8)  
**Business Model:** ₹50 per assisted application (`5000` paise via Razorpay, reusing existing backend integration and hardening it with idempotency, failure/refund webhooks, receipts, and strict RBAC admin operations).

---

## 1. Deliverables Summary

| Deliverable | Files | Highlights |
| --- | --- | --- |
| Hardened Payment APIs & Service | `backend/app/services/payments_service.py`, `backend/app/routers/payments.py`, `backend/app/db.py` | Idempotent Razorpay order reuse, HMAC-SHA256 payment & webhook verification, duplicate webhook guard, `payment.failed` + `refund.*` webhooks, stale failure protection, structured ₹50 receipt JSON, refund requests |
| Granular Workflow Status Machine | `backend/app/services/workflow_status.py` | All 12 workflow statuses, strict transition matrix, hard `SUBMITTED` portal-confirmation guard, dynamic `pending_actions` calculator |
| Phase 7 DB Service & Persistence | `backend/app/services/phase7_db.py`, `backend/app/models.py` | SQLite + Postgres persistence for refunds, support tickets, portal runtime configs, overview KPIs, and audit logs; backward-compatible `OrderOut` & `CitizenOrderSummary` fields |
| Support Requests API | `backend/app/routers/support.py` | Rate-limited citizen support ticket submission & user-scoped ticket listing (`/api/support/my`) |
| Strict-RBAC Admin Dashboard APIs | `backend/app/routers/admin_ops.py`, `backend/app/main.py` | All `/api/admin/*` routes enforce `require_admin_or_cron_key` (rejects anonymous, citizen JWT, and non-admin `agent` JWT) |
| Database Migration & RLS | `supabase/migrations/0005_payments_tracking_and_support.sql`, `supabase/schema.sql` | Adds `workflow_status`, `refund_status`, `portal_confirmed` on `orders` plus 3 new RLS tables (`payment_refunds`, `support_requests`, `portal_runtime_configs`); **24/24 total tables** with RLS |
| Tracking, Receipt & Support UI | `web/src/components/OrderSupportAndReceipt.jsx`, `web/src/components/TrackSection.jsx`, `web/src/components/UserProfile.jsx`, `web/src/api.js` | Shows `workflow_status`, `pending_actions`, `portal_reference_no`, ₹50 payment receipt card, refund request form, and inline support request form |
| RBAC Admin Console UI | `web/src/components/AdminConsolePanels.jsx`, `web/src/components/AgentDashboard.jsx` | Admin-only tabbed dashboard: Overview KPIs, Payments & Refunds, Failed/Manual Applications, Schemes, Portals, Support, and Audit Logs |
| Automated Test Suite | `backend/tests/test_phase7_payments_admin.py` | Covers ₹50 Razorpay flow, idempotent orders, invalid signatures, failed & duplicate webhooks, refund lifecycle, strict RBAC, workflow transitions, `SUBMITTED` guard, support tickets, and audit logs |

---

## 2. Payment Security & Lifecycle (`₹50` per Application)

- **Backend order creation & duplicate prevention:** `create_razorpay_order_for_application()` checks `find_reusable_created_transaction()` and reuses an existing `CREATED` Razorpay order for the same `tracking_code` and `amount_paise` instead of creating duplicate unpaid orders. Returns `409 Conflict` if already `PAID`.
- **Never trust frontend payment success:** `verify_and_complete_razorpay_payment()` verifies HMAC-SHA256 signature with constant-time `hmac.compare_digest`, binds `provider_order_id` to `tracking_code`, validates exact `amount_paise`, and rejects `payment_id` replay across orders.
- **Webhook handling (`POST /api/payments/razorpay/webhook`):**
  - Rejects invalid webhook signatures (`400`).
  - Deduplicates via `razorpay_webhook_events` (`{"ok": true, "duplicate": true}`).
  - Handles `payment.captured` / `order.paid` → `PAID` & `workflow_status = 'PAYMENT_SUCCESSFUL'`.
  - Handles `payment.failed` → `FAILED` & `workflow_status = 'PAYMENT_PENDING'` (stale failure webhooks **never** downgrade an already-`PAID` order).
  - Handles `refund.created` / `refund.processed` / `refund.failed` → updates `payment_refunds`, `payment_transactions`, and `orders.refund_status` / `orders.payment_status = 'REFUNDED'`.
- **Receipts & Refunds:**
  - `GET /api/payments/orders/{tracking_code}/receipt` returns structured receipt JSON (`RCPT-YJ-...`) only when `PAID` or `REFUNDED`.
  - `POST /api/payments/orders/{tracking_code}/refund-request` records a citizen refund request (`REQUESTED`) and prevents duplicates; **only admins** can process/reject refunds via `POST /api/admin/payments/refunds/{refund_id}/process`.

---

## 3. Application Workflow Statuses

All 12 granular statuses supported via `orders.workflow_status` (preserving legacy `orders.status` for backward compatibility):
1. `DRAFT`
2. `DOCUMENTS_PENDING`
3. `ELIGIBILITY_REVIEW`
4. `READY_FOR_APPLICATION`
5. `PAYMENT_PENDING`
6. `PAYMENT_SUCCESSFUL`
7. `BROWSER_SESSION_ACTIVE`
8. `FORM_FILLING`
9. `USER_REVIEW_REQUIRED`
10. `SUBMITTED` *(strictly blocked unless `portal_reference_no` is provided or `portal_confirmed=true`)*
11. `SUBMISSION_FAILED`
12. `MANUAL_ASSISTANCE_REQUIRED`

Dynamic `pending_actions` are computed for every order returned by the API so users see exact next steps.

---

## 4. Database Migration & RLS Verification

- `supabase/migrations/0005_payments_tracking_and_support.sql`: **3/3 new tables** (`payment_refunds`, `support_requests`, `portal_runtime_configs`) with `ENABLE ROW LEVEL SECURITY` and deny-all policies for `anon`/`authenticated`.
- `supabase/schema.sql`: **24/24 total tables** verified with `ENABLE ROW LEVEL SECURITY`.

---

## 5. Verification & Test Results

### Backend & Real Playwright Test Suite (Executed)
Command (in `backend/`):
```bash
.venv/bin/python -m pytest -v tests/test_api.py tests/test_document_intelligence.py tests/test_ai_agents.py tests/test_browser_worker.py tests/test_form_automation.py tests/test_phase7_payments_admin.py
```
Result: **`34 passed, 1 warning in 45.86s`** (exit code `0`).

All 3 Phase 7 suites in `backend/tests/test_phase7_payments_admin.py` passed:
- `test_successful_payment_idempotency_invalid_sig_and_receipt` — **PASSED**
- `test_failed_payment_duplicate_webhooks_and_refund_workflow` — **PASSED**
- `test_rbac_strict_admin_only_workflow_transitions_support_and_audit` — **PASSED**

All 31 existing Phase 2–6 tests also passed with zero regressions.

### Frontend Production Build (Executed)
Command (in `web/`): `npm run build`  
Result: **`✓ 1593 modules transformed. built in 5.83s`** (exit code `0`, PWA `dist/sw.js` generated).

---

## 6. Known Notes

- Live Razorpay refund payout API call (`POST https://api.razorpay.com/v1/payments/{id}/refund`) should be enabled after live Razorpay credentials & merchant payout rules are configured; currently admin refund approval tracks full refund state, provider refund ID, and audit log cleanly inside the database and handles gateway `refund.*` webhooks.
- Minor cleanup note: remove unused inline `from pydantic import BaseModel, Field as _Field` inside `razorpay_webhook()` in a future pass.
- Phase 7 changes are **local on `main`** (not committed/pushed yet), and migrations `0001`–`0005` remain ready to apply to Supabase via [schema.sql](file:///home/antigravity/yojana/supabase/schema.sql).
