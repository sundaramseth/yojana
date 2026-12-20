"""Agent 5 — Browser Automation Agent (Phase 5 Playwright Worker Contract).

Enforces strict portal automation policy and SSRF / domain allowlists:
- Only HTTPS `.gov.in` / `.nic.in` destinations are permitted.
- Private/loopback/link-local/metadata IPs are strictly rejected.
- Never bypasses CAPTCHA, OTP, anti-bot, or portal access restrictions.
- Cleanly falls back to GUIDED_MANUAL mode when automation is disallowed or the
  Phase 5 cloud browser worker is not yet attached.
"""

import ipaddress
import uuid
from typing import Any, Dict, Protocol
from urllib.parse import urlparse

from . import AgentResult
from .scheme_agent import is_official_gov_url


class BrowserAdapter(Protocol):
    def create_session(self, *, session_id: str, target_url: str, tracking_code: str) -> Dict[str, Any]: ...


def _is_ssrf_safe_host(url: str) -> bool:
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").strip().lower()
        if not host or host in ("localhost", "metadata.google.internal"):
            return False
        try:
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        except ValueError:
            # Domain name (checked by is_official_gov_url)
            pass
        return is_official_gov_url(url)
    except Exception:
        return False


class BrowserAutomationAgent:
    name = "browser_automation_agent"

    def __init__(self, adapter: BrowserAdapter | None = None):
        self._adapter = adapter

    def initiate_session(
        self,
        *,
        tracking_code: str,
        scheme: Dict[str, Any],
        requested_mode: str = "GUIDED_MANUAL",
    ) -> AgentResult:
        target_url = scheme.get("application_url") or scheme.get("official_url") or ""
        policy = scheme.get("automation_policy") or "GUIDED_MANUAL_ONLY"

        if not _is_ssrf_safe_host(target_url):
            return AgentResult(
                agent_name=self.name,
                status="BLOCKED",
                confidence=1.0,
                data={"execution_mode": "GUIDED_MANUAL", "target_url": "", "session_id": None},
                warnings=["Target URL rejected: only HTTPS .gov.in/.nic.in public URLs are allowed."],
            )

        session_id = f"sess-{uuid.uuid4().hex[:12]}"

        if policy == "BLOCKED":
            return AgentResult(
                agent_name=self.name,
                status="BLOCKED",
                confidence=1.0,
                data={
                    "session_id": None,
                    "execution_mode": "GUIDED_MANUAL",
                    "automation_policy": policy,
                    "target_url": target_url,
                    "reason": "Portal policy blocks automated browser access.",
                },
                warnings=["Portal policy disallows browser automation. Switching to Guided/Manual mode."],
            )

        if requested_mode != "CLOUD_ASSISTED" or policy != "PERMITTED_ASSISTED":
            return AgentResult(
                agent_name=self.name,
                status="FALLBACK",
                confidence=1.0,
                data={
                    "session_id": session_id,
                    "execution_mode": "GUIDED_MANUAL",
                    "automation_policy": policy,
                    "target_url": target_url,
                    "session_state": "GUIDED_MANUAL_FALLBACK",
                    "user_takeover_required_for": ["LOGIN", "CAPTCHA", "OTP", "FINAL_SUBMIT"],
                },
                warnings=["Using safe Guided/Manual mode (cloud browser runs only for PERMITTED_ASSISTED portals)."],
            )

        active_adapter = self._adapter
        if active_adapter is None:
            from ..services.browser_worker_client import browser_worker_client
            if browser_worker_client.is_configured():
                active_adapter = browser_worker_client

        if active_adapter is not None:
            info = active_adapter.create_session(
                session_id=session_id,
                target_url=target_url,
                tracking_code=tracking_code,
            )
            return AgentResult(
                agent_name=self.name,
                status="OK",
                confidence=1.0,
                data={
                    "session_id": session_id,
                    "execution_mode": "CLOUD_ASSISTED",
                    "automation_policy": policy,
                    "target_url": target_url,
                    **info,
                },
            )

        # Phase 5 Playwright worker not attached in this phase — truthful contract fallback
        return AgentResult(
            agent_name=self.name,
            status="FALLBACK",
            confidence=1.0,
            data={
                "session_id": session_id,
                "execution_mode": "GUIDED_MANUAL",
                "automation_policy": policy,
                "target_url": target_url,
                "session_state": "WORKER_NOT_ATTACHED_PHASE_5",
                "user_takeover_required_for": ["LOGIN", "CAPTCHA", "OTP", "FINAL_SUBMIT"],
            },
            warnings=["Cloud Playwright worker is scheduled for Phase 5; continuing safely with Guided/Manual fill plan."],
        )


browser_agent = BrowserAutomationAgent()
