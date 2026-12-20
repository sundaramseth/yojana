"""Agent 8 — Application Orchestrator (DB-Backed Finite State Machine).

Coordinates all 7 specialized agents in strict, auditable sequence with hard gates:
  DRAFT -> DOCS_COLLECTED -> ELIGIBILITY_CHECKED -> FORM_ANALYZED
        -> FIELDS_MAPPED -> SESSION_READY / GUIDED_MANUAL
        -> FILLING_PLANNED -> VERIFICATION_PENDING
        -> USER_APPROVED (requires exact snapshot_hash + explicit confirmation!)
        -> SUBMITTED_READY (requires valid approval record!)
"""

import json
import uuid
from typing import Any, Dict, List, Optional

from .. import db
from .browser_agent import BrowserAutomationAgent, browser_agent
from .document_agent import DocumentIntelligenceAgent, document_agent
from .eligibility_agent import EligibilityAssessmentAgent, eligibility_agent
from .form_agent import FormUnderstandingAgent, form_agent
from .form_filler_agent import FormFillingAgent, form_filler_agent
from .scheme_agent import SchemeIntelligenceAgent, scheme_agent
from .verification_agent import VerificationAgent, verification_agent

ALLOWED_TRANSITIONS: Dict[str, set] = {
    "DRAFT": {"DOCS_COLLECTED", "CANCELLED", "FAILED"},
    "DOCS_COLLECTED": {"ELIGIBILITY_CHECKED", "DOCS_COLLECTED", "CANCELLED", "FAILED"},
    "ELIGIBILITY_CHECKED": {"FORM_ANALYZED", "DOCS_COLLECTED", "GUIDED_MANUAL", "CANCELLED", "FAILED"},
    "FORM_ANALYZED": {"FIELDS_MAPPED", "GUIDED_MANUAL", "CANCELLED", "FAILED"},
    "FIELDS_MAPPED": {"SESSION_READY", "GUIDED_MANUAL", "CANCELLED", "FAILED"},
    "SESSION_READY": {"FILLING_PLANNED", "GUIDED_MANUAL", "CANCELLED", "FAILED"},
    "GUIDED_MANUAL": {"FILLING_PLANNED", "VERIFICATION_PENDING", "USER_APPROVED", "SUBMITTED_READY", "CANCELLED"},
    "FILLING_PLANNED": {"VERIFICATION_PENDING", "CANCELLED", "FAILED"},
    "VERIFICATION_PENDING": {"USER_APPROVED", "DOCS_COLLECTED", "FORM_ANALYZED", "CANCELLED"},
    "USER_APPROVED": {"SUBMITTED_READY", "GUIDED_MANUAL", "CANCELLED"},
    "SUBMITTED_READY": {"SUBMITTED_READY"},
    "FAILED": {"DRAFT", "DOCS_COLLECTED", "CANCELLED"},
    "CANCELLED": {"CANCELLED"},
}


def init_agent_schema(conn) -> None:
    """Create Phase 4 tables on SQLite (Postgres uses supabase/migrations/0003_ai_agents_and_orchestration.sql)."""
    if db.is_postgres():
        return
    db._safe_add_sqlite_column(conn, "schemes", "application_url", "TEXT")
    db._safe_add_sqlite_column(conn, "schemes", "application_start_date", "TEXT")
    db._safe_add_sqlite_column(conn, "schemes", "application_end_date", "TEXT")
    db._safe_add_sqlite_column(conn, "schemes", "last_verified_at", "TEXT")
    db._safe_add_sqlite_column(conn, "schemes", "publication_status", "TEXT NOT NULL DEFAULT 'VERIFIED'")
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS scheme_reviews (
            id TEXT PRIMARY KEY,
            scheme_slug TEXT NOT NULL,
            official_url TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            source_note TEXT,
            status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
            reviewed_by TEXT,
            review_note TEXT,
            created_at TEXT NOT NULL,
            reviewed_at TEXT
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS ai_usage_logs (
            id TEXT PRIMARY KEY,
            agent_name TEXT NOT NULL,
            operation TEXT NOT NULL,
            model TEXT NOT NULL,
            cache_hit INTEGER NOT NULL DEFAULT 0,
            prompt_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0,
            latency_ms INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'OK',
            created_at TEXT NOT NULL
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS agent_workflow_runs (
            id TEXT PRIMARY KEY,
            tracking_code TEXT UNIQUE NOT NULL,
            order_id TEXT,
            user_id TEXT,
            scheme_id TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'DRAFT',
            execution_mode TEXT NOT NULL DEFAULT 'GUIDED_MANUAL',
            snapshot_hash TEXT,
            context_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS agent_workflow_events (
            id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL,
            tracking_code TEXT NOT NULL,
            from_state TEXT,
            to_state TEXT NOT NULL,
            agent_name TEXT NOT NULL,
            summary TEXT NOT NULL,
            meta_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL
        )
        """,
    )
    db._execute(
        conn,
        """
        CREATE TABLE IF NOT EXISTS application_approvals (
            id TEXT PRIMARY KEY,
            workflow_id TEXT NOT NULL,
            tracking_code TEXT NOT NULL,
            user_id TEXT,
            snapshot_hash TEXT NOT NULL,
            approved_fields_count INTEGER NOT NULL DEFAULT 0,
            statement_accepted INTEGER NOT NULL DEFAULT 0,
            ip_hash TEXT,
            approved_at TEXT NOT NULL
        )
        """,
    )


class ApplicationOrchestrator:
    def __init__(
        self,
        *,
        doc_agent: DocumentIntelligenceAgent = document_agent,
        sch_agent: SchemeIntelligenceAgent = scheme_agent,
        elig_agent: EligibilityAssessmentAgent = eligibility_agent,
        frm_agent: FormUnderstandingAgent = form_agent,
        brw_agent: BrowserAutomationAgent = browser_agent,
        fill_agent: FormFillingAgent = form_filler_agent,
        ver_agent: VerificationAgent = verification_agent,
    ):
        self.doc_agent = doc_agent
        self.sch_agent = sch_agent
        self.elig_agent = elig_agent
        self.frm_agent = frm_agent
        self.brw_agent = brw_agent
        self.fill_agent = fill_agent
        self.ver_agent = ver_agent

    def _transition(
        self,
        conn,
        workflow_id: str,
        tracking_code: str,
        from_state: str,
        to_state: str,
        agent_name: str,
        summary: str,
        meta: Optional[Dict[str, Any]] = None,
        context: Optional[Dict[str, Any]] = None,
        snapshot_hash: Optional[str] = None,
        execution_mode: Optional[str] = None,
    ) -> str:
        allowed = ALLOWED_TRANSITIONS.get(from_state, set())
        if to_state not in allowed:
            raise ValueError(f"Illegal workflow transition: {from_state} -> {to_state}")
        now = db._now_iso()
        updates = ["state = ?", "updated_at = ?"]
        params: List[Any] = [to_state, now]
        if context is not None:
            updates.append("context_json = ?")
            params.append(json.dumps(context, ensure_ascii=False))
        if snapshot_hash is not None:
            updates.append("snapshot_hash = ?")
            params.append(snapshot_hash)
        if execution_mode is not None:
            updates.append("execution_mode = ?")
            params.append(execution_mode)
        params.append(workflow_id)

        db._execute(conn, f"UPDATE agent_workflow_runs SET {', '.join(updates)} WHERE id = ?", tuple(params))
        db._execute(
            conn,
            """
            INSERT INTO agent_workflow_events (id, workflow_id, tracking_code, from_state, to_state, agent_name, summary, meta_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                workflow_id,
                tracking_code,
                from_state,
                to_state,
                agent_name,
                summary[:400],
                json.dumps(meta or {}, ensure_ascii=False),
                now,
            ),
        )
        return to_state

    def start_or_get(self, order: Dict[str, Any], execution_mode: str = "GUIDED_MANUAL") -> Dict[str, Any]:
        code = order["tracking_code"]
        with db._ConnCtx() as conn:
            row = db._query_one(conn, "SELECT * FROM agent_workflow_runs WHERE tracking_code = ?", (code,))
            if not row:
                wf_id = str(uuid.uuid4())
                now = db._now_iso()
                mode = "CLOUD_ASSISTED" if execution_mode == "CLOUD_ASSISTED" else "GUIDED_MANUAL"
                db._execute(
                    conn,
                    """
                    INSERT INTO agent_workflow_runs (
                        id, tracking_code, order_id, user_id, scheme_id, state,
                        execution_mode, context_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'DRAFT', ?, '{}', ?, ?)
                    """,
                    (wf_id, code, order["id"], order.get("user_id"), order["scheme_id"], mode, now, now),
                )
                db._execute(
                    conn,
                    """
                    INSERT INTO agent_workflow_events (id, workflow_id, tracking_code, from_state, to_state, agent_name, summary, meta_json, created_at)
                    VALUES (?, ?, ?, NULL, 'DRAFT', 'orchestrator', 'Workflow initialized for application.', '{}', ?)
                    """,
                    (str(uuid.uuid4()), wf_id, code, now),
                )
                conn.commit()
        return self.get_workflow(code)  # type: ignore

    def get_workflow(self, tracking_code: str) -> Optional[Dict[str, Any]]:
        code = tracking_code.strip().upper()
        with db._ConnCtx() as conn:
            row = db._query_one(conn, "SELECT * FROM agent_workflow_runs WHERE tracking_code = ?", (code,))
            if not row:
                return None
            events = db._query_all(
                conn,
                "SELECT from_state, to_state, agent_name, summary, meta_json, created_at FROM agent_workflow_events WHERE workflow_id = ? ORDER BY created_at ASC",
                (row["id"],),
            )
            approvals = db._query_all(
                conn,
                "SELECT id, snapshot_hash, approved_fields_count, statement_accepted, approved_at FROM application_approvals WHERE workflow_id = ? ORDER BY approved_at DESC LIMIT 5",
                (row["id"],),
            )
        return {
            "id": str(row["id"]),
            "tracking_code": row["tracking_code"],
            "scheme_id": row["scheme_id"],
            "state": row["state"],
            "execution_mode": row["execution_mode"],
            "snapshot_hash": row.get("snapshot_hash"),
            "context": db._parse_json(row.get("context_json"), {}),
            "events": [
                {
                    "from_state": e.get("from_state"),
                    "to_state": e["to_state"],
                    "agent_name": e["agent_name"],
                    "summary": e["summary"],
                    "meta": db._parse_json(e.get("meta_json"), {}),
                    "created_at": str(e["created_at"]),
                }
                for e in events
            ],
            "approvals": [
                {
                    "id": str(a["id"]),
                    "snapshot_hash": a["snapshot_hash"],
                    "approved_fields_count": int(a["approved_fields_count"]),
                    "statement_accepted": bool(a["statement_accepted"]),
                    "approved_at": str(a["approved_at"]),
                }
                for a in approvals
            ],
            "updated_at": str(row["updated_at"]),
        }

    def run_pipeline(
        self,
        *,
        order: Dict[str, Any],
        user_profile: Optional[Dict[str, Any]] = None,
        form_fields: Optional[List[Dict[str, Any]]] = None,
        requested_mode: str = "GUIDED_MANUAL",
        use_ai: bool = False,
    ) -> Dict[str, Any]:
        """Execute agents 1 -> 7 up to the mandatory human verification/approval gate."""
        code = order["tracking_code"]
        wf = self.start_or_get(order, execution_mode=requested_mode)
        scheme = db.get_scheme(order["scheme_id"])
        if not scheme:
            raise ValueError("Scheme not found")

        merged_profile = {**(user_profile or {})}
        merged_profile.setdefault("citizen_name", order.get("citizen_name"))
        merged_profile.setdefault("citizen_phone", order.get("citizen_phone"))
        merged_profile.setdefault("state_code", order.get("state_code"))
        merged_profile.setdefault("district", order.get("district"))

        # Default representative portal fields if none provided by caller
        fields_input = form_fields or [
            {"field_id": "applicant_name", "tag": "input", "input_type": "text", "label": "Applicant Full Name", "required": True},
            {"field_id": "mobile_no", "tag": "input", "input_type": "tel", "label": "Mobile Number", "required": True},
            {"field_id": "state_select", "tag": "select", "input_type": "select", "label": "State", "required": True},
            {"field_id": "district_name", "tag": "input", "input_type": "text", "label": "District"},
            {"field_id": "captcha_input", "tag": "input", "input_type": "text", "label": "Enter CAPTCHA", "required": True},
            {"field_id": "otp_code", "tag": "input", "input_type": "text", "label": "Aadhaar OTP", "required": True},
        ]

        # 1. Scheme Intelligence
        sch_res = self.sch_agent.get_verified_scheme(scheme["id"])
        if sch_res.status == "BLOCKED":
            raise ValueError("Scheme URL failed official .gov.in/.nic.in policy verification.")

        # 2. Document Intelligence (confirmed-only provenance!)
        doc_res = self.doc_agent.run(
            user_id=order.get("user_id"),
            scheme=scheme,
            order_documents=order.get("documents") or [],
        )
        verified_fields = doc_res.data.get("verified_fields", {})

        # 3. Eligibility Assessment
        elig_res = self.elig_agent.assess(
            scheme=scheme,
            user_profile=merged_profile,
            verified_fields=verified_fields,
            use_ai_explanation=use_ai,
        )

        # 4. Form Understanding (prompt-injection safe + hard OTP/CAPTCHA block)
        frm_res = self.frm_agent.analyze(
            scheme_id=scheme["id"],
            form_fields=fields_input,
            use_ai_fallback=use_ai,
        )

        # 5. Browser Automation Agent (policy gate + Guided/Manual fallback)
        brw_res = self.brw_agent.initiate_session(
            tracking_code=code,
            scheme=scheme,
            requested_mode=requested_mode,
        )
        eff_mode = brw_res.data.get("execution_mode", "GUIDED_MANUAL")

        # 6. Form Filling Agent (safe FillPlan, final submit blocked)
        fill_res = self.fill_agent.build_fill_plan(
            mapped_fields=frm_res.data.get("fields", []),
            user_profile=merged_profile,
            verified_fields=verified_fields,
        )

        # 7. Verification Agent (snapshot hash for approval gate)
        ver_res = self.ver_agent.verify(
            tracking_code=code,
            scheme=scheme,
            planned_fills=fill_res.data.get("planned_fills", []),
            missing_documents=doc_res.data.get("missing_documents", []),
            missing_value_fields=fill_res.data.get("missing_value_fields", []),
            user_only_actions=fill_res.data.get("user_only_actions", []),
        )
        snap_hash = ver_res.data["snapshot_hash"]

        context = {
            "scheme": sch_res.data,
            "documents": doc_res.data,
            "eligibility": elig_res.data,
            "form_understanding": frm_res.data,
            "browser_session": brw_res.data,
            "fill_plan": fill_res.data,
            "verification": ver_res.data,
        }

        with db._ConnCtx() as conn:
            cur = wf["state"]
            # Allow re-running from DRAFT / DOCS_COLLECTED / VERIFICATION_PENDING
            if cur in ("VERIFICATION_PENDING", "ELIGIBILITY_CHECKED"):
                cur = self._transition(conn, wf["id"], code, cur, "DOCS_COLLECTED", self.doc_agent.name, "Re-ran document check.", {"status": doc_res.status})
            elif cur == "DRAFT":
                cur = self._transition(conn, wf["id"], code, cur, "DOCS_COLLECTED", self.doc_agent.name, "Collected documents & verified provenance.", {"status": doc_res.status})
            else:
                # Already approved/submitted — return current workflow without mutating approval
                return self.get_workflow(code)  # type: ignore

            cur = self._transition(conn, wf["id"], code, cur, "ELIGIBILITY_CHECKED", self.elig_agent.name, f"Verdict: {elig_res.data['verdict']}", {"verdict": elig_res.data["verdict"]})
            cur = self._transition(conn, wf["id"], code, cur, "FORM_ANALYZED", self.frm_agent.name, f"Mapped {frm_res.data['mapped_count']} fields, blocked {frm_res.data['blocked_count']} security fields.")
            cur = self._transition(conn, wf["id"], code, cur, "FIELDS_MAPPED", self.frm_agent.name, "Canonical field mappings prepared.")

            next_sess = "SESSION_READY" if eff_mode == "CLOUD_ASSISTED" else "GUIDED_MANUAL"
            cur = self._transition(conn, wf["id"], code, cur, next_sess, self.brw_agent.name, f"Mode: {eff_mode}", {"policy": brw_res.data.get("automation_policy")}, execution_mode=eff_mode)
            cur = self._transition(conn, wf["id"], code, cur, "FILLING_PLANNED", self.fill_agent.name, f"Prepared {len(fill_res.data['planned_fills'])} safe fill item(s); final submit blocked.")
            self._transition(
                conn,
                wf["id"],
                code,
                cur,
                "VERIFICATION_PENDING",
                self.ver_agent.name,
                "Snapshot ready for explicit user review and approval.",
                {"snapshot_hash": snap_hash[:12]},
                context=context,
                snapshot_hash=snap_hash,
                execution_mode=eff_mode,
            )
            conn.commit()
        return self.get_workflow(code)  # type: ignore

    def approve(
        self,
        *,
        tracking_code: str,
        user_id: Optional[str],
        snapshot_hash: str,
        statement_accepted: bool,
        ip_hash: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not statement_accepted:
            raise ValueError("Explicit user approval confirmation is required.")
        wf = self.get_workflow(tracking_code)
        if not wf:
            raise LookupError("Workflow not found.")
        if wf["state"] != "VERIFICATION_PENDING":
            raise ValueError(f"Cannot approve workflow in state '{wf['state']}'. Must be VERIFICATION_PENDING.")
        if not wf.get("snapshot_hash") or wf["snapshot_hash"] != snapshot_hash.strip():
            raise ValueError("Snapshot hash mismatch — form data changed. Please review again before approving.")

        fills = (wf.get("context") or {}).get("fill_plan", {}).get("planned_fills", [])
        with db._ConnCtx() as conn:
            db._execute(
                conn,
                """
                INSERT INTO application_approvals (
                    id, workflow_id, tracking_code, user_id, snapshot_hash,
                    approved_fields_count, statement_accepted, ip_hash, approved_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    wf["id"],
                    wf["tracking_code"],
                    user_id,
                    snapshot_hash.strip(),
                    len(fills),
                    db._bool_val(True),
                    ip_hash,
                    db._now_iso(),
                ),
            )
            self._transition(
                conn,
                wf["id"],
                wf["tracking_code"],
                wf["state"],
                "USER_APPROVED",
                "user_approval_gate",
                "User explicitly approved reviewed form snapshot.",
                {"snapshot_hash": snapshot_hash[:12], "fields": len(fills)},
            )
            conn.commit()
        return self.get_workflow(tracking_code)  # type: ignore

    def record_submission_status(
        self,
        *,
        tracking_code: str,
        portal_reference_no: Optional[str] = None,
    ) -> Dict[str, Any]:
        wf = self.get_workflow(tracking_code)
        if not wf:
            raise LookupError("Workflow not found.")
        if wf["state"] not in ("USER_APPROVED", "SUBMITTED_READY"):
            raise ValueError("Explicit user approval is required before recording submission.")
        if not wf.get("approvals"):
            raise ValueError("Missing application approval record.")

        with db._ConnCtx() as conn:
            if wf["state"] == "USER_APPROVED":
                self._transition(
                    conn,
                    wf["id"],
                    wf["tracking_code"],
                    wf["state"],
                    "SUBMITTED_READY",
                    "orchestrator",
                    "Application marked ready/submitted after explicit user approval.",
                    {"portal_reference_no": portal_reference_no or ""},
                )
            if portal_reference_no:
                db._execute(
                    conn,
                    "UPDATE orders SET portal_reference_no = ?, updated_at = ? WHERE tracking_code = ?",
                    (portal_reference_no[:64], db._now_iso(), wf["tracking_code"]),
                )
            conn.commit()
        return self.get_workflow(tracking_code)  # type: ignore


orchestrator = ApplicationOrchestrator()
