"""Database persistence for Phase 5 Cloud Browser Sessions & audit events.

Security:
- Session URLs are encrypted at rest via AES-256-GCM (`encryption.encrypt_text`).
- NEVER stores cookies, OTPs, CAPTCHA answers, passwords, or raw form values.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from .. import db, encryption


def init_browser_schema(conn) -> None:
    """Create Phase 5 tables on SQLite (Postgres uses supabase/migrations/0004_cloud_browser_sessions.sql)."""
    if db.is_postgres():
        return
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS browser_sessions (
            id TEXT PRIMARY KEY,
            session_id TEXT UNIQUE NOT NULL,
            tracking_code TEXT NOT NULL,
            order_id TEXT,
            user_id TEXT,
            scheme_id TEXT NOT NULL,
            worker_session_id TEXT,
            status TEXT NOT NULL DEFAULT 'STARTING',
            execution_mode TEXT NOT NULL DEFAULT 'CLOUD_ASSISTED',
            current_url_encrypted TEXT,
            last_title TEXT NOT NULL DEFAULT '',
            pending_action TEXT,
            last_error TEXT,
            expires_at TEXT NOT NULL,
            last_activity_at TEXT NOT NULL,
            closed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS browser_session_events (
            id TEXT PRIMARY KEY,
            browser_session_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            summary TEXT NOT NULL,
            meta_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """,
    )


def _encrypt_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    return encryption.encrypt_text(url[:2048])


def _decrypt_url(enc: Optional[str]) -> str:
    if not enc:
        return ""
    try:
        return encryption.decrypt_text(enc)
    except Exception:
        return ""


def _serialize_row(row: Dict[str, Any], events: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    out = {
        "id": str(row["id"]),
        "session_id": row["session_id"],
        "tracking_code": row["tracking_code"],
        "scheme_id": row["scheme_id"],
        "status": row["status"],
        "execution_mode": row["execution_mode"],
        "current_url": _decrypt_url(row.get("current_url_encrypted")),
        "last_title": row.get("last_title") or "",
        "pending_action": row.get("pending_action"),
        "last_error": row.get("last_error"),
        "expires_at": str(row["expires_at"]),
        "last_activity_at": str(row["last_activity_at"]),
        "closed_at": str(row["closed_at"]) if row.get("closed_at") else None,
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }
    if events is not None:
        out["events"] = [
            {
                "event_type": e["event_type"],
                "summary": e["summary"],
                "meta": db._parse_json(e.get("meta_json"), {}),
                "created_at": str(e["created_at"]),
            }
            for e in events
        ]
    return out


def create_session_record(
    *,
    session_id: str,
    tracking_code: str,
    order_id: Optional[str],
    user_id: Optional[str],
    scheme_id: str,
    execution_mode: str,
    ttl_seconds: int,
    status: str = "ACTIVE",
    worker_session_id: Optional[str] = None,
    current_url: Optional[str] = None,
    last_title: str = "",
    pending_action: Optional[str] = None,
    last_error: Optional[str] = None,
) -> Dict[str, Any]:
    now_dt = datetime.now(timezone.utc)
    now = now_dt.isoformat()
    expires_at = (now_dt + timedelta(seconds=max(5, int(ttl_seconds)))).isoformat()
    rec_id = str(uuid.uuid4())
    with db._ConnCtx() as conn:
        db._execute(
            conn,
            """
            INSERT INTO browser_sessions (
                id, session_id, tracking_code, order_id, user_id, scheme_id,
                worker_session_id, status, execution_mode, current_url_encrypted,
                last_title, pending_action, last_error, expires_at, last_activity_at,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rec_id,
                session_id,
                tracking_code.upper(),
                order_id,
                user_id,
                scheme_id,
                worker_session_id,
                status,
                execution_mode,
                _encrypt_url(current_url),
                (last_title or "")[:200],
                pending_action,
                last_error[:300] if last_error else None,
                expires_at,
                now,
                now,
                now,
            ),
        )
        db._execute(
            conn,
            """
            INSERT INTO browser_session_events (id, browser_session_id, session_id, event_type, summary, meta_json, created_at)
            VALUES (?, ?, ?, 'SESSION_CREATED', ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                rec_id,
                session_id,
                f"Session initialized ({execution_mode}).",
                json.dumps({"status": status}),
                now,
            ),
        )
        conn.commit()
    return get_session_record(session_id)  # type: ignore


def get_session_record(session_id: str, include_events: bool = True) -> Optional[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        row = db._query_one(conn, "SELECT * FROM browser_sessions WHERE session_id = ?", (session_id,))
        if not row:
            return None
        events = (
            db._query_all(
                conn,
                "SELECT event_type, summary, meta_json, created_at FROM browser_session_events WHERE browser_session_id = ? ORDER BY created_at ASC LIMIT 100",
                (row["id"],),
            )
            if include_events
            else None
        )
    return _serialize_row(row, events=events)


def get_session_row_raw(session_id: str) -> Optional[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        return db._query_one(conn, "SELECT * FROM browser_sessions WHERE session_id = ?", (session_id,))


def list_sessions_for_order(tracking_code: str) -> List[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        rows = db._query_all(
            conn,
            "SELECT * FROM browser_sessions WHERE tracking_code = ? ORDER BY created_at DESC LIMIT 20",
            (tracking_code.strip().upper(),),
        )
    return [_serialize_row(r) for r in rows]


def update_session_record(
    session_id: str,
    *,
    status: Optional[str] = None,
    current_url: Optional[str] = None,
    last_title: Optional[str] = None,
    pending_action: Optional[str] = None,
    clear_pending_action: bool = False,
    last_error: Optional[str] = None,
    closed: bool = False,
    event_type: Optional[str] = None,
    event_summary: Optional[str] = None,
    event_meta: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    now = db._now_iso()
    with db._ConnCtx() as conn:
        row = db._query_one(conn, "SELECT id FROM browser_sessions WHERE session_id = ?", (session_id,))
        if not row:
            return None
        sets = ["last_activity_at = ?", "updated_at = ?"]
        params: List[Any] = [now, now]
        if status is not None:
            sets.append("status = ?")
            params.append(status)
        if current_url is not None:
            sets.append("current_url_encrypted = ?")
            params.append(_encrypt_url(current_url))
        if last_title is not None:
            sets.append("last_title = ?")
            params.append(last_title[:200])
        if clear_pending_action:
            sets.append("pending_action = NULL")
        elif pending_action is not None:
            sets.append("pending_action = ?")
            params.append(pending_action)
        if last_error is not None:
            sets.append("last_error = ?")
            params.append(last_error[:300])
        if closed:
            sets.append("closed_at = ?")
            params.append(now)
        params.append(session_id)
        db._execute(conn, f"UPDATE browser_sessions SET {', '.join(sets)} WHERE session_id = ?", tuple(params))

        if event_type and event_summary:
            db._execute(
                conn,
                """
                INSERT INTO browser_session_events (id, browser_session_id, session_id, event_type, summary, meta_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    row["id"],
                    session_id,
                    event_type[:48],
                    event_summary[:300],
                    json.dumps(event_meta or {}, ensure_ascii=False),
                    now,
                ),
            )
        conn.commit()
    return get_session_record(session_id)
