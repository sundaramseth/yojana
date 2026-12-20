"""Agent 1 — Document Intelligence Agent.

Retrieves user Vault documents and ONLY user-confirmed/corrected extracted fields
(with field-level provenance). Never treats unconfirmed OCR output as verified facts.
"""

from typing import Any, Dict, List, Optional

from ..services import doc_catalog, vault_db
from . import AgentResult


class DocumentIntelligenceAgent:
    name = "document_intelligence_agent"

    def run(
        self,
        *,
        user_id: Optional[str],
        scheme: Dict[str, Any],
        order_documents: Optional[List[Dict[str, Any]]] = None,
    ) -> AgentResult:
        required_docs: List[str] = list(scheme.get("required_documents") or [])
        verified_fields: Dict[str, Dict[str, Any]] = {}
        vault_docs: List[Dict[str, Any]] = []
        warnings: List[str] = []
        unverified_ocr_docs: List[str] = []

        if user_id:
            vault_docs = vault_db.list_vault_documents_v2(user_id)
            for vf in vault_db.get_verified_profile_provenance(user_id):
                verified_fields[vf["field_name"]] = vf
            for vd in vault_docs:
                ex = vd.get("extraction_summary")
                if ex and ex.get("status") in ("PENDING_REVIEW", "PARTIALLY_CONFIRMED") and ex.get("needs_review_count", 0) > 0:
                    unverified_ocr_docs.append(vd["filename"])

        available_categories = {
            doc_catalog.normalize_doc_category(d.get("doc_type", "other"), d.get("category"))
            for d in vault_docs
        }
        available_types = {str(d.get("doc_type", "")).lower() for d in vault_docs}
        for od in order_documents or []:
            dt = str(od.get("doc_type", "")).lower()
            available_types.add(dt)
            available_categories.add(doc_catalog.normalize_doc_category(dt))

        present_docs: List[str] = []
        missing_docs: List[str] = []
        for req in required_docs:
            req_l = req.lower()
            req_cat = doc_catalog.normalize_doc_category(req_l)
            matched = (
                req_l in available_types
                or (req_cat != "other" and req_cat in available_categories)
                or (req_l == "mobile_number")
                or (req_l.startswith("aadhaar") and "aadhaar_card" in available_categories)
            )
            if matched:
                present_docs.append(req)
            else:
                missing_docs.append(req)

        if unverified_ocr_docs:
            warnings.append(
                f"{len(unverified_ocr_docs)} uploaded document(s) have unconfirmed OCR fields — unconfirmed values are excluded until you verify them."
            )
        if missing_docs:
            warnings.append(f"Missing required document(s): {', '.join(missing_docs)}")

        coverage = len(present_docs) / len(required_docs) if required_docs else 1.0
        status = "OK" if not missing_docs and not unverified_ocr_docs else "NEEDS_REVIEW"

        return AgentResult(
            agent_name=self.name,
            status=status,
            confidence=round(coverage, 2),
            used_ai=False,
            data={
                "required_documents": required_docs,
                "present_documents": present_docs,
                "missing_documents": missing_docs,
                "vault_document_count": len(vault_docs),
                "verified_fields": verified_fields,
                "unverified_ocr_documents": unverified_ocr_docs,
            },
            warnings=warnings,
        )


document_agent = DocumentIntelligenceAgent()
