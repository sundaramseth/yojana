from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from .. import storage
from ..security import verify_signed_file_token
from ..validators import sanitize_filename

router = APIRouter(prefix="/api/files", tags=["Files"])


@router.get("/signed")
def access_signed_file(token: str = Query(...), inline: bool = Query(default=False)):
    data = verify_signed_file_token(token)
    raw = storage.download_file_bytes(data["bucket"], data["storage_path"])
    if raw is None:
        raise HTTPException(status_code=404, detail="फाइल नहीं मिली या डिलीट हो चुकी है।")
    safe_name = sanitize_filename(data.get("filename", "document.bin"))
    media_type = data.get("content_type") or "application/octet-stream"
    allow_inline = inline and media_type in ("image/jpeg", "image/png", "image/webp", "application/pdf")
    disposition = "inline" if allow_inline else "attachment"
    return Response(
        content=raw,
        media_type=media_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'{disposition}; filename="{safe_name}"',
            "Cache-Control": "no-store, max-age=0",
        },
    )
