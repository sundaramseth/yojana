import os
import urllib.parse
from typing import Optional, Tuple

import httpx

from . import config, encryption
from .logging_config import get_logger
from .security import create_signed_file_token

logger = get_logger("storage")

_ALLOWED_BUCKETS = {"citizen-docs", "official-receipts"}


def _use_supabase_storage() -> bool:
    return bool(config.SUPABASE_URL and config.SUPABASE_SERVICE_KEY)


def _safe_local_path(bucket: str, storage_path: str) -> str:
    if bucket not in _ALLOWED_BUCKETS:
        raise ValueError("Invalid storage bucket")
    base_dir = os.path.realpath(os.path.join(config.UPLOAD_DIR, bucket))
    target = os.path.realpath(os.path.join(base_dir, storage_path))
    if not (target == base_dir or target.startswith(base_dir + os.sep)):
        raise ValueError("Invalid storage path")
    return target


def upload_file(
    bucket: str,
    storage_path: str,
    content: bytes,
    content_type: str = "application/octet-stream",
) -> bool:
    """Upload file (encrypted with AES-256-GCM when ENCRYPTION_KEY is set). Returns is_encrypted."""
    if bucket not in _ALLOWED_BUCKETS:
        raise ValueError("Invalid storage bucket")
    payload, is_encrypted = encryption.encrypt_bytes(content)
    upload_ctype = "application/octet-stream" if is_encrypted else content_type

    if _use_supabase_storage():
        url = f"{config.SUPABASE_URL}/storage/v1/object/{bucket}/{storage_path}"
        headers = {
            "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}",
            "apikey": config.SUPABASE_SERVICE_KEY,
            "Content-Type": upload_ctype,
            "x-upsert": "true",
        }
        with httpx.Client(timeout=20.0) as client:
            res = client.post(url, headers=headers, content=payload)
            if res.status_code not in (200, 201):
                logger.error(
                    "Supabase upload failed",
                    extra={"extra_fields": {"bucket": bucket, "status_code": res.status_code}},
                )
                raise RuntimeError("फाइल स्टोरेज अपलोड विफल हुआ।")
        return is_encrypted

    local_path = _safe_local_path(bucket, storage_path)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(payload)
    return is_encrypted


def download_file_bytes(bucket: str, storage_path: str) -> Optional[bytes]:
    """Download and transparently decrypt file bytes."""
    if bucket not in _ALLOWED_BUCKETS:
        return None
    if _use_supabase_storage():
        url = f"{config.SUPABASE_URL}/storage/v1/object/authenticated/{bucket}/{storage_path}"
        headers = {
            "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}",
            "apikey": config.SUPABASE_SERVICE_KEY,
        }
        with httpx.Client(timeout=20.0) as client:
            res = client.get(url, headers=headers)
            if res.status_code == 200:
                return encryption.decrypt_bytes(res.content)
            return None

    local_path = _safe_local_path(bucket, storage_path)
    if not os.path.exists(local_path):
        return None
    with open(local_path, "rb") as f:
        return encryption.decrypt_bytes(f.read())


def copy_file(
    src_bucket: str,
    src_path: str,
    dst_bucket: str,
    dst_path: str,
    content_type: str = "application/octet-stream",
) -> Tuple[bool, bool]:
    """Copy a file to an independent storage path (prevents Vault deletion bug).

    Returns (copied_ok, is_encrypted).
    """
    raw = download_file_bytes(src_bucket, src_path)
    if raw is None:
        return False, False
    is_enc = upload_file(dst_bucket, dst_path, raw, content_type=content_type)
    return True, is_enc


def get_signed_url(
    bucket: str,
    storage_path: str,
    filename: str,
    content_type: str = "application/octet-stream",
    is_encrypted: bool = False,
    expires_in: int = 300,
) -> str:
    # App-level encrypted objects must stream through the backend so they are decrypted in memory.
    if _use_supabase_storage() and not is_encrypted:
        url = f"{config.SUPABASE_URL}/storage/v1/object/sign/{bucket}/{storage_path}"
        headers = {
            "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}",
            "apikey": config.SUPABASE_SERVICE_KEY,
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=15.0) as client:
            res = client.post(url, headers=headers, json={"expiresIn": expires_in})
            if res.status_code == 200:
                signed_part = res.json().get("signedURL", "")
                if signed_part.startswith("http"):
                    return signed_part
                return f"{config.SUPABASE_URL}/storage/v1{signed_part}"
        logger.error("Failed generating Supabase signed URL", extra={"extra_fields": {"bucket": bucket}})
        raise RuntimeError("Could not generate signed file URL")

    token = create_signed_file_token(
        bucket=bucket,
        storage_path=storage_path,
        filename=filename,
        content_type=content_type,
        expires_in=expires_in,
    )
    return f"/api/files/signed?token={urllib.parse.quote(token)}"


def get_local_file_path(bucket: str, storage_path: str) -> Optional[str]:
    try:
        local_path = _safe_local_path(bucket, storage_path)
    except ValueError:
        return None
    return local_path if os.path.exists(local_path) else None


def delete_file(bucket: str, storage_path: str) -> None:
    if bucket not in _ALLOWED_BUCKETS:
        return
    if _use_supabase_storage():
        url = f"{config.SUPABASE_URL}/storage/v1/object/{bucket}"
        headers = {
            "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}",
            "apikey": config.SUPABASE_SERVICE_KEY,
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=15.0) as client:
            res = client.request("DELETE", url, headers=headers, json={"prefixes": [storage_path]})
            if res.status_code not in (200, 204, 404):
                logger.warning(
                    "Supabase delete returned non-OK status",
                    extra={"extra_fields": {"bucket": bucket, "status_code": res.status_code}},
                )
        return

    try:
        local_path = _safe_local_path(bucket, storage_path)
    except ValueError:
        return
    if os.path.exists(local_path):
        os.remove(local_path)
