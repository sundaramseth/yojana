"""Agent 7 — Verification Agent.

Verifies the complete pre-submission fill plan against confirmed user data and
required document coverage, and computes an immutable SHA-256 `snapshot_hash`
that binds explicit user approval to the exact reviewed payload.
"""

import hashlib
import json
from typing import Any, Dict, List

from . import AgentResult


def compute_snapshot_hash(
    *,
    tracking_code: str,
    scheme_id: str,
    planned_fills: List[Dict[str, Any]],
) -> str:
    canonical = {
        "tracking_code": tracking_code.strip().upper(),
        "scheme_id": scheme_id,
        "fields": sorted(
            [
                {
                    "field_id": str(f.get("field_id", "")),
                    "canonical_key": str(f.get("canonical_key", "")),
                    "value": str(f.get("value", "")),
                }
                for f in planned_fills
            ],
            key=lambda x: (x["field_id"], x["canonical_key"]),
        ),
    }
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class VerificationAgent:
    name = "verification_agent"

    def verify(
        self,
        *,
        tracking_code: str,
        scheme: Dict[str, Any],
        planned_fills: List[Dict[str, Any]],
        missing_documents: List[str],
        missing_value_fields: List[str],
        user_only_actions: List[Dict[str, Any]],
    ) -> AgentResult:
        issues: List[Dict[str, str]] = []

        if missing_documents:
            issues.append({
                "severity": "WARNING",
                "code": "MISSING_DOCUMENTS",
                "message": f"Required documents not yet uploaded: {', '.join(missing_documents)}",
            })
        if missing_value_fields:
            issues.append({
                "severity": "WARNING",
                "code": "MISSING_FIELD_VALUES",
                "message": f"Some form fields lack confirmed values: {', '.join(missing_value_fields[:10])}",
            })
        for f in planned_fills:
            if not str(f.get("value") or "").strip():
                issues.append({
                    "severity": "ERROR",
                    "code": "EMPTY_MAPPED_VALUE",
                    "message": f"Field '{f.get('label')}' mapped to an empty value.",
                })
            elif f.get("is_sensitive"):
                issues.append({
                    "severity": "INFO",
                    "code": "SENSITIVE_FIELD_CONFIRM",
                    "message": f"Sensitive field '{f.get('label')}' requires explicit confirmation.",
                })

        has_error = any(i["severity"] == "ERROR" for i in issues)
        snapshot_hash = compute_snapshot_hash(
            tracking_code=tracking_code,
            scheme_id=scheme["id"],
            planned_fills=planned_fills,
        )

        return AgentResult(
            agent_name=self.name,
            status="NEEDS_REVIEW" if (has_error or issues or user_only_actions) else "OK",
            confidence=0.95 if not has_error else 0.4,
            used_ai=False,
            data={
                "tracking_code": tracking_code,
                "scheme_id": scheme["id"],
                "snapshot_hash": snapshot_hash,
                "ready_for_user_approval": not has_error,
                "field_count": len(planned_fills),
                "user_only_action_count": len(user_only_actions),
                "issues": issues,
                "approval_statement_en": "I have reviewed all mapped fields, documents, and disclaimers, and authorize proceeding to the official portal.",
                "approval_statement_hi": "मैंने सभी जानकारी, दस्तावेज़ और अस्वीकरण की जाँच कर ली है और आधिकारिक पोर्टल प्रक्रिया की अनुमति देता/देती हूँ।",
            },
            warnings=[i["message"] for i in issues if i["severity"] in ("WARNING", "ERROR")],
        )


verification_agent = VerificationAgent()
