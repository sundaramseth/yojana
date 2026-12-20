-- Yojana Sahayak — Phase 4: AI Agent System & Orchestration (0003)
-- Non-destructive, idempotent migration. Enables RLS on all new tables.

-- Enhance schemes with verification & publication lifecycle metadata
alter table public.schemes
  add column if not exists application_url text;
alter table public.schemes
  add column if not exists application_start_date text;
alter table public.schemes
  add column if not exists application_end_date text;
alter table public.schemes
  add column if not exists last_verified_at timestamptz;
alter table public.schemes
  add column if not exists publication_status text not null default 'VERIFIED';

-- Staging review table for AI-discovered / unverified schemes (never auto-published)
create table if not exists public.scheme_reviews (
  id uuid primary key default gen_random_uuid(),
  scheme_slug text not null,
  official_url text not null,
  payload_json jsonb not null,
  source_note text,
  status text not null default 'PENDING_REVIEW'
    check (status in ('PENDING_REVIEW', 'APPROVED', 'REJECTED')),
  reviewed_by text,
  review_note text,
  created_at timestamptz not null default now(),
  reviewed_at timestamptz
);

create index if not exists idx_scheme_reviews_status on public.scheme_reviews(status, created_at desc);

-- AI usage & cost-control telemetry (NO prompts, NO raw documents, NO PII stored)
create table if not exists public.ai_usage_logs (
  id uuid primary key default gen_random_uuid(),
  agent_name text not null,
  operation text not null,
  model text not null,
  cache_hit boolean not null default false,
  prompt_tokens integer not null default 0,
  output_tokens integer not null default 0,
  latency_ms integer not null default 0,
  status text not null default 'OK',
  created_at timestamptz not null default now()
);

create index if not exists idx_ai_usage_created on public.ai_usage_logs(created_at desc);
create index if not exists idx_ai_usage_agent on public.ai_usage_logs(agent_name, created_at desc);

-- Persistent Application Orchestrator workflow runs
create table if not exists public.agent_workflow_runs (
  id uuid primary key default gen_random_uuid(),
  tracking_code text unique not null,
  order_id uuid references public.orders(id) on delete cascade,
  user_id uuid references public.users(id) on delete set null,
  scheme_id text not null references public.schemes(id),
  state text not null default 'DRAFT',
  execution_mode text not null default 'GUIDED_MANUAL'
    check (execution_mode in ('CLOUD_ASSISTED', 'GUIDED_MANUAL')),
  snapshot_hash text,
  context_json jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_workflow_user on public.agent_workflow_runs(user_id);
create index if not exists idx_workflow_state on public.agent_workflow_runs(state);

-- Append-only workflow transition & agent audit events
create table if not exists public.agent_workflow_events (
  id uuid primary key default gen_random_uuid(),
  workflow_id uuid not null references public.agent_workflow_runs(id) on delete cascade,
  tracking_code text not null,
  from_state text,
  to_state text not null,
  agent_name text not null,
  summary text not null,
  meta_json jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists idx_workflow_events_wf on public.agent_workflow_events(workflow_id, created_at);

-- Explicit pre-submission user approval bound to exact verified snapshot hash
create table if not exists public.application_approvals (
  id uuid primary key default gen_random_uuid(),
  workflow_id uuid not null references public.agent_workflow_runs(id) on delete cascade,
  tracking_code text not null,
  user_id uuid references public.users(id) on delete set null,
  snapshot_hash text not null,
  approved_fields_count integer not null default 0,
  statement_accepted boolean not null default false,
  ip_hash text,
  approved_at timestamptz not null default now()
);

create index if not exists idx_approvals_tracking on public.application_approvals(tracking_code, approved_at desc);

-- Enable RLS across all new Phase 4 tables (backend uses service_role after JWT + ownership verification)
alter table public.scheme_reviews enable row level security;
alter table public.ai_usage_logs enable row level security;
alter table public.agent_workflow_runs enable row level security;
alter table public.agent_workflow_events enable row level security;
alter table public.application_approvals enable row level security;

drop policy if exists "deny_direct_scheme_reviews" on public.scheme_reviews;
create policy "deny_direct_scheme_reviews" on public.scheme_reviews for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_ai_usage_logs" on public.ai_usage_logs;
create policy "deny_direct_ai_usage_logs" on public.ai_usage_logs for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_agent_workflow_runs" on public.agent_workflow_runs;
create policy "deny_direct_agent_workflow_runs" on public.agent_workflow_runs for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_agent_workflow_events" on public.agent_workflow_events;
create policy "deny_direct_agent_workflow_events" on public.agent_workflow_events for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_application_approvals" on public.application_approvals;
create policy "deny_direct_application_approvals" on public.application_approvals for all to anon, authenticated using (false) with check (false);
