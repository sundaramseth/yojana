import json
import os
import sqlite3
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from . import config, storage
from .logging_config import get_logger
from .security import hash_password
from .validators import generate_tracking_code, normalize_phone, sanitize_filename, validate_utr

logger = get_logger("db")

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:
    psycopg = None
    dict_row = None

try:
    from psycopg_pool import ConnectionPool
except ImportError:
    ConnectionPool = None

DATA_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "schemes_up_mp.json")

_pg_pool = None

# Allowed forward/ops order status transitions (admin/agent can reject or recover carefully)
ALLOWED_STATUS_TRANSITIONS: Dict[str, set] = {
    "SUBMITTED": {"SUBMITTED", "DOCS_CHECKED", "FILLING", "OTP_REQUIRED", "COMPLETED", "REJECTED"},
    "DOCS_CHECKED": {"DOCS_CHECKED", "FILLING", "OTP_REQUIRED", "COMPLETED", "REJECTED"},
    "FILLING": {"FILLING", "DOCS_CHECKED", "OTP_REQUIRED", "COMPLETED", "REJECTED"},
    "OTP_REQUIRED": {"OTP_REQUIRED", "FILLING", "DOCS_CHECKED", "COMPLETED", "REJECTED"},
    "COMPLETED": {"COMPLETED"},
    "REJECTED": {"REJECTED", "SUBMITTED"},
}


def is_postgres() -> bool:
    return bool(config.DATABASE_URL)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().isoformat()


def _normalize_phone(phone: str) -> str:
    return normalize_phone(phone)


def _adapt_sql(sql: str) -> str:
    return sql.replace("?", "%s") if is_postgres() else sql


def _get_pool():
    global _pg_pool
    if _pg_pool is None and is_postgres() and ConnectionPool is not None:
        _pg_pool = ConnectionPool(
            config.DATABASE_URL,
            min_size=1,
            max_size=5,
            kwargs={"row_factory": dict_row},
            open=True,
        )
    return _pg_pool


def close_pool() -> None:
    global _pg_pool
    if _pg_pool is not None:
        try:
            _pg_pool.close()
        except Exception:
            pass
        _pg_pool = None


class _ConnCtx:
    """Unified connection wrapper supporting optional psycopg connection pooling."""

    def __init__(self):
        self._pooled = False
        self.conn = None

    def __enter__(self):
        if is_postgres():
            if psycopg is None:
                raise RuntimeError("psycopg is required when DATABASE_URL is set")
            pool = _get_pool()
            if pool is not None:
                self._ctx = pool.connection()
                self.conn = self._ctx.__enter__()
                self._pooled = True
                return self.conn
            self.conn = psycopg.connect(config.DATABASE_URL, row_factory=dict_row)
            return self.conn
        self.conn = sqlite3.connect(config.SQLITE_DB_PATH, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        if self._pooled:
            return self._ctx.__exit__(exc_type, exc, tb)
        if self.conn is not None:
            if exc_type is not None:
                try:
                    self.conn.rollback()
                except Exception:
                    pass
            self.conn.close()
        return False


def _get_conn():
    """Backward-compatible helper returning a raw DB connection (used by legacy scripts/tests)."""
    if is_postgres():
        if psycopg is None:
            raise RuntimeError("psycopg is required when DATABASE_URL is set")
        return psycopg.connect(config.DATABASE_URL, row_factory=dict_row)
    conn = sqlite3.connect(config.SQLITE_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _query_all(conn, sql: str, params: Tuple = ()) -> List[Dict[str, Any]]:
    cur = conn.cursor()
    cur.execute(_adapt_sql(sql), params)
    return [dict(r) for r in cur.fetchall()]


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


def _bool_val(v: bool):
    return bool(v) if is_postgres() else (1 if v else 0)


def _safe_add_sqlite_column(conn, table: str, col: str, col_def: str) -> None:
    cols = [r["name"] for r in _query_all(conn, f"PRAGMA table_info({table})")]
    if col not in cols:
        _execute(conn, f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")


def ping_db() -> bool:
    try:
        with _ConnCtx() as conn:
            row = _query_one(conn, "SELECT 1 AS ok")
            return bool(row and row.get("ok") == 1)
    except Exception:
        logger.warning("Database readiness ping failed")
        return False


def init_db() -> None:
    if not storage._use_supabase_storage():
        os.makedirs(config.UPLOAD_DIR, exist_ok=True)

    with _ConnCtx() as conn:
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
                    automation_policy TEXT NOT NULL DEFAULT 'GUIDED_MANUAL_ONLY',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT
                )
                """,
            )
            _safe_add_sqlite_column(conn, "schemes", "automation_policy", "TEXT NOT NULL DEFAULT 'GUIDED_MANUAL_ONLY'")
            _safe_add_sqlite_column(conn, "schemes", "updated_at", "TEXT")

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
                    failed_login_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT,
                    token_version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
            )
            _safe_add_sqlite_column(conn, "users", "failed_login_attempts", "INTEGER NOT NULL DEFAULT 0")
            _safe_add_sqlite_column(conn, "users", "locked_until", "TEXT")
            _safe_add_sqlite_column(conn, "users", "token_version", "INTEGER NOT NULL DEFAULT 1")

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
                    token_version INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT
                )
                """,
            )
            _safe_add_sqlite_column(conn, "agents", "token_version", "INTEGER NOT NULL DEFAULT 1")
            _safe_add_sqlite_column(conn, "agents", "updated_at", "TEXT")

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
                    application_channel TEXT NOT NULL DEFAULT 'GUIDED_MANUAL',
                    fee_inr INTEGER NOT NULL DEFAULT 0,
                    payment_status TEXT NOT NULL,
                    upi_utr TEXT,
                    status TEXT NOT NULL,
                    assigned_agent_id TEXT,
                    notes_hi TEXT,
                    portal_reference_no TEXT,
                    dpdp_consent INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
            )
            _safe_add_sqlite_column(conn, "orders", "user_id", "TEXT")
            _safe_add_sqlite_column(conn, "orders", "application_channel", "TEXT NOT NULL DEFAULT 'GUIDED_MANUAL'")
            _safe_add_sqlite_column(conn, "orders", "portal_reference_no", "TEXT")
            _execute(
                conn,
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_unique_upi_utr ON orders(upi_utr) WHERE upi_utr IS NOT NULL",
            )
            _execute(conn, "CREATE INDEX IF NOT EXISTS idx_orders_user_id ON orders(user_id)")
            _execute(conn, "CREATE INDEX IF NOT EXISTS idx_orders_phone ON orders(citizen_phone)")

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
                    content_type TEXT NOT NULL DEFAULT 'application/octet-stream',
                    storage_bucket TEXT NOT NULL,
                    storage_path TEXT NOT NULL,
                    is_encrypted INTEGER NOT NULL DEFAULT 0,
                    is_receipt INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    created_at TEXT NOT NULL
                )
                """,
            )
            _safe_add_sqlite_column(conn, "documents", "content_type", "TEXT NOT NULL DEFAULT 'application/octet-stream'")
            _safe_add_sqlite_column(conn, "documents", "is_encrypted", "INTEGER NOT NULL DEFAULT 0")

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
                    is_encrypted INTEGER NOT NULL DEFAULT 0,
                    expires_at TEXT,
                    created_at TEXT NOT NULL
                )
                """,
            )
            _safe_add_sqlite_column(conn, "user_documents", "is_encrypted", "INTEGER NOT NULL DEFAULT 0")
            _safe_add_sqlite_column(conn, "user_documents", "expires_at", "TEXT")

            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS payment_transactions (
                    id TEXT PRIMARY KEY,
                    order_id TEXT NOT NULL,
                    tracking_code TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'razorpay',
                    provider_order_id TEXT UNIQUE,
                    provider_payment_id TEXT UNIQUE,
                    amount_paise INTEGER NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'INR',
                    status TEXT NOT NULL DEFAULT 'CREATED',
                    raw_meta TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS razorpay_webhook_events (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    processed_at TEXT NOT NULL
                )
                """,
            )
            _execute(
                conn,
                """
                CREATE TABLE IF NOT EXISTS consent_records (
                    id TEXT PRIMARY KEY,
                    user_id TEXT,
                    tracking_code TEXT,
                    purpose TEXT NOT NULL,
                    policy_version TEXT NOT NULL DEFAULT 'v1.0',
                    granted INTEGER NOT NULL,
                    ip_hash TEXT,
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
            from .services import browser_sessions_db as _browser_db
            from .services import phase7_db as _phase7_db
            from .services import vault_db as _vault_db
            from .agents import orchestrator as _orch

            _vault_db.init_vault_intelligence_schema(conn)
            _orch.init_agent_schema(conn)
            _browser_db.init_browser_schema(conn)
            _phase7_db.init_phase7_schema(conn)
        else:
            # Non-destructive Postgres bootstrap aligned with supabase/migrations/*.sql
            migrations_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
                "supabase",
                "migrations",
            )
            for fname in (
                "0001_baseline_schema.sql",
                "0002_document_intelligence.sql",
                "0003_ai_agents_and_orchestration.sql",
                "0004_cloud_browser_sessions.sql",
                "0005_payments_tracking_and_support.sql",
            ):
                sql_path = os.path.join(migrations_dir, fname)
                if os.path.exists(sql_path):
                    with open(sql_path, "r", encoding="utf-8") as mf:
                        _execute(conn, mf.read())

        # Upsert the 20 curated schemes from backend/data/schemes_up_mp.json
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
                    required_documents, self_fill_steps_hi, agent_fee_inr, automation_policy, is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    s.get("automation_policy", "GUIDED_MANUAL_ONLY"),
                    _bool_val(True),
                    now,
                ),
            )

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
                    _bool_val(True),
                    now,
                ),
            )

        conn.commit()


def _log_audit(
    conn,
    actor_type: str,
    actor_id: Optional[str],
    action: str,
    target_id: Optional[str] = None,
    details: Optional[Dict] = None,
) -> None:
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


# ================= SCHEMES =================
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
        "automation_policy": row.get("automation_policy") or "GUIDED_MANUAL_ONLY",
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
    with _ConnCtx() as conn:
        if state in ("UP", "MP"):
            rows = _query_all(
                conn,
                "SELECT * FROM schemes WHERE is_active = ? AND state_code IN (?, 'ALL') ORDER BY state_code DESC, id ASC",
                (_bool_val(True), state),
            )
        else:
            rows = _query_all(
                conn,
                "SELECT * FROM schemes WHERE is_active = ? ORDER BY state_code, id",
                (_bool_val(True),),
            )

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
    with _ConnCtx() as conn:
        row = _query_one(conn, "SELECT * FROM schemes WHERE id = ?", (scheme_id,))
        return _format_scheme(row) if row else None


def upsert_schemes(schemes: List[Dict[str, Any]]) -> int:
    if not schemes:
        return 0
    saved = 0
    now = _now_iso()
    with _ConnCtx() as conn:
        for s in schemes:
            _execute(
                conn,
                """
                INSERT INTO schemes (
                    id, state_code, category, name_en, name_hi,
                    benefit_en, benefit_hi, description_en, description_hi,
                    official_url, eligibility_rules, eligibility_text_hi, eligibility_text_en,
                    required_documents, self_fill_steps_hi, agent_fee_inr, automation_policy, is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    s.get("automation_policy", "GUIDED_MANUAL_ONLY"),
                    _bool_val(True),
                    now,
                ),
            )
            saved += 1
        conn.commit()
    return saved


# ================= USERS (CITIZEN AUTH & LOCKOUT) =================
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
    with _ConnCtx() as conn:
        return _query_one(conn, "SELECT * FROM users WHERE phone = ?", (norm,))


def get_user_raw_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    with _ConnCtx() as conn:
        return _query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    row = get_user_raw_by_id(user_id)
    return _format_user(row) if row else None


def is_user_locked(raw_user: Dict[str, Any]) -> bool:
    locked_until = raw_user.get("locked_until")
    if not locked_until:
        return False
    try:
        dt = locked_until if isinstance(locked_until, datetime) else datetime.fromisoformat(str(locked_until))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt > _now()
    except Exception:
        return False


def record_failed_user_login(user_id: str, current_attempts: int) -> bool:
    """Increment failed attempts; lock account if threshold reached. Returns True if locked."""
    attempts = int(current_attempts or 0) + 1
    locked_until = None
    locked = False
    if attempts >= config.MAX_LOGIN_ATTEMPTS:
        locked_until = (_now() + timedelta(minutes=config.LOGIN_LOCKOUT_MINUTES)).isoformat()
        locked = True
    with _ConnCtx() as conn:
        _execute(
            conn,
            "UPDATE users SET failed_login_attempts = ?, locked_until = ?, updated_at = ? WHERE id = ?",
            (attempts, locked_until, _now_iso(), user_id),
        )
        if locked:
            _log_audit(conn, "system", user_id, "USER_ACCOUNT_LOCKED", user_id, {"attempts": attempts})
        conn.commit()
    return locked


def reset_user_login_failures(user_id: str) -> None:
    with _ConnCtx() as conn:
        _execute(
            conn,
            "UPDATE users SET failed_login_attempts = 0, locked_until = NULL, updated_at = ? WHERE id = ?",
            (_now_iso(), user_id),
        )
        conn.commit()


def bump_user_token_version(user_id: str) -> None:
    with _ConnCtx() as conn:
        _execute(
            conn,
            "UPDATE users SET token_version = COALESCE(token_version, 1) + 1, updated_at = ? WHERE id = ?",
            (_now_iso(), user_id),
        )
        _log_audit(conn, "user", user_id, "USER_LOGOUT_ALL", user_id)
        conn.commit()


def create_user(payload: Dict[str, Any]) -> Dict[str, Any]:
    norm_phone = _normalize_phone(payload["phone"])
    with _ConnCtx() as conn:
        if _query_one(conn, "SELECT id FROM users WHERE phone = ?", (norm_phone,)):
            raise ValueError("यह मोबाइल नंबर पहले से रजिस्टर्ड है। कृपया लॉगिन करें।")
        user_id = str(uuid.uuid4())
        now = _now_iso()
        _execute(
            conn,
            """
            INSERT INTO users (
                id, phone, name, pin_hash, state_code, district, age, gender,
                occupation, annual_income_inr, preferred_language, token_version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                1,
                now,
                now,
            ),
        )
        _execute(
            conn,
            "UPDATE orders SET user_id = ? WHERE citizen_phone = ? AND user_id IS NULL",
            (user_id, norm_phone),
        )
        _log_audit(conn, "user", user_id, "REGISTER_USER", user_id)
        conn.commit()
        row = _query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
        return _format_user(row)


def update_user(user_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    with _ConnCtx() as conn:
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
                payload.get("district") if "district" in payload else existing.get("district"),
                payload.get("age") if "age" in payload else existing.get("age"),
                payload.get("gender") or existing.get("gender") or "all",
                payload.get("occupation") if "occupation" in payload else existing.get("occupation"),
                payload.get("annual_income_inr") if "annual_income_inr" in payload else existing.get("annual_income_inr"),
                payload.get("preferred_language") or existing.get("preferred_language") or "hi",
                _now_iso(),
                user_id,
            ),
        )
        conn.commit()
        row = _query_one(conn, "SELECT * FROM users WHERE id = ?", (user_id,))
        return _format_user(row)


# ================= CONSENTS (DPDP AUDIT) =================
def record_consent(
    purpose: str,
    granted: bool,
    user_id: Optional[str] = None,
    tracking_code: Optional[str] = None,
    policy_version: str = "v1.0",
    ip_hash: Optional[str] = None,
) -> Dict[str, Any]:
    cid = str(uuid.uuid4())
    now = _now_iso()
    code = tracking_code.strip().upper() if tracking_code else None
    with _ConnCtx() as conn:
        _execute(
            conn,
            """
            INSERT INTO consent_records (id, user_id, tracking_code, purpose, policy_version, granted, ip_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (cid, user_id, code, purpose, policy_version, _bool_val(granted), ip_hash, now),
        )
        conn.commit()
    return {
        "id": cid,
        "user_id": user_id,
        "tracking_code": code,
        "purpose": purpose,
        "policy_version": policy_version,
        "granted": bool(granted),
        "created_at": now,
    }


def list_user_consents(user_id: str) -> List[Dict[str, Any]]:
    with _ConnCtx() as conn:
        rows = _query_all(
            conn,
            "SELECT * FROM consent_records WHERE user_id = ? ORDER BY created_at DESC LIMIT 100",
            (user_id,),
        )
    return [
        {
            "id": str(r["id"]),
            "user_id": str(r["user_id"]) if r.get("user_id") else None,
            "tracking_code": r.get("tracking_code"),
            "purpose": r["purpose"],
            "policy_version": r["policy_version"],
            "granted": bool(r["granted"]),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


# ================= AGENTS =================
def get_agent_by_phone(phone: str) -> Optional[Dict[str, Any]]:
    norm = _normalize_phone(phone)
    with _ConnCtx() as conn:
        return _query_one(conn, "SELECT * FROM agents WHERE phone = ?", (norm,))


def get_agent_by_id(agent_id: str) -> Optional[Dict[str, Any]]:
    with _ConnCtx() as conn:
        return _query_one(conn, "SELECT * FROM agents WHERE id = ?", (agent_id,))


def list_agents() -> List[Dict[str, Any]]:
    with _ConnCtx() as conn:
        rows = _query_all(
            conn,
            "SELECT id, name, phone, role, state_scope, is_active, created_at FROM agents ORDER BY created_at DESC",
        )
    return [
        {
            "id": str(r["id"]),
            "name": r["name"],
            "phone": r["phone"],
            "role": r["role"],
            "state_scope": r["state_scope"],
            "is_active": bool(r["is_active"]),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


def upsert_agent(payload: Dict[str, Any], actor_id: Optional[str] = None) -> Dict[str, Any]:
    norm_phone = _normalize_phone(payload["phone"])
    with _ConnCtx() as conn:
        existing = _query_one(conn, "SELECT * FROM agents WHERE phone = ?", (norm_phone,))
        now = _now_iso()
        is_active_val = _bool_val(payload.get("is_active", True))

        if existing:
            pw_hash = hash_password(payload["password"]) if payload.get("password") else existing["password_hash"]
            _execute(
                conn,
                """
                UPDATE agents SET name = ?, password_hash = ?, role = ?, state_scope = ?, is_active = ?, updated_at = ?
                WHERE phone = ?
                """,
                (payload["name"], pw_hash, payload["role"], payload["state_scope"], is_active_val, now, norm_phone),
            )
            agent_id = existing["id"]
        else:
            if not payload.get("password"):
                raise ValueError("नए एजेंट के लिए पासवर्ड आवश्यक है।")
            agent_id = str(uuid.uuid4())
            _execute(
                conn,
                """
                INSERT INTO agents (id, name, phone, password_hash, role, state_scope, is_active, token_version, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    agent_id,
                    payload["name"],
                    norm_phone,
                    hash_password(payload["password"]),
                    payload["role"],
                    payload["state_scope"],
                    is_active_val,
                    1,
                    now,
                    now,
                ),
            )
        _log_audit(conn, "admin", actor_id, "UPSERT_AGENT", str(agent_id), {"role": payload["role"]})
        conn.commit()
        row = _query_one(
            conn,
            "SELECT id, name, phone, role, state_scope, is_active, created_at FROM agents WHERE id = ?",
            (agent_id,),
        )
        row["id"] = str(row["id"])
        row["is_active"] = bool(row["is_active"])
        row["created_at"] = str(row["created_at"])
        return row


# ================= ORDERS & BATCH HYDRATION =================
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


def _hydrate_orders_batch(conn, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Batch-load order_logs and documents for all rows in 2 SQL queries (eliminates N+1 DB storm)."""
    if not rows:
        return []
    order_ids = [r["id"] for r in rows]
    placeholders = ",".join("?" for _ in order_ids)

    logs_rows = _query_all(
        conn,
        f"SELECT order_id, status, message_hi, created_at FROM order_logs WHERE order_id IN ({placeholders}) ORDER BY created_at ASC",
        tuple(order_ids),
    )
    docs_rows = _query_all(
        conn,
        f"""
        SELECT id, order_id, doc_type, filename, content_type, storage_bucket, storage_path,
               is_encrypted, is_receipt, expires_at, created_at
        FROM documents WHERE order_id IN ({placeholders}) ORDER BY created_at ASC
        """,
        tuple(order_ids),
    )

    logs_by_order: Dict[str, List[Dict[str, Any]]] = {}
    for l in logs_rows:
        oid = str(l["order_id"])
        logs_by_order.setdefault(oid, []).append(
            {"status": l["status"], "message_hi": l["message_hi"], "created_at": str(l["created_at"])}
        )

    docs_by_order: Dict[str, List[Dict[str, Any]]] = {}
    receipt_by_order: Dict[str, Dict[str, Any]] = {}
    for d in docs_rows:
        oid = str(d["order_id"])
        is_enc = bool(d.get("is_encrypted", False))
        ctype = d.get("content_type") or "application/octet-stream"
        signed_url = storage.get_signed_url(
            d["storage_bucket"],
            d["storage_path"],
            d["filename"],
            content_type=ctype,
            is_encrypted=is_enc,
            expires_in=300,
        )
        item = {
            "id": str(d["id"]),
            "doc_type": d["doc_type"],
            "filename": d["filename"],
            "is_receipt": bool(d["is_receipt"]),
            "is_encrypted": is_enc,
            "signed_url": signed_url,
            "expires_at": str(d["expires_at"]) if d.get("expires_at") else None,
            "created_at": str(d["created_at"]),
        }
        if item["is_receipt"]:
            receipt_by_order[oid] = item
        else:
            docs_by_order.setdefault(oid, []).append(item)

    results = []
    for row in rows:
        oid = str(row["id"])
        res = dict(row)
        res["id"] = oid
        res["user_id"] = str(res["user_id"]) if res.get("user_id") else None
        res["assigned_agent_id"] = str(res["assigned_agent_id"]) if res.get("assigned_agent_id") else None
        res["application_channel"] = res.get("application_channel") or "GUIDED_MANUAL"
        res["dpdp_consent"] = bool(res["dpdp_consent"])
        res["expires_at"] = str(res["expires_at"]) if res.get("expires_at") else None
        res["created_at"] = str(res["created_at"])
        res["updated_at"] = str(res["updated_at"])
        res["upi_intent_url"] = (
            build_upi_intent(res["tracking_code"], res["fee_inr"])
            if res["mode"] == "AGENT_PAID" and res["payment_status"] == "PENDING"
            else None
        )
        res["logs"] = logs_by_order.get(oid, [])
        res["documents"] = docs_by_order.get(oid, [])
        res["receipt"] = receipt_by_order.get(oid)
        raw_ws = (res.get("workflow_status") or "").strip().upper()
        portal_ok = bool(res.get("portal_confirmed", False)) or bool((res.get("portal_reference_no") or "").strip())
        if not raw_ws or raw_ws == "DRAFT":
            if res["payment_status"] == "PAID":
                if res["status"] == "COMPLETED" and portal_ok:
                    computed_ws = "SUBMITTED"
                elif res["status"] == "OTP_REQUIRED":
                    computed_ws = "USER_REVIEW_REQUIRED"
                elif res["status"] == "FILLING":
                    computed_ws = "FORM_FILLING"
                else:
                    computed_ws = "PAYMENT_SUCCESSFUL"
            elif res["mode"] == "AGENT_PAID" and res["payment_status"] in ("PENDING", "FAILED", "VERIFICATION_PENDING"):
                computed_ws = "PAYMENT_PENDING"
            elif res["status"] == "COMPLETED" and portal_ok:
                computed_ws = "SUBMITTED"
            elif res["status"] == "OTP_REQUIRED":
                computed_ws = "USER_REVIEW_REQUIRED"
            elif res["status"] == "FILLING":
                computed_ws = "FORM_FILLING"
            elif res["mode"] == "SELF_FREE":
                computed_ws = "READY_FOR_APPLICATION"
            else:
                computed_ws = "DRAFT"
            res["workflow_status"] = computed_ws
        else:
            res["workflow_status"] = raw_ws
        res["refund_status"] = res.get("refund_status") or "NONE"
        res["portal_confirmed"] = bool(res.get("portal_confirmed", False))
        from .services.workflow_status import compute_pending_actions as _pending_fn
        res["pending_actions"] = _pending_fn(res)
        res["duplicate_reused"] = False
        res["order_token"] = None
        results.append(res)
    return results


def get_order_by_tracking(tracking_code: str) -> Optional[Dict[str, Any]]:
    code = (tracking_code or "").strip().upper()
    with _ConnCtx() as conn:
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
        if not row:
            return None
        return _hydrate_orders_batch(conn, [row])[0]


def get_user_orders_and_stats(user_id: str, phone: Optional[str] = None) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    norm_phone = _normalize_phone(phone) if phone else ""
    with _ConnCtx() as conn:
        if norm_phone:
            rows = _query_all(
                conn,
                """
                SELECT o.*, s.name_hi AS scheme_name_hi, s.name_en AS scheme_name_en, s.official_url AS official_url
                FROM orders o
                LEFT JOIN schemes s ON o.scheme_id = s.id
                WHERE o.user_id = ? OR (o.user_id IS NULL AND o.citizen_phone = ?)
                ORDER BY o.created_at DESC
                """,
                (user_id, norm_phone),
            )
        else:
            rows = _query_all(
                conn,
                """
                SELECT o.*, s.name_hi AS scheme_name_hi, s.name_en AS scheme_name_en, s.official_url AS official_url
                FROM orders o
                LEFT JOIN schemes s ON o.scheme_id = s.id
                WHERE o.user_id = ?
                ORDER BY o.created_at DESC
                """,
                (user_id,),
            )
        orders = _hydrate_orders_batch(conn, rows)

    stats = {
        "total_orders": len(orders),
        "manual_count": sum(1 for o in orders if o["mode"] == "SELF_FREE"),
        "ai_assisted_count": sum(1 for o in orders if o["mode"] == "AGENT_PAID"),
        "completed_count": sum(1 for o in orders if o["status"] == "COMPLETED"),
        "paid_total_inr": sum(int(o["fee_inr"] or 0) for o in orders if o["payment_status"] == "PAID"),
    }
    return orders, stats


def create_order(payload: Dict[str, Any], authenticated_user_id: Optional[str] = None) -> Dict[str, Any]:
    norm_phone = _normalize_phone(payload["citizen_phone"])
    with _ConnCtx() as conn:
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
            row = _query_one(
                conn,
                """
                SELECT o.*, s.name_hi AS scheme_name_hi, s.name_en AS scheme_name_en, s.official_url AS official_url
                FROM orders o
                LEFT JOIN schemes s ON o.scheme_id = s.id
                WHERE o.tracking_code = ?
                """,
                (existing_code,),
            )
            if row:
                reused = _hydrate_orders_batch(conn, [row])[0]
                reused["duplicate_reused"] = True
                return reused

        order_id = str(uuid.uuid4())
        state_code = payload.get("state_code", "UP")
        if state_code not in ("UP", "MP", "ALL"):
            state_code = "UP"
        tracking_code = generate_tracking_code(state_code)
        while _query_one(conn, "SELECT id FROM orders WHERE tracking_code = ?", (tracking_code,)):
            tracking_code = generate_tracking_code(state_code)

        # Ownership rule: only bind user_id from authenticated JWT (never blindly bind guest order to someone else's account)
        user_id = authenticated_user_id

        now = _now_iso()
        expires_at = (_now() + timedelta(days=config.ORDER_DOC_RETENTION_DAYS)).isoformat()
        is_paid_mode = payload["mode"] == "AGENT_PAID"
        fee_inr = config.AGENT_ASSIST_FEE_INR if is_paid_mode else 0
        payment_status = "PENDING" if is_paid_mode else "NOT_REQUIRED"
        channel = payload.get("application_channel") or "GUIDED_MANUAL"
        init_msg = (
            "आवेदन दर्ज हुआ। कृपया डॉक्यूमेंट अपलोड करें और ₹50 ऑनलाइन पेमेंट पूरा करें ताकि AI सहायक आगे बढ़े।"
            if is_paid_mode
            else "मैनुअल (₹0) आवेदन आपके प्रोफाइल में सेव हो गया है। AI गाइड से आप सीधे .gov.in पर फॉर्म भर सकते हैं।"
        )

        init_workflow_status = "PAYMENT_PENDING" if is_paid_mode else "READY_FOR_APPLICATION"
        _execute(
            conn,
            """
            INSERT INTO orders (
                id, tracking_code, scheme_id, user_id, citizen_name, citizen_phone,
                state_code, district, mode, application_channel, fee_inr, payment_status, upi_utr,
                status, workflow_status, assigned_agent_id, notes_hi, dpdp_consent, expires_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                channel,
                fee_inr,
                payment_status,
                None,
                "SUBMITTED",
                init_workflow_status,
                None,
                payload.get("notes_hi"),
                _bool_val(bool(payload["dpdp_consent"])),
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
        _execute(
            conn,
            """
            INSERT INTO consent_records (id, user_id, tracking_code, purpose, policy_version, granted, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (str(uuid.uuid4()), user_id, tracking_code, "APPLICATION_STORAGE", "v1.0", _bool_val(True), now),
        )
        _log_audit(conn, "user" if user_id else "citizen", user_id or "guest", "CREATE_ORDER", tracking_code)
        conn.commit()
    return get_order_by_tracking(tracking_code)  # type: ignore


def citizen_lookup(phone: str, tracking_code: str) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    if _normalize_phone(phone) != _normalize_phone(order["citizen_phone"]):
        return None
    return order


def list_citizen_orders(phone: str, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
    norm = _normalize_phone(phone)
    with _ConnCtx() as conn:
        if user_id:
            rows = _query_all(
                conn,
                """
                SELECT o.tracking_code, o.scheme_id, s.name_hi AS scheme_name_hi, s.name_en AS scheme_name_en,
                       o.status, o.mode, o.payment_status, o.created_at
                FROM orders o
                LEFT JOIN schemes s ON o.scheme_id = s.id
                WHERE o.user_id = ? OR (o.user_id IS NULL AND o.citizen_phone = ?)
                ORDER BY o.created_at DESC
                """,
                (user_id, norm),
            )
        else:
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


# ================= DOCUMENTS & VAULT (ISOLATED COPY-ON-ATTACH) =================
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
    safe_name = sanitize_filename(filename, fallback_ext=".bin")
    bucket = "official-receipts" if is_receipt else "citizen-docs"
    storage_path = f"orders/{code}/{doc_id}_{safe_name}"

    is_encrypted = storage.upload_file(bucket=bucket, storage_path=storage_path, content=content, content_type=content_type)

    now = _now_iso()
    expires_at = None if is_receipt else (_now() + timedelta(days=config.ORDER_DOC_RETENTION_DAYS)).isoformat()
    with _ConnCtx() as conn:
        _execute(
            conn,
            """
            INSERT INTO documents (
                id, order_id, doc_type, filename, content_type, storage_bucket,
                storage_path, is_encrypted, is_receipt, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                order["id"],
                doc_type[:64],
                safe_name,
                content_type,
                bucket,
                storage_path,
                _bool_val(is_encrypted),
                _bool_val(is_receipt),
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
    return get_order_by_tracking(code)


def delete_citizen_documents(
    tracking_code: str,
    actor_type: str = "citizen",
    actor_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    with _ConnCtx() as conn:
        rows = _query_all(
            conn,
            "SELECT id, storage_bucket, storage_path FROM documents WHERE order_id = ? AND is_receipt = ?",
            (order["id"], _bool_val(False)),
        )
        for r in rows:
            # Guard against legacy shared Vault storage paths before deleting from object storage
            if not str(r["storage_path"]).startswith("vault/"):
                storage.delete_file(r["storage_bucket"], r["storage_path"])
        _execute(
            conn,
            "DELETE FROM documents WHERE order_id = ? AND is_receipt = ?",
            (order["id"], _bool_val(False)),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                order["id"],
                order["status"],
                "DPDP सुरक्षा नियम के तहत इस आवेदन के अपलोड किए गए डॉक्यूमेंट्स डिलीट कर दिए गए हैं।",
                _now_iso(),
            ),
        )
        _log_audit(conn, actor_type, actor_id, "DELETE_CITIZEN_DOCS", order["tracking_code"], {"deleted_count": len(rows)})
        conn.commit()
    return get_order_by_tracking(order["tracking_code"])


def add_vault_document(
    user_id: str,
    doc_type: str,
    filename: str,
    content: bytes,
    content_type: str,
) -> Dict[str, Any]:
    doc_id = str(uuid.uuid4())
    safe_name = sanitize_filename(filename, fallback_ext=".bin")
    bucket = "citizen-docs"
    storage_path = f"vault/{user_id}/{doc_id}_{safe_name}"
    is_encrypted = storage.upload_file(bucket=bucket, storage_path=storage_path, content=content, content_type=content_type)
    size_kb = max(1, round(len(content) / 1024))
    now = _now_iso()
    expires_at = (_now() + timedelta(days=config.VAULT_RETENTION_DAYS)).isoformat()
    with _ConnCtx() as conn:
        _execute(
            conn,
            """
            INSERT INTO user_documents (
                id, user_id, doc_type, filename, content_type, storage_bucket,
                storage_path, file_size_kb, is_encrypted, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_id, user_id, doc_type[:64], safe_name, content_type, bucket, storage_path, size_kb, _bool_val(is_encrypted), expires_at, now),
        )
        _log_audit(conn, "user", user_id, "UPLOAD_VAULT_DOC", doc_id, {"doc_type": doc_type[:64], "encrypted": is_encrypted})
        conn.commit()
    return {
        "id": doc_id,
        "doc_type": doc_type[:64],
        "filename": safe_name,
        "content_type": content_type,
        "file_size_kb": size_kb,
        "is_encrypted": is_encrypted,
        "expires_at": expires_at,
        "signed_url": storage.get_signed_url(
            bucket, storage_path, safe_name, content_type=content_type, is_encrypted=is_encrypted, expires_in=300
        ),
        "created_at": now,
    }


def list_vault_documents(user_id: str) -> List[Dict[str, Any]]:
    with _ConnCtx() as conn:
        rows = _query_all(
            conn,
            "SELECT * FROM user_documents WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        )
    return [
        {
            "id": str(r["id"]),
            "doc_type": r["doc_type"],
            "filename": r["filename"],
            "content_type": r.get("content_type") or "application/octet-stream",
            "file_size_kb": int(r.get("file_size_kb") or 0),
            "is_encrypted": bool(r.get("is_encrypted", False)),
            "expires_at": str(r["expires_at"]) if r.get("expires_at") else None,
            "signed_url": storage.get_signed_url(
                r["storage_bucket"],
                r["storage_path"],
                r["filename"],
                content_type=r.get("content_type") or "application/octet-stream",
                is_encrypted=bool(r.get("is_encrypted", False)),
                expires_in=300,
            ),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


def delete_vault_document(user_id: str, doc_id: str) -> bool:
    with _ConnCtx() as conn:
        row = _query_one(
            conn,
            "SELECT * FROM user_documents WHERE id = ? AND user_id = ?",
            (doc_id, user_id),
        )
        if not row:
            return False
        storage.delete_file(row["storage_bucket"], row["storage_path"])
        _execute(conn, "DELETE FROM user_documents WHERE id = ? AND user_id = ?", (doc_id, user_id))
        _log_audit(conn, "user", user_id, "DELETE_VAULT_DOC", doc_id)
        conn.commit()
        return True


def attach_vault_doc_to_order(user_id: str, tracking_code: str, vault_doc_id: str) -> Optional[Dict[str, Any]]:
    """Copy Vault file to an isolated order path (fixes shared-path deletion bug)."""
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    with _ConnCtx() as conn:
        vdoc = _query_one(
            conn,
            "SELECT * FROM user_documents WHERE id = ? AND user_id = ?",
            (vault_doc_id, user_id),
        )
        if not vdoc:
            raise ValueError("वॉल्ट डॉक्यूमेंट नहीं मिला।")
        doc_id = str(uuid.uuid4())
        dst_path = f"orders/{order['tracking_code']}/{doc_id}_{sanitize_filename(vdoc['filename'], '.bin')}"
        ctype = vdoc.get("content_type") or "application/octet-stream"
        copied_ok, is_encrypted = storage.copy_file(
            vdoc["storage_bucket"],
            vdoc["storage_path"],
            "citizen-docs",
            dst_path,
            content_type=ctype,
        )
        if not copied_ok:
            raise ValueError("वॉल्ट फाइल स्टोरेज में उपलब्ध नहीं है। कृपया दोबारा अपलोड करें।")

        now = _now_iso()
        expires_at = (_now() + timedelta(days=config.ORDER_DOC_RETENTION_DAYS)).isoformat()
        _execute(
            conn,
            """
            INSERT INTO documents (
                id, order_id, doc_type, filename, content_type, storage_bucket,
                storage_path, is_encrypted, is_receipt, expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                doc_id,
                order["id"],
                vdoc["doc_type"],
                vdoc["filename"],
                ctype,
                "citizen-docs",
                dst_path,
                _bool_val(is_encrypted),
                _bool_val(False),
                expires_at,
                now,
            ),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                order["id"],
                order["status"],
                f"वॉल्ट से डॉक्यूमेंट की सुरक्षित कॉपी जोड़ी गई: {vdoc['doc_type']} ({vdoc['filename']})",
                now,
            ),
        )
        _execute(conn, "UPDATE orders SET updated_at = ? WHERE id = ?", (now, order["id"]))
        conn.commit()
    return get_order_by_tracking(order["tracking_code"])


# ================= PAYMENTS (UTR + RAZORPAY BINDING & REPLAY PROTECTION) =================
def confirm_payment(tracking_code: str, upi_utr: str) -> Optional[Dict[str, Any]]:
    clean_utr = validate_utr(upi_utr)
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    if order["payment_status"] == "PAID":
        raise ValueError("इस आवेदन का पेमेंट पहले ही वेरिफाई हो चुका है।")

    now = _now_iso()
    with _ConnCtx() as conn:
        dup = _query_one(
            conn,
            "SELECT tracking_code FROM orders WHERE upi_utr = ? AND tracking_code != ?",
            (clean_utr, order["tracking_code"]),
        )
        if dup:
            raise ValueError("यह UTR नंबर पहले किसी अन्य आवेदन में उपयोग किया जा चुका है।")
        try:
            _execute(
                conn,
                "UPDATE orders SET payment_status = 'VERIFICATION_PENDING', upi_utr = ?, updated_at = ? WHERE tracking_code = ?",
                (clean_utr, now, order["tracking_code"]),
            )
        except Exception as exc:
            if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
                raise ValueError("यह UTR नंबर पहले किसी अन्य आवेदन में उपयोग किया जा चुका है।")
            raise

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
    return get_order_by_tracking(order["tracking_code"])


def create_payment_transaction(
    order_id: str,
    tracking_code: str,
    provider: str,
    provider_order_id: str,
    amount_paise: int,
    currency: str = "INR",
) -> None:
    now = _now_iso()
    with _ConnCtx() as conn:
        _execute(
            conn,
            """
            INSERT INTO payment_transactions (
                id, order_id, tracking_code, provider, provider_order_id,
                amount_paise, currency, status, raw_meta, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'CREATED', '{}', ?, ?)
            """,
            (str(uuid.uuid4()), order_id, tracking_code, provider, provider_order_id, amount_paise, currency, now, now),
        )
        conn.commit()


def get_payment_transaction_by_order_id(provider_order_id: str) -> Optional[Dict[str, Any]]:
    with _ConnCtx() as conn:
        return _query_one(
            conn,
            "SELECT * FROM payment_transactions WHERE provider_order_id = ?",
            (provider_order_id,),
        )


def mark_webhook_event_processed(event_id: str, event_type: str) -> bool:
    """Idempotency guard: returns False if event_id was already processed."""
    with _ConnCtx() as conn:
        existing = _query_one(conn, "SELECT event_id FROM razorpay_webhook_events WHERE event_id = ?", (event_id,))
        if existing:
            return False
        _execute(
            conn,
            "INSERT INTO razorpay_webhook_events (event_id, event_type, processed_at) VALUES (?, ?, ?)",
            (event_id, event_type, _now_iso()),
        )
        conn.commit()
        return True


def mark_payment_verified_gateway(
    tracking_code: str,
    payment_ref: str,
    provider_order_id: Optional[str] = None,
    amount_paise: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Atomically verify Razorpay order binding, amount, and prevent payment_id replay."""
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None

    expected_paise = int(order["fee_inr"]) * 100
    if amount_paise is not None and amount_paise != expected_paise:
        raise ValueError("भुगतान राशि आवेदन शुल्क से मेल नहीं खाती।")

    now = _now_iso()
    with _ConnCtx() as conn:
        # Check replay: payment_ref already bound to another order
        existing_pay = _query_one(
            conn,
            "SELECT tracking_code FROM payment_transactions WHERE provider_payment_id = ? AND tracking_code != ?",
            (payment_ref, order["tracking_code"]),
        )
        if existing_pay:
            raise ValueError("यह पेमेंट ID पहले किसी अन्य आवेदन में उपयोग हो चुकी है।")

        # Idempotent success if already verified with the same payment reference
        if order["payment_status"] == "PAID" and order.get("upi_utr") == payment_ref:
            return order

        if provider_order_id:
            tx = _query_one(
                conn,
                "SELECT * FROM payment_transactions WHERE provider_order_id = ?",
                (provider_order_id,),
            )
            if not tx or tx["tracking_code"] != order["tracking_code"]:
                raise ValueError("Razorpay ऑर्डर ID इस आवेदन से मेल नहीं खाती।")
            if int(tx["amount_paise"]) != expected_paise:
                raise ValueError("Razorpay ऑर्डर राशि आवेदन शुल्क से मेल नहीं खाती।")
            _execute(
                conn,
                """
                UPDATE payment_transactions
                SET provider_payment_id = ?, status = 'PAID', updated_at = ?
                WHERE provider_order_id = ?
                """,
                (payment_ref, now, provider_order_id),
            )

        _execute(
            conn,
            "UPDATE orders SET payment_status = 'PAID', status = 'FILLING', workflow_status = 'PAYMENT_SUCCESSFUL', upi_utr = ?, updated_at = ? WHERE tracking_code = ?",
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
        _log_audit(conn, "payment_gateway", "razorpay", "PAYMENT_VERIFIED", order["tracking_code"], {"amount_paise": expected_paise})
        conn.commit()
    return get_order_by_tracking(order["tracking_code"])


# ================= AGENT OPS =================
def list_agent_orders(status: Optional[str] = None, state_scope: str = "ALL") -> List[Dict[str, Any]]:
    with _ConnCtx() as conn:
        sql = """
            SELECT o.*, s.name_hi AS scheme_name_hi, s.name_en AS scheme_name_en, s.official_url AS official_url
            FROM orders o
            LEFT JOIN schemes s ON o.scheme_id = s.id
            WHERE o.mode = 'AGENT_PAID'
        """
        params: List[Any] = []
        if status and status != "ALL":
            sql += " AND o.status = ?"
            params.append(status)
        if state_scope in ("UP", "MP"):
            sql += " AND o.state_code IN (?, 'ALL')"
            params.append(state_scope)
        sql += " ORDER BY o.created_at DESC"
        rows = _query_all(conn, sql, tuple(params))
        return _hydrate_orders_batch(conn, rows)


def verify_order_payment(tracking_code: str, agent_id: str, verified: bool, note_hi: Optional[str] = None) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    now = _now_iso()
    new_pay_status = "PAID" if verified else "PENDING"
    new_status = "FILLING" if verified and order["status"] in ("SUBMITTED", "DOCS_CHECKED") else order["status"]
    new_workflow_status = "PAYMENT_SUCCESSFUL" if verified else "PAYMENT_PENDING"
    msg = note_hi or (
        "₹50 UPI पेमेंट वेरिफाई हो गया है। फॉर्म भरने की प्रक्रिया शुरू।"
        if verified
        else "पेमेंट वेरिफाई नहीं हो सका, कृपया सही UTR जांचें।"
    )
    with _ConnCtx() as conn:
        _execute(
            conn,
            "UPDATE orders SET payment_status = ?, status = ?, workflow_status = ?, assigned_agent_id = ?, updated_at = ? WHERE tracking_code = ?",
            (new_pay_status, new_status, new_workflow_status, agent_id, now, order["tracking_code"]),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], new_status, msg, now),
        )
        _log_audit(conn, "agent", agent_id, "VERIFY_PAYMENT", order["tracking_code"], {"verified": verified})
        conn.commit()
    return get_order_by_tracking(order["tracking_code"])


def update_order_status(tracking_code: str, status: str, message_hi: str, agent_id: str, agent_name: str) -> Optional[Dict[str, Any]]:
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    allowed = ALLOWED_STATUS_TRANSITIONS.get(order["status"], {status})
    if status not in allowed:
        raise ValueError(f"स्थिति '{order['status']}' से '{status}' में बदलाव की अनुमति नहीं है।")

    portal_ok = bool(order.get("portal_confirmed", False)) or bool((order.get("portal_reference_no") or "").strip())
    if status == "FILLING":
        new_ws = "FORM_FILLING"
    elif status == "OTP_REQUIRED":
        new_ws = "USER_REVIEW_REQUIRED"
    elif status == "COMPLETED":
        new_ws = "SUBMITTED" if portal_ok else "USER_REVIEW_REQUIRED"
    elif status == "REJECTED":
        new_ws = "MANUAL_ASSISTANCE_REQUIRED"
    elif status == "DOCS_CHECKED":
        new_ws = "PAYMENT_SUCCESSFUL" if order.get("payment_status") == "PAID" else "READY_FOR_APPLICATION"
    else:
        new_ws = order.get("workflow_status") or ("PAYMENT_PENDING" if order.get("mode") == "AGENT_PAID" and order.get("payment_status") != "PAID" else "READY_FOR_APPLICATION")

    now = _now_iso()
    expires_at = (_now() + timedelta(days=config.ORDER_DOC_RETENTION_DAYS)).isoformat() if status == "COMPLETED" else order["expires_at"]
    with _ConnCtx() as conn:
        _execute(
            conn,
            "UPDATE orders SET status = ?, workflow_status = ?, assigned_agent_id = ?, expires_at = ?, updated_at = ? WHERE tracking_code = ?",
            (status, new_ws, agent_id, expires_at, now, order["tracking_code"]),
        )
        if status == "COMPLETED":
            _execute(
                conn,
                "UPDATE documents SET expires_at = ? WHERE order_id = ? AND is_receipt = ?",
                (expires_at, order["id"], _bool_val(False)),
            )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], status, f"[{agent_name}] {message_hi}", now),
        )
        _log_audit(conn, "agent", agent_id, "UPDATE_STATUS", order["tracking_code"], {"status": status, "workflow_status": new_ws})
        conn.commit()
    return get_order_by_tracking(order["tracking_code"])


def request_otp(tracking_code: str, agent_id: str, agent_name: str) -> Optional[Dict[str, Any]]:
    """Notify citizen that portal requires OTP — NEVER asks citizen to share OTP via WhatsApp."""
    order = get_order_by_tracking(tracking_code)
    if not order:
        return None
    now = _now_iso()
    msg_hi = (
        "सरकारी पोर्टल पर OTP सत्यापन आवश्यक है। सुरक्षा के लिए अपना OTP किसी को WhatsApp या फोन पर न बताएं — "
        "कृपया सीधे आधिकारिक .gov.in पोर्टल / वेबसाइट सेशन में स्वयं दर्ज करें।"
    )
    with _ConnCtx() as conn:
        _execute(
            conn,
            "UPDATE orders SET status = 'OTP_REQUIRED', assigned_agent_id = ?, updated_at = ? WHERE tracking_code = ?",
            (agent_id, now, order["tracking_code"]),
        )
        _execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], "OTP_REQUIRED", f"[{agent_name}] {msg_hi}", now),
        )
        _log_audit(conn, "agent", agent_id, "NOTIFY_OTP_REQUIRED", order["tracking_code"])
        conn.commit()

    phone_10 = _normalize_phone(order["citizen_phone"])
    wa_text = (
        f"नमस्ते {order['citizen_name']}, आपके {order['scheme_name_hi']} आवेदन "
        f"({order['tracking_code']}) में सरकारी पोर्टल पर OTP सत्यापन चरण तैयार है। "
        f"कृपया सुरक्षित रूप से स्वयं आधिकारिक पोर्टल पर OTP दर्ज करें — OTP किसी के साथ साझा न करें।"
    )
    whatsapp_url = f"https://wa.me/91{phone_10}?text={urllib.parse.quote(wa_text)}"
    return {
        "tracking_code": order["tracking_code"],
        "status": "OTP_REQUIRED",
        "whatsapp_url": whatsapp_url,
        "message_hi": msg_hi,
    }


def cleanup_expired_docs(actor_id: Optional[str] = "cron") -> int:
    """Delete expired order documents (protecting legacy shared vault paths) and expired vault documents."""
    now = _now_iso()
    deleted_count = 0
    with _ConnCtx() as conn:
        rows = _query_all(
            conn,
            "SELECT id, storage_bucket, storage_path FROM documents WHERE is_receipt = ? AND expires_at IS NOT NULL AND expires_at <= ?",
            (_bool_val(False), now),
        )
        for r in rows:
            if not str(r["storage_path"]).startswith("vault/"):
                storage.delete_file(r["storage_bucket"], r["storage_path"])
            _execute(conn, "DELETE FROM documents WHERE id = ?", (r["id"],))
            deleted_count += 1

        vault_rows = _query_all(
            conn,
            "SELECT id, storage_bucket, storage_path FROM user_documents WHERE expires_at IS NOT NULL AND expires_at <= ?",
            (now,),
        )
        for vr in vault_rows:
            storage.delete_file(vr["storage_bucket"], vr["storage_path"])
            _execute(
                conn,
                "DELETE FROM field_correction_history WHERE field_id IN (SELECT id FROM document_extracted_fields WHERE document_id = ?)",
                (vr["id"],),
            )
            _execute(conn, "DELETE FROM document_extracted_fields WHERE document_id = ?", (vr["id"],))
            _execute(conn, "DELETE FROM document_extractions WHERE document_id = ?", (vr["id"],))
            _execute(conn, "DELETE FROM user_documents WHERE id = ?", (vr["id"],))
            deleted_count += 1

        _log_audit(conn, "admin", actor_id, "CLEANUP_EXPIRED_DOCS", None, {"deleted_count": deleted_count})
        conn.commit()
    return deleted_count
