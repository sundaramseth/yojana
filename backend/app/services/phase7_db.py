"""Phase 7 DB service — Refunds, Payment Failure/Receipt, Workflow Status, Support Requests,
Portal Runtime Configs, Admin KPIs & Audit Logs.

Works seamlessly on both SQLite (local/test) and PostgreSQL/Supabase.
"""

import json
import uuid
from typing import Any, Dict, List, Optional

from .. import config, db
from .workflow_status import compute_pending_actions, validate_workflow_transition


def init_phase7_schema(conn) -> None:
    """Create/alter Phase 7 tables & columns on SQLite (Postgres uses migration 0005)."""
    if db.is_postgres():
        return
    db._safe_add_sqlite_column(conn, "orders", "workflow_status", "TEXT NOT NULL DEFAULT 'DRAFT'")
    db._safe_add_sqlite_column(conn, "orders", "refund_status", "TEXT NOT NULL DEFAULT 'NONE'")
    db._safe_add_sqlite_column(conn, "orders", "portal_confirmed", "INTEGER NOT NULL DEFAULT 0")

    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS payment_refunds (
            id TEXT PRIMARY KEY,
            transaction_id TEXT,
            order_id TEXT NOT NULL,
            tracking_code TEXT NOT NULL,
            provider_refund_id TEXT UNIQUE,
            amount_paise INTEGER NOT NULL,
            currency TEXT NOT NULL DEFAULT 'INR',
            status TEXT NOT NULL DEFAULT 'REQUESTED',
            reason TEXT NOT NULL DEFAULT '',
            requested_by TEXT,
            processed_by TEXT,
            admin_note TEXT,
            processed_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS support_requests (
            id TEXT PRIMARY KEY,
            tracking_code TEXT,
            user_id TEXT,
            citizen_name TEXT NOT NULL,
            citizen_phone TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'OTHER',
            subject TEXT NOT NULL,
            message TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'OPEN',
            admin_note TEXT,
            resolved_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS portal_runtime_configs (
            portal_id TEXT PRIMARY KEY,
            automation_policy TEXT NOT NULL DEFAULT 'GUIDED_MANUAL_ONLY',
            enabled INTEGER NOT NULL DEFAULT 1,
            notes TEXT,
            updated_by TEXT,
            updated_at TEXT NOT NULL
        )
        """,
    )


# ================= PAYMENTS, REFUNDS & RECEIPTS =================

def find_reusable_created_transaction(tracking_code: str, amount_paise: int) -> Optional[Dict[str, Any]]:
    """Duplicate payment order guard: reuse an existing CREATED Razorpay order for same amount."""
    with db._ConnCtx() as conn:
        row = db._query_one(
            conn,
            """
            SELECT * FROM payment_transactions
            WHERE tracking_code = ? AND provider = 'razorpay' AND status = 'CREATED' AND amount_paise = ?
            ORDER BY created_at DESC LIMIT 1
            """,
            (tracking_code.strip().upper(), int(amount_paise)),
        )
    return row


def mark_payment_failed(
    *,
    provider_order_id: Optional[str],
    provider_payment_id: Optional[str] = None,
    reason: str = "Payment failed at gateway.",
) -> Optional[Dict[str, Any]]:
    now = db._now_iso()
    with db._ConnCtx() as conn:
        tx = None
        if provider_order_id:
            tx = db._query_one(
                conn,
                "SELECT * FROM payment_transactions WHERE provider_order_id = ?",
                (provider_order_id,),
            )
        if not tx:
            return None
        tracking_code = tx["tracking_code"]
        order = db._query_one(conn, "SELECT id, payment_status FROM orders WHERE tracking_code = ?", (tracking_code,))
        # NEVER downgrade an already PAID order on a stale failure webhook!
        if order and order["payment_status"] == "PAID":
            return {"tracking_code": tracking_code, "ignored": True, "reason": "already_paid"}

        db._execute(
            conn,
            "UPDATE payment_transactions SET status = 'FAILED', provider_payment_id = COALESCE(?, provider_payment_id), updated_at = ? WHERE id = ?",
            (provider_payment_id, now, tx["id"]),
        )
        db._execute(
            conn,
            "UPDATE orders SET payment_status = 'FAILED', workflow_status = 'PAYMENT_PENDING', updated_at = ? WHERE tracking_code = ?",
            (now, tracking_code),
        )
        if order:
            db._execute(
                conn,
                "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), order["id"], "SUBMITTED", f"भुगतान विफल रहा ({reason[:120]})। कृपया पुनः प्रयास करें।", now),
            )
        db._log_audit(conn, "payment_gateway", "razorpay", "PAYMENT_FAILED", tracking_code, {"reason": reason[:120]})
        conn.commit()
    return {"tracking_code": tracking_code, "status": "FAILED"}


def get_order_payments_and_refunds(tracking_code: str) -> Dict[str, Any]:
    code = tracking_code.strip().upper()
    with db._ConnCtx() as conn:
        txs = db._query_all(
            conn,
            "SELECT * FROM payment_transactions WHERE tracking_code = ? ORDER BY created_at DESC",
            (code,),
        )
        refs = db._query_all(
            conn,
            "SELECT * FROM payment_refunds WHERE tracking_code = ? ORDER BY created_at DESC",
            (code,),
        )
    return {
        "transactions": [
            {
                "id": str(t["id"]),
                "tracking_code": t["tracking_code"],
                "provider": t["provider"],
                "provider_order_id": t.get("provider_order_id"),
                "provider_payment_id": t.get("provider_payment_id"),
                "amount_paise": int(t["amount_paise"]),
                "amount_inr": round(int(t["amount_paise"]) / 100, 2),
                "currency": t.get("currency", "INR"),
                "status": t["status"],
                "created_at": str(t["created_at"]),
                "updated_at": str(t["updated_at"]),
            }
            for t in txs
        ],
        "refunds": [
            {
                "id": str(r["id"]),
                "tracking_code": r["tracking_code"],
                "provider_refund_id": r.get("provider_refund_id"),
                "amount_paise": int(r["amount_paise"]),
                "amount_inr": round(int(r["amount_paise"]) / 100, 2),
                "status": r["status"],
                "reason": r.get("reason", ""),
                "admin_note": r.get("admin_note"),
                "processed_at": str(r["processed_at"]) if r.get("processed_at") else None,
                "created_at": str(r["created_at"]),
            }
            for r in refs
        ],
    }


def create_refund_request(
    *,
    order: Dict[str, Any],
    reason: str,
    requested_by: str,
) -> Dict[str, Any]:
    if order["payment_status"] != "PAID":
        raise ValueError("Refund can only be requested for a verified PAID application.")
    code = order["tracking_code"]
    now = db._now_iso()
    with db._ConnCtx() as conn:
        active = db._query_one(
            conn,
            "SELECT * FROM payment_refunds WHERE tracking_code = ? AND status IN ('REQUESTED', 'PROCESSED')",
            (code,),
        )
        if active:
            raise ValueError(f"A refund already exists for this application (status: {active['status']}).")
        tx = db._query_one(
            conn,
            "SELECT id, amount_paise FROM payment_transactions WHERE tracking_code = ? AND status = 'PAID' ORDER BY updated_at DESC LIMIT 1",
            (code,),
        )
        amt = int(tx["amount_paise"]) if tx else int(order["fee_inr"]) * 100
        rid = str(uuid.uuid4())
        db._execute(
            conn,
            """
            INSERT INTO payment_refunds (
                id, transaction_id, order_id, tracking_code, amount_paise, currency,
                status, reason, requested_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'INR', 'REQUESTED', ?, ?, ?, ?)
            """,
            (rid, tx["id"] if tx else None, order["id"], code, amt, reason[:400], requested_by[:80], now, now),
        )
        db._execute(
            conn,
            "UPDATE orders SET refund_status = 'REQUESTED', updated_at = ? WHERE tracking_code = ?",
            (now, code),
        )
        db._execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], order["status"], "रिफंड अनुरोध दर्ज हो गया है — एडमिन समीक्षा पेंडिंग है।", now),
        )
        db._log_audit(conn, "user", requested_by, "REFUND_REQUESTED", code, {"amount_paise": amt})
        conn.commit()
    return {"id": rid, "tracking_code": code, "status": "REQUESTED", "amount_paise": amt, "amount_inr": round(amt / 100, 2)}


def process_refund_decision(
    *,
    refund_id: str,
    new_status: str,
    admin_id: str,
    provider_refund_id: Optional[str] = None,
    admin_note: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if new_status not in ("PROCESSED", "FAILED"):
        raise ValueError("Refund status must be PROCESSED or FAILED.")
    now = db._now_iso()
    with db._ConnCtx() as conn:
        ref = db._query_one(conn, "SELECT * FROM payment_refunds WHERE id = ?", (refund_id,))
        if not ref:
            return None
        if ref["status"] == "PROCESSED":
            raise ValueError("Refund has already been processed.")
        db._execute(
            conn,
            """
            UPDATE payment_refunds
            SET status = ?, provider_refund_id = COALESCE(?, provider_refund_id),
                processed_by = ?, admin_note = ?, processed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_status, provider_refund_id, admin_id, (admin_note or "")[:400], now, now, refund_id),
        )
        if new_status == "PROCESSED":
            db._execute(
                conn,
                "UPDATE orders SET payment_status = 'REFUNDED', refund_status = 'REFUNDED', updated_at = ? WHERE tracking_code = ?",
                (now, ref["tracking_code"]),
            )
            if ref.get("transaction_id"):
                db._execute(
                    conn,
                    "UPDATE payment_transactions SET status = 'REFUNDED', updated_at = ? WHERE id = ?",
                    (now, ref["transaction_id"]),
                )
        else:
            db._execute(
                conn,
                "UPDATE orders SET refund_status = 'FAILED', updated_at = ? WHERE tracking_code = ?",
                (now, ref["tracking_code"]),
            )
        db._execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                str(uuid.uuid4()),
                ref["order_id"],
                "REJECTED" if new_status == "PROCESSED" else "SUBMITTED",
                "₹50 रिफंड सफलतापूर्वक प्रोसेस हो गया है।" if new_status == "PROCESSED" else "रिफंड प्रक्रिया विफल रही — सपोर्ट से संपर्क करें।",
                now,
            ),
        )
        db._log_audit(conn, "admin", admin_id, f"REFUND_{new_status}", ref["tracking_code"], {"refund_id": refund_id})
        conn.commit()
    return {
        "id": refund_id,
        "tracking_code": ref["tracking_code"],
        "status": new_status,
        "provider_refund_id": provider_refund_id or ref.get("provider_refund_id"),
        "admin_note": admin_note,
        "processed_at": now,
    }


def apply_refund_webhook(
    *,
    provider_payment_id: str,
    provider_refund_id: str,
    amount_paise: int,
    status: str,
) -> Optional[Dict[str, Any]]:
    now = db._now_iso()
    with db._ConnCtx() as conn:
        tx = db._query_one(
            conn,
            "SELECT * FROM payment_transactions WHERE provider_payment_id = ?",
            (provider_payment_id,),
        )
        if not tx:
            return None
        code = tx["tracking_code"]
        existing = db._query_one(conn, "SELECT id FROM payment_refunds WHERE provider_refund_id = ?", (provider_refund_id,))
        if existing:
            db._execute(
                conn,
                "UPDATE payment_refunds SET status = ?, processed_at = ?, updated_at = ? WHERE id = ?",
                (status, now, now, existing["id"]),
            )
        else:
            db._execute(
                conn,
                """
                INSERT INTO payment_refunds (
                    id, transaction_id, order_id, tracking_code, provider_refund_id,
                    amount_paise, currency, status, reason, requested_by, processed_by,
                    processed_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'INR', ?, 'Gateway webhook refund', 'razorpay', 'razorpay', ?, ?, ?)
                """,
                (str(uuid.uuid4()), tx["id"], tx["order_id"], code, provider_refund_id, int(amount_paise), status, now, now, now),
            )
        if status == "PROCESSED":
            db._execute(conn, "UPDATE orders SET payment_status = 'REFUNDED', refund_status = 'REFUNDED', updated_at = ? WHERE tracking_code = ?", (now, code))
            db._execute(conn, "UPDATE payment_transactions SET status = 'REFUNDED', updated_at = ? WHERE id = ?", (now, tx["id"]))
        elif status == "FAILED":
            db._execute(conn, "UPDATE orders SET refund_status = 'FAILED', updated_at = ? WHERE tracking_code = ?", (now, code))
        db._log_audit(conn, "payment_gateway", "razorpay", f"WEBHOOK_REFUND_{status}", code, {"provider_refund_id": provider_refund_id})
        conn.commit()
    return {"tracking_code": code, "status": status}


def build_payment_receipt(order: Dict[str, Any]) -> Dict[str, Any]:
    if order["payment_status"] not in ("PAID", "REFUNDED"):
        raise ValueError("Payment receipt is available only for verified PAID or REFUNDED applications.")
    info = get_order_payments_and_refunds(order["tracking_code"])
    paid_tx = next((t for t in info["transactions"] if t["status"] in ("PAID", "REFUNDED")), None)
    return {
        "receipt_no": f"RCPT-{order['tracking_code']}",
        "tracking_code": order["tracking_code"],
        "scheme_id": order["scheme_id"],
        "scheme_name_en": order.get("scheme_name_en") or order["scheme_id"],
        "scheme_name_hi": order.get("scheme_name_hi") or order["scheme_id"],
        "citizen_name": order["citizen_name"],
        "amount_inr": int(order["fee_inr"]),
        "currency": "INR",
        "provider": paid_tx["provider"] if paid_tx else "upi",
        "provider_order_id": paid_tx.get("provider_order_id") if paid_tx else None,
        "payment_ref": order.get("upi_utr") or (paid_tx.get("provider_payment_id") if paid_tx else None),
        "payment_status": order["payment_status"],
        "refund_status": order.get("refund_status") or "NONE",
        "verified_at": paid_tx["updated_at"] if paid_tx else order["updated_at"],
        "merchant_name": config.MERCHANT_NAME,
        "disclaimer_en": config.DISCLAIMER_EN,
        "refunds": info["refunds"],
    }


# ================= WORKFLOW STATUS UPDATES =================

def update_order_workflow_status(
    *,
    tracking_code: str,
    target_status: str,
    actor_id: str,
    actor_role: str = "admin",
    portal_reference_no: Optional[str] = None,
    portal_confirmed: bool = False,
    note_hi: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    order = db.get_order_by_tracking(tracking_code)
    if not order:
        return None
    cur_ws = order.get("workflow_status") or "DRAFT"
    eff_ref = portal_reference_no if portal_reference_no is not None else order.get("portal_reference_no")
    eff_conf = bool(portal_confirmed or order.get("portal_confirmed"))
    validate_workflow_transition(
        cur_ws,
        target_status,
        portal_reference_no=eff_ref,
        portal_confirmed=eff_conf,
    )
    now = db._now_iso()
    tgt = target_status.upper()
    with db._ConnCtx() as conn:
        db._execute(
            conn,
            """
            UPDATE orders
            SET workflow_status = ?,
                portal_reference_no = COALESCE(?, portal_reference_no),
                portal_confirmed = ?,
                updated_at = ?
            WHERE tracking_code = ?
            """,
            (tgt, portal_reference_no, db._bool_val(eff_conf), now, order["tracking_code"]),
        )
        msg = note_hi or f"वर्कफ़्लो स्थिति अपडेट: {tgt}"
        db._execute(
            conn,
            "INSERT INTO order_logs (id, order_id, status, message_hi, created_at) VALUES (?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), order["id"], order["status"], msg[:400], now),
        )
        db._log_audit(conn, actor_role, actor_id, "WORKFLOW_STATUS_UPDATED", order["tracking_code"], {"from": cur_ws, "to": tgt, "portal_confirmed": eff_conf})
        conn.commit()
    return db.get_order_by_tracking(order["tracking_code"])


# ================= SUPPORT REQUESTS =================

def create_support_request(
    *,
    tracking_code: Optional[str],
    user_id: Optional[str],
    citizen_name: str,
    citizen_phone: str,
    category: str,
    subject: str,
    message: str,
) -> Dict[str, Any]:
    now = db._now_iso()
    tid = str(uuid.uuid4())
    code = tracking_code.strip().upper() if tracking_code else None
    phone = db._normalize_phone(citizen_phone)
    with db._ConnCtx() as conn:
        db._execute(
            conn,
            """
            INSERT INTO support_requests (
                id, tracking_code, user_id, citizen_name, citizen_phone,
                category, subject, message, status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)
            """,
            (tid, code, user_id, citizen_name[:100], phone, category, subject[:160], message[:1500], now, now),
        )
        db._log_audit(conn, "user", user_id or phone[-4:], "SUPPORT_TICKET_CREATED", code or tid, {"category": category})
        conn.commit()
    return {
        "id": tid,
        "tracking_code": code,
        "category": category,
        "subject": subject,
        "status": "OPEN",
        "created_at": now,
    }


def list_user_support_requests(user_id: str) -> List[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        rows = db._query_all(
            conn,
            "SELECT * FROM support_requests WHERE user_id = ? ORDER BY created_at DESC LIMIT 50",
            (user_id,),
        )
    return [
        {
            "id": str(r["id"]),
            "tracking_code": r.get("tracking_code"),
            "category": r["category"],
            "subject": r["subject"],
            "message": r["message"],
            "status": r["status"],
            "admin_note": r.get("admin_note"),
            "created_at": str(r["created_at"]),
            "updated_at": str(r["updated_at"]),
        }
        for r in rows
    ]


def admin_list_support_requests(status: Optional[str] = None) -> List[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        if status and status != "ALL":
            rows = db._query_all(conn, "SELECT * FROM support_requests WHERE status = ? ORDER BY created_at DESC LIMIT 100", (status,))
        else:
            rows = db._query_all(conn, "SELECT * FROM support_requests ORDER BY created_at DESC LIMIT 100")
    return [
        {
            "id": str(r["id"]),
            "tracking_code": r.get("tracking_code"),
            "citizen_name": r["citizen_name"],
            "citizen_phone": r["citizen_phone"],
            "category": r["category"],
            "subject": r["subject"],
            "message": r["message"],
            "status": r["status"],
            "admin_note": r.get("admin_note"),
            "resolved_by": r.get("resolved_by"),
            "created_at": str(r["created_at"]),
            "updated_at": str(r["updated_at"]),
        }
        for r in rows
    ]


def admin_update_support_request(
    *,
    ticket_id: str,
    status: str,
    admin_note: Optional[str],
    admin_id: str,
) -> Optional[Dict[str, Any]]:
    now = db._now_iso()
    with db._ConnCtx() as conn:
        row = db._query_one(conn, "SELECT id FROM support_requests WHERE id = ?", (ticket_id,))
        if not row:
            return None
        db._execute(
            conn,
            "UPDATE support_requests SET status = ?, admin_note = ?, resolved_by = ?, updated_at = ? WHERE id = ?",
            (status, (admin_note or "")[:500], admin_id, now, ticket_id),
        )
        db._log_audit(conn, "admin", admin_id, "SUPPORT_TICKET_UPDATED", ticket_id, {"status": status})
        conn.commit()
    return {"id": ticket_id, "status": status, "admin_note": admin_note, "updated_at": now}


# ================= ADMIN OVERVIEW, PORTAL CONFIG, AUDIT LOGS =================

def get_admin_overview() -> Dict[str, Any]:
    with db._ConnCtx() as conn:
        orders = db._query_all(conn, "SELECT status, workflow_status, payment_status, refund_status, fee_inr, mode FROM orders")
        open_tickets = db._query_one(conn, "SELECT COUNT(*) AS cnt FROM support_requests WHERE status IN ('OPEN', 'IN_PROGRESS')")
        pending_refunds = db._query_one(conn, "SELECT COUNT(*) AS cnt FROM payment_refunds WHERE status = 'REQUESTED'")
        total_tx = db._query_one(conn, "SELECT COUNT(*) AS cnt FROM payment_transactions")

    by_wf: Dict[str, int] = {}
    paid_count = 0
    paid_revenue_inr = 0
    failed_pay_count = 0
    refunded_count = 0
    failed_apps_count = 0
    for o in orders:
        ws = o.get("workflow_status") or "DRAFT"
        by_wf[ws] = by_wf.get(ws, 0) + 1
        ps = o.get("payment_status") or ""
        if ps == "PAID":
            paid_count += 1
            paid_revenue_inr += int(o.get("fee_inr") or 0)
        elif ps == "FAILED":
            failed_pay_count += 1
        elif ps == "REFUNDED":
            refunded_count += 1
        if ws in ("SUBMISSION_FAILED", "MANUAL_ASSISTANCE_REQUIRED") or ps == "FAILED":
            failed_apps_count += 1

    return {
        "applications_total": len(orders),
        "applications_by_workflow_status": by_wf,
        "failed_or_manual_count": failed_apps_count,
        "payments": {
            "total_transactions": int((total_tx or {}).get("cnt") or 0),
            "paid_count": paid_count,
            "paid_revenue_inr": paid_revenue_inr,
            "failed_count": failed_pay_count,
            "refunded_count": refunded_count,
            "pending_refund_requests": int((pending_refunds or {}).get("cnt") or 0),
        },
        "open_support_requests": int((open_tickets or {}).get("cnt") or 0),
    }


def list_all_payments_and_refunds(status: Optional[str] = None) -> Dict[str, Any]:
    with db._ConnCtx() as conn:
        if status and status != "ALL":
            txs = db._query_all(conn, "SELECT * FROM payment_transactions WHERE status = ? ORDER BY created_at DESC LIMIT 150", (status,))
        else:
            txs = db._query_all(conn, "SELECT * FROM payment_transactions ORDER BY created_at DESC LIMIT 150")
        refs = db._query_all(conn, "SELECT * FROM payment_refunds ORDER BY created_at DESC LIMIT 150")
    return {
        "transactions": [
            {
                "id": str(t["id"]),
                "tracking_code": t["tracking_code"],
                "provider": t["provider"],
                "provider_order_id": t.get("provider_order_id"),
                "provider_payment_id": t.get("provider_payment_id"),
                "amount_inr": round(int(t["amount_paise"]) / 100, 2),
                "status": t["status"],
                "created_at": str(t["created_at"]),
            }
            for t in txs
        ],
        "refunds": [
            {
                "id": str(r["id"]),
                "tracking_code": r["tracking_code"],
                "provider_refund_id": r.get("provider_refund_id"),
                "amount_inr": round(int(r["amount_paise"]) / 100, 2),
                "status": r["status"],
                "reason": r.get("reason", ""),
                "admin_note": r.get("admin_note"),
                "created_at": str(r["created_at"]),
            }
            for r in refs
        ],
    }


def get_portal_runtime_overrides() -> Dict[str, Dict[str, Any]]:
    with db._ConnCtx() as conn:
        rows = db._query_all(conn, "SELECT * FROM portal_runtime_configs")
    return {
        r["portal_id"]: {
            "portal_id": r["portal_id"],
            "automation_policy": r["automation_policy"],
            "enabled": bool(r["enabled"]),
            "notes": r.get("notes"),
            "updated_by": r.get("updated_by"),
            "updated_at": str(r["updated_at"]),
        }
        for r in rows
    }


def upsert_portal_runtime_config(
    *,
    portal_id: str,
    automation_policy: str,
    enabled: bool,
    notes: Optional[str],
    admin_id: str,
) -> Dict[str, Any]:
    now = db._now_iso()
    with db._ConnCtx() as conn:
        existing = db._query_one(conn, "SELECT portal_id FROM portal_runtime_configs WHERE portal_id = ?", (portal_id,))
        if existing:
            db._execute(
                conn,
                "UPDATE portal_runtime_configs SET automation_policy = ?, enabled = ?, notes = ?, updated_by = ?, updated_at = ? WHERE portal_id = ?",
                (automation_policy, db._bool_val(enabled), (notes or "")[:500], admin_id, now, portal_id),
            )
        else:
            db._execute(
                conn,
                "INSERT INTO portal_runtime_configs (portal_id, automation_policy, enabled, notes, updated_by, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                (portal_id, automation_policy, db._bool_val(enabled), (notes or "")[:500], admin_id, now),
            )
        db._log_audit(conn, "admin", admin_id, "PORTAL_CONFIG_UPDATED", portal_id, {"policy": automation_policy, "enabled": enabled})
        conn.commit()
    return {"portal_id": portal_id, "automation_policy": automation_policy, "enabled": enabled, "notes": notes, "updated_at": now}


def list_audit_logs(limit: int = 100) -> List[Dict[str, Any]]:
    with db._ConnCtx() as conn:
        rows = db._query_all(
            conn,
            "SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT ?",
            (min(200, max(1, limit)),),
        )
    return [
        {
            "id": str(r["id"]),
            "actor_type": r["actor_type"],
            "actor_id": r.get("actor_id"),
            "action": r["action"],
            "target": r.get("target"),
            "details": db._parse_json(r.get("details"), {}),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


def attach_pending_actions(order: Dict[str, Any]) -> Dict[str, Any]:
    order["pending_actions"] = compute_pending_actions(order)
    return order
