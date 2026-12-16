import os
import urllib.parse
from typing import Optional

import httpx

from . import config
from .security import create_signed_file_token


def _use_supabase_storage() -> bool:
    return bool(config.SUPABASE_URL and config.SUPABASE_SERVICE_KEY)


def upload_file(bucket: str, storage_path: str, content: bytes, content_type: str = "application/octet-stream") -> None:
    if _use_supabase_storage():
        url = f"{config.SUPABASE_URL}/storage/v1/object/{bucket}/{storage_path}"
        headers = {
            "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}",
            "apikey": config.SUPABASE_SERVICE_KEY,
            "Content-Type": content_type,
            "x-upsert": "true",
        }
        with httpx.Client(timeout=20.0) as client:
            res = client.post(url, headers=headers, content=content)
            if res.status_code not in (200, 201):
                raise RuntimeError(f"Supabase Storage upload failed: {res.status_code} {res.text}")
        return

    local_path = os.path.join(config.UPLOAD_DIR, bucket, storage_path)
    os.makedirs(os.path.dirname(local_path), exist_ok=True)
    with open(local_path, "wb") as f:
        f.write(content)


def get_signed_url(bucket: str, storage_path: str, filename: str, expires_in: int = 300) -> str:
    if _use_supabase_storage():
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
        # Fallback should not silently expose public bucket; raise
        raise RuntimeError("Could not generate Supabase signed URL")

    token = create_signed_file_token(bucket=bucket, storage_path=storage_path, filename=filename, expires_in=expires_in)
    return f"/api/files/signed?token={urllib.parse.quote(token)}"


def get_local_file_path(bucket: str, storage_path: str) -> Optional[str]:
    local_path = os.path.join(config.UPLOAD_DIR, bucket, storage_path)
    return local_path if os.path.exists(local_path) else None


def delete_file(bucket: str, storage_path: str) -> None:
    if _use_supabase_storage():
        url = f"{config.SUPABASE_URL}/storage/v1/object/{bucket}"
        headers = {
            "Authorization": f"Bearer {config.SUPABASE_SERVICE_KEY}",
            "apikey": config.SUPABASE_SERVICE_KEY,
            "Content-Type": "application/json",
        }
        with httpx.Client(timeout=15.0) as client:
            client.request("DELETE", url, headers=headers, json={"prefixes": [storage_path]})
        return

    local_path = os.path.join(config.UPLOAD_DIR, bucket, storage_path)
    if os.path.exists(local_path):
        os.remove(local_path)
