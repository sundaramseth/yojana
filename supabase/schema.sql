-- Canonical Supabase schema entrypoint (idempotent, non-destructive).
-- Mirrors supabase/migrations/0001_baseline_schema.sql.
-- Run this in the Supabase SQL Editor for fresh or existing deployments.
-- For versioned upgrades, run files in supabase/migrations/ in numeric order.

create extension if not exists "pgcrypto";

create table if not exists public.schemes (
  id text primary key,
  state_code text not null check (state_code in ('UP', 'MP', 'ALL')),
  category text not null,
  name_en text not null,
  name_hi text not null,
  benefit_en text not null,
  benefit_hi text not null,
  description_en text not null,
  description_hi text not null,
  official_url text not null,
  eligibility_rules jsonb not null default '{}'::jsonb,
  eligibility_text_hi text not null,
  eligibility_text_en text not null,
  required_documents jsonb not null default '[]'::jsonb,
  self_fill_steps_hi jsonb not null default '[]'::jsonb,
  agent_fee_inr integer not null default 50 check (agent_fee_inr >= 0),
  automation_policy text not null default 'GUIDED_MANUAL_ONLY'
    check (automation_policy in ('PERMITTED_ASSISTED', 'GUIDED_MANUAL_ONLY', 'BLOCKED')),
  is_active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.schemes add column if not exists automation_policy text not null default 'GUIDED_MANUAL_ONLY';
alter table public.schemes add column if not exists updated_at timestamptz not null default now();

create table if not exists public.users (
  id uuid primary key default gen_random_uuid(),
  phone text unique not null,
  name text not null,
  pin_hash text not null,
  state_code text not null default 'UP' check (state_code in ('UP', 'MP', 'ALL')),
  district text,
  age integer check (age is null or (age >= 0 and age <= 120)),
  gender text not null default 'all' check (gender in ('male', 'female', 'other', 'all')),
  occupation text default 'all',
  annual_income_inr integer check (annual_income_inr is null or annual_income_inr >= 0),
  preferred_language text not null default 'hi' check (preferred_language in ('hi', 'en')),
  failed_login_attempts integer not null default 0,
  locked_until timestamptz,
  token_version integer not null default 1,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.users add column if not exists failed_login_attempts integer not null default 0;
alter table public.users add column if not exists locked_until timestamptz;
alter table public.users add column if not exists token_version integer not null default 1;
create index if not exists idx_users_phone on public.users(phone);

create table if not exists public.agents (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  phone text unique not null,
  password_hash text not null,
  role text not null default 'agent' check (role in ('admin', 'agent')),
  state_scope text not null default 'ALL' check (state_scope in ('UP', 'MP', 'ALL')),
  is_active boolean not null default true,
  token_version integer not null default 1,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.agents add column if not exists token_version integer not null default 1;
alter table public.agents add column if not exists updated_at timestamptz not null default now();
create index if not exists idx_agents_phone on public.agents(phone);

create table if not exists public.orders (
  id uuid primary key default gen_random_uuid(),
  tracking_code text unique not null,
  scheme_id text not null references public.schemes(id),
  user_id uuid references public.users(id) on delete set null,
  citizen_name text not null,
  citizen_phone text not null,
  state_code text not null default 'UP' check (state_code in ('UP', 'MP', 'ALL')),
  district text,
  mode text not null check (mode in ('SELF_FREE', 'AGENT_PAID')),
  application_channel text not null default 'GUIDED_MANUAL'
    check (application_channel in ('GUIDED_MANUAL', 'CLOUD_ASSISTED')),
  fee_inr integer not null default 0 check (fee_inr >= 0),
  payment_status text not null default 'NOT_REQUIRED'
    check (payment_status in ('NOT_REQUIRED', 'PENDING', 'VERIFICATION_PENDING', 'PAID', 'FAILED', 'REFUNDED')),
  upi_utr text,
  status text not null default 'SUBMITTED'
    check (status in ('SUBMITTED', 'DOCS_CHECKED', 'FILLING', 'OTP_REQUIRED', 'COMPLETED', 'REJECTED')),
  assigned_agent_id uuid references public.agents(id) on delete set null,
  notes_hi text,
  dpdp_consent boolean not null default false,
  portal_reference_no text,
  expires_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.orders add column if not exists user_id uuid references public.users(id) on delete set null;
alter table public.orders add column if not exists application_channel text not null default 'GUIDED_MANUAL';
alter table public.orders add column if not exists portal_reference_no text;
alter table public.orders drop constraint if exists orders_payment_status_check;
alter table public.orders
  add constraint orders_payment_status_check
  check (payment_status in ('NOT_REQUIRED', 'PENDING', 'VERIFICATION_PENDING', 'PAID', 'FAILED', 'REFUNDED'));

create unique index if not exists idx_orders_unique_upi_utr on public.orders(upi_utr) where upi_utr is not null;
create index if not exists idx_orders_user_id on public.orders(user_id);
create index if not exists idx_orders_phone on public.orders(citizen_phone);
create index if not exists idx_orders_status_state on public.orders(status, state_code);

create table if not exists public.order_logs (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references public.orders(id) on delete cascade,
  status text not null,
  message_hi text not null,
  created_at timestamptz not null default now()
);

create index if not exists idx_order_logs_order on public.order_logs(order_id, created_at);

create table if not exists public.documents (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references public.orders(id) on delete cascade,
  doc_type text not null,
  filename text not null,
  content_type text not null default 'application/octet-stream',
  storage_bucket text not null default 'citizen-docs',
  storage_path text not null,
  is_encrypted boolean not null default false,
  is_receipt boolean not null default false,
  expires_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.documents add column if not exists content_type text not null default 'application/octet-stream';
alter table public.documents add column if not exists is_encrypted boolean not null default false;
create index if not exists idx_documents_order on public.documents(order_id);
create index if not exists idx_documents_expiry on public.documents(expires_at) where is_receipt = false and expires_at is not null;

create table if not exists public.user_documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  doc_type text not null,
  filename text not null,
  content_type text not null default 'application/octet-stream',
  storage_bucket text not null default 'citizen-docs',
  storage_path text not null,
  file_size_kb integer not null default 0,
  is_encrypted boolean not null default false,
  expires_at timestamptz,
  created_at timestamptz not null default now()
);

alter table public.user_documents add column if not exists is_encrypted boolean not null default false;
alter table public.user_documents add column if not exists expires_at timestamptz;
create index if not exists idx_user_documents_user on public.user_documents(user_id);
create index if not exists idx_user_documents_expiry on public.user_documents(expires_at) where expires_at is not null;

create table if not exists public.payment_transactions (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references public.orders(id) on delete cascade,
  tracking_code text not null,
  provider text not null default 'razorpay' check (provider in ('razorpay', 'upi_manual')),
  provider_order_id text unique,
  provider_payment_id text unique,
  amount_paise integer not null check (amount_paise >= 0),
  currency text not null default 'INR',
  status text not null default 'CREATED'
    check (status in ('CREATED', 'PENDING_VERIFICATION', 'PAID', 'FAILED', 'REFUNDED')),
  raw_meta jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_payment_tx_order on public.payment_transactions(order_id);
create index if not exists idx_payment_tx_tracking on public.payment_transactions(tracking_code);

create table if not exists public.razorpay_webhook_events (
  event_id text primary key,
  event_type text not null,
  processed_at timestamptz not null default now()
);

create table if not exists public.consent_records (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references public.users(id) on delete set null,
  tracking_code text,
  purpose text not null check (purpose in ('APPLICATION_STORAGE', 'VAULT_STORAGE', 'AI_DOCUMENT_CHECK', 'AI_OCR', 'BROWSER_AUTOMATION')),
  policy_version text not null default 'v1.0',
  granted boolean not null,
  ip_hash text,
  created_at timestamptz not null default now()
);

create index if not exists idx_consent_user on public.consent_records(user_id, purpose);
create index if not exists idx_consent_tracking on public.consent_records(tracking_code);

create table if not exists public.audit_logs (
  id uuid primary key default gen_random_uuid(),
  actor_type text not null,
  actor_id text,
  action text not null,
  target_id text,
  details jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);

create index if not exists idx_audit_logs_created on public.audit_logs(created_at desc);

-- Enable RLS across all tables (service_role bypasses RLS in FastAPI backend)
alter table public.schemes enable row level security;
alter table public.users enable row level security;
alter table public.agents enable row level security;
alter table public.orders enable row level security;
alter table public.order_logs enable row level security;
alter table public.documents enable row level security;
alter table public.user_documents enable row level security;
alter table public.payment_transactions enable row level security;
alter table public.razorpay_webhook_events enable row level security;
alter table public.consent_records enable row level security;
alter table public.audit_logs enable row level security;

drop policy if exists "public_read_active_schemes" on public.schemes;
create policy "public_read_active_schemes" on public.schemes for select to anon, authenticated using (is_active = true);

drop policy if exists "deny_direct_users" on public.users;
create policy "deny_direct_users" on public.users for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_agents" on public.agents;
create policy "deny_direct_agents" on public.agents for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_orders" on public.orders;
create policy "deny_direct_orders" on public.orders for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_order_logs" on public.order_logs;
create policy "deny_direct_order_logs" on public.order_logs for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_documents" on public.documents;
create policy "deny_direct_documents" on public.documents for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_user_documents" on public.user_documents;
create policy "deny_direct_user_documents" on public.user_documents for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_payment_transactions" on public.payment_transactions;
create policy "deny_direct_payment_transactions" on public.payment_transactions for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_webhook_events" on public.razorpay_webhook_events;
create policy "deny_direct_webhook_events" on public.razorpay_webhook_events for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_consent_records" on public.consent_records;
create policy "deny_direct_consent_records" on public.consent_records for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_audit_logs" on public.audit_logs;
create policy "deny_direct_audit_logs" on public.audit_logs for all to anon, authenticated using (false) with check (false);

-- ============================================================================
-- PHASE 3: DOCUMENT INTELLIGENCE & ENHANCED VAULT (mirrors 0002_document_intelligence.sql)
-- ============================================================================
alter table public.user_documents add column if not exists category text not null default 'other';
alter table public.user_documents add column if not exists sha256_hash text;
alter table public.user_documents add column if not exists upload_status text not null default 'READY';
alter table public.user_documents add column if not exists retention_days integer not null default 180;
alter table public.user_documents add column if not exists ocr_consent boolean not null default false;
alter table public.user_documents add column if not exists updated_at timestamptz not null default now();

create index if not exists idx_user_documents_user_hash
  on public.user_documents(user_id, sha256_hash) where sha256_hash is not null;
create index if not exists idx_user_documents_user_category
  on public.user_documents(user_id, category);

create table if not exists public.document_extractions (
  id uuid primary key default gen_random_uuid(),
  document_id uuid not null references public.user_documents(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  engine text not null default 'tesseract_local',
  status text not null default 'PENDING_REVIEW'
    check (status in ('PENDING_REVIEW', 'PARTIALLY_CONFIRMED', 'CONFIRMED', 'FAILED', 'NOT_APPLICABLE')),
  overall_confidence real not null default 0.0,
  warnings_json jsonb not null default '[]'::jsonb,
  extracted_at timestamptz not null default now(),
  confirmed_at timestamptz,
  updated_at timestamptz not null default now()
);
create index if not exists idx_doc_extractions_doc on public.document_extractions(document_id, extracted_at desc);

create table if not exists public.document_extracted_fields (
  id uuid primary key default gen_random_uuid(),
  extraction_id uuid not null references public.document_extractions(id) on delete cascade,
  document_id uuid not null references public.user_documents(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  field_name text not null,
  value_encrypted text,
  masked_value text,
  is_sensitive boolean not null default false,
  confidence real not null default 0.0,
  verification_status text not null default 'UNVERIFIED'
    check (verification_status in ('UNVERIFIED', 'USER_CONFIRMED', 'USER_CORRECTED')),
  needs_review boolean not null default true,
  corrected_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (extraction_id, field_name)
);
create index if not exists idx_extracted_fields_doc on public.document_extracted_fields(document_id);
create index if not exists idx_extracted_fields_user_verified
  on public.document_extracted_fields(user_id, verification_status, field_name);

create table if not exists public.field_correction_history (
  id uuid primary key default gen_random_uuid(),
  field_id uuid not null references public.document_extracted_fields(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  field_name text not null,
  previous_masked text,
  new_masked text,
  previous_encrypted text,
  new_encrypted text,
  changed_at timestamptz not null default now()
);
create index if not exists idx_field_corrections_field on public.field_correction_history(field_id, changed_at desc);

alter table public.document_extractions enable row level security;
alter table public.document_extracted_fields enable row level security;
alter table public.field_correction_history enable row level security;

drop policy if exists "deny_direct_document_extractions" on public.document_extractions;
create policy "deny_direct_document_extractions" on public.document_extractions for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_document_extracted_fields" on public.document_extracted_fields;
create policy "deny_direct_document_extracted_fields" on public.document_extracted_fields for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_field_correction_history" on public.field_correction_history;
create policy "deny_direct_field_correction_history" on public.field_correction_history for all to anon, authenticated using (false) with check (false);

-- ============================================================================
-- PHASE 4: AI AGENT SYSTEM & ORCHESTRATION (mirrors 0003_ai_agents_and_orchestration.sql)
-- ============================================================================
alter table public.schemes add column if not exists application_url text;
alter table public.schemes add column if not exists application_start_date text;
alter table public.schemes add column if not exists application_end_date text;
alter table public.schemes add column if not exists last_verified_at timestamptz;
alter table public.schemes add column if not exists publication_status text not null default 'VERIFIED';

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

-- ============================================================================
-- PHASE 5: CLOUD BROWSER AUTOMATION SESSIONS (mirrored from 0004)
-- ============================================================================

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

alter table public.browser_sessions enable row level security;
alter table public.browser_session_events enable row level security;

drop policy if exists "deny_direct_browser_sessions" on public.browser_sessions;
create policy "deny_direct_browser_sessions" on public.browser_sessions for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_browser_session_events" on public.browser_session_events;
create policy "deny_direct_browser_session_events" on public.browser_session_events for all to anon, authenticated using (false) with check (false);

-- ============================================================================
-- PHASE 7: PAYMENTS, REFUNDS, WORKFLOW TRACKING, SUPPORT & ADMIN CONFIG (0005)
-- ============================================================================

alter table public.orders
  add column if not exists workflow_status text not null default 'DRAFT';
alter table public.orders
  add column if not exists refund_status text not null default 'NONE';
alter table public.orders
  add column if not exists portal_confirmed boolean not null default false;

alter table public.orders drop constraint if exists orders_workflow_status_check;
alter table public.orders
  add constraint orders_workflow_status_check
  check (workflow_status in (
    'DRAFT',
    'DOCUMENTS_PENDING',
    'ELIGIBILITY_REVIEW',
    'READY_FOR_APPLICATION',
    'PAYMENT_PENDING',
    'PAYMENT_SUCCESSFUL',
    'BROWSER_SESSION_ACTIVE',
    'FORM_FILLING',
    'USER_REVIEW_REQUIRED',
    'SUBMITTED',
    'SUBMISSION_FAILED',
    'MANUAL_ASSISTANCE_REQUIRED'
  ));

alter table public.orders drop constraint if exists orders_refund_status_check;
alter table public.orders
  add constraint orders_refund_status_check
  check (refund_status in ('NONE', 'REQUESTED', 'REFUNDED', 'FAILED'));

create table if not exists public.payment_refunds (
  id uuid primary key default gen_random_uuid(),
  transaction_id uuid references public.payment_transactions(id) on delete set null,
  order_id uuid not null references public.orders(id) on delete cascade,
  tracking_code text not null,
  provider_refund_id text unique,
  amount_paise integer not null check (amount_paise > 0),
  currency text not null default 'INR',
  status text not null default 'REQUESTED'
    check (status in ('REQUESTED', 'PROCESSED', 'FAILED')),
  reason text not null default '',
  requested_by text,
  processed_by text,
  admin_note text,
  processed_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists idx_refunds_tracking on public.payment_refunds(tracking_code, created_at desc);

create table if not exists public.support_requests (
  id uuid primary key default gen_random_uuid(),
  tracking_code text,
  user_id uuid references public.users(id) on delete set null,
  citizen_name text not null,
  citizen_phone text not null,
  category text not null default 'OTHER'
    check (category in ('PAYMENT', 'APPLICATION', 'DOCUMENT', 'PORTAL', 'OTHER')),
  subject text not null,
  message text not null,
  status text not null default 'OPEN'
    check (status in ('OPEN', 'IN_PROGRESS', 'RESOLVED', 'CLOSED')),
  admin_note text,
  resolved_by text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index if not exists idx_support_status on public.support_requests(status, created_at desc);

create table if not exists public.portal_runtime_configs (
  portal_id text primary key,
  automation_policy text not null default 'GUIDED_MANUAL_ONLY'
    check (automation_policy in ('MOCK_TEST_PERMITTED', 'GUIDED_MANUAL_ONLY', 'PERMITTED_ASSISTED', 'BLOCKED')),
  enabled boolean not null default true,
  notes text,
  updated_by text,
  updated_at timestamptz not null default now()
);

alter table public.payment_refunds enable row level security;
alter table public.support_requests enable row level security;
alter table public.portal_runtime_configs enable row level security;

drop policy if exists "deny_direct_payment_refunds" on public.payment_refunds;
create policy "deny_direct_payment_refunds" on public.payment_refunds for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_support_requests" on public.support_requests;
create policy "deny_direct_support_requests" on public.support_requests for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_portal_runtime_configs" on public.portal_runtime_configs;
create policy "deny_direct_portal_runtime_configs" on public.portal_runtime_configs for all to anon, authenticated using (false) with check (false);
