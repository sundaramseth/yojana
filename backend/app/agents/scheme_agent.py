"""Agent 2 — Scheme Intelligence Agent.

Maintains verified scheme metadata from official (.gov.in / .nic.in) HTTPS sources.
Unverified or AI-discovered schemes are ALWAYS staged in `scheme_reviews` as
PENDING_REVIEW and NEVER auto-published as confirmed scheme information.
"""

import json
import re
import uuid
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

from .. import db
from . import AgentResult
from .gemini_client import GeminiService, gemini_service


def is_official_gov_url(url: str) -> bool:
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    return host.endswith(".gov.in") or host.endswith(".nic.in")


class DiscoveredSchemeCandidate(BaseModel):
    id: str = Field(..., min_length=4, max_length=64)
    state_code: str
    category: str = "welfare"
    name_en: str = Field(..., min_length=3, max_length=160)
    name_hi: str = Field(..., min_length=2, max_length=160)
    benefit_en: str = ""
    benefit_hi: str = ""
    description_en: str = ""
    description_hi: str = ""
    official_url: str
    application_url: Optional[str] = None
    application_start_date: Optional[str] = None
    application_end_date: Optional[str] = None
    eligibility_text_hi: str = "पात्रता की जानकारी आधिकारिक पोर्टल पर देखें।"
    eligibility_text_en: str = "Check official portal for eligibility."
    required_documents: List[str] = Field(default_factory=list)
    self_fill_steps_hi: List[str] = Field(default_factory=list)


class DiscoveredSchemesEnvelope(BaseModel):
    schemes: List[DiscoveredSchemeCandidate] = Field(default_factory=list, max_length=5)


def _sanitize_candidate(c: DiscoveredSchemeCandidate) -> Optional[Dict[str, Any]]:
    slug = re.sub(r"[^a-z0-9-]+", "-", c.id.strip().lower()).strip("-")
    if len(slug) < 4:
        return None
    state = c.state_code.strip().upper()
    if state not in ("UP", "MP", "ALL"):
        return None
    if not is_official_gov_url(c.official_url):
        return None
    app_url = c.application_url.strip() if c.application_url else c.official_url.strip()
    if not is_official_gov_url(app_url):
        app_url = c.official_url.strip()
    return {
        "id": slug[:64],
        "state_code": state,
        "category": re.sub(r"[^a-z0-9_-]+", "", c.category.lower())[:32] or "welfare",
        "name_en": c.name_en.strip()[:160],
        "name_hi": c.name_hi.strip()[:160],
        "benefit_en": (c.benefit_en or c.name_en).strip()[:240],
        "benefit_hi": (c.benefit_hi or c.name_hi).strip()[:240],
        "description_en": (c.description_en or c.benefit_en or c.name_en).strip()[:600],
        "description_hi": (c.description_hi or c.benefit_hi or c.name_hi).strip()[:600],
        "official_url": c.official_url.strip(),
        "application_url": app_url,
        "application_start_date": c.application_start_date,
        "application_end_date": c.application_end_date,
        "eligibility_rules": {},
        "eligibility_text_hi": c.eligibility_text_hi.strip()[:400],
        "eligibility_text_en": c.eligibility_text_en.strip()[:400],
        "required_documents": [str(d).strip().lower().replace(" ", "_") for d in (c.required_documents or ["aadhaar_card"])[:8]],
        "self_fill_steps_hi": [str(s).strip()[:240] for s in (c.self_fill_steps_hi or [])[:6]],
        "agent_fee_inr": 50,
        "automation_policy": "GUIDED_MANUAL_ONLY",
        "publication_status": "NEEDS_REVIEW",
    }


class SchemeIntelligenceAgent:
    name = "scheme_intelligence_agent"

    def __init__(self, llm: Optional[GeminiService] = None):
        self._llm = llm or gemini_service

    def get_verified_scheme(self, scheme_id: str) -> AgentResult:
        scheme = db.get_scheme(scheme_id)
        if not scheme:
            return AgentResult(agent_name=self.name, status="ERROR", confidence=0.0, error="Scheme not found")
        if not is_official_gov_url(scheme["official_url"]):
            return AgentResult(
                agent_name=self.name,
                status="BLOCKED",
                confidence=0.0,
                warnings=["Scheme official_url failed HTTPS .gov.in/.nic.in check."],
            )
        return AgentResult(
            agent_name=self.name,
            status="OK",
            confidence=1.0,
            data={
                "scheme_id": scheme["id"],
                "name_en": scheme["name_en"],
                "name_hi": scheme["name_hi"],
                "official_url": scheme["official_url"],
                "application_url": scheme.get("application_url") or scheme["official_url"],
                "eligibility_rules": scheme.get("eligibility_rules") or {},
                "required_documents": scheme.get("required_documents") or [],
                "application_start_date": scheme.get("application_start_date"),
                "application_end_date": scheme.get("application_end_date"),
                "last_verified_at": scheme.get("last_verified_at"),
                "publication_status": scheme.get("publication_status") or "VERIFIED",
                "automation_policy": scheme.get("automation_policy") or "GUIDED_MANUAL_ONLY",
            },
        )

    def discover_and_stage(self, existing_ids: Optional[List[str]] = None) -> AgentResult:
        """Discover candidate schemes via Gemini and STAGE them in `scheme_reviews` (never auto-publish!)."""
        existing_set = set(existing_ids or [])
        preview = ", ".join(sorted(existing_set)[:40])
        prompt = (
            "Search official Indian government portals (.gov.in and .nic.in ONLY) for active or newly launched "
            "welfare schemes in Uttar Pradesh (UP), Madhya Pradesh (MP), or Central India (ALL) NOT in: "
            f"[{preview}]. Do NOT invent dates or URLs; leave application_start_date/application_end_date null if unverified. "
            'Return JSON: {"schemes": [{"id","state_code","category","name_en","name_hi","benefit_en","benefit_hi",'
            '"description_en","description_hi","official_url","application_url","application_start_date",'
            '"application_end_date","eligibility_text_hi","eligibility_text_en","required_documents","self_fill_steps_hi"}]}.'
        )
        parsed, meta = self._llm.generate_structured(
            agent_name=self.name,
            operation="discover_schemes",
            prompt=prompt,
            response_model=DiscoveredSchemesEnvelope,
            cache_key=f"discover:{preview}",
            cache_ttl=21600,  # 6h safe cache for non-personal discovery
            use_search_grounding=True,
            timeout=25.0,
        )
        if not parsed:
            return AgentResult(
                agent_name=self.name,
                status="FALLBACK",
                confidence=0.0,
                used_ai=meta.get("used_ai", False),
                cache_hit=meta.get("cache_hit", False),
                data={"staged_count": 0, "candidates": [], "status": meta.get("status")},
                warnings=[f"Scheme discovery unavailable ({meta.get('status')}). No unverified schemes were published."],
            )

        staged: List[Dict[str, Any]] = []
        now = db._now_iso()
        with db._ConnCtx() as conn:
            for cand in parsed.schemes:
                clean = _sanitize_candidate(cand)
                if not clean or clean["id"] in existing_set:
                    continue
                review_id = str(uuid.uuid4())
                db._execute(
                    conn,
                    """
                    INSERT INTO scheme_reviews (id, scheme_slug, official_url, payload_json, source_note, status, created_at)
                    VALUES (?, ?, ?, ?, ?, 'PENDING_REVIEW', ?)
                    """,
                    (
                        review_id,
                        clean["id"],
                        clean["official_url"],
                        json.dumps(clean, ensure_ascii=False),
                        "AI discovery candidate — requires human verification before publishing",
                        now,
                    ),
                )
                staged.append({"review_id": review_id, **clean})
            conn.commit()

        return AgentResult(
            agent_name=self.name,
            status="NEEDS_REVIEW" if staged else "OK",
            confidence=0.8 if staged else 1.0,
            used_ai=meta.get("used_ai", False),
            cache_hit=meta.get("cache_hit", False),
            data={"staged_count": len(staged), "candidates": staged},
            warnings=["Discovered schemes are staged as PENDING_REVIEW and require admin verification before publishing."] if staged else [],
        )


scheme_agent = SchemeIntelligenceAgent()
