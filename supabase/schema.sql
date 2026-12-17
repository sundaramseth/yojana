-- Run this in Supabase SQL Editor (safe to re-run, preserves existing data)
create extension if not exists "pgcrypto";

create table if not exists public.users (
  id uuid primary key default gen_random_uuid(),
  phone text unique not null,
  name text not null,
  pin_hash text not null,
  state_code text not null default 'UP',
  district text,
  age integer,
  gender text not null default 'all',
  occupation text default 'all',
  annual_income_inr integer,
  preferred_language text not null default 'hi',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists idx_users_phone on public.users(phone);

create table if not exists public.user_documents (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  doc_type text not null,
  filename text not null,
  content_type text not null default 'application/octet-stream',
  storage_bucket text not null default 'citizen-docs',
  storage_path text not null,
  file_size_kb integer not null default 0,
  created_at timestamptz not null default now()
);

create index if not exists idx_user_documents_user on public.user_documents(user_id);

alter table public.orders
  add column if not exists user_id uuid references public.users(id);

-- Fix orders_payment_status_check to allow 'VERIFICATION_PENDING' for submitted UPI UTRs
alter table public.orders
  drop constraint if exists orders_payment_status_check;

alter table public.orders
  add constraint orders_payment_status_check
  check (payment_status in ('NOT_REQUIRED', 'PENDING', 'VERIFICATION_PENDING', 'PAID', 'FAILED', 'REFUNDED'));
