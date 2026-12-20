"""Phase 3 Document Intelligence & Enhanced Vault database operations."""

import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional

from .. import config, db, encryption, storage
from ..services.doc_catalog import default_retention_days, normalize_doc_category
from ..services.ocr_pipeline import run_document_extraction
from ..services.pii_masking import is_sensitive_field, mask_field_value
from ..validators import sanitize_filename


def init_vault_intelligence_schema(conn) -> None:
    """Ensure Phase 3 tables and columns exist on SQLite (Postgres uses migration 0002)."""
    if db.is_postgres():
        return
    db._safe_add_sqlite_column(conn, "user_documents", "category", "TEXT NOT NULL DEFAULT 'other'")
    db._safe_add_sqlite_column(conn, "user_documents", "sha256_hash", "TEXT")
    db._safe_add_sqlite_column(conn, "user_documents", "upload_status", "TEXT NOT NULL DEFAULT 'READY'")
    db._safe_add_sqlite_column(conn, "user_documents", "retention_days", "INTEGER NOT NULL DEFAULT 180")
    db._safe_add_sqlite_column(conn, "user_documents", "ocr_consent", "INTEGER NOT NULL DEFAULT 0")
    db._safe_add_sqlite_column(conn, "user_documents", "updated_at", "TEXT")
    db._execute(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_user_documents_user_hash ON user_documents(user_id, sha256_hash)",
    )
    db._execute(
        conn,
        "CREATE INDEX IF NOT EXISTS idx_user_documents_user_category ON user_documents(user_id, category)",
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS document_extractions (
            id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            engine TEXT NOT NULL DEFAULT 'tesseract_local',
            status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
            overall_confidence REAL NOT NULL DEFAULT 0.0,
            warnings_json TEXT NOT NULL DEFAULT '[]',
            extracted_at TEXT NOT NULL,
            confirmed_at TEXT,
            updated_at TEXT NOT NULL
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS document_extracted_fields (
            id TEXT PRIMARY KEY,
            extraction_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            field_name TEXT NOT NULL,
            value_encrypted TEXT,
            masked_value TEXT,
            is_sensitive INTEGER NOT NULL DEFAULT 0,
            confidence REAL NOT NULL DEFAULT 0.0,
            verification_status TEXT NOT NULL DEFAULT 'UNVERIFIED',
            needs_review INTEGER NOT NULL DEFAULT 1,
            corrected_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (extraction_id, field_name)
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS field_correction_history (
            id TEXT PRIMARY KEY,
            field_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            field_name TEXT NOT NULL,
            previous_masked TEXT,
            new_masked TEXT,
            previous_encrypted TEXT,
            new_encrypted TEXT,
            changed_at TEXT NOT NULL
        )
        """,
    )


def compute_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def find_duplicate_vault_doc(user_id: str, sha256_hash: str) -> Optional[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        return db._query_one(
            conn,
            "SELECT * FROM user_documents WHERE user_id = ? AND sha256_hash = ? ORDER BY created_at DESC LIMIT 1",
            (user_id, sha256_hash),
        )


def get_vault_doc_for_user(user_id: str, doc_id: str) -> Optional[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        return db._query_one(
            conn,
            "SELECT * FROM user_documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        )


def _format_vault_doc(row: Dict[str, Any], summary: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {
        "id": str(row["id"]),
        "doc_type": row["doc_type"],
        "category": row.get("category") or normalize_doc_category(row["doc_type"]),
        "filename": row["filename"],
        "content_type": row.get("content_type") or "application/octet-stream",
        "file_size_kb": int(row.get("file_size_kb") or 0),
        "is_encrypted": bool(row.get("is_encrypted", False)),
        "upload_status": row.get("upload_status") or "READY",
        "retention_days": int(row.get("retention_days") or config.VAULT_RETENTION_DAYS),
        "ocr_consent": bool(row.get("ocr_consent", False)),
        "sha256_prefix": str(row["sha256_hash"])[:12] if row.get("sha256_hash") else None,
        "expires_at": str(row["expires_at"]) if row.get("expires_at") else None,
        "signed_url": storage.get_signed_url(
            row["storage_bucket"],
            row["storage_path"],
            row["filename"],
            content_type=row.get("content_type") or "application/octet-stream",
            is_encrypted=bool(row.get("is_encrypted", False)),
            expires_in=300,
        ),
        "extraction_summary": summary,
        "created_at": str(row["created_at"]),
    }


def add_vault_document_v2(
    user_id: str,
    doc_type: str,
    filename: str,
    content: bytes,
    content_type: str,
    category: Optional[str] = None,
    retention_days: Optional[int] = None,
    ocr_consent: bool = False,
    allow_duplicate: bool = False,
) -> Dict[str, Any]:
    norm_cat = normalize_doc_category(doc_type, category)
    file_hash = compute_sha256(content)
    if not allow_duplicate:
        dup = find_duplicate_vault_doc(user_id, file_hash)
        if dup:
            raise FileExistsError(
                json.dumps(
                    {
                        "message": "यह दस्तावेज़ पहले से आपके वॉल्ट में मौजूद है (Duplicate detected)।",
                        "duplicate_doc_id": str(dup["id"]),
                        "duplicate_filename": dup["filename"],
                    },
                    ensure_ascii=False,
                )
            )

    ret_days = int(retention_days) if retention_days is not None else default_retention_days(norm_cat)
    ret_days = max(1, min(3650, ret_days))
    doc_id = str(uuid.uuid4())
    safe_name = sanitize_filename(filename, fallback_ext=".bin")
    bucket = "citizen-docs"
    storage_path = f"vault/{user_id}/{doc_id}_{safe_name}"
    is_encrypted = storage.upload_file(bucket=bucket, storage_path=storage_path, content=content, content_type=content_type)
    size_kb = max(1, round(len(content) / 1024))
    now = db._now_iso()
    expires_at = (db._now() + timedelta(days=ret_days)).isoformat()

    with db._ConnCtx() as conn:
        db._execute(
            conn,
            """
            INSERT INTO user_documents (
                id, user_id, doc_type, category, filename, content_type, storage_bucket,
                storage_path, file_size_kb, is_encrypted, sha256_hash, upload_status,
                retention_days, ocr_consent, expires_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                user_id,
                doc_type[:64],
                norm_cat,
                safe_name,
                content_type,
                bucket,
                storage_path,
                size_kb,
                db._bool_val(is_encrypted),
                file_hash,
                "READY",
                ret_days,
                db._bool_val(ocr_consent),
                expires_at,
                now,
                now,
            ),
        )
        if ocr_consent:
            db._execute(
                conn,
                """
                INSERT INTO consent_records (id, user_id, purpose, policy_version, granted, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), user_id, "AI_OCR", "v1.0", db._bool_val(True), now),
            )
        db._log_audit(
            conn,
            "user",
            user_id,
            "UPLOAD_VAULT_DOC",
            doc_id,
            {"category": norm_cat, "encrypted": is_encrypted, "ocr_consent": ocr_consent},
        )
        conn.commit()
        row = db._query_one(conn, "SELECT * FROM user_documents WHERE id = ?", (doc_id,))
    return _format_vault_doc(row, None)


def list_vault_documents_v2(user_id: str, category: Optional[str] = None) -> List[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        if category and category.lower() != "all":
            norm_cat = normalize_doc_category(category, category)
            rows = db._query_all(
                conn,
                "SELECT * FROM user_documents WHERE user_id = ? AND category = ? ORDER BY created_at DESC",
                (user_id, norm_cat),
            )
        else:
            rows = db._query_all(
                conn,
                "SELECT * FROM user_documents WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            )
        if not rows:
            return []

        doc_ids = [r["id"] for r in rows]
        placeholders = ",".join("?" for _ in doc_ids)
        ext_rows = db._query_all(
            conn,
            f"SELECT * FROM document_extractions WHERE document_id IN ({placeholders}) ORDER BY extracted_at DESC",
            tuple(doc_ids),
        )
        latest_ext: Dict[str, Dict[str, Any]] = {}
        for er in ext_rows:
            did = str(er["document_id"])
            if did not in latest_ext:
                latest_ext[did] = er

        summaries: Dict[str, Dict[str, Any]] = {}
        if latest_ext:
            ext_ids = [e["id"] for e in latest_ext.values()]
            ep = ",".join("?" for _ in ext_ids)
            f_rows = db._query_all(
                conn,
                f"SELECT extraction_id, verification_status, needs_review FROM document_extracted_fields WHERE extraction_id IN ({ep})",
                tuple(ext_ids),
            )
            stats_by_ext: Dict[str, Dict[str, int]] = {}
            for fr in f_rows:
                eid = str(fr["extraction_id"])
                st = stats_by_ext.setdefault(eid, {"field_count": 0, "confirmed_count": 0, "needs_review_count": 0})
                st["field_count"] += 1
                if fr["verification_status"] in ("USER_CONFIRMED", "USER_CORRECTED"):
                    st["confirmed_count"] += 1
                if bool(fr["needs_review"]) and fr["verification_status"] == "UNVERIFIED":
                    st["needs_review_count"] += 1

            for did, er in latest_ext.items():
                st = stats_by_ext.get(str(er["id"]), {"field_count": 0, "confirmed_count": 0, "needs_review_count": 0})
                summaries[did] = {
                    "extraction_id": str(er["id"]),
                    "engine": er["engine"],
                    "status": er["status"],
                    "overall_confidence": float(er["overall_confidence"] or 0.0),
                    "field_count": st["field_count"],
                    "confirmed_count": st["confirmed_count"],
                    "needs_review_count": st["needs_review_count"],
                    "extracted_at": str(er["extracted_at"]),
                }

    return [_format_vault_doc(r, summaries.get(str(r["id"]))) for r in rows]


def update_vault_doc_retention(user_id: str, doc_id: str, retention_days: int) -> Optional[Dict[str, Any]]:
    days = max(1, min(3650, int(retention_days)))
    new_expiry = (db._now() + timedelta(days=days)).isoformat()
    with db._ConnCtx() as conn:
        row = db._query_one(
            conn,
            "SELECT * FROM user_documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        )
        if not row:
            return None
        db._execute(
            conn,
            "UPDATE user_documents SET retention_days = ?, expires_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (days, new_expiry, db._now_iso(), doc_id, user_id),
        )
        db._log_audit(conn, "user", user_id, "UPDATE_VAULT_RETENTION", doc_id, {"retention_days": days})
        conn.commit()
        updated = db._query_one(conn, "SELECT * FROM user_documents WHERE id = ?", (doc_id,))
    return _format_vault_doc(updated, None)


def delete_vault_document_v2(user_id: str, doc_id: str) -> bool:
    with db._ConnCtx() as conn:
        row = db._query_one(
            conn,
            "SELECT * FROM user_documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        )
        if not row:
            return False
        storage.delete_file(row["storage_bucket"], row["storage_path"])
        # Explicitly cascade for SQLite compatibility even if older DB lacks FK cascade
        db._execute(
            conn,
            "DELETE FROM field_correction_history WHERE field_id IN (SELECT id FROM document_extracted_fields WHERE document_id = ? AND user_id = ?)",
            (doc_id, user_id),
        )
        db._execute(conn, "DELETE FROM document_extracted_fields WHERE document_id = ? AND user_id = ?", (doc_id, user_id))
        db._execute(conn, "DELETE FROM document_extractions WHERE document_id = ? AND user_id = ?", (doc_id, user_id))
        db._execute(conn, "DELETE FROM user_documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
        db._log_audit(conn, "user", user_id, "DELETE_VAULT_DOC", doc_id)
        conn.commit()
        return True


def run_and_store_extraction(user_id: str, doc_id: str, grant_ocr_consent: bool = False) -> Optional[Dict[str, Any]]:
    doc = get_vault_doc_for_user(user_id, doc_id)
    if not doc:
        return None
    if not bool(doc.get("ocr_consent")) and not grant_ocr_consent:
        raise PermissionError("OCR प्रोसेसिंग के लिए आपकी स्पष्ट सहमति (ocr_consent) आवश्यक है।")

    raw_bytes = storage.download_file_bytes(doc["storage_bucket"], doc["storage_path"])
    if raw_bytes is None:
        raise FileNotFoundError("डॉक्यूमेंट फाइल स्टोरेज में नहीं मिली।")

    category = doc.get("category") or normalize_doc_category(doc["doc_type"])
    content_type = doc.get("content_type") or "application/octet-stream"

    with db._ConnCtx() as conn:
        db._execute(
            conn,
            "UPDATE user_documents SET upload_status = 'PROCESSING', ocr_consent = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (db._bool_val(True), db._now_iso(), doc_id, user_id),
        )
        if grant_ocr_consent and not bool(doc.get("ocr_consent")):
            db._execute(
                conn,
                "INSERT INTO consent_records (id, user_id, purpose, policy_version, granted, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), user_id, "AI_OCR", "v1.0", db._bool_val(True), db._now_iso()),
            )
        conn.commit()

    res = run_document_extraction(raw_bytes, content_type, category)
    ext_id = str(uuid.uuid4())
    now = db._now_iso()
    upload_status = "EXTRACTED" if res.status == "PENDING_REVIEW" else ("READY" if res.status == "NOT_APPLICABLE" else "FAILED")

    with db._ConnCtx() as conn:
        db._execute(
            conn,
            """
            INSERT INTO document_extractions (
                id, document_id, user_id, engine, status, overall_confidence, warnings_json, extracted_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ext_id,
                doc_id,
                user_id,
                res.engine,
                res.status,
                res.overall_confidence,
                json.dumps(res.warnings, ensure_ascii=False),
                now,
                now,
            ),
        )
        for f in res.fields:
            fid = str(uuid.uuid4())
            db._execute(
                conn,
                """
                INSERT INTO document_extracted_fields (
                    id, extraction_id, document_id, user_id, field_name,
                    value_encrypted, masked_value, is_sensitive, confidence,
                    verification_status, needs_review, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'UNVERIFIED', ?, ?, ?)
                """,
                (
                    fid,
                    ext_id,
                    doc_id,
                    user_id,
                    f.field_name,
                    encryption.encrypt_text(f.value),
                    f.masked_value,
                    db._bool_val(f.is_sensitive),
                    f.confidence,
                    db._bool_val(f.needs_review),
                    now,
                    now,
                ),
            )
        db._execute(
            conn,
            "UPDATE user_documents SET upload_status = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (upload_status, now, doc_id, user_id),
        )
        db._log_audit(
            conn,
            "user",
            user_id,
            "RUN_LOCAL_OCR",
            doc_id,
            {"engine": res.engine, "status": res.status, "field_count": len(res.fields)},
        )
        conn.commit()
    return get_latest_extraction(user_id, doc_id)


def get_latest_extraction(user_id: str, doc_id: str) -> Optional[Dict[str, Any]]:
    doc = get_vault_doc_for_user(user_id, doc_id)
    if not doc:
        return None
    with db._ConnCtx() as conn:
        er = db._query_one(
            conn,
            "SELECT * FROM document_extractions WHERE document_id = ? AND user_id = ? ORDER BY extracted_at DESC LIMIT 1",
            (doc_id, user_id),
        )
        if not er:
            return None
        f_rows = db._query_all(
            conn,
            "SELECT * FROM document_extracted_fields WHERE extraction_id = ? ORDER BY created_at ASC",
            (er["id"],),
        )
        hist_rows = []
        if f_rows:
            fids = [f["id"] for f in f_rows]
            ph = ",".join("?" for _ in fids)
            hist_rows = db._query_all(
                conn,
                f"SELECT id, field_id, field_name, previous_masked, new_masked, changed_at FROM field_correction_history WHERE field_id IN ({ph}) ORDER BY changed_at DESC",
                tuple(fids),
            )

    hist_by_field: Dict[str, List[Dict[str, Any]]] = {}
    for h in hist_rows:
        hist_by_field.setdefault(str(h["field_id"]), []).append(
            {
                "id": str(h["id"]),
                "field_name": h["field_name"],
                "previous_masked": h.get("previous_masked"),
                "new_masked": h.get("new_masked"),
                "changed_at": str(h["changed_at"]),
            }
        )

    fields_out = []
    for fr in f_rows:
        is_sens = bool(fr["is_sensitive"])
        # Always return masked value for sensitive fields; decrypt non-sensitive values for user editing
        display_val = fr.get("masked_value") or ""
        if not is_sens:
            decrypted = encryption.decrypt_text(fr.get("value_encrypted"))
            display_val = decrypted if decrypted is not None else display_val
        fields_out.append(
            {
                "id": str(fr["id"]),
                "extraction_id": str(fr["extraction_id"]),
                "source_document_id": str(fr["document_id"]),
                "source_filename": doc["filename"],
                "field_name": fr["field_name"],
                "display_value": display_val,
                "masked_value": fr.get("masked_value") or display_val,
                "is_sensitive": is_sens,
                "confidence": float(fr["confidence"] or 0.0),
                "verification_status": fr["verification_status"],
                "needs_review": bool(fr["needs_review"]) and fr["verification_status"] == "UNVERIFIED",
                "corrected_at": str(fr["corrected_at"]) if fr.get("corrected_at") else None,
                "correction_history": hist_by_field.get(str(fr["id"]), []),
            }
        )

    return {
        "extraction_id": str(er["id"]),
        "document_id": str(er["document_id"]),
        "document_filename": doc["filename"],
        "document_category": doc.get("category") or normalize_doc_category(doc["doc_type"]),
        "engine": er["engine"],
        "status": er["status"],
        "overall_confidence": float(er["overall_confidence"] or 0.0),
        "warnings": db._parse_json(er.get("warnings_json"), []),
        "extracted_at": str(er["extracted_at"]),
        "confirmed_at": str(er["confirmed_at"]) if er.get("confirmed_at") else None,
        "fields": fields_out,
    }


def apply_extraction_review(
    user_id: str,
    doc_id: str,
    updates: List[Dict[str, Any]],
    confirm_all: bool = False,
) -> Optional[Dict[str, Any]]:
    doc = get_vault_doc_for_user(user_id, doc_id)
    if not doc:
        return None
    now = db._now_iso()
    with db._ConnCtx() as conn:
        er = db._query_one(
            conn,
            "SELECT * FROM document_extractions WHERE document_id = ? AND user_id = ? ORDER BY extracted_at DESC LIMIT 1",
            (doc_id, user_id),
        )
        if not er:
            # Allow user to manually add verified fields even if OCR produced none
            ext_id = str(uuid.uuid4())
            db._execute(
                conn,
                """
                INSERT INTO document_extractions (
                    id, document_id, user_id, engine, status, overall_confidence, warnings_json, extracted_at, updated_at
                ) VALUES (?, ?, ?, 'manual', 'PENDING_REVIEW', 1.0, '[]', ?, ?)
                """,
                (ext_id, doc_id, user_id, now, now),
            )
            er = {"id": ext_id}
        ext_id = str(er["id"])

        for u in updates:
            fname = str(u["field_name"]).strip().lower()[:64]
            new_val = u.get("value")
            confirm = bool(u.get("confirm", True))
            existing = db._query_one(
                conn,
                "SELECT * FROM document_extracted_fields WHERE extraction_id = ? AND field_name = ? AND user_id = ?",
                (ext_id, fname, user_id),
            )
            is_sens = is_sensitive_field(fname)

            if existing:
                old_plain = encryption.decrypt_text(existing.get("value_encrypted")) or ""
                old_masked = existing.get("masked_value") or ""
                if new_val is not None and str(new_val).strip() != old_plain and str(new_val).strip() != old_masked:
                    cleaned_new = str(new_val).strip()[:200]
                    new_masked = mask_field_value(fname, cleaned_new)
                    stored_plain = new_masked if fname == "aadhaar_masked" else cleaned_new
                    new_enc = encryption.encrypt_text(stored_plain)
                    db._execute(
                        conn,
                        """
                        INSERT INTO field_correction_history (
                            id, field_id, user_id, field_name, previous_masked, new_masked,
                            previous_encrypted, new_encrypted, changed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(uuid.uuid4()),
                            existing["id"],
                            user_id,
                            fname,
                            old_masked,
                            new_masked,
                            existing.get("value_encrypted"),
                            new_enc,
                            now,
                        ),
                    )
                    db._execute(
                        conn,
                        """
                        UPDATE document_extracted_fields
                        SET value_encrypted = ?, masked_value = ?, is_sensitive = ?,
                            verification_status = 'USER_CORRECTED', needs_review = ?,
                            corrected_at = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (new_enc, new_masked, db._bool_val(is_sens), db._bool_val(False), now, now, existing["id"]),
                    )
                elif confirm:
                    db._execute(
                        conn,
                        """
                        UPDATE document_extracted_fields
                        SET verification_status = 'USER_CONFIRMED', needs_review = ?, updated_at = ?
                        WHERE id = ? AND verification_status = 'UNVERIFIED'
                        """,
                        (db._bool_val(False), now, existing["id"]),
                    )
            elif new_val is not None and str(new_val).strip():
                cleaned_new = str(new_val).strip()[:200]
                new_masked = mask_field_value(fname, cleaned_new)
                stored_plain = new_masked if fname == "aadhaar_masked" else cleaned_new
                fid = str(uuid.uuid4())
                db._execute(
                    conn,
                    """
                    INSERT INTO document_extracted_fields (
                        id, extraction_id, document_id, user_id, field_name,
                        value_encrypted, masked_value, is_sensitive, confidence,
                        verification_status, needs_review, corrected_at, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1.0, 'USER_CORRECTED', ?, ?, ?, ?)
                    """,
                    (
                        fid,
                        ext_id,
                        doc_id,
                        user_id,
                        fname,
                        encryption.encrypt_text(stored_plain),
                        new_masked,
                        db._bool_val(is_sens),
                        db._bool_val(False),
                        now,
                        now,
                        now,
                    ),
                )

        if confirm_all:
            db._execute(
                conn,
                """
                UPDATE document_extracted_fields
                SET verification_status = 'USER_CONFIRMED', needs_review = ?, updated_at = ?
                WHERE extraction_id = ? AND user_id = ? AND verification_status = 'UNVERIFIED'
                """,
                (db._bool_val(False), now, ext_id, user_id),
            )

        all_fields = db._query_all(
            conn,
            "SELECT verification_status FROM document_extracted_fields WHERE extraction_id = ?",
            (ext_id,),
        )
        confirmed_n = sum(1 for f in all_fields if f["verification_status"] in ("USER_CONFIRMED", "USER_CORRECTED"))
        if all_fields and confirmed_n == len(all_fields):
            new_status = "CONFIRMED"
            confirmed_at = now
        elif confirmed_n > 0:
            new_status = "PARTIALLY_CONFIRMED"
            confirmed_at = None
        else:
            new_status = "PENDING_REVIEW"
            confirmed_at = None

        db._execute(
            conn,
            "UPDATE document_extractions SET status = ?, confirmed_at = ?, updated_at = ? WHERE id = ?",
            (new_status, confirmed_at, now, ext_id),
        )
        db._log_audit(conn, "user", user_id, "REVIEW_EXTRACTION", doc_id, {"status": new_status, "updates": len(updates)})
        conn.commit()
    return get_latest_extraction(user_id, doc_id)


def get_verified_profile_provenance(user_id: str) -> List[Dict[str, Any]]:
    """Return latest user-confirmed/corrected field values with source document provenance."""
    with db._ConnCtx() as conn:
        rows = db._query_all(
            conn,
            """
            SELECT f.*, d.filename AS source_filename, d.category AS source_category
            FROM document_extracted_fields f
            JOIN user_documents d ON f.document_id = d.id
            WHERE f.user_id = ? AND f.verification_status IN ('USER_CONFIRMED', 'USER_CORRECTED')
            ORDER BY f.updated_at DESC
            """,
            (user_id,),
        )
    seen = set()
    out: List[Dict[str, Any]] = []
    for r in rows:
        fn = r["field_name"]
        if fn in seen:
            continue
        seen.add(fn)
        is_sens = bool(r["is_sensitive"])
        val = r.get("masked_value") or ""
        if not is_sens:
            dec = encryption.decrypt_text(r.get("value_encrypted"))
            val = dec if dec is not None else val
        out.append(
            {
                "field_name": fn,
                "display_value": val,
                "masked_value": r.get("masked_value") or val,
                "is_sensitive": is_sens,
                "verification_status": r["verification_status"],
                "confidence": float(r["confidence"] or 0.0),
                "source_document_id": str(r["document_id"]),
                "source_filename": r["source_filename"],
                "source_category": r.get("source_category") or "other",
                "updated_at": str(r["updated_at"]),
            }
        )
    return out
