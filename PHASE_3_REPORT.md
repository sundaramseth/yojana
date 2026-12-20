# PHASE 3 REPORT — Document Intelligence & Secure Document Vault

**Repository:** `/home/antigravity/yojana`  
**Completion Date:** December 20, 2026  
**Status:** Complete — **Stopped before Phase 4 (AI Agent Orchestration) as requested.**

---

## 1. Deliverables Summary

| Deliverable | Path(s) | Status |
|---|---|---|
| **Database Migration & RLS** | `supabase/migrations/0002_document_intelligence.sql`, synced `supabase/schema.sql` | Complete (14/14 tables with RLS) |
| **Document Category Catalog (11 categories)** | `backend/app/services/doc_catalog.py` | Complete |
| **PII Masking & Verhoeff Validator** | `backend/app/services/pii_masking.py`, `backend/app/encryption.py` (`encrypt_text` / `decrypt_text`) | Complete |
| **Extensible Local OCR Pipeline** | `backend/app/services/ocr_pipeline.py`, `backend/app/services/field_extractor.py`, `backend/Dockerfile` | Complete (Tesseract 5.3.4 `eng+hin` + `pypdf`) |
| **Vault & Extraction DB Service** | `backend/app/services/vault_db.py`, cascade cleanup in `backend/app/db.py` | Complete |
| **Vault & Extraction API Router** | `backend/app/routers/vault.py`, `backend/app/models.py`, `backend/app/schemas/__init__.py` | Complete |
| **Frontend Document Vault & Review UI** | `web/src/components/DocumentVault.jsx`, `web/src/components/DocumentExtractionModal.jsx`, integrated in `UserProfile.jsx` & `ApplyWizardModal.jsx`, updated `web/src/api.js` | Complete |
| **Automated Tests** | `backend/tests/test_document_intelligence.py`, `backend/tests/test_api.py` | **17/17 Passed** |

---

## 2. Supported Document Categories (11 Canonical Groups)

Exposed via `GET /api/vault/categories` (bilingual Hindi/English metadata, OCR support flag, sensitivity flag, default retention):

1. `aadhaar_card` *(subtypes: `aadhaar_card`, `aadhaar_front`, `aadhaar_back`)*
2. `pan_card`
3. `income_certificate`
4. `caste_certificate`
5. `domicile_certificate`
6. `ration_card` *(subtypes: `ration_card`, `samagra_id`)*
7. `bank_passbook`
8. `passport_photo` *(OCR not applicable)*
9. `signature` *(OCR not applicable)*
10. `educational_certificate` *(subtypes: `educational_certificate`, `previous_marksheet`)*
11. `other` *(subtypes: `other`, `birth_certificate`, `marriage_card`, `land_khatauni`, `age_proof`)*

---

## 3. OCR & Structured Extraction Pipeline

Built with a provider protocol (`OcrProvider`) in `backend/app/services/ocr_pipeline.py` so additional engines can be plugged in cleanly later:

- **`PdfTextProvider` (`pypdf`):** Extracts embedded text locally from digital government e-certificates (up to 5 pages). Cleanly warns when a PDF is scanned/image-only.
- **`TesseractOcrProvider` (`pytesseract` + `Pillow`):** Preprocesses images locally (EXIF transpose, grayscale, upscaling `<1200px` scans, autocontrast, sharpening) and extracts text + per-word confidence scores.
  - **Key Accuracy Finding During Testing:** Using `hin+eng` caused Tesseract 5 to bias digits toward Devanagari glyphs (`15/08/1992` → `5/08/992`, `226001` → `226004`, `SBIN0001234` → `58॥00004 234`). Switching priority to **`eng+hin`** restored clean alphanumeric accuracy (`0.92–0.95` confidence on synthetic cards).
  - **RBI IFSC Normalization:** Added fallback normalization for classic `O` → `0` OCR confusion at the mandatory 5th character position of labeled IFSC codes, automatically flagging the field `needs_review=True`.
- **Normalized Fields Extracted (`field_extractor.py`):** Only fields actually present in the document are emitted (never fabricated):
  `full_name`, `date_of_birth`, `gender`, `address`, `state` (EN/HI alias support), `district`, `pin_code`, `certificate_number`, `issue_date`, `expiry_date`, `annual_income_inr`, `caste_category`, `ration_card_number`, `ifsc_code`, `aadhaar_masked`, `pan_masked`, `account_masked`.
- **Graceful Handling:** Non-text categories (`passport_photo`, `signature`) return `status="NOT_APPLICABLE"`. Missing Tesseract binaries return structured warnings without crashing.

---

## 4. Database Model & Field-Level Provenance

Migration **`supabase/migrations/0002_document_intelligence.sql`** (non-destructive & idempotent; mirrored in `supabase/schema.sql` and SQLite `vault_db.init_vault_intelligence_schema()`):

- Enhanced `public.user_documents` with: `category`, `sha256_hash` (per-user duplicate index), `upload_status`, `retention_days`, `ocr_consent`, `updated_at`.
- **`public.document_extractions`:** `id`, `document_id`, `user_id`, `engine`, `status` (`PENDING_REVIEW`, `PARTIALLY_CONFIRMED`, `CONFIRMED`, `FAILED`, `NOT_APPLICABLE`), `overall_confidence`, `warnings_json`, `extracted_at`, `confirmed_at`.
- **`public.document_extracted_fields`:** `extraction_id`, `document_id` (source provenance), `user_id`, `field_name`, `value_encrypted` (AES-256-GCM via `YSSTR1:`), `masked_value`, `is_sensitive`, `confidence`, `verification_status` (`UNVERIFIED`, `USER_CONFIRMED`, `USER_CORRECTED`), `needs_review`, `corrected_at`.
- **`public.field_correction_history`:** Immutable audit of edits (`previous_masked`, `new_masked`, `previous_encrypted`, `new_encrypted`, `changed_at`).
- **RLS:** Enabled on all 3 new tables with explicit deny-all policies for `anon`/`authenticated`. Total RLS coverage: **14/14 tables**.

---

## 5. Privacy & Security Controls Implemented

- **Local-First OCR:** Complete identity documents are **never** sent to Gemini by default.
- **Explicit Consent Gate:** Uploading with `ocr_consent=false` skips extraction; calling `POST /api/users/me/vault/{doc_id}/extract` without consent returns `400`. Consent grants are appended to `consent_records` (`purpose='AI_OCR'`).
- **Aadhaar / PAN / Bank Account Masking:**
  - Verhoeff checksum validator for Aadhaar (`is_valid_aadhaar_verhoeff`).
  - Aadhaar is masked **immediately** to `XXXX-XXXX-1234` and the raw 12-digit number is **never** stored in the database, returned in API responses, or logged.
  - PAN (`XXXXXX234F`) and bank account numbers (`XXXXXXXXXX1234`) are encrypted at rest (`AES-256-GCM` when `ENCRYPTION_KEY` is configured) and returned **masked** in all API & UI responses.
- **Zero Raw OCR Logging:** Raw OCR text stays purely in memory and is discarded immediately after parsing. Logs record only `category`, `engine`, `confidence`, and `text_length`.
- **Safe Inline Preview:** `GET /api/files/signed?token=...&inline=1` permits inline rendering strictly for validated `image/jpeg`, `image/png`, `image/webp`, and `application/pdf` while keeping `X-Content-Type-Options: nosniff` and `Cache-Control: no-store`.
- **Duplicate Detection & Retention:** Per-user SHA-256 duplicate check returns `409 DUPLICATE_DOCUMENT` with `duplicate_doc_id` (overrideable via `allow_duplicate=true`). Per-document retention (`1–3650` days) recalculates `expires_at`, and both manual delete and scheduled `cleanup_expired_docs()` cascade-delete extraction records and correction history.
- **Strict Ownership:** Every Vault/preview/retention/OCR/review/provenance endpoint filters by `user_id` from the verified JWT. Cross-user access returns `404`.
- **Human-in-the-Loop Verification:** `/api/users/me/verified-profile` returns **only** `USER_CONFIRMED` or `USER_CORRECTED` fields, never unverified OCR output, along with `source_document_id`, `source_filename`, and `source_category`.

---

## 6. Verification Results (Actual Executions)

### 6.1 Backend & Real OCR Tests (`backend/.venv/bin/python -m pytest -v tests/test_api.py tests/test_document_intelligence.py`)
- **Result:** **`17 passed, 1 warning in 27.94s`**
  - All 11 Phase 2 regression & security tests passed.
  - `test_pii_masking_and_verhoeff_helpers` — Passed.
  - `test_11_document_categories_catalog` — Passed.
  - `test_upload_validation_duplicate_detection_and_cross_user_isolation` — Passed (rejects `.exe`, rejects `>5 MB` PDF, detects duplicate `409`, allows override, inline preview with `nosniff`, cross-user `404` on all endpoints).
  - `test_real_tesseract_ocr_aadhaar_masking_and_review_history` — Passed (consent gate `400`, Tesseract `eng+hin` extraction, masked Aadhaar verified absent from API & raw DB dump, empty `verified-profile` before confirmation, correction history recorded, provenance populated after confirmation).
  - `test_real_tesseract_pan_and_bank_passbook_masking` — Passed (PAN masked `XXXXXX234F`, raw PAN absent from response, IFSC `SBIN0001234` normalized from OCR `O`→`0`, account masked `...1234`).
  - `test_pdf_income_certificate_extraction_and_cascade_delete` — Passed (`pypdf` extracted certificate no., income, issue/expiry dates, district, state; `signature` returned `NOT_APPLICABLE`; delete cascaded cleanly).

### 6.2 Frontend Production Build (`npm run build` in `web/`)
- **Result:** **Exit code 0** — `1589 modules transformed`, built in `6.28s` (`dist/assets/index-Brs8wwsF.js` `350.97 kB`, PWA `dist/sw.js` generated).

### 6.3 Static Parity Checks
- Missing `api.*` methods in `web/src`: **`[]`** (0 missing).
- `supabase/schema.sql` tables with RLS enabled: **`14/14`** (0 missing).

---

## 7. Remaining Limitations & Notes for Phase 4

1. **Synthetic vs. real scanned documents:** Tesseract accuracy was verified against clean synthetic English/bilingual cards; noisy/skewed mobile photos of real Devanagari certificates may produce lower confidence scores (the UI correctly highlights `<75%` fields for manual review and correction).
2. **Scanned image-only PDFs:** Currently returns a helpful warning prompting a clear JPG/PNG upload; adding `pdf2image`/`poppler` rasterization can be done if scanned PDF volume is high.
3. **Production container image:** `backend/Dockerfile` now installs `tesseract-ocr`, `tesseract-ocr-eng`, and `tesseract-ocr-hin`, which increases image size slightly; verify memory footprint on Render free tier (512 MB) during staging smoke tests.
4. **Live Supabase Postgres execution:** Migrations `0001` & `0002` were verified statically and mirrored in SQLite tests; run them once in Supabase SQL Editor for live Postgres deployment.

---

**Phase 3 complete. Stopped here as requested — Phase 4 (AI Agent Orchestration) has NOT been started.**
