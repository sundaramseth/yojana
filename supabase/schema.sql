-- Yojana Sahayak — Production Supabase PostgreSQL Schema (End-User Profile + AI Assistant)
-- Safe to run multiple times (idempotent) in Supabase SQL Editor.

create extension if not exists "pgcrypto";

-- 1. Government Schemes (UP + MP + Central MVP - 20 Schemes)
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
    agent_fee_inr integer not null default 50,
    is_active boolean not null default true,
    created_at timestamptz not null default now()
);

-- 2. Citizen User Profiles (Zero-SMS Phone + PIN Auth)
create table if not exists public.users (
    id uuid primary key default gen_random_uuid(),
    phone text unique not null,
    name text not null,
    pin_hash text not null,
    state_code text not null default 'UP' check (state_code in ('UP', 'MP')),
    district text,
    age integer,
    gender text not null default 'all',
    occupation text default 'all',
    annual_income_inr integer,
    preferred_language text not null default 'hi',
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

-- 3. Background Admin / Ops Agents (hidden from citizen UI)
create table if not exists public.agents (
    id uuid primary key default gen_random_uuid(),
    name text not null,
    phone text unique not null,
    password_hash text not null,
    role text not null check (role in ('admin', 'agent')),
    state_scope text not null default 'ALL' check (state_scope in ('UP', 'MP', 'ALL')),
    is_active boolean not null default true,
    created_at timestamptz not null default now()
);

-- 4. Orders / Applications (Manual ₹0 Self-Fill or ₹50 AI-Assisted)
create table if not exists public.orders (
    id uuid primary key default gen_random_uuid(),
    tracking_code text unique not null,
    scheme_id text not null references public.schemes(id),
    user_id uuid references public.users(id),
    citizen_name text not null,
    citizen_phone text not null,
    state_code text not null check (state_code in ('UP', 'MP', 'ALL')),
    district text,
    mode text not null check (mode in ('SELF_FREE', 'AGENT_PAID')),
    fee_inr integer not null default 0,
    payment_status text not null default 'NOT_REQUIRED' check (payment_status in ('NOT_REQUIRED', 'PENDING', 'PAID', 'REFUNDED')),
    upi_utr text,
    status text not null default 'SUBMITTED' check (
        status in ('SUBMITTED', 'DOCS_CHECKED', 'FILLING', 'OTP_REQUIRED', 'COMPLETED', 'REJECTED')
    ),
    assigned_agent_id uuid references public.agents(id),
    notes_hi text,
    dpdp_consent boolean not null default false,
    expires_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

-- Safe upgrade if orders table already exists without user_id
alter table public.orders add column if not exists user_id uuid references public.users(id);

-- 5. Status Timeline Logs
create table if not exists public.order_logs (
    id uuid primary key default gen_random_uuid(),
    order_id uuid not null references public.orders(id) on delete cascade,
    status text not null,
    message_hi text not null,
    created_at timestamptz not null default now()
);

-- 6. Uploaded Documents & Official Receipts (Supabase Storage Private Buckets)
create table if not exists public.documents (
    id uuid primary key default gen_random_uuid(),
    order_id uuid not null references public.orders(id) on delete cascade,
    doc_type text not null,
    filename text not null,
    storage_bucket text not null check (storage_bucket in ('citizen-docs', 'official-receipts')),
    storage_path text not null,
    is_receipt boolean not null default false,
    expires_at timestamptz,
    created_at timestamptz not null default now()
);

-- 7. Security & Compliance Audit Logs
create table if not exists public.audit_logs (
    id uuid primary key default gen_random_uuid(),
    actor_type text not null,
    actor_id text,
    action text not null,
    target_id text,
    details jsonb default '{}'::jsonb,
    created_at timestamptz not null default now()
);

create index if not exists idx_schemes_state on public.schemes(state_code);
create index if not exists idx_schemes_category on public.schemes(category);
create index if not exists idx_users_phone on public.users(phone);
create index if not exists idx_orders_tracking on public.orders(tracking_code);
create index if not exists idx_orders_phone on public.orders(citizen_phone);
create index if not exists idx_orders_status on public.orders(status);
create index if not exists idx_documents_expires on public.documents(expires_at);
