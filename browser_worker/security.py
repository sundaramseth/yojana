"""Navigation allowlist, DNS-level SSRF protection, and input redaction helpers.

Design rules:
- NEVER bypass CAPTCHA, OTP, anti-bot protections, or portal restrictions.
- NEVER permit file://, data://, javascript://, chrome://, ftp://, or metadata IPs.
- In production, ONLY HTTPS URLs on approved Indian government domains (.gov.in / .nic.in)
  resolving strictly to globally-routable public IPs are allowed.
- In non-production dev/test mode, exact host[:port] entries in BROWSER_ALLOW_TEST_HOSTS
  may be allowed over HTTP for local mock portal testing.
"""

import hmac
import ipaddress
import socket
from typing import FrozenSet, Optional, Tuple
from urllib.parse import urlparse

from . import config

_ALLOWED_SCHEMES = {"http", "https"}
_METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata.azure.internal"})

SECURITY_FIELD_KEYWORDS = (
    "otp",
    "captcha",
    "password",
    "passwd",
    "mpin",
    "cvv",
    "secret",
    "csrf",
    "ओटीपी",
    "कैप्चा",
    "पासवर्ड",
    "सुरक्षा कोड",
)

SUBMIT_KEYWORDS = (
    "submit",
    "final",
    "lock",
    "pay_now",
    "confirm_pay",
    "delete",
    "सबमिट",
    "अंतिम",
)


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest((a or "").encode("utf-8"), (b or "").encode("utf-8"))


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def _matches_test_host(parsed, test_hosts: FrozenSet[str]) -> bool:
    if not test_hosts or config.is_production():
        return False
    host = (parsed.hostname or "").lower()
    if not host or host in _METADATA_HOSTS:
        return False
    # Never allow link-local metadata IP even in dev/test mode!
    if host.startswith("169.254."):
        return False
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    host_port = f"{host}:{port}"
    return host_port in test_hosts or host in test_hosts


def validate_navigation_url(
    url: str,
    *,
    allowed_suffixes: Optional[FrozenSet[str]] = None,
    test_hosts: Optional[FrozenSet[str]] = None,
    resolve_dns: bool = True,
) -> Tuple[bool, str]:
    """Validate that a URL is safe and permitted for browser navigation.

    Returns `(is_allowed, reason)`.
    """
    if not url or not isinstance(url, str):
        return False, "Empty or invalid URL."

    raw = url.strip()
    if len(raw) > 2048:
        return False, "URL exceeds maximum length."

    try:
        parsed = urlparse(raw)
    except Exception:
        return False, "Malformed URL."

    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        return False, f"Scheme '{scheme}' is blocked; only HTTPS (or explicit local test HTTP) is allowed."

    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Missing hostname."
    if parsed.username or parsed.password:
        return False, "Credentials embedded in URLs are forbidden."
    if host in _METADATA_HOSTS or host.startswith("169.254."):
        return False, "Cloud metadata host access is blocked."

    active_test_hosts = config.ALLOW_TEST_HOSTS if test_hosts is None else test_hosts
    if _matches_test_host(parsed, active_test_hosts):
        return True, "ALLOWED_TEST_HOST"

    # Strict government portal policy (HTTPS only + approved domain suffix + public IP)
    if scheme != "https":
        return False, "Only HTTPS is permitted for external government portals."

    if host in ("localhost", "localhost.localdomain"):
        return False, "Localhost access is blocked unless explicitly allowlisted for testing."

    # Reject raw IP literals for external portals
    try:
        ipaddress.ip_address(host)
        return False, "Direct IP navigation is blocked; use official .gov.in/.nic.in domains."
    except ValueError:
        pass

    suffixes = config.ALLOWED_DOMAIN_SUFFIXES if allowed_suffixes is None else allowed_suffixes
    if not any(host.endswith(suf) for suf in suffixes):
        return False, f"Domain '{host}' is not in the approved government portal allowlist (.gov.in / .nic.in)."

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
            for info in infos:
                addr = info[4][0]
                if _is_forbidden_ip(addr):
                    return False, f"Domain '{host}' resolved to a forbidden non-public IP address."
        except socket.gaierror:
            return False, f"Could not resolve hostname '{host}'."

    return True, "ALLOWED_GOV_PORTAL"


def is_security_field(field_id: str, name: str, label: str, input_type: str) -> bool:
    """Detect OTP, CAPTCHA, password, and auth fields requiring direct user interaction."""
    if (input_type or "").lower() in ("password", "hidden"):
        return True
    blob = " ".join([field_id or "", name or "", label or ""]).lower()
    if any(kw in blob for kw in SECURITY_FIELD_KEYWORDS):
        # Allow Indian postal PIN code explicitly
        if "pin code" in blob or "pincode" in blob or "postal" in blob or "पिन कोड" in blob:
            return False
        return True
    if blob.strip() in ("pin", "enter pin"):
        return True
    return False


def is_submit_control(field_id: str, name: str, label: str, input_type: str, tag: str) -> bool:
    it = (input_type or "").lower()
    tg = (tag or "").lower()
    if it in ("submit", "reset", "image"):
        return True
    if tg == "button" or it == "button":
        blob = " ".join([field_id or "", name or "", label or ""]).lower()
        return any(kw in blob for kw in SUBMIT_KEYWORDS)
    return False


def mask_sensitive_value(value: str, field_id: str, label: str, input_type: str) -> str:
    """Mask sensitive values before returning page inspection data."""
    if not value:
        return ""
    if is_security_field(field_id, "", label, input_type):
        return "••••••"
    blob = f"{field_id} {label}".lower()
    digits = "".join(ch for ch in value if ch.isdigit())
    if ("aadhaar" in blob or "aadhar" in blob or "आधार" in blob) and len(digits) == 12:
        return f"XXXX-XXXX-{digits[-4:]}"
    if ("pan" in blob or "पैन" in blob) and len(value.strip()) == 10:
        v = value.strip().upper()
        return f"XXXXX{v[5:9]}X"
    return value
