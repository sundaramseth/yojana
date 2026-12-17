import json
import os
import random
import re
import sqlite3
import uuid
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import config, storage
from .security import hash_password

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

DATA_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "schemes_up_mp.json")


def is_postgres() -> bool:
    return bool(config.DATABASE_URL)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _normalize_phone(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def _adapt_sql(sql: str) -> str:
    return sql.replace("?", "%s") if is_postgres() else sql


def _get_conn():
    if is_postgres():
        if psycopg is None:
            raise RuntimeError("psycopg is required when DATABASE_URL is set")
        return psycopg.connect(config.DATABASE_URL, row_factory=dict_row)
    conn = sqlite3.connect(config.SQLITE_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _query_all(conn, sql: str, params: Tuple = ()) -> List[Dict[str, Any]]:
    cur = conn.cursor()
    cur.execute(_adapt_sql(sql), params)
    rows = cur.fetchall()
    return [dict(r) for r in rows]


def _query_one(conn, sql: str, params: Tuple = ()) -> Optional[Dict[str, Any]]:
    cur = conn.cursor()
    cur.execute(_adapt_sql(sql), params)
    row = cur.fetchone()
    return dict(row) if row else None


def _execute(conn, sql: str, params: Tuple = ()) -> None:
    cur = conn.cursor()
    if params:
        cur.execute(_adapt_sql(sql), params)
    else:
        cur.execute(sql)


def _parse_json(val: Any, default: Any) -> Any:
    if val is None:
        return default
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return default


def init_db() -> None:
    if not storage._use_supabase_storage():
        os.makedirs(config.UPLOAD_DIR, exist_ok=True)

    conn = _get_conn()
    try:
        if not is_postgres():
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS schemes (
                    id TEXT PRIMARY KEY,
                    state_code TEXT NOT NULL,
                    category TEXT NOT NULL,
                    name_en TEXT NOT NULL,
                    name_hi TEXT NOT NULL,
                    benefit_en TEXT NOT NULL,
                    benefit_hi TEXT NOT NULL,
                    description_en TEXT NOT NULL,
                    description_hi TEXT NOT NULL,
                    official_url TEXT NOT NULL,
                    eligibility_rules TEXT NOT NULL,
                    eligibility_text_hi TEXT NOT NULL,
                    eligibility_text_en TEXT NOT NULL,
                    required_documents TEXT NOT NULL,
                    self_fill_steps_hi TEXT NOT NULL,
                    agent_fee_inr INTEGER NOT NULL DEFAULT 50,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                )
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    phone TEXT UNIQUE NOT NULL,
                    name TEXT NOT NULL,
                    pin_hash TEXT NOT NULL,
                    state_code TEXT NOT NULL DEFAULT 'UP',
                    district TEXT,
                    age INTEGER,
                    gender TEXT NOT NULL DEFAULT 'all',
                    occupation TEXT DEFAULT 'all',
                    annual_income_inr INTEGER,
                    preferred_language TEXT NOT NULL DEFAULT 'hi',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS agents (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    phone TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL,
                    state_scope TEXT NOT NULL DEFAULT 'ALL',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                )
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY,
                    tracking_code TEXT UNIQUE NOT NULL,
                    scheme_id TEXT NOT NULL,
                    user_id TEXT,
                    citizen_name TEXT NOT NULL,
                    citizen_phone TEXT NOT NULL,
                    state_code TEXT NOT NULL,
                    district TEXT,
                    mode TEXT NOT NULL,
                    fee_inr INTEGER NOT NULL DEFAULT 0,
                    payment_status TEXT NOT NULL,
                    upi_utr TEXT,
                    status TEXT NOT NULL,
                    assigned_agent_id TEXT,
                    notes_hi TEXT,
                    dpdp_consent INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
            )
            # Safe migration for existing SQLite orders tables
            cols = [r["name"] for r in _query_all(conn, "PRAGMA table_info(orders)")]
            if "user_id" not in cols:
                _execute(conn, "ALTER TABLE orders ADD COLUMN user_id TEXT")
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS order_logs (
                    id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    message_hi TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS documents (
                    id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    doc_type TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    storage_bucket TEXT NOT NULL,
                    storage_path TEXT NOT NULL,
                    is_receipt INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    created_at TEXT NOT NULL
                )
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS user_documents (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    doc_type TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                    storage_bucket TEXT NOT NULL DEFAULT 'citizen-docs',
                    storage_path TEXT NOT NULL,
                    file_size_kb INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id TEXT PRIMARY KEY,
                    actor_type TEXT NOT NULL,
                    actor_id TEXT,
                    action TEXT NOT NULL,
                    target_id TEXT,
                    details TEXT,
                    created_at TEXT NOT NULL
                )
                """,
            )
        else:
            # Ensure users table and user_id column exist on Supabase Postgres without touching existing data
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS public.users (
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
                )
                """,
            )
            _execute(conn, "ALTER TABLE public.orders ADD COLUMN IF NOT EXISTS user_id uuid")
            _execute(
                conn,
                """
                DO $$
                BEGIN
                    IF EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conname = 'orders_payment_status_check'
                          AND conrelid = 'public.orders'::regclass
                          AND position('VERIFICATION_PENDING' in pg_get_constraintdef(oid)) = 0
                    ) THEN
                        ALTER TABLE public.orders DROP CONSTRAINT orders_payment_status_check;
                        ALTER TABLE public.orders
                            ADD CONSTRAINT orders_payment_status_check
                            CHECK (payment_status IN ('NOT_REQUIRED', 'PENDING', 'VERIFICATION_PENDING', 'PAID', 'FAILED', 'REFUNDED'));
                    END IF;
                END $$;
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS public.user_documents (
                    id uuid primary key default gen_random_uuid(),
                    user_id uuid not null references public.users(id) on delete cascade,
                    doc_type text not null,
                    filename text not null,
                    content_type text not null default 'application/octet-stream',
                    storage_bucket text not null default 'citizen-docs',
                    storage_path text not null,
                    file_size_kb integer not null default 0,
                    created_at timestamptz not null default now()
                )
                """,
            )

        # Upsert all 20 schemes from backend/data/schemes_up_mp.json
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            schemes = json.load(f)

        now = _now_iso()
        for s in schemes:
            _execute(
                conn,
                """
                INSERT INTO schemes (
                    id, state_code, category, name_en, name_hi,
                    benefit_en, benefit_hi, description_en, description_hi,
                    official_url, eligibility_rules, eligibility_text_hi, eligibility_text_en,
                    required_documents, self_fill_steps_hi, agent_fee_inr, is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET
                    state_code = EXCLUDED.state_code,
                    category = EXCLUDED.category,
                    name_en = EXCLUDED.name_en,
                    name_hi = EXCLUDED.name_hi,
                    benefit_en = EXCLUDED.benefit_en,
                    benefit_hi = EXCLUDED.benefit_hi,
                    description_en = EXCLUDED.description_en,
                    description_hi = EXCLUDED.description_hi,
                    official_url = EXCLUDED.official_url,
                    eligibility_rules = EXCLUDED.eligibility_rules,
                    eligibility_text_hi = EXCLUDED.eligibility_text_hi,
                    eligibility_text_en = EXCLUDED.eligibility_text_en,
                    required_documents = EXCLUDED.required_documents,
                    self_fill_steps_hi = EXCLUDED.self_fill_steps_hi,
                    agent_fee_inr = EXCLUDED.agent_fee_inr,
                    is_active = EXCLUDED.is_active
                """,
                (
                    s["id"],
                    s["state_code"],
                    s["category"],
                    s["name_en"],
                    s["name_hi"],
                    s["benefit_en"],
                    s["benefit_hi"],
                    s["description_en"],
                    s["description_hi"],
                    s["official_url"],
                    json.dumps(s.get("eligibility_rules", {}), ensure_ascii=False),
                    s["eligibility_text_hi"],
                    s["eligibility_text_en"],
                    json.dumps(s.get("required_documents", []), ensure_ascii=False),
                    json.dumps(s.get("self_fill_steps_hi", []), ensure_ascii=False),
                    s.get("agent_fee_inr", 50),
                    True if is_postgres() else 1,
                    now,
                ),
            )

        # Seed 1 default admin agent if agents table is empty
        existing_agents = _query_one(conn, "SELECT COUNT(*) AS cnt FROM agents")
        if existing_agents and existing_agents["cnt"] == 0:
            default_phone = _normalize_phone(config.DEFAULT_AGENT_PHONE)
            _execute(
                conn,
                """
                INSERT INTO agents (id, name, phone, password_hash, role, state_scope, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    "Admin Agent",
                    default_phone,
                    hash_password(config.DEFAULT_AGENT_PASSWORD),
                    "admin",
                    "ALL",
                    True if is_postgres() else 1,
                    now,
                ),
            )

        conn.commit()
    finally:
        conn.close()


def _log_audit(conn, actor_type: str, actor_id: Optional[str], action: str, target_id: Optional[str] = None, details: Optional[Dict] = None) -> None:
    _execute(
        conn,
        """
        INSERT INTO audit_logs (id, actor_type, actor_id, action, target_id, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            actor_type,
            actor_id,
            action,
            target_id,
            json.dumps(details or {}, ensure_ascii=False),
            _now_iso(),
        ),
    )


def _format_scheme(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "state_code": row["state_code"],
        "category": row["category"],
        "name_en": row["name_en"],
        "name_hi": row["name_hi"],
        "benefit_en": row["benefit_en"],
        "benefit_hi": row["benefit_hi"],
        "description_en": row["description_en"],
        "description_hi": row["description_hi"],
        "official_url": row["official_url"],
        "eligibility_rules": _parse_json(row["eligibility_rules"], {}),
        "eligibility_text_hi": row["eligibility_text_hi"],
        "eligibility_text_en": row["eligibility_text_en"],
        "required_documents": _parse_json(row["required_documents"], []),
        "self_fill_steps_hi": _parse_json(row["self_fill_steps_hi"], []),
        "agent_fee_inr": row["agent_fee_inr"],
        "is_active": bool(row["is_active"]),
    }


def _matches_eligibility(
    rules: Dict[str, Any],
    age: Optional[int],
    gender: Optional[str],
    income: Optional[int],
    occupation: Optional[str],
) -> bool:
    if age is not None:
        if age < rules.get("min_age", 0) or age > rules.get("max_age", 120):
            return False
    if income is not None and rules.get("max_income") is not None:
        if income > rules["max_income"]:
            return False
    if gender and gender.lower() != "all":
        rule_gender = str(rules.get("gender", "all")).lower()
        if rule_gender != "all" and rule_gender != gender.lower():
            return False
    if occupation and occupation.lower() not in ("all", "other", ""):
        rule_occ = rules.get("occupation")
        if rule_occ and str(rule_occ).lower() != occupation.lower():
            return False
    return True


def list_schemes(
    state: Optional[str] = None,
    category: Optional[str] = None,
    age: Optional[int] = None,
    gender: Optional[str] = None,
    income: Optional[int] = None,
    occupation: Optional[str] = None,
) -> List[Dict[str, Any]]:
    conn = _get_conn()
    try:
        if state in ("UP", "MP"):
            rows = _query_all(
                conn,
                "SELECT * FROM schemes WHERE is_active = ? AND state_code IN (?, 'ALL') ORDER BY state_code DESC, id ASC",
                (True if is_postgres() else 1, state),
            )
        else:
            rows = _query_all(
                conn,
                "SELECT * FROM schemes WHERE is_active = ? ORDER BY state_code, id",
                (True if is_postgres() else 1,),
            )
    finally:
        conn.close()

    results = []
    for r in rows:
        s = _format_scheme(r)
        if category and category.lower() != "all" and s["category"].lower() != category.lower():
            continue
        if not _matches_eligibility(s["eligibility_rules"], age, gender, income, occupation):
            continue
        results.append(s)
    return results


def get_scheme(scheme_id: str) -> Optional[Dict[str, Any]]:
    conn = _get_conn()
    try:
        row = _query_one(conn, "SELECT * FROM schemes WHERE id = ?", (scheme_id,))
        return _format_scheme(row) if row else None
    finally:
        conn.close()


# ================= USER PROFILES (END-USER AUTH) =================
def _format_user(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": str(row["id"]),
        "phone": row["phone"],
        "name": row["name"],
        "state_code": row["state_code"],
        "district": row.get("district"),
        "age": row.get("age"),
        "gender": row.get("gender") or "all",
        "occupation": row.get("occupation") or "all",
        "annual_income_inr": row.get("annual_income_inr"),
        "preferred_language": row.get("preferred_language") or "hi",
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]) if row.get("updated_at") else None,
    }


def get_user_by_phone(phone: str) -> Optional[Dict[str, Any]]:
    norm = _normalize_phone(phone)
    conn = _get_conn()
    try:
        return _query_one(conn, "SELECT * FROM users WHERE phone = ?", (norm,))
    finally:
        conn.close()


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    conn = _get_conn()
    try:
        row = _query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
        return _format_user(row) if row else None
    finally:
        conn.close()


def create_user(payload: Dict[str, Any]) -> Dict[str, Any]:
    norm_phone = _normalize_phone(payload["phone"])
    conn = _get_conn()
    try:
        if _query_one(conn, "SELECT id FROM users WHERE phone = ?", (norm_phone,)):
            raise ValueError("यह मोबाइल नंबर पहले से रजिस्टर्ड है। कृपया लॉगिन करें।")
        user_id = str(uuid.uuid4())
        now = _now_iso()
        _execute(
            conn,
            """
            INSERT INTO users (
                id, phone, name, pin_hash, state_code, district, age, gender,
                occupation, annual_income_inr, preferred_language, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                norm_phone,
                payload["name"],
                hash_password(payload["pin"]),
                payload.get("state_code", "UP"),
                payload.get("district"),
                payload.get("age"),
                payload.get("gender", "all"),
                payload.get("occupation", "all"),
                payload.get("annual_income_inr"),
                payload.get("preferred_language", "hi"),
                now,
                now,
            ),
        )
        # Link any prior guest orders with same phone to this user profile
        _execute(
            conn,
            "UPDATE orders SET user_id = ? WHERE citizen_phone = ? AND user_id IS NULL",
            (user_id, norm_phone),
        )
        _log_audit(conn, "user", user_id, "REGISTER_USER", norm_phone)
        conn.commit()
        row = _query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
        return _format_user(row)
    finally:
        conn.close()


def update_user(user_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    conn = _get_conn()
    try:
        existing = _query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
        if not existing:
            return None
        _execute(
            conn,
            """
            UPDATE users SET
                name = ?, state_code = ?, district = ?, age = ?, gender = ?,
                occupation = ?, annual_income_inr = ?, preferred_language = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.get("name") or existing["name"],
                payload.get("state_code") or existing["state_code"],
                payload.get("district") if payload.get("district") is not None else existing.get("district"),
                payload.get("age") if payload.get("age") is not None else existing.get("age"),
                payload.get("gender") or existing.get("gender") or "all",
                payload.get("occupation") if payload.get("occupation") is not None else existing.get("occupation"),
                payload.get("annual_income_inr") if payload.get("annual_income_inr") is not None else existing.get("annual_income_inr"),
                payload.get("preferred_language") or existing.get("preferred_language") or "hi",
                _now_iso(),
                user_id,
            ),
        )
        conn.commit()
        row = _query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
        return _format_user(row)
    finally:
        conn.close()


def get_user_orders_and_stats(phone: str) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    norm = _normalize_phone(phone)
    conn = _get_conn()
    try:
        rows = _query_all(
            conn,
            "SELECT tracking_code FROM orders WHERE citizen_phone = ? ORDER BY created_at DESC",
            (norm,),
        )
        codes = [r["tracking_code"] for r in rows]
    finally:
        conn.close()

    orders = [o for c in codes if (o := get_order_by_tracking(c))]
    stats = {
        "total_orders": len(orders),
        "manual_count": sum(1 for o in orders if o["mode"] == "SELF_FREE"),
        "ai_assisted_count": sum(1 for o in orders if o["mode"] == "AGENT_PAID"),
        "completed_count": sum(1 for o in orders if o["status"] == "COMPLETED"),
        "paid_total_inr": sum(int(o["fee_inr"] or 0) for o in orders if o["payment_status"] == "PAID"),
    }
    return orders, stats


# ================= AGENTS (BACKGROUND OPS) =================
def get_agent_by_phone(phone: str) -> Optional[Dict[str, Any]]:
    norm = _normalize_phone(phone)
    conn = _get_conn()
    try:
        return _query_one(conn, "SELECT * FROM agents WHERE phone = ?", (norm,))
    finally:
        conn.close()


def upsert_agent(payload: Dict[str, Any], actor_id: Optional[str] = None) -> Dict[str, Any]:
    norm_phone = _normalize_phone(payload["phone"])
    conn = _get_conn()
    try:
        existing = _query_one(conn, "SELECT * FROM agents WHERE phone = ?", (norm_phone,))
        now = _now_iso()
        is_active_val = (True if payload.get("is_active", True) else False) if is_postgres() else (1 if payload.get("is_active", True) else 0)

        if existing:
            pw_hash = hash_password(payload["password"]) if payload.get("password") else existing["password_hash"]
            _execute(
                conn,
                """
                UPDATE agents SET name = ?, password_hash = ?, role = ?, state_scope = ?, is_active = ?
                WHERE phone = ?
                """,
                (payload["name"], pw_hash, payload["role"], payload["state_scope"], is_active_val, norm_phone),
            )
            agent_id = existing["id"]
        else:
            if not payload.get("password"):
                raise ValueError("नए एजेंट के लिए पासवर्ड आवश्यक है।")
            agent_id = str(uuid.uuid4())
            _execute(
                conn,
                """
                INSERT INTO agents (id, name, phone, password_hash, role, state_scope, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    agent_id,
                    payload["name"],
                    norm_phone,
                    hash_password(payload["password"]),
                    payload["role"],
                    payload["state_scope"],
                    is_active_val,
                    now,
                ),
            )
        _log_audit(conn, "admin", actor_id, "UPSERT_AGENT", str(agent_id), {"phone": norm_phone, "role": payload["role"]})
        conn.commit()
        row = _query_one(conn, "SELECT id, name, phone, role, state_scope, is_active, created_at FROM agents WHERE id = ?", (agent_id,))
        row["id"] = str(row["id"])
        row["is_active"] = bool(row["is_active"])
        row["created_at"] = str(row["created_at"])
        return row
    finally:
        conn.close()


# ================= ORDERS & DOCUMENTS =================
def build_upi_intent(tracking_code: str, amount_inr: int) -> str:
    params = urllib.parse.urlencode(
        {
            "pa": config.MERCHANT_UPI_ID,
            "pn": config.MERCHANT_NAME,
            "tn": f"Yojana Sahayak {tracking_code}",
            "am": str(amount_inr),
            "cu": "INR",
        }
    )
    return f"upi://pay?{params}"


def create_order(payload: Dict[str, Any]) -> Dict[str, Any]:
    conn = _get_conn()
    try:
        norm_phone = _normalize_phone(payload["citizen_phone"])
        # Prevent duplicate active applications for the same citizen + scheme
        existing_active = _query_one(
            conn,
            """
            SELECT tracking_code FROM orders
            WHERE citizen_phone = ? AND scheme_id = ? AND status NOT IN ('COMPLETED', 'REJECTED')
            ORDER BY created_at DESC LIMIT 1
            """,
            (norm_phone, payload["scheme_id"]),
        )
        if existing_active:
            existing_code = existing_active["tracking_code"]
            conn.close()
            reused = get_order_by_tracking(existing_code)
            if reused:
                reused["duplicate_reused"] = True
                return reused

        order_id = str(uuid.uuid4())
        state_code = payload.get("state_code", "UP")
        tracking_code = f"YJ-{state_code}-{random.randint(1000, 9999)}"
        while _query_one(conn, "SELECT id FROM orders WHERE tracking_code = ?", (tracking_code,)):
            tracking_code = f"YJ-{state_code}-{random.randint(1000, 9999)}"

        linked_user = _query_one(conn, "SELECT id FROM users WHERE phone = ?", (norm_phone,))
        user_id = str(linked_user["id"]) if linked_user else None

        now = _now_iso()
        expires_at = (_now() + timedelta(days=15)).isoformat()
        is_paid_mode = payload["mode"] == "AGENT_PAID"
        fee_inr = config.AGENT_ASSIST_FEE_INR if is_paid_mode else 0
        payment_status = "PENDING" if is_paid_mode else "NOT_REQUIRED"
        init_msg = (
            "आवेदन दर्ज हुआ। कृपया डॉक्यूमेंट अपलोड करें और ₹50 UPI पेमेंट पूरा करें ताकि AI सहायक आपका फॉर्म तैयार करे।"
            if is_paid_mode
            else "मैनुअल (₹0) आवेदन आपके प्रोफाइल में सेव हो गया है। AI गाइड से आप सीधे .gov.in पर फॉर्म भर सकते हैं।"
        )

        _execute(
            conn,
            """
            INSERT INTO orders (
                id, tracking_code, scheme_id, user_id, citizen_name, citizen_phone,
                state_code, district, mode, fee_inr, payment_status, upi_utr,
                status, assigned_agent_id, notes_hi, dpdp_consent, expires_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order_id,
                tracking_code,
                payload["scheme_id"],
                user_id,
                payload["citizen_name"],
                norm_phone,
                state_code,
                payload.get("district"),
                payload["mode"],
                fee_inr,
                payment_status,
                None,
                "SUBMITTED",
                None,
                payload.get("notes_hi"),
                (True if payload["dpdp_consent"] else False) if is_postgres() else (1 if payload["dpdp_consent"] else 0),
                expires_at,
                now,
                now,
            ),
        )

        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order_id, "SUBMITTED", init_msg, now),
        )
        _log_audit(conn, "citizen", norm_phone, "CREATE_ORDER", tracking_code)
        conn.commit()
    finally:
        conn.close()
    return get_order_by_tracking(tracking_code)  # type: ignore


def _hydrate_order(conn, row: Dict[str, Any]) -> Dict[str, Any]:
    logs = _query_all(
        conn,
        "SELECT status, message_hi, created_at FROM order_logs WHERE order_id = ? ORDER BY created_at ASC",
        (row["id"],),
    )
    docs_rows = _query_all(
        conn,
        "SELECT id, doc_type, filename, storage_bucket, storage_path, is_receipt, expires_at, created_at FROM documents WHERE order_id = ? ORDER BY created_at ASC",
        (row["id"],),
    )

    documents = []
    receipt = None
    for d in docs_rows:
        signed_url = storage.get_signed_url(d["storage_bucket"], d["storage_path"], d["filename"], expires_in=300)
        item = {
            "id": str(d["id"]),
            "doc_type": d["doc_type"],
            "filename": d["filename"],
            "is_receipt": bool(d["is_receipt"]),
            "signed_url": signed_url,
            "expires_at": str(d["expires_at"]) if d["expires_at"] else None,
            "created_at": str(d["created_at"]),
        }
        if item["is_receipt"]:
            receipt = item
        else:
            documents.append(item)

    res = dict(row)
    res["id"] = str(res["id"])
    res["assigned_agent_id"] = str(res["assigned_agent_id"]) if res.get("assigned_agent_id") else None
    res["dpdp_consent"] = bool(res["dpdp_consent"])
    res["expires_at"] = str(res["expires_at"]) if res.get("expires_at") else None
    res["created_at"] = str(res["created_at"])
    res["updated_at"] = str(res["updated_at"])
    res["upi_intent_url"] = (
        build_upi_intent(res["tracking_code"], res["fee_inr"])
        if res["mode"] == "AGENT_PAID" and res["payment_status"] == "PENDING"
        else None
    )
    res["logs"] = [
        {"status": l["status"], "message_hi": l["message_hi"], "created_at": str(l["created_at"])}
        for l in logs
    ]
    res["documents"] = documents
    res["receipt"] = receipt
    res["duplicate_reused"] = False
    return res


def get_order_by_tracking(tracking_code: str) -> Optional[Dict[str, Any]]:
    conn = _get_conn()
    try:
        code = tracking_code.strip().upper()
        row = _query_one(
            conn,
            """
            SELECT o.*, s.name_hi AS scheme_name_hi, s.name_en AS scheme_name_en, s.official_url AS official_url
            FROM orders o
            LEFT JOIN schemes s ON o.scheme_id = s.id
            WHERE o.tracking_code = ?
            """,
            (code,),
        )
        return _hydrate_order(conn, row) if row else None
    finally:
        conn.close()


def citizen_lookup(phone: str, tracking_code: str) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    if _normalize_phone(phone) != _normalize_phone(order["citizen_phone"]):
        return None
    return order


def list_citizen_orders(phone: str) -> List[Dict[str, Any]]:
    norm = _normalize_phone(phone)
    conn = _get_conn()
    try:
        rows = _query_all(
            conn,
            """
            SELECT o.tracking_code, o.scheme_id, s.name_hi AS scheme_name_hi, s.name_en AS scheme_name_en,
                   o.status, o.mode, o.payment_status, o.created_at
            FROM orders o
            LEFT JOIN schemes s ON o.scheme_id = s.id
            WHERE o.citizen_phone = ?
            ORDER BY o.created_at DESC
            """,
            (norm,),
        )
        return [
            {
                "tracking_code": r["tracking_code"],
                "scheme_id": r["scheme_id"],
                "scheme_name_hi": r["scheme_name_hi"],
                "scheme_name_en": r["scheme_name_en"],
                "status": r["status"],
                "mode": r["mode"],
                "payment_status": r["payment_status"],
                "created_at": str(r["created_at"]),
            }
            for r in rows
        ]
    finally:
        conn.close()


def add_document(
    tracking_code: str,
    doc_type: str,
    filename: str,
    content: bytes,
    content_type: str,
    is_receipt: bool = False,
) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None

    code = order["tracking_code"]
    doc_id = str(uuid.uuid4())
    safe_name = os.path.basename(filename) or "document.bin"
    bucket = "official-receipts" if is_receipt else "citizen-docs"
    storage_path = f"{code}/{doc_id}_{safe_name}"

    storage.upload_file(bucket=bucket, storage_path=storage_path, content=content, content_type=content_type)

    now = _now_iso()
    expires_at = None if is_receipt else (_now() + timedelta(days=15)).isoformat()
    conn = _get_conn()
    try:
        _execute(
            conn,
            """
            INSERT INTO documents (id, order_id, doc_type, filename, storage_bucket, storage_path, is_receipt, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                order["id"],
                doc_type,
                safe_name,
                bucket,
                storage_path,
                True if (is_postgres() and is_receipt) else (False if is_postgres() else (1 if is_receipt else 0)),
                expires_at,
                now,
            ),
        )
        log_msg = (
            f"सरकारी रसीद अपलोड हो गई है ({safe_name})। आप नीचे से डाउनलोड कर सकते हैं।"
            if is_receipt
            else f"डॉक्यूमेंट अपलोड हुआ: {doc_type} ({safe_name})"
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], order["status"], log_msg, now),
        )
        _execute(conn, "UPDATE orders SET updated_at = ? WHERE id = ?", (now, order["id"]))
        conn.commit()
    finally:
        conn.close()
    return get_order_by_tracking(code)


def delete_citizen_documents(tracking_code: str, actor_type: str = "citizen", actor_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    conn = _get_conn()
    try:
        rows = _query_all(
            conn,
            "SELECT id, storage_bucket, storage_path FROM documents WHERE order_id = ? AND is_receipt = ?",
            (order["id"], False if is_postgres() else 0),
        )
        for r in rows:
            storage.delete_file(r["storage_bucket"], r["storage_path"])
        _execute(
            conn,
            "DELETE FROM documents WHERE order_id = ? AND is_receipt = ?",
            (order["id"], False if is_postgres() else 0),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                order["id"],
                order["status"],
                "DPDP सुरक्षा नियम के तहत नागरिक के अपलोड किए गए डॉक्यूमेंट्स डिलीट कर दिए गए हैं।",
                _now_iso(),
            ),
        )
        _log_audit(conn, actor_type, actor_id, "DELETE_CITIZEN_DOCS", order["tracking_code"], {"deleted_count": len(rows)})
        conn.commit()
    finally:
        conn.close()
    return get_order_by_tracking(order["tracking_code"])


def confirm_payment(tracking_code: str, upi_utr: str) -> Optional[Dict[str, Any]]:
    clean_utr = "".join(ch for ch in (upi_utr or "") if ch.isdigit())
    if not re.fullmatch(r"\d{12}", clean_utr):
        raise ValueError("सही 12-अंक का numeric UPI UTR / RRN नंबर डालें (उदाहरण: 412345678901)।")

    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    now = _now_iso()
    conn = _get_conn()
    try:
        # Reject reusing the same UTR on a different order
        dup = _query_one(
            conn,
            "SELECT tracking_code FROM orders WHERE upi_utr = ? AND tracking_code != ?",
            (clean_utr, order["tracking_code"]),
        )
        if dup:
            raise ValueError("यह UTR नंबर पहले किसी अन्य आवेदन में उपयोग किया जा चुका है।")

        _execute(
            conn,
            "UPDATE orders SET payment_status = 'VERIFICATION_PENDING', upi_utr = ?, updated_at = ? WHERE tracking_code = ?",
            (clean_utr, now, order["tracking_code"]),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                order["id"],
                order["status"],
                f"UTR {clean_utr} दर्ज हुआ। पेमेंट वेरिफिकेशन पेंडिंग है — वेरिफाई होते ही फॉर्म प्रक्रिया आगे बढ़ेगी।",
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_order_by_tracking(order["tracking_code"])


def mark_payment_verified_gateway(tracking_code: str, payment_ref: str) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    now = _now_iso()
    conn = _get_conn()
    try:
        _execute(
            conn,
            "UPDATE orders SET payment_status = 'PAID', status = 'FILLING', upi_utr = ?, updated_at = ? WHERE tracking_code = ?",
            (payment_ref, now, order["tracking_code"]),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                order["id"],
                "FILLING",
                f"₹{order['fee_inr']} पेमेंट गेटवे से ऑटो-वेरिफाई हो गया ({payment_ref})। AI सहायक सक्रिय!",
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_order_by_tracking(order["tracking_code"])


# ================= USER DOCUMENT VAULT =================
def add_vault_document(
    user_id: str,
    doc_type: str,
    filename: str,
    content: bytes,
    content_type: str,
) -> Dict[str, Any]:
    doc_id = str(uuid.uuid4())
    safe_name = os.path.basename(filename) or "document.bin"
    bucket = "citizen-docs"
    storage_path = f"vault/{user_id}/{doc_id}_{safe_name}"
    storage.upload_file(bucket=bucket, storage_path=storage_path, content=content, content_type=content_type)
    size_kb = max(1, round(len(content) / 1024))
    now = _now_iso()
    conn = _get_conn()
    try:
        _execute(
            conn,
            """
            INSERT INTO user_documents (id, user_id, doc_type, filename, content_type, storage_bucket, storage_path, file_size_kb, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_id, user_id, doc_type, safe_name, content_type, bucket, storage_path, size_kb, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {
        "id": doc_id,
        "doc_type": doc_type,
        "filename": safe_name,
        "content_type": content_type,
        "file_size_kb": size_kb,
        "signed_url": storage.get_signed_url(bucket, storage_path, safe_name, expires_in=300),
        "created_at": now,
    }


def list_vault_documents(user_id: str) -> List[Dict[str, Any]]:
    conn = _get_conn()
    try:
        rows = _query_all(
            conn,
            "SELECT * FROM user_documents WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        )
    finally:
        conn.close()
    return [
        {
            "id": str(r["id"]),
            "doc_type": r["doc_type"],
            "filename": r["filename"],
            "content_type": r.get("content_type") or "application/octet-stream",
            "file_size_kb": int(r.get("file_size_kb") or 0),
            "signed_url": storage.get_signed_url(r["storage_bucket"], r["storage_path"], r["filename"], expires_in=300),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


def delete_vault_document(user_id: str, doc_id: str) -> bool:
    conn = _get_conn()
    try:
        row = _query_one(
            conn,
            "SELECT * FROM user_documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        )
        if not row:
            return False
        storage.delete_file(row["storage_bucket"], row["storage_path"])
        _execute(conn, "DELETE FROM user_documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
        conn.commit()
        return True
    finally:
        conn.close()


def attach_vault_doc_to_order(user_id: str, tracking_code: str, vault_doc_id: str) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    conn = _get_conn()
    try:
        vdoc = _query_one(
            conn,
            "SELECT * FROM user_documents WHERE id = ? AND user_id = ?",
            (vault_doc_id, user_id),
        )
        if not vdoc:
            raise ValueError("वॉल्ट डॉक्यूमेंट नहीं मिला।")
        doc_id = str(uuid.uuid4())
        now = _now_iso()
        expires_at = (_now() + timedelta(days=15)).isoformat()
        _execute(
            conn,
            """
            INSERT INTO documents (id, order_id, doc_type, filename, storage_bucket, storage_path, is_receipt, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                order["id"],
                vdoc["doc_type"],
                vdoc["filename"],
                vdoc["storage_bucket"],
                vdoc["storage_path"],
                False if is_postgres() else 0,
                expires_at,
                now,
            ),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], order["status"], f"वॉल्ट से डॉक्यूमेंट जोड़ा गया: {vdoc['doc_type']} ({vdoc['filename']})", now),
        )
        _execute(conn, "UPDATE orders SET updated_at = ? WHERE id = ?", (now, order["id"]))
        conn.commit()
    finally:
        conn.close()
    return get_order_by_tracking(order["tracking_code"])


def list_agent_orders(status: Optional[str] = None, state_scope: str = "ALL") -> List[Dict[str, Any]]:
    conn = _get_conn()
    try:
        sql = "SELECT tracking_code FROM orders WHERE mode = 'AGENT_PAID'"
        params: List[Any] = []
        if status and status != "ALL":
            sql += " AND status = ?"
            params.append(status)
        if state_scope in ("UP", "MP"):
            sql += " AND state_code IN (?, 'ALL')"
            params.append(state_scope)
        sql += " ORDER BY created_at DESC"
        rows = _query_all(conn, sql, tuple(params))
        codes = [r["tracking_code"] for r in rows]
    finally:
        conn.close()
    return [o for c in codes if (o := get_order_by_tracking(c))]


def verify_order_payment(tracking_code: str, agent_id: str, verified: bool, note_hi: Optional[str] = None) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    now = _now_iso()
    new_pay_status = "PAID" if verified else "PENDING"
    new_status = "FILLING" if verified and order["status"] in ("SUBMITTED", "DOCS_CHECKED") else order["status"]
    msg = note_hi or ("₹50 UPI पेमेंट वेरिफाई हो गया है। फॉर्म भरने की प्रक्रिया शुरू।" if verified else "पेमेंट वेरिफाई नहीं हो सका, कृपया सही UTR जांचें।")

    conn = _get_conn()
    try:
        _execute(
            conn,
            "UPDATE orders SET payment_status = ?, status = ?, assigned_agent_id = ?, updated_at = ? WHERE tracking_code = ?",
            (new_pay_status, new_status, agent_id, now, order["tracking_code"]),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], new_status, msg, now),
        )
        _log_audit(conn, "agent", agent_id, "VERIFY_PAYMENT", order["tracking_code"], {"verified": verified})
        conn.commit()
    finally:
        conn.close()
    return get_order_by_tracking(order["tracking_code"])


def update_order_status(tracking_code: str, status: str, message_hi: str, agent_id: str, agent_name: str) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    now = _now_iso()
    expires_at = (_now() + timedelta(days=15)).isoformat() if status == "COMPLETED" else order["expires_at"]
    conn = _get_conn()
    try:
        _execute(
            conn,
            "UPDATE orders SET status = ?, assigned_agent_id = ?, expires_at = ?, updated_at = ? WHERE tracking_code = ?",
            (status, agent_id, expires_at, now, order["tracking_code"]),
        )
        if status == "COMPLETED":
            _execute(
                conn,
                "UPDATE documents SET expires_at = ? WHERE order_id = ? AND is_receipt = ?",
                (expires_at, order["id"], False if is_postgres() else 0),
            )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], status, f"[{agent_name}] {message_hi}", now),
        )
        _log_audit(conn, "agent", agent_id, "UPDATE_STATUS", order["tracking_code"], {"status": status})
        conn.commit()
    finally:
        conn.close()
    return get_order_by_tracking(order["tracking_code"])


def request_otp(tracking_code: str, agent_id: str, agent_name: str) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    now = _now_iso()
    msg_hi = f"सरकारी पोर्टल पर आधार/मोबाइल OTP की आवश्यकता है। कृपया WhatsApp पर OTP साझा करें।"
    conn = _get_conn()
    try:
        _execute(
            conn,
            "UPDATE orders SET status = 'OTP_REQUIRED', assigned_agent_id = ?, updated_at = ? WHERE tracking_code = ?",
            (agent_id, now, order["tracking_code"]),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], "OTP_REQUIRED", msg_hi, now),
        )
        _log_audit(conn, "agent", agent_id, "REQUEST_OTP", order["tracking_code"])
        conn.commit()
    finally:
        conn.close()

    phone_10 = _normalize_phone(order["citizen_phone"])
    wa_text = (
        f"नमस्ते {order['citizen_name']}, आपके {order['scheme_name_hi']} आवेदन "
        f"({order['tracking_code']}) के लिए सरकारी पोर्टल पर OTP आया है। कृपया अभी OTP साझा करें।"
    )
    whatsapp_url = f"https://wa.me/91{phone_10}?text={urllib.parse.quote(wa_text)}"
    return {
        "tracking_code": order["tracking_code"],
        "status": "OTP_REQUIRED",
        "whatsapp_url": whatsapp_url,
        "message_hi": msg_hi,
    }


def cleanup_expired_docs(actor_id: Optional[str] = "cron") -> int:
    now = _now_iso()
    conn = _get_conn()
    try:
        rows = _query_all(
            conn,
            "SELECT id, storage_bucket, storage_path FROM documents WHERE is_receipt = ? AND expires_at IS NOT NULL AND expires_at <= ?",
            (False if is_postgres() else 0, now),
        )
        for r in rows:
            storage.delete_file(r["storage_bucket"], r["storage_path"])
            _execute(conn, "DELETE FROM documents WHERE id = ?", (r["id"],))
        _log_audit(conn, "admin", actor_id, "CLEANUP_EXPIRED_DOCS", None, {"deleted_count": len(rows)})
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def upsert_schemes(schemes: List[Dict[str, Any]]) -> int:
    if not schemes:
        return 0
    conn = _get_conn()
    saved = 0
    now = _now_iso()
    try:
        for s in schemes:
            _execute(
                conn,
                """
                INSERT INTO schemes (
                    id, state_code, category, name_en, name_hi,
                    benefit_en, benefit_hi, description_en, description_hi,
                    official_url, eligibility_rules, eligibility_text_hi, eligibility_text_en,
                    required_documents, self_fill_steps_hi, agent_fee_inr, is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET
                    state_code = EXCLUDED.state_code,
                    category = EXCLUDED.category,
                    name_en = EXCLUDED.name_en,
                    name_hi = EXCLUDED.name_hi,
                    benefit_en = EXCLUDED.benefit_en,
                    benefit_hi = EXCLUDED.benefit_hi,
                    description_en = EXCLUDED.description_en,
                    description_hi = EXCLUDED.description_hi,
                    official_url = EXCLUDED.official_url,
                    eligibility_rules = EXCLUDED.eligibility_rules,
                    eligibility_text_hi = EXCLUDED.eligibility_text_hi,
                    eligibility_text_en = EXCLUDED.eligibility_text_en,
                    required_documents = EXCLUDED.required_documents,
                    self_fill_steps_hi = EXCLUDED.self_fill_steps_hi,
                    agent_fee_inr = EXCLUDED.agent_fee_inr,
                    is_active = EXCLUDED.is_active
                """,
                (
                    s["id"],
                    s["state_code"],
                    s["category"],
                    s["name_en"],
                    s["name_hi"],
                    s["benefit_en"],
                    s["benefit_hi"],
                    s["description_en"],
                    s["description_hi"],
                    s["official_url"],
                    json.dumps(s.get("eligibility_rules", {}), ensure_ascii=False),
                    s["eligibility_text_hi"],
                    s["eligibility_text_en"],
                    json.dumps(s.get("required_documents", []), ensure_ascii=False),
                    json.dumps(s.get("self_fill_steps_hi", []), ensure_ascii=False),
                    s.get("agent_fee_inr", 50),
                    True if is_postgres() else 1,
                    now,
                ),
            )
            saved += 1
        conn.commit()
    finally:
        conn.close()
    return saved
