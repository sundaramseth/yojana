"""Configuration and runtime safety checks for the isolated browser worker."""

import os
from typing import FrozenSet, List

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").strip().lower()
WORKER_HOST = os.getenv("BROWSER_WORKER_HOST", "127.0.0.1").strip()
WORKER_PORT = int(os.getenv("BROWSER_WORKER_PORT", "8090"))
_DEFAULT_DEV_SECRET = "dev-browser-worker-secret-change-in-prod"
WORKER_SECRET = os.getenv("BROWSER_WORKER_SECRET", _DEFAULT_DEV_SECRET).strip()

# Resource limits (tuned for affordable 1-2 GB RAM containers)
MAX_CONCURRENT_SESSIONS = max(1, int(os.getenv("BROWSER_MAX_CONCURRENT_SESSIONS", "5")))
SESSION_TTL_SECONDS = max(10, int(os.getenv("BROWSER_SESSION_TTL_SECONDS", "900")))  # 15 min
IDLE_TIMEOUT_SECONDS = max(10, int(os.getenv("BROWSER_IDLE_TIMEOUT_SECONDS", "300")))  # 5 min
REAPER_INTERVAL_SECONDS = max(2, int(os.getenv("BROWSER_REAPER_INTERVAL_SECONDS", "15")))

# Timeouts
NAV_TIMEOUT_MS = max(2000, int(os.getenv("BROWSER_NAV_TIMEOUT_MS", "15000")))
ACTION_TIMEOUT_MS = max(1000, int(os.getenv("BROWSER_ACTION_TIMEOUT_MS", "8000")))

# Viewport (compact for low RAM & fast screenshots)
VIEWPORT_WIDTH = int(os.getenv("BROWSER_VIEWPORT_WIDTH", "1024"))
VIEWPORT_HEIGHT = int(os.getenv("BROWSER_VIEWPORT_HEIGHT", "720"))

# Optional explicit browser binary path (useful in VMs with preinstalled Chrome)
CHROMIUM_EXECUTABLE_PATH = os.getenv("CHROMIUM_EXECUTABLE_PATH", "").strip() or None

# Additional approved government domain suffixes (strictly HTTPS)
_extra_domains = os.getenv("BROWSER_EXTRA_ALLOWED_DOMAINS", "")
ALLOWED_DOMAIN_SUFFIXES: FrozenSet[str] = frozenset(
    {".gov.in", ".nic.in"}
    | {
        d.strip().lower()
        for d in _extra_domains.split(",")
        if d.strip().startswith(".") and len(d.strip()) > 4
    }
)

# Dev/test-ONLY explicit host allowlist (e.g. "127.0.0.1:8765,localhost:8765").
# Strictly ignored when ENVIRONMENT == "production".
_raw_test_hosts = os.getenv("BROWSER_ALLOW_TEST_HOSTS", "")
ALLOW_TEST_HOSTS: FrozenSet[str] = (
    frozenset()
    if ENVIRONMENT == "production"
    else frozenset(h.strip().lower() for h in _raw_test_hosts.split(",") if h.strip())
)


def is_production() -> bool:
    return ENVIRONMENT == "production"


def validate_worker_config() -> List[str]:
    warnings: List[str] = []
    if is_production():
        if WORKER_SECRET == _DEFAULT_DEV_SECRET or len(WORKER_SECRET) < 24:
            raise RuntimeError(
                "BROWSER_WORKER_SECRET must be a strong secret (>= 24 chars) in production."
            )
        if _raw_test_hosts.strip():
            warnings.append("BROWSER_ALLOW_TEST_HOSTS is ignored in production mode.")
    else:
        if WORKER_SECRET == _DEFAULT_DEV_SECRET:
            warnings.append("Using development BROWSER_WORKER_SECRET default.")
    return warnings
