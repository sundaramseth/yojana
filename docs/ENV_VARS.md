# Yojana Sahayak — Environment Variables Documentation

**Rule:** Never commit `.env` files or paste live secrets into source code, chat, or build logs.

## 1. Frontend (`web/`)
| Variable | Required (Prod) | Default | Purpose |
| --- | --- | --- | --- |
| `VITE_API_BASE_URL` | Yes | `http://127.0.0.1:8000` | Public HTTPS URL of FastAPI backend (non-secret) |

## 2. Backend API (`backend/` — Render)
| Variable | Required (Prod) | Default | Purpose |
| --- | --- | --- | --- |
| `ENVIRONMENT` | Yes | `development` | Set to `production` to enforce strict secret/CORS checks |
| `LOG_LEVEL` | No | `INFO` | Logging verbosity (`INFO`, `WARNING`, `ERROR`) |
| `ENABLE_DOCS` | No | `false` in prod | Disables `/docs` and `/redoc` in production |
| `TRUST_PROXY_HEADERS` | No | `true` | Enables client IP extraction behind Render/Vercel proxies |
| `ALLOWED_ORIGINS` | Yes | localhost dev list | Comma-separated exact HTTPS frontend origin(s); `*` rejected in prod |
| `DATABASE_URL` | Yes | *(empty → SQLite)* | Supabase PostgreSQL connection URI |
| `SUPABASE_URL` | Yes | *(empty → local disk)* | Supabase project URL |
| `SUPABASE_SERVICE_KEY` | Yes | *(empty)* | Supabase `service_role` key (server-side only!) |
| `JWT_SECRET` | Yes | dev default (blocked in prod) | Random string `>= 32` chars for signing JWTs |
| `FILE_TOKEN_SECRET` | No | derived from `JWT_SECRET` | Optional separate signing secret for file URLs |
| `GUEST_TOKEN_SECRET` | No | derived from `JWT_SECRET` | Optional separate signing secret for guest order tokens |
| `JWT_EXPIRE_MINUTES` | No | `720` | Token lifetime (12 hours) |
| `GUEST_ORDER_TOKEN_EXPIRE_MINUTES` | No | `120` | Scoped guest token lifetime (2 hours) |
| `ENCRYPTION_KEY` | Recommended | *(disabled if empty)* | 32-byte base64 key or strong passphrase for AES-256-GCM at-rest encryption |
| `DEFAULT_AGENT_PHONE` | Yes | `9999999999` | Bootstrap admin login phone (rotate/replace after setup) |
| `DEFAULT_AGENT_PASSWORD` | Yes | dev default (blocked in prod) | Bootstrap admin password (`>= 10` chars) |
| `ADMIN_CRON_KEY` | Yes | dev default (blocked in prod) | Secret (`>= 16` chars) for `X-Admin-Key` cron/metrics calls |
| `GEMINI_API_KEY` | Optional | *(empty)* | Gemini API key for AI discovery/mapping/explanations |
| `GEMINI_MODEL` | No | `gemini-3.5-flash-lite` | Gemini model ID (`gemini-2.0-flash` was retired June 2026) |
| `GEMINI_MAX_DAILY_CALLS` | No | `500` | Daily cost-control cap on non-cached Gemini calls |
| `GEMINI_CACHE_TTL_SECONDS` | No | `3600` | TTL for safe non-personal response cache |
| `GEMINI_TIMEOUT_SECONDS` | No | `12.0` | HTTP timeout for Gemini calls |
| `MERCHANT_UPI_ID` | Yes | placeholder | Fallback manual UPI ID |
| `MERCHANT_NAME` | No | `Yojana Sahayak` | Displayed merchant name on receipts |
| `MERCHANT_QR_URL` | No | *(empty)* | Optional static UPI QR URL |
| `AGENT_ASSIST_FEE_INR` | No | `50` | Standard per-application fee in INR |
| `RAZORPAY_KEY_ID` | For live pay | *(empty)* | Razorpay Key ID |
| `RAZORPAY_KEY_SECRET` | For live pay | *(empty)* | Razorpay Key Secret (required if Key ID is set) |
| `RAZORPAY_WEBHOOK_SECRET` | For live pay | *(empty)* | Razorpay webhook HMAC verification secret |
| `VAULT_RETENTION_DAYS` | No | `180` | Default retention for reusable Vault documents |
| `ORDER_DOC_RETENTION_DAYS` | No | `15` | Default retention for order documents after completion |
| `MAX_LOGIN_ATTEMPTS` | No | `5` | Failed login lockout threshold |
| `LOGIN_LOCKOUT_MINUTES` | No | `15` | Lockout duration after repeated failures |
| `BROWSER_WORKER_URL` | Optional | *(empty → Guided Manual)* | Private internal URL of browser worker (e.g. `http://browser-worker:8090`) |
| `BROWSER_WORKER_SECRET` | If worker set | *(empty)* | Shared secret (`>= 24` chars required in prod when worker URL is set) |
| `BROWSER_SESSION_TTL_SECONDS` | No | `900` | Max session lifetime (15 min) |
| `BROWSER_WORKER_TIMEOUT_SECONDS` | No | `30.0` | Backend HTTP timeout calling worker |

## 3. Cloud Browser Worker (`browser_worker/`)
| Variable | Required (Prod) | Default | Purpose |
| --- | --- | --- | --- |
| `ENVIRONMENT` | Yes | `development` | Must be `production` in live deployment (disables test host allowlist) |
| `BROWSER_WORKER_HOST` | No | `127.0.0.1` (`0.0.0.0` in Docker) | Bind address inside private network |
| `BROWSER_WORKER_PORT` | No | `8090` | Internal HTTP port (never publish publicly) |
| `BROWSER_WORKER_SECRET` | Yes | dev default (blocked in prod) | Shared secret (`>= 24` chars) matching backend |
| `BROWSER_MAX_CONCURRENT_SESSIONS` | No | `5` (`3` in Compose) | Hard cap on parallel isolated browser contexts |
| `BROWSER_SESSION_TTL_SECONDS` | No | `900` | Hard TTL per session |
| `BROWSER_IDLE_TIMEOUT_SECONDS` | No | `300` | Auto-close idle/abandoned sessions |
| `BROWSER_REAPER_INTERVAL_SECONDS` | No | `15` | Reaper cleanup loop cadence |
| `BROWSER_NAV_TIMEOUT_MS` | No | `15000` | Navigation timeout |
| `BROWSER_ACTION_TIMEOUT_MS` | No | `8000` | Action/screenshot timeout |
| `BROWSER_VIEWPORT_WIDTH` | No | `1024` | Viewport width |
| `BROWSER_VIEWPORT_HEIGHT` | No | `720` | Viewport height |
| `BROWSER_EXTRA_ALLOWED_DOMAINS` | No | *(empty)* | Optional comma-separated extra HTTPS `.gov` suffixes |
| `BROWSER_ALLOW_TEST_HOSTS` | **Never in prod** | *(empty)* | Local mock test hosts only (ignored when `ENVIRONMENT=production`) |
| `CHROMIUM_EXECUTABLE_PATH` | No | *(Playwright Chromium)* | Optional override path to Chromium/Chrome binary |
