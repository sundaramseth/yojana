-- Yojana Sahayak — Phase 7: Payments, Refunds, Workflow Tracking, Support & Admin Config (0005)
-- Non-destructive, idempotent migration. Enables RLS on all new tables.

-- Add granular Phase 7 workflow & refund status columns on orders (keeps existing `status` intact)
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

-- Refund tracking table (linked to payment_transactions & orders)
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
create index if not exists idx_refunds_status on public.payment_refunds(status);

-- Citizen support requests table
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
create index if not exists idx_support_user on public.support_requests(user_id, created_at desc);

-- Admin-managed portal runtime configuration overrides
create table if not exists public.portal_runtime_configs (
  portal_id text primary key,
  automation_policy text not null default 'GUIDED_MANUAL_ONLY'
    check (automation_policy in ('MOCK_TEST_PERMITTED', 'GUIDED_MANUAL_ONLY', 'PERMITTED_ASSISTED', 'BLOCKED')),
  enabled boolean not null default true,
  notes text,
  updated_by text,
  updated_at timestamptz not null default now()
);

-- Enable RLS across all new Phase 7 tables
alter table public.payment_refunds enable row level security;
alter table public.support_requests enable row level security;
alter table public.portal_runtime_configs enable row level security;

drop policy if exists "deny_direct_payment_refunds" on public.payment_refunds;
create policy "deny_direct_payment_refunds" on public.payment_refunds for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_support_requests" on public.support_requests;
create policy "deny_direct_support_requests" on public.support_requests for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_portal_runtime_configs" on public.portal_runtime_configs;
create policy "deny_direct_portal_runtime_configs" on public.portal_runtime_configs for all to anon, authenticated using (false) with check (false);
