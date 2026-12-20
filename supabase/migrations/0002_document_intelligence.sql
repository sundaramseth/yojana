-- Yojana Sahayak — Phase 3: Document Intelligence & Enhanced Vault (0002)
-- Non-destructive, idempotent migration. Enables RLS on all new tables.

-- Enhance existing user_documents table
alter table public.user_documents
  add column if not exists category text not null default 'other';
alter table public.user_documents
  add column if not exists sha256_hash text;
alter table public.user_documents
  add column if not exists upload_status text not null default 'READY';
alter table public.user_documents
  add column if not exists retention_days integer not null default 180;
alter table public.user_documents
  add column if not exists ocr_consent boolean not null default false;
alter table public.user_documents
  add column if not exists updated_at timestamptz not null default now();

create index if not exists idx_user_documents_user_hash
  on public.user_documents(user_id, sha256_hash)
  where sha256_hash is not null;

create index if not exists idx_user_documents_user_category
  on public.user_documents(user_id, category);

-- Normalized extraction metadata (one latest extraction record per run/document)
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
create index if not exists idx_doc_extractions_user on public.document_extractions(user_id);

-- Field-level extracted data with provenance, encryption & verification status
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

-- Immutable user correction history (masked values + encrypted audit snapshot)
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
create index if not exists idx_field_corrections_user on public.field_correction_history(user_id);

-- Enable Row Level Security (backend uses service_role after strict JWT + ownership check)
alter table public.document_extractions enable row level security;
alter table public.document_extracted_fields enable row level security;
alter table public.field_correction_history enable row level security;

drop policy if exists "deny_direct_document_extractions" on public.document_extractions;
create policy "deny_direct_document_extractions"
  on public.document_extractions for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_document_extracted_fields" on public.document_extracted_fields;
create policy "deny_direct_document_extracted_fields"
  on public.document_extracted_fields for all to anon, authenticated using (false) with check (false);

drop policy if exists "deny_direct_field_correction_history" on public.field_correction_history;
create policy "deny_direct_field_correction_history"
  on public.field_correction_history for all to anon, authenticated using (false) with check (false);
