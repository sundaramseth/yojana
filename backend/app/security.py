import hashlib
import hmac
import os
import time
from collections import defaultdict, deque
from typing import Deque, Dict

import jwt
from fastapi import HTTPException, Request

from .config import JWT_SECRET, JWT_EXPIRE_MINUTES


def hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, salt, hex_dk = stored_hash.split("$", 2)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000)
        return hmac.compare_digest(dk.hex(), hex_dk)
    except Exception:
        return False


def create_agent_token(agent_id: str, role: str, state_scope: str, name: str) -> str:
    now = int(time.time())
    payload = {
        "purpose": "agent",
        "sub": agent_id,
        "agent_id": agent_id,
        "role": role,
        "state_scope": state_scope,
        "name": name,
        "iat": now,
        "exp": now + (JWT_EXPIRE_MINUTES * 60),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def decode_agent_token(token: str) -> Dict:
    try:
        data = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        if data.get("purpose") == "user":
            raise HTTPException(status_code=403, detail="एडमिन/एजेंट टोकन आवश्यक है।")
        return data
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="सेशन समाप्त हो गया है, कृपया फिर से लॉगिन करें।")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="अमान्य ऑथेंटिकेशन टोकन।")


def create_user_token(user_id: str, phone: str, name: str) -> str:
    now = int(time.time())
    payload = {
        "purpose": "user",
        "sub": user_id,
        "user_id": user_id,
        "phone": phone,
        "name": name,
        "iat": now,
        "exp": now + (JWT_EXPIRE_MINUTES * 60),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def decode_user_token(token: str) -> Dict:
    try:
        data = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        if data.get("purpose") != "user":
            raise HTTPException(status_code=403, detail="यूज़र लॉगिन टोकन आवश्यक है।")
        return data
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="सेशन समाप्त हो गया है, कृपया फिर से लॉगिन करें।")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="अमान्य यूज़र टोकन।")


def create_signed_file_token(bucket: str, storage_path: str, filename: str, expires_in: int = 300) -> str:
    now = int(time.time())
    payload = {
        "purpose": "file_access",
        "bucket": bucket,
        "storage_path": storage_path,
        "filename": filename,
        "exp": now + expires_in,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def verify_signed_file_token(token: str) -> Dict:
    try:
        data = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        if data.get("purpose") != "file_access":
            raise HTTPException(status_code=403, detail="अमान्य फाइल टोकन।")
        return data
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=403, detail="फाइल डाउनलोड लिंक की समय-सीमा समाप्त हो गई है।")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=403, detail="अमान्य फाइल डाउनलोड लिंक।")


class InMemoryRateLimiter:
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


def rate_limit(max_requests: int, window_seconds: int = 60):
    def dependency(request: Request):
        client_ip = request.client.host if request.client else "unknown"
        route_key = f"{client_ip}:{request.url.path}"
        rate_limiter.check(route_key, max_requests=max_requests, window_seconds=window_seconds)

    return dependency
