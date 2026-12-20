-- Yojana Sahayak — Baseline Idempotent Schema & RLS Migration (0001)
-- Safe to run on both a fresh Supabase PostgreSQL project and an existing MVP database.
-- Non-destructive: uses CREATE TABLE IF NOT EXISTS and ADD COLUMN IF NOT EXISTS.

create extension if not exists "pgcrypto";

-- ============================================================================
-- 1. SCHEMES CATALOG
-- ============================================================================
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

alter table public.schemes
  add column if not exists automation_policy text not null default 'GUIDED_MANUAL_ONLY';
alter table public.schemes
  add column if not exists updated_at timestamptz not null default now();

create index if not exists idx_schemes_state_active on public.schemes(state_code, is_active);
create index if not exists idx_schemes_category on public.schemes(category);

-- ============================================================================
-- 2. CITIZEN USERS
-- ============================================================================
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

alter table public.users
  add column if not exists failed_login_attempts integer not null default 0;
alter table public.users
  add column if not exists locked_until timestamptz;
alter table public.users
  add column if not exists token_version integer not null default 1;

create index if not exists idx_users_phone on public.users(phone);

-- ============================================================================
-- 3. OPS AGENTS & ADMINS
-- ============================================================================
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

alter table public.agents
  add column if not exists token_version integer not null default 1;
alter table public.agents
  add column if not exists updated_at timestamptz not null default now();

create index if not exists idx_agents_phone on public.agents(phone);

-- ============================================================================
-- 4. APPLICATION ORDERS
-- ============================================================================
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

alter table public.orders
  add column if not exists user_id uuid references public.users(id) on delete set null;
alter table public.orders
  add column if not exists application_channel text not null default 'GUIDED_MANUAL';
alter table public.orders
  add column if not exists portal_reference_no text;

-- Ensure payment_status check allows VERIFICATION_PENDING
alter table public.orders drop constraint if exists orders_payment_status_check;
alter table public.orders
  add constraint orders_payment_status_check
  check (payment_status in ('NOT_REQUIRED', 'PENDING', 'VERIFICATION_PENDING', 'PAID', 'FAILED', 'REFUNDED'));

-- Prevent duplicate UTR reuse across orders at the DB level
create unique index if not exists idx_orders_unique_upi_utr
  on public.orders(upi_utr)
  where upi_utr is not null;

create index if not exists idx_orders_user_id on public.orders(user_id);
create index if not exists idx_orders_phone on public.orders(citizen_phone);
create index if not exists idx_orders_status_state on public.orders(status, state_code);

-- ============================================================================
-- 5. ORDER TIMELINE LOGS
-- ============================================================================
create table if not exists public.order_logs (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references public.orders(id) on delete cascade,
  status text not null,
  message_hi text not null,
  created_at timestamptz not null default now()
);

create index if not exists idx_order_logs_order on public.order_logs(order_id, created_at);

-- ============================================================================
-- 6. APPLICATION DOCUMENTS & RECEIPTS
-- ============================================================================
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

alter table public.documents
  add column if not exists content_type text not null default 'application/octet-stream';
alter table public.documents
  add column if not exists is_encrypted boolean not null default false;

create index if not exists idx_documents_order on public.documents(order_id);
create index if not exists idx_documents_expiry on public.documents(expires_at) where is_receipt = false and expires_at is not null;

-- ============================================================================
-- 7. USER DOCUMENT VAULT
-- ============================================================================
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

alter table public.user_documents
  add column if not exists is_encrypted boolean not null default false;
alter table public.user_documents
  add column if not exists expires_at timestamptz;

create index if not exists idx_user_documents_user on public.user_documents(user_id);
create index if not exists idx_user_documents_expiry on public.user_documents(expires_at) where expires_at is not null;

-- ============================================================================
-- 8. PAYMENT TRANSACTIONS (RAZORPAY ORDER BINDING & REPLAY PROTECTION)
-- ============================================================================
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

-- ============================================================================
-- 9. DPDP CONSENT RECORDS (APPEND-ONLY AUDIT)
-- ============================================================================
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

-- ============================================================================
-- 10. SECURITY AUDIT LOGS
-- ============================================================================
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
create index if not exists idx_audit_logs_actor on public.audit_logs(actor_type, actor_id);

-- ============================================================================
-- 11. ROW LEVEL SECURITY (RLS) POLICIES
-- Architecture: All browser requests go through the FastAPI backend using
-- SUPABASE_SERVICE_KEY (which bypasses RLS safely on the server side after
-- strict JWT + ownership verification). Direct client access via anon/auth
-- keys is DENIED by default on all sensitive tables.
-- Only active public schemes may be read directly if anon access is ever used.
-- ============================================================================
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

-- Drop & recreate read-only policy for public active schemes (idempotent)
drop policy if exists "public_read_active_schemes" on public.schemes;
create policy "public_read_active_schemes"
  on public.schemes
  for select
  to anon, authenticated
  using (is_active = true);

-- Explicit deny-all policies for anon & authenticated on all PII/ops tables
-- (Backend service_role bypasses RLS; this documents & guarantees zero direct exposure.)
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
