from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

router = APIRouter(tags=["media"])


@router.get("/api/media/{token}")
async def fetch_signed_media(token: str, request: Request) -> FileResponse:
    security = request.app.state.security
    filename = security.verify_media_token(token)
    if not filename:
        raise HTTPException(status_code=403, detail="Invalid or expired media token")

    media_root = Path(request.app.state.config.env.MEDIA_TMP_DIR).resolve()
    target = (media_root / filename).resolve()
    if media_root not in target.parents or not target.is_file():
        raise HTTPException(status_code=404, detail="Media file not found")

    return FileResponse(path=target, filename=target.name)
