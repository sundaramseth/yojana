-- Yojana Sahayak — Phase 5: Cloud Browser Automation Sessions (0004)
-- Non-destructive, idempotent migration. Enables RLS on all new tables.
-- Stores ONLY encrypted session URLs/metadata & audit events (NEVER cookies, OTPs, CAPTCHA answers, or passwords).

create table if not exists public.browser_sessions (
  id uuid primary key default gen_random_uuid(),
  session_id text unique not null,
  tracking_code text not null,
  order_id uuid references public.orders(id) on delete cascade,
  user_id uuid references public.users(id) on delete set null,
  scheme_id text not null references public.schemes(id),
  worker_session_id text,
  status text not null default 'STARTING'
    check (status in (
      'STARTING',
      'ACTIVE',
      'AWAITING_USER_ACTION',
      'PAUSED_FOR_OTP',
      'PAUSED_FOR_CAPTCHA',
      'APPROVED',
      'GUIDED_MANUAL',
      'CLOSED',
      'EXPIRED',
      'ERROR'
    )),
  execution_mode text not null default 'CLOUD_ASSISTED'
    check (execution_mode in ('CLOUD_ASSISTED', 'GUIDED_MANUAL')),
  current_url_encrypted text,
  last_title text not null default '',
  pending_action text,
  last_error text,
  expires_at timestamptz not null,
  last_activity_at timestamptz not null default now(),
  closed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_browser_sessions_tracking on public.browser_sessions(tracking_code, created_at desc);
create index if not exists idx_browser_sessions_user on public.browser_sessions(user_id, created_at desc);
create index if not exists idx_browser_sessions_status_exp on public.browser_sessions(status, expires_at);

-- Append-only session lifecycle audit events (NO OTPs, CAPTCHA text, cookies, or field values)
create table if not exists public.browser_session_events (
  id uuid primary key default gen_random_uuid(),
  browser_session_id uuid not null references public.browser_sessions(id) on delete cascade,
  session_id text not null,
  event_type text not null,
  summary text not null,
  meta_json jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists idx_browser_session_events_sid on public.browser_session_events(browser_session_id, created_at);

-- Enable RLS (backend uses service_role after strict JWT/order ownership checks)
alter table public.browser_sessions enable row level security;
alter table public.browser_session_events enable row level security;

drop policy if exists "deny_direct_browser_sessions" on public.browser_sessions;
create policy "deny_direct_browser_sessions" on public.browser_sessions for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_browser_session_events" on public.browser_session_events;
create policy "deny_direct_browser_session_events" on public.browser_session_events for all to anon, authenticated using (false) with check (false);
