import json
import os
import shutil
import sqlite3
import uuid
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any

from .config import (
    SQLITE_DB_PATH,
    UPLOAD_DIR,
    MERCHANT_UPI_ID,
    MERCHANT_NAME,
    AGENT_ASSIST_FEE_INR,
)
from .seed_data import SCHEMES_SEED


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(SQLITE_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    conn = _get_conn()
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS schemes (
            id TEXT PRIMARY KEY,
            state TEXT NOT NULL,
            title_hi TEXT NOT NULL,
            title_en TEXT NOT NULL,
            category TEXT NOT NULL,
            short_desc_hi TEXT NOT NULL,
            eligibility_hi TEXT NOT NULL,
            required_docs_hi TEXT NOT NULL,
            official_url TEXT NOT NULL,
            self_guide_steps_hi TEXT NOT NULL,
            agent_fee_inr INTEGER NOT NULL DEFAULT 50,
            min_age INTEGER DEFAULT 0,
            max_age INTEGER DEFAULT 120,
            max_annual_income INTEGER,
            target_gender TEXT DEFAULT 'ALL'
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS applications (
            id TEXT PRIMARY KEY,
            tracking_code TEXT UNIQUE NOT NULL,
            scheme_id TEXT NOT NULL,
            citizen_name TEXT NOT NULL,
            citizen_phone TEXT NOT NULL,
            state TEXT NOT NULL,
            district TEXT,
            mode TEXT NOT NULL,
            fee_inr INTEGER NOT NULL DEFAULT 0,
            payment_status TEXT NOT NULL,
            upi_utr TEXT,
            status TEXT NOT NULL,
            notes_hi TEXT,
            dpdp_consent INTEGER NOT NULL DEFAULT 0,
            auto_delete_docs_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (scheme_id) REFERENCES schemes(id)
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS application_logs (
            id TEXT PRIMARY KEY,
            application_id TEXT NOT NULL,
            status TEXT NOT NULL,
            message_hi TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (application_id) REFERENCES applications(id)
        )
        """
    )

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY,
            application_id TEXT NOT NULL,
            doc_type TEXT NOT NULL,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            is_receipt INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY (application_id) REFERENCES applications(id)
        )
        """
    )

    for s in SCHEMES_SEED:
        cur.execute(
            """
            INSERT OR REPLACE INTO schemes (
                id, state, title_hi, title_en, category, short_desc_hi,
                eligibility_hi, required_docs_hi, official_url, self_guide_steps_hi,
                agent_fee_inr, min_age, max_age, max_annual_income, target_gender
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                s["id"],
                s["state"],
                s["title_hi"],
                s["title_en"],
                s["category"],
                s["short_desc_hi"],
                json.dumps(s["eligibility_hi"], ensure_ascii=False),
                json.dumps(s["required_docs_hi"], ensure_ascii=False),
                s["official_url"],
                json.dumps(s["self_guide_steps_hi"], ensure_ascii=False),
                s["agent_fee_inr"],
                s["min_age"],
                s["max_age"],
                s["max_annual_income"],
                s["target_gender"],
            ),
        )

    conn.commit()
    conn.close()


def _row_to_scheme(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "state": row["state"],
        "title_hi": row["title_hi"],
        "title_en": row["title_en"],
        "category": row["category"],
        "short_desc_hi": row["short_desc_hi"],
        "eligibility_hi": json.loads(row["eligibility_hi"]),
        "required_docs_hi": json.loads(row["required_docs_hi"]),
        "official_url": row["official_url"],
        "self_guide_steps_hi": json.loads(row["self_guide_steps_hi"]),
        "agent_fee_inr": row["agent_fee_inr"],
        "min_age": row["min_age"],
        "max_age": row["max_age"],
        "max_annual_income": row["max_annual_income"],
        "target_gender": row["target_gender"],
    }


def list_schemes(state: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = _get_conn()
    cur = conn.cursor()
    if state in ("UP", "MH"):
        cur.execute("SELECT * FROM schemes WHERE state = ? ORDER BY id", (state,))
    else:
        cur.execute("SELECT * FROM schemes ORDER BY state, id")
    rows = cur.fetchall()
    conn.close()
    return [_row_to_scheme(r) for r in rows]


def get_scheme(scheme_id: str) -> Optional[Dict[str, Any]]:
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute("SELECT * FROM schemes WHERE id = ?", (scheme_id,))
    row = cur.fetchone()
    conn.close()
    return _row_to_scheme(row) if row else None


def check_eligibility(
    state: str, age: int, annual_income_inr: int, gender: str, occupation: str
) -> List[Dict[str, Any]]:
    schemes = list_schemes(state=state)
    matched = []
    for s in schemes:
        if age < s["min_age"] or age > s["max_age"]:
            continue
        if s["max_annual_income"] is not None and annual_income_inr > s["max_annual_income"]:
            continue
        if s["target_gender"] != "ALL" and s["target_gender"] != gender:
            continue
        matched.append(s)
    return matched


def build_upi_intent(tracking_code: str, amount_inr: int) -> str:
    params = urllib.parse.urlencode(
        {
            "pa": MERCHANT_UPI_ID,
            "pn": MERCHANT_NAME,
            "tn": f"Yojana Sahayak {tracking_code}",
            "am": str(amount_inr),
            "cu": "INR",
        }
    )
    return f"upi://pay?{params}"


def create_application(payload: Dict[str, Any]) -> Dict[str, Any]:
    conn = _get_conn()
    cur = conn.cursor()

    app_id = str(uuid.uuid4())
    tracking_code = f"YS-{uuid.uuid4().hex[:6].upper()}"
    now = _now_iso()
    auto_delete = (datetime.now(timezone.utc) + timedelta(days=15)).isoformat()

    is_paid_mode = payload["mode"] == "AGENT_PAID"
    fee_inr = AGENT_ASSIST_FEE_INR if is_paid_mode else 0
    payment_status = "PENDING" if is_paid_mode else "NOT_REQUIRED"
    init_msg = (
        "आवेदन प्राप्त हुआ। कृपया अपने डॉक्यूमेंट्स अपलोड करें और ₹50 UPI पेमेंट पूरा करें।"
        if is_paid_mode
        else "सेल्फ-फिल आवेदन दर्ज हुआ। आप आधिकारिक पोर्टल लिंक से मुफ्त फॉर्म भर सकते हैं।"
    )

    cur.execute(
        """
        INSERT INTO applications (
            id, tracking_code, scheme_id, citizen_name, citizen_phone,
            state, district, mode, fee_inr, payment_status, upi_utr,
            status, notes_hi, dpdp_consent, auto_delete_docs_at,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            app_id,
            tracking_code,
            payload["scheme_id"],
            payload["citizen_name"],
            payload["citizen_phone"],
            payload["state"],
            payload.get("district"),
            payload["mode"],
            fee_inr,
            payment_status,
            None,
            "SUBMITTED",
            payload.get("notes_hi"),
            1 if payload["dpdp_consent"] else 0,
            auto_delete,
            now,
            now,
        ),
    )

    cur.execute(
        """
        INSERT INTO application_logs (id, application_id, status, message_hi, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (str(uuid.uuid4()), app_id, "SUBMITTED", init_msg, now),
    )

    conn.commit()
    conn.close()
    return get_application_by_tracking(tracking_code)  # type: ignore


def get_application_by_tracking(tracking_code: str) -> Optional[Dict[str, Any]]:
    conn = _get_conn()
    cur = conn.cursor()
    code = tracking_code.upper()
    cur.execute(
        """
        SELECT a.*, s.title_hi AS scheme_title_hi, s.official_url AS official_url
        FROM applications a
        LEFT JOIN schemes s ON a.scheme_id = s.id
        WHERE a.tracking_code = ?
        """,
        (code,),
    )
    row = cur.fetchone()
    if not row:
        conn.close()
        return None

    cur.execute(
        "SELECT status, message_hi, created_at FROM application_logs WHERE application_id = ? ORDER BY created_at ASC",
        (row["id"],),
    )
    logs = [dict(l) for l in cur.fetchall()]

    cur.execute(
        "SELECT id, doc_type, filename, is_receipt, created_at FROM documents WHERE application_id = ? ORDER BY created_at ASC",
        (row["id"],),
    )
    docs_rows = cur.fetchall()
    conn.close()

    documents = []
    receipt = None
    for d in docs_rows:
        item = {
            "id": d["id"],
            "doc_type": d["doc_type"],
            "filename": d["filename"],
            "is_receipt": bool(d["is_receipt"]),
            "download_url": f"/api/applications/{code}/documents/{d['id']}",
            "created_at": d["created_at"],
        }
        if item["is_receipt"]:
            receipt = item
        else:
            documents.append(item)

    res = dict(row)
    res["dpdp_consent"] = bool(res["dpdp_consent"])
    res["upi_intent_url"] = (
        build_upi_intent(res["tracking_code"], res["fee_inr"])
        if res["mode"] == "AGENT_PAID" and res["payment_status"] == "PENDING"
        else None
    )
    res["logs"] = logs
    res["documents"] = documents
    res["receipt"] = receipt
    return res


def add_document(
    tracking_code: str,
    doc_type: str,
    filename: str,
    content: bytes,
    is_receipt: bool = False,
) -> Optional[Dict[str, Any]]:
    app = get_application_by_tracking(tracking_code)
    if not app:
        return None

    code = tracking_code.upper()
    doc_id = str(uuid.uuid4())
    safe_name = os.path.basename(filename) or "document.bin"
    app_dir = os.path.join(UPLOAD_DIR, code)
    os.makedirs(app_dir, exist_ok=True)
    stored_path = os.path.join(app_dir, f"{doc_id}_{safe_name}")

    with open(stored_path, "wb") as f:
        f.write(content)

    now = _now_iso()
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO documents (id, application_id, doc_type, filename, stored_path, is_receipt, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (doc_id, app["id"], doc_type, safe_name, stored_path, 1 if is_receipt else 0, now),
    )

    log_msg = (
        f"एजेंट ने सरकारी रसीद अपलोड कर दी है ({safe_name})। आप नीचे से डाउनलोड कर सकते हैं।"
        if is_receipt
        else f"नागरिक ने डॉक्यूमेंट अपलोड किया: {doc_type} ({safe_name})"
    )
    cur.execute(
        """
        INSERT INTO application_logs (id, application_id, status, message_hi, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (str(uuid.uuid4()), app["id"], app["status"], log_msg, now),
    )
    cur.execute("UPDATE applications SET updated_at = ? WHERE id = ?", (now, app["id"]))
    conn.commit()
    conn.close()
    return get_application_by_tracking(code)


def get_document_record(tracking_code: str, doc_id: str) -> Optional[Dict[str, Any]]:
    app = get_application_by_tracking(tracking_code)
    if not app:
        return None
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT * FROM documents WHERE id = ? AND application_id = ?",
        (doc_id, app["id"]),
    )
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None


def delete_citizen_documents(tracking_code: str) -> Optional[Dict[str, Any]]:
    app = get_application_by_tracking(tracking_code)
    if not app:
        return None
    code = tracking_code.upper()
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "SELECT stored_path FROM documents WHERE application_id = ? AND is_receipt = 0",
        (app["id"],),
    )
    for r in cur.fetchall():
        if os.path.exists(r["stored_path"]):
            os.remove(r["stored_path"])
    cur.execute("DELETE FROM documents WHERE application_id = ? AND is_receipt = 0", (app["id"],))
    now = _now_iso()
    cur.execute(
        """
        INSERT INTO application_logs (id, application_id, status, message_hi, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            app["id"],
            app["status"],
            "DPDP सुरक्षा नियम के तहत नागरिक के अपलोड किए गए डॉक्यूमेंट्स डिलीट कर दिए गए हैं।",
            now,
        ),
    )
    conn.commit()
    conn.close()
    return get_application_by_tracking(code)


def confirm_payment(tracking_code: str, upi_utr: str) -> Optional[Dict[str, Any]]:
    app = get_application_by_tracking(tracking_code)
    if not app:
        return None
    now = _now_iso()
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "UPDATE applications SET payment_status = 'PAID', upi_utr = ?, updated_at = ? WHERE tracking_code = ?",
        (upi_utr, now, tracking_code.upper()),
    )
    cur.execute(
        """
        INSERT INTO application_logs (id, application_id, status, message_hi, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            app["id"],
            app["status"],
            f"₹{app['fee_inr']} UPI पेमेंट प्राप्त (UTR: {upi_utr})। जल्द ही एजेंट असाइन होगा।",
            now,
        ),
    )
    conn.commit()
    conn.close()
    return get_application_by_tracking(tracking_code)


def list_agent_orders(status: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = _get_conn()
    cur = conn.cursor()
    if status:
        cur.execute(
            """
            SELECT tracking_code FROM applications
            WHERE mode = 'AGENT_PAID' AND status = ?
            ORDER BY created_at DESC
            """,
            (status,),
        )
    else:
        cur.execute(
            """
            SELECT tracking_code FROM applications
            WHERE mode = 'AGENT_PAID'
            ORDER BY created_at DESC
            """
        )
    codes = [r["tracking_code"] for r in cur.fetchall()]
    conn.close()
    return [get_application_by_tracking(c) for c in codes if c]  # type: ignore


def update_application_status(
    tracking_code: str, status: str, message_hi: str, agent_name: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    app = get_application_by_tracking(tracking_code)
    if not app:
        return None
    now = _now_iso()
    conn = _get_conn()
    cur = conn.cursor()
    cur.execute(
        "UPDATE applications SET status = ?, updated_at = ? WHERE tracking_code = ?",
        (status, now, tracking_code.upper()),
    )
    log_msg = f"[{agent_name}] {message_hi}" if agent_name else message_hi
    cur.execute(
        """
        INSERT INTO application_logs (id, application_id, status, message_hi, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (str(uuid.uuid4()), app["id"], status, log_msg, now),
    )
    conn.commit()
    conn.close()
    return get_application_by_tracking(tracking_code)
