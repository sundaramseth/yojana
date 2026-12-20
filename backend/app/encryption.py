import base64
import hashlib
import os
from typing import Tuple

from . import config

_MAGIC_PREFIX = b"YSENC1:"
_TEXT_PREFIX = "YSSTR1:"

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:
    AESGCM = None


def _derive_key() -> bytes | None:
    raw = config.ENCRYPTION_KEY
    if not raw:
        return None
    try:
        decoded = base64.b64decode(raw, validate=True)
        if len(decoded) == 32:
            return decoded
    except Exception:
        pass
    return hashlib.sha256(raw.encode("utf-8")).digest()


def is_encryption_enabled() -> bool:
    return AESGCM is not None and _derive_key() is not None


def encrypt_bytes(data: bytes) -> Tuple[bytes, bool]:
    """Encrypt bytes with AES-256-GCM when ENCRYPTION_KEY and cryptography are available."""
    key = _derive_key()
    if not key or AESGCM is None:
        return data, False
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, data, None)
    return _MAGIC_PREFIX + nonce + ct, True


def decrypt_bytes(data: bytes) -> bytes:
    """Decrypt AES-256-GCM blob produced by encrypt_bytes; pass through legacy plaintext blobs."""
    if not data.startswith(_MAGIC_PREFIX):
        return data
    key = _derive_key()
    if not key or AESGCM is None:
        raise RuntimeError("Encrypted file encountered but ENCRYPTION_KEY / cryptography is not configured.")
    payload = data[len(_MAGIC_PREFIX) :]
    if len(payload) < 13:
        raise RuntimeError("Corrupted encrypted file payload.")
    nonce, ct = payload[:12], payload[12:]
    return AESGCM(key).decrypt(nonce, ct, None)


def encrypt_text(value: str | None) -> str | None:
    """Encrypt sensitive extracted field text with AES-256-GCM."""
    if value is None:
        return None
    key = _derive_key()
    if not key or AESGCM is None:
        return value
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, value.encode("utf-8"), None)
    return _TEXT_PREFIX + base64.b64encode(nonce + ct).decode("ascii")


def decrypt_text(value: str | None) -> str | None:
    """Decrypt field text encrypted by encrypt_text; pass through legacy plaintext strings."""
    if value is None or not value.startswith(_TEXT_PREFIX):
        return value
    key = _derive_key()
    if not key or AESGCM is None:
        raise RuntimeError("Encrypted field encountered but ENCRYPTION_KEY / cryptography is not configured.")
    raw = base64.b64decode(value[len(_TEXT_PREFIX) :])
    if len(raw) < 13:
        raise RuntimeError("Corrupted encrypted field payload.")
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8")
