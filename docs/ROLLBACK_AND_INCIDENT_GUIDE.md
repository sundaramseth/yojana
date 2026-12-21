# Yojana Sahayak — Rollback, Backup & Incident Response Guide

---

## 1. Rollback Procedures

### Frontend (Vercel)
1. Open Vercel → Project → **Deployments**.
2. Select the last verified green deployment → **Instant Rollback**.
3. Verify `https://<vercel-url>` loads and calls the API without CORS errors.

### Backend (Render)
1. Open Render → `yojana-sahayak-api` → **Deploys**.
2. Click **Rollback to this deploy** on the previous healthy commit.
3. Verify `GET /health/ready` returns `200` and `"database": "ok"`.

### Cloud Browser Worker (Docker VPS)
1. If browser automation misbehaves or a portal blocks access:
   - **Immediate safe kill-switch:** unset `BROWSER_WORKER_URL` on Render (or set affected portal/scheme `automation_policy` to `GUIDED_MANUAL_ONLY` / `BLOCKED` in Admin Panel → **Portals** / **Schemes**). Citizens immediately continue safely in Guided/Manual mode without downtime.
   - To roll back worker container: `docker compose down browser-worker`, check out previous git tag/commit, run `docker compose up -d --build browser-worker`.

### Database (Supabase PostgreSQL)
- All migrations `0001`–`0005` are **additive and idempotent** (no destructive drops of user/order data), so rolling back application code to the prior commit generally remains compatible with the newer schema.
- **Never** run `DROP TABLE` in production to roll back. If a data repair is required, restore from Supabase Point-in-Time / daily backup into a **staging project** first, verify, then promote.

---

## 2. Backup Strategy
- **Database:** Enable Supabase automated daily backups (PITR recommended on Pro plans for live paid volume). Run weekly restore verification into a staging DB.
- **Document Storage:** Private Supabase Storage buckets (`citizen-docs`, `official-receipts`) hold AES-256-GCM encrypted objects; retain backup copies of `ENCRYPTION_KEY` in a separate secure secret vault (**losing `ENCRYPTION_KEY` makes encrypted stored files unrecoverable**).
- **Code & Config:** All code, Dockerfiles, migrations, and `render.yaml` / `vercel.json` versioned in GitHub (`main`). Secrets stored exclusively in host secret managers.

---

## 3. Incident Response Checklist

### A. Suspected Secret / Key Exposure
1. Rotate the exposed key immediately:
   - `JWT_SECRET` (invalidates all active tokens cleanly)
   - `ADMIN_CRON_KEY`
   - `BROWSER_WORKER_SECRET`
   - `RAZORPAY_KEY_SECRET` / `RAZORPAY_WEBHOOK_SECRET`
   - `GEMINI_API_KEY`
   - `SUPABASE_SERVICE_KEY`
2. If an agent/user credential is compromised, increment `token_version` or deactivate the agent via `/api/admin/agents`.
3. Inspect `GET /api/admin/audit-logs` for unauthorized actions during the exposure window.

### B. Payment Webhook / Reconciliation Failures
1. Check `GET /api/admin/metrics` for `payment_webhook_errors` and `alerts`.
2. Verify `RAZORPAY_WEBHOOK_SECRET` matches the Razorpay Dashboard webhook configuration.
3. Replay missed webhooks from Razorpay Dashboard (webhook handler is idempotent via `razorpay_webhook_events`).
4. Cross-check `GET /api/admin/payments` against Razorpay settlements; never manually mark unpaid orders as `PAID` without gateway verification.

### C. Portal Blocks Automation / Unexpected DOM Change
1. Immediately switch the portal/scheme `automation_policy` to `GUIDED_MANUAL_ONLY` or `BLOCKED` in Admin Panel.
2. Do **not** add stealth plugins or bypass anti-bot/CAPTCHA controls.
3. Notify affected citizens via support ticket or order note to use the official `.gov.in` link.

### D. Suspected PII / Identity Document Exposure
1. Disable the affected route/bucket immediately and rotate `FILE_TOKEN_SECRET` / `JWT_SECRET`.
2. Confirm Supabase RLS is enabled on all 24 tables and both storage buckets have Public **OFF**.
3. Check logs confirm zero raw Aadhaar/PAN/OTP values were emitted (JSON redaction filter active in `backend/app/logging_config.py`).
4. Follow DPDP Act notification and citizen remediation steps with legal review.

### E. Browser Worker Crash / Memory Spike
1. Check container stats (`docker stats`) and worker `/health` (`active_sessions`, `crash_recoveries`).
2. Lower `BROWSER_MAX_CONCURRENT_SESSIONS` (e.g., `3` → `2`) and `BROWSER_IDLE_TIMEOUT_SECONDS` (e.g., `300` → `180`).
3. Restart container (`docker compose restart browser-worker`); abandoned contexts are purged automatically.
