# Yojana Sahayak — Production Deployment Guide

Architecture: **Vercel (Frontend PWA)** + **Render (FastAPI Backend)** + **Supabase (PostgreSQL + Private Storage)** + **Separate Docker VPS (Playwright Browser Worker)**.

---

## 1. Supabase Database & Storage Setup
1. Open your Supabase project (recommended region: **Mumbai / `ap-south-1`**).
2. Open **SQL Editor** and run migrations in order (all idempotent, non-destructive):
   - `supabase/migrations/0001_baseline_schema.sql`
   - `supabase/migrations/0002_document_intelligence.sql`
   - `supabase/migrations/0003_ai_agents_and_orchestration.sql`
   - `supabase/migrations/0004_cloud_browser_sessions.sql`
   - `supabase/migrations/0005_payments_tracking_and_support.sql`  
   *(Or paste `supabase/schema.sql` for a fresh database.)*
3. Verify **24/24 tables** have Row Level Security (RLS) enabled (`Table Editor` or SQL check against `pg_tables` where `rowsecurity = true`).
4. In **Storage → Buckets**, create **2 Private buckets** (Public toggle **OFF**):
   - `citizen-docs`
   - `official-receipts`
5. Record connection strings/keys (never commit to git):
   - `DATABASE_URL` (pooled Postgres URI; prefer transaction pooler or direct SSL URI)
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_KEY` (`service_role` key — backend only!)

## 2. Backend Deployment (Render Docker Web Service)
1. In Render, connect `sundaramseth/yojana` using **`render.yaml`** (`rootDir: backend`, `dockerfilePath: ./Dockerfile`, health check `/health/ready`).
2. Populate all required secrets in Render Environment Variables (see `docs/ENV_VARS.md`).
   - Do **not** set `ALLOWED_ORIGINS=*` in production — set exact Vercel domain(s), e.g., `https://your-app.vercel.app`.
   - Set `ENVIRONMENT=production` and `ENABLE_DOCS=false`.
   - Set `DEFAULT_AGENT_PHONE` and a strong `DEFAULT_AGENT_PASSWORD` (`>= 10` chars).
   - Generate strong `JWT_SECRET` (`>= 32` chars), `ENCRYPTION_KEY`, and `ADMIN_CRON_KEY` (`>= 16` chars).
   - Configure Razorpay live/sandbox keys (`RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`) and register webhook URL `https://<api-host>/api/payments/razorpay/webhook` for events: `payment.captured`, `order.paid`, `payment.failed`, `refund.created`, `refund.processed`, `refund.failed`.
3. Verify readiness:
   - `GET https://<api-host>/health/live` → `{"ok": true, "status": "alive"}`
   - `GET https://<api-host>/health/ready` → `{"ok": true, "status": "ready", "checks": {"database": "ok", "storage": "supabase", "encryption": "enabled"}}`

## 3. Frontend PWA Deployment (Vercel)
1. Import `sundaramseth/yojana` in Vercel with:
   - **Root Directory:** `web`
   - **Framework Preset:** Vite
   - **Build Command:** `npm run build`
   - **Output Directory:** `dist`
2. Set `VITE_API_BASE_URL=https://<api-host>`.
3. Deploy — `web/vercel.json` configures SPA rewrites and strict HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Strict-Transport-Security`).
4. Update Render's `ALLOWED_ORIGINS` to include the exact live Vercel URL.

## 4. Separate Cloud Browser Worker (VPS / Container Host)
*Optional for initial controlled launch: if `BROWSER_WORKER_URL` is unset, Yojana Sahayak cleanly falls back to `GUIDED_MANUAL` mode.*
1. Provision an affordable **2 GB RAM / 2 vCPU / 10+ GB SSD** Linux VPS (Indian region recommended if government portals restrict non-Indian IPs).
2. Run using `docker-compose.yml` (with conservative caps: worker `1280M` RAM / `1.0` CPU / `shm_size: 512m` / `BROWSER_MAX_CONCURRENT_SESSIONS=3`).
3. Keep port `8090` **private** (internal Docker network, WireGuard/Tailscale, or TLS reverse proxy restricted strictly to your backend IP). **Never expose port `8090` or Chromium CDP debugging ports publicly.**
4. On the backend host (Render), set `BROWSER_WORKER_URL` and the matching `BROWSER_WORKER_SECRET` (`>= 24` chars).

## 5. Admin Setup & Daily Maintenance Cron
1. Sign in at `https://<vercel-url>/admin` using `DEFAULT_AGENT_PHONE` and `DEFAULT_AGENT_PASSWORD`.
2. Immediately create named admin/state-scoped agent accounts via `POST /api/admin/agents` and disable or rotate bootstrap credentials.
3. Configure an uptime monitor (e.g. UptimeRobot / Better Stack) to poll:
   - `GET https://<api-host>/health/ready` every 1–5 minutes (alert on non-200).
   - Optionally poll `GET https://<api-host>/api/admin/metrics` with header `X-Admin-Key` (alert on `alerts` containing `CRITICAL`).
4. Schedule daily DPDP expired-document cleanup cron:
   - `POST https://<api-host>/api/admin/cleanup-expired-docs`
   - Header: `X-Admin-Key: <ADMIN_CRON_KEY>`
