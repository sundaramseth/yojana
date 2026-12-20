import hashlib
import hmac
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict, Optional

import jwt
from fastapi import HTTPException, Request

from . import config

_PBKDF2_ITERS_NEW = 600_000
_PBKDF2_ITERS_LEGACY = 100_000


def _signing_key(purpose: str) -> str:
    """Return a domain-separated signing key per token purpose."""
    if purpose == "file_access" and config.FILE_TOKEN_SECRET:
        return config.FILE_TOKEN_SECRET
    if purpose == "guest_order" and config.GUEST_TOKEN_SECRET:
        return config.GUEST_TOKEN_SECRET
    return hmac.new(
        config.JWT_SECRET.encode("utf-8"),
        f"yojana-token-purpose:{purpose}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        _PBKDF2_ITERS_NEW,
    )
    return f"pbkdf2_sha256${_PBKDF2_ITERS_NEW}${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify PBKDF2-SHA256 hash; supports both new (iters embedded) and legacy 100k format."""
    try:
        parts = stored_hash.split("$")
        if len(parts) == 4:
            algo, iter_str, salt, hex_dk = parts
            iters = int(iter_str)
        elif len(parts) == 3:
            algo, salt, hex_dk = parts
            iters = _PBKDF2_ITERS_LEGACY
        else:
            return False
        if algo != "pbkdf2_sha256" or iters < 10_000 or iters > 2_000_000:
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iters)
        return hmac.compare_digest(dk.hex(), hex_dk)
    except Exception:
        return False


def constant_time_equals(a: Optional[str], b: Optional[str]) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def hash_ip(ip: Optional[str]) -> str:
    raw = (ip or "unknown").encode("utf-8")
    return hmac.new(config.JWT_SECRET.encode("utf-8"), raw, hashlib.sha256).hexdigest()[:24]


def create_agent_token(
    agent_id: str,
    role: str,
    state_scope: str,
    name: str,
    token_version: int = 1,
) -> str:
    now = int(time.time())
    payload = {
        "purpose": "agent",
        "sub": str(agent_id),
        "agent_id": str(agent_id),
        "role": role,
        "state_scope": state_scope,
        "name": name,
        "tv": int(token_version or 1),
        "iat": now,
        "exp": now + (config.JWT_EXPIRE_MINUTES * 60),
    }
    return jwt.encode(payload, _signing_key("agent"), algorithm="HS256")


def decode_agent_token(token: str) -> Dict:
    try:
        data = jwt.decode(token, _signing_key("agent"), algorithms=["HS256"])
        # Strict allowlist check (fixes S1 token confusion vulnerability)
        if data.get("purpose") != "agent" or not data.get("agent_id") or data.get("role") not in ("admin", "agent"):
            raise HTTPException(status_code=403, detail="एडमिन/एजेंट टोकन आवश्यक है।")
        return data
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="सेशन समाप्त हो गया है, कृपया फिर से लॉगिन करें।")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="अमान्य ऑथेंटिकेशन टोकन।")


def create_user_token(user_id: str, phone: str, name: str, token_version: int = 1) -> str:
    now = int(time.time())
    payload = {
        "purpose": "user",
        "sub": str(user_id),
        "user_id": str(user_id),
        "phone": phone,
        "name": name,
        "tv": int(token_version or 1),
        "iat": now,
        "exp": now + (config.JWT_EXPIRE_MINUTES * 60),
    }
    return jwt.encode(payload, _signing_key("user"), algorithm="HS256")


def decode_user_token(token: str) -> Dict:
    try:
        data = jwt.decode(token, _signing_key("user"), algorithms=["HS256"])
        if data.get("purpose") != "user" or not data.get("user_id"):
            raise HTTPException(status_code=403, detail="यूज़र लॉगिन टोकन आवश्यक है।")
        return data
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="सेशन समाप्त हो गया है, कृपया फिर से लॉगिन करें।")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="अमान्य यूज़र टोकन।")


def create_guest_order_token(tracking_code: str, phone: str) -> str:
    """Short-lived token scoped strictly to one guest application order."""
    now = int(time.time())
    payload = {
        "purpose": "guest_order",
        "tracking_code": tracking_code.strip().upper(),
        "phone": phone,
        "iat": now,
        "exp": now + (config.GUEST_ORDER_TOKEN_EXPIRE_MINUTES * 60),
    }
    return jwt.encode(payload, _signing_key("guest_order"), algorithm="HS256")


def decode_guest_order_token(token: str) -> Dict:
    try:
        data = jwt.decode(token, _signing_key("guest_order"), algorithms=["HS256"])
        if data.get("purpose") != "guest_order" or not data.get("tracking_code"):
            raise HTTPException(status_code=403, detail="अमान्य आवेदन एक्सेस टोकन।")
        return data
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="आवेदन सेशन समाप्त हो गया है, कृपया फिर से ट्रैक करें।")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="अमान्य आवेदन एक्सेस टोकन।")


def create_signed_file_token(
    bucket: str,
    storage_path: str,
    filename: str,
    content_type: str = "application/octet-stream",
    expires_in: int = 300,
) -> str:
    now = int(time.time())
    payload = {
        "purpose": "file_access",
        "bucket": bucket,
        "storage_path": storage_path,
        "filename": filename,
        "content_type": content_type,
        "exp": now + expires_in,
    }
    return jwt.encode(payload, _signing_key("file_access"), algorithm="HS256")


def verify_signed_file_token(token: str) -> Dict:
    try:
        data = jwt.decode(token, _signing_key("file_access"), algorithms=["HS256"])
        if data.get("purpose") != "file_access" or not data.get("bucket") or not data.get("storage_path"):
            raise HTTPException(status_code=403, detail="अमान्य फाइल टोकन।")
        return data
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=403, detail="फाइल डाउनलोड लिंक की समय-सीमा समाप्त हो गई है।")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=403, detail="अमान्य फाइल डाउनलोड लिंक।")


class InMemoryRateLimiter:
    """Thread-safe-enough single-process sliding window limiter (replace with Redis for multi-worker prod)."""

    def __init__(self):
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def reset(self):
        self._hits.clear()

    def check(self, key: str, max_requests: int, window_seconds: int = 60) -> None:
        now = time.time()
        q = self._hits[key]
        while q and q[0] <= now - window_seconds:
            q.popleft()
        if len(q) >= max_requests:
            raise HTTPException(
                status_code=429,
                detail="बहुत अधिक अनुरोध (Too many requests)। कृपया 1 मिनट बाद पुनः प्रयास करें।",
            )
        q.append(now)


rate_limiter = InMemoryRateLimiter()


def get_client_ip(request: Request) -> str:
    if config.TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for", "").strip()
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(max_requests: int, window_seconds: int = 60):
    def dependency(request: Request):
        client_ip = get_client_ip(request)
        route_key = f"{client_ip}:{request.url.path}"
        rate_limiter.check(route_key, max_requests=max_requests, window_seconds=window_seconds)

    return dependency
