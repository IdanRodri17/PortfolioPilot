"""Daily pulse / weekly brief endpoints (V31).

GET  /api/digests/{kind}/preview/{user_id}   build it, send nothing (settings preview)
POST /api/digests/{kind}/send/{user_id}      build and send it now (ignores schedule)

kind is "pulse" or "brief". Both are owner-only. A preview still costs one
small-model call and up to a few news searches (news is cached per day), so the
settings page calls it only when the button is pressed.
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import require_owner
from app.delivery.digest_dispatcher import DigestError, run_digest

router = APIRouter()

Kind = Literal["pulse", "brief", "monthly"]


async def _run(user_id: str, kind: str, send: bool) -> dict:
    try:
        return await run_digest(user_id, kind, send=send)
    except DigestError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))


@router.get(
    "/api/digests/{kind}/preview/{user_id}",
    summary="Preview the daily pulse or weekly brief (no send)",
)
async def preview_digest(kind: Kind, user_id: str, _owner: str = Depends(require_owner)) -> dict:
    return await _run(user_id, kind, send=False)


@router.post(
    "/api/digests/{kind}/send/{user_id}",
    summary="Send the daily pulse or weekly brief now (ignores schedule)",
)
async def send_digest(kind: Kind, user_id: str, _owner: str = Depends(require_owner)) -> dict:
    return await _run(user_id, kind, send=True)
