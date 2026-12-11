"""
Delivery trigger endpoints (V7).

POST /api/deliveries/run-now/{user_id}   deliver a report to a user immediately

Manual/demo trigger that mirrors the SRS's digest/run-now. It runs the full
delivery for one user regardless of schedule (no due check) — the report is
produced, archived, and sent to every enabled channel. The scheduled trigger
(POST /api/run-due-deliveries) and the due check arrive in V7c-2.

async def: deliver_for_user awaits the graph, so this handler is async (like
generate/resume, unlike the sync DB-only CRUD handlers).

Versioning:
    V7: this file (V7c).
    V30: /api/run-due-deliveries needs the X-Cron-Secret header (CRON_SECRET);
         with no secret configured the HTTP trigger is off (503).
"""

import logging
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.api.deps import require_owner
from app.core.config import get_settings
from app.delivery.dispatcher import deliver_for_user, DeliveryError, dispatch_due

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post(
    "/api/deliveries/run-now/{user_id}",
    summary="Deliver a report to a user immediately (ignores schedule)",
)
async def run_now(user_id: str, _owner: str = Depends(require_owner)) -> dict:
    """Produce and deliver one report for user_id across their enabled channels.

    Returns the dispatcher result ({report_id, channels} or {skipped}). A
    DeliveryError (no portfolio / no report produced) surfaces as 500 — the
    request was understood, the delivery just couldn't be completed.
    """
    try:
        return await deliver_for_user(user_id)
    except DeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.post(
    "/api/run-due-deliveries",
    summary="Deliver to every user whose schedule is due now",
)
def require_cron_secret(x_cron_secret: str | None = Header(default=None)) -> None:
    """Guard for the external-cron trigger (V30).

    Before V30 anyone who found the URL could make the server generate (and pay
    for) a report for every due user. Now the caller must send CRON_SECRET in
    X-Cron-Secret. Unset secret = trigger disabled (503), so a fresh deployment
    is closed by default.
    """
    expected = get_settings().cron_secret
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The HTTP delivery trigger is disabled (CRON_SECRET is not set).",
        )
    if not x_cron_secret or not secrets.compare_digest(x_cron_secret, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or wrong X-Cron-Secret.",
        )


async def run_due_deliveries(_cron: None = Depends(require_cron_secret)) -> dict:
    """The scheduled trigger for an external cron every ~10 min. Idempotent
    within a period via last_sent_at, so over-frequent calls are harmless.

    The in-process APScheduler tick calls dispatch_due() directly, not over
    HTTP, so it needs no secret (V30).
    """
    return await dispatch_due()
