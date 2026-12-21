"""Phase 6 — Autofill Engine.

Orchestrates reusable, post-fill-verified autofill across an active isolated
cloud browser session using ONLY confirmed, high-confidence user data:
- Immediately stops and returns Guided Manual Fallback if portal restricts automation.
- Skips security fields (OTP/CAPTCHA/password), submit buttons, uncertain fields, and missing values.
- Decrypts matched Vault documents strictly in-memory for permitted `file` uploads
  (worker purges temp file immediately after `set_input_files`).
"""

import base64
from typing import Any, Dict, List, Optional

from .. import storage
from ..services import vault_db
from ..services.browser_worker_client import BrowserWorkerClient
from .mapping_engine import map_detected_fields
from .portal_configs import PortalConfig


def execute_verified_autofill(
    *,
    worker_client: BrowserWorkerClient,
    session_id: str,
    user_id: Optional[str],
    user_profile: Dict[str, Any],
    verified_fields: Dict[str, Dict[str, Any]],
    vault_docs: List[Dict[str, Any]],
    portal_config: Optional[PortalConfig] = None,
    include_file_uploads: bool = False,
) -> Dict[str, Any]:
    snap = worker_client.inspect(session_id)

    # Hard fallback gate: never circumvent blocked portals!
    if snap.get("fallback_required"):
        return {
            "status": "FALLBACK_REQUIRED",
            "fallback_required": True,
            "fallback_reason": snap.get("fallback_reason"),
            "manual_steps_en": portal_config.manual_steps_en if portal_config else [],
            "manual_steps_hi": portal_config.manual_steps_hi if portal_config else [],
            "official_url": portal_config.official_url if portal_config else snap.get("url", ""),
            "mapping": None,
            "fill_results": [],
            "file_results": [],
            "snapshot": snap,
        }

    mapping = map_detected_fields(
        detected_fields=snap.get("fields", []),
        user_profile=user_profile,
        verified_fields=verified_fields,
        vault_docs=vault_docs,
        portal_config=portal_config,
    )

    to_fill: List[Dict[str, Any]] = []
    file_candidates: List[Dict[str, Any]] = []
    skipped_items: List[Dict[str, Any]] = []

    for mf in mapping["fields"]:
        if not mf.get("auto_fill_permitted"):
            skipped_items.append({
                "field_id": mf["field_id"],
                "label": mf["label"],
                "status": mf["status"],
                "reason": mf["note"],
            })
            continue
        if mf["control_type"] == "file":
            file_candidates.append(mf)
            continue
        to_fill.append({
            "field_id": mf["field_id"],
            "selector": mf["selector"],
            "control_type": mf["control_type"],
            "value": mf["proposed_value"],
        })

    fill_res: Dict[str, Any] = {"results": [], "verified_count": 0, "failed_count": 0, "skipped_security_count": 0, "snapshot": snap}
    if to_fill:
        fill_res = worker_client.autofill(session_id, to_fill)

    file_results: List[Dict[str, Any]] = []
    latest_snap = fill_res.get("snapshot") or snap

    if include_file_uploads and user_id and file_candidates:
        for fc in file_candidates:
            pv = fc.get("proposed_value") or {}
            vdoc_id = pv.get("vault_doc_id")
            if not vdoc_id:
                continue
            vdoc = vault_db.get_vault_doc_for_user(user_id, vdoc_id)
            if not vdoc:
                file_results.append({
                    "field_id": fc["field_id"],
                    "verified": False,
                    "status": "ERROR",
                    "error": "Vault document not found or unauthorized.",
                })
                continue
            bucket = vdoc.get("storage_bucket") or "citizen-docs"
            raw_bytes = storage.download_file_bytes(bucket, vdoc["storage_path"])
            if not raw_bytes:
                file_results.append({
                    "field_id": fc["field_id"],
                    "verified": False,
                    "status": "ERROR",
                    "error": "Could not read encrypted Vault document.",
                })
                continue
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            up = worker_client.upload_file(
                session_id,
                selector=fc["selector"],
                filename=vdoc["filename"],
                content_base64=b64,
            )
            latest_snap = up.get("snapshot") or latest_snap
            file_results.append({
                "field_id": fc["field_id"],
                "filename": vdoc["filename"],
                "verified": bool(up.get("verified")),
                "status": up.get("status", "ERROR"),
            })

    return {
        "status": "FALLBACK_REQUIRED" if latest_snap.get("fallback_required") else "FILLED_AND_VERIFIED",
        "fallback_required": bool(latest_snap.get("fallback_required")),
        "fallback_reason": latest_snap.get("fallback_reason"),
        "mapping": mapping,
        "fill_results": fill_res.get("results", []),
        "verified_count": fill_res.get("verified_count", 0) + sum(1 for r in file_results if r.get("verified")),
        "failed_count": fill_res.get("failed_count", 0) + sum(1 for r in file_results if not r.get("verified")),
        "file_results": file_results,
        "skipped_items": skipped_items,
        "snapshot": latest_snap,
    }
