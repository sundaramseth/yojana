-- Yojana Sahayak — Supabase PostgreSQL Schema (Free Tier)
-- Run this in Supabase SQL Editor (https://supabase.com -> SQL Editor)

create extension if not exists "pgcrypto";

-- 1. Government Schemes (UP + Maharashtra MVP)
create table if not exists public.schemes (
    id text primary key,
    state text not null check (state in ('UP', 'MH', 'ALL')),
    title_hi text not null,
    title_en text not null,
    category text not null,
    short_desc_hi text not null,
    eligibility_hi text[] not null default '{}',
    required_docs_hi text[] not null default '{}',
    official_url text not null,
    self_guide_steps_hi text[] not null default '{}',
    agent_fee_inr integer not null default 50,
    min_age integer default 0,
    max_age integer default 120,
    max_annual_income integer,
    target_gender text default 'ALL',
    is_active boolean not null default true,
    created_at timestamptz not null default now()
);

-- 2. Citizens / Users
create table if not exists public.users (
    id uuid primary key default gen_random_uuid(),
    full_name text not null,
    phone text unique not null,
    state text not null check (state in ('UP', 'MH')),
    district text,
    preferred_language text not null default 'hi',
    dpdp_consent_given boolean not null default false,
    dpdp_consent_at timestamptz,
    created_at timestamptz not null default now()
);

-- 3. Cyber Cafe / Freelance Agents (Uber Model)
create table if not exists public.agents (
    id uuid primary key default gen_random_uuid(),
    full_name text not null,
    phone text unique not null,
    state text not null check (state in ('UP', 'MH')),
    city text,
    upi_id text,
    is_verified boolean not null default false,
    is_available boolean not null default true,
    completed_orders integer not null default 0,
    created_at timestamptz not null default now()
);

-- 4. Form Applications / Orders (Free Self-Fill or ₹50 Agent-Assisted)
create table if not exists public.applications (
    id uuid primary key default gen_random_uuid(),
    tracking_code text unique not null,
    scheme_id text not null references public.schemes(id),
    citizen_name text not null,
    citizen_phone text not null,
    state text not null check (state in ('UP', 'MH')),
    district text,
    mode text not null check (mode in ('SELF_FREE', 'AGENT_PAID')),
    fee_inr integer not null default 0,
    payment_status text not null default 'NOT_REQUIRED' check (payment_status in ('NOT_REQUIRED', 'PENDING', 'PAID', 'REFUNDED')),
    upi_utr text,
    status text not null default 'SUBMITTED' check (
        status in ('SUBMITTED', 'DOCS_CHECKED', 'FORM_IN_PROGRESS', 'OTP_REQUIRED', 'COMPLETED', 'REJECTED')
    ),
    assigned_agent_id uuid references public.agents(id),
    notes_hi text,
    dpdp_consent boolean not null default false,
    auto_delete_docs_at timestamptz,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

-- 5. Status Timeline Logs (for Live Status Tracker)
create table if not exists public.application_logs (
    id uuid primary key default gen_random_uuid(),
    application_id uuid not null references public.applications(id) on delete cascade,
    status text not null,
    message_hi text not null,
    created_at timestamptz not null default now()
);

create index if not exists idx_applications_tracking on public.applications(tracking_code);
create index if not exists idx_applications_status on public.applications(status);
create index if not exists idx_schemes_state on public.schemes(state);
