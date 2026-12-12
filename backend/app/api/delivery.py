"""
CRUD endpoints for scheduled-delivery preferences (V7).

GET /api/delivery-preferences/{user_id}   fetch current prefs + channel availability
PUT /api/delivery-preferences/{user_id}   create or full-replace the prefs

Sync `def` like api/portfolio.py: these are pure DB handlers (no graph await),
so FastAPI runs them in the threadpool and the event loop stays free. The
generate/resume endpoints stay async because they await the graph.

Two layers of validation, by design:
    1. schemas/delivery.py (Pydantic) already enforced the self-contained rules
       on the PUT body — at least one channel, the cadence parameter, a valid
       IANA timezone — before this handler runs.
    2. THIS handler enforces the cross-entity rule the boundary model can't: a
       checked channel must have a usable address on the User row. Email needs
       User.email; Telegram needs a linked User.telegram_chat_id. The settings
       UI gates the checkboxes on the same facts (returned by GET), so this is
       a defensive backstop, not the primary UX.

PUT /api/users/{user_id}/language        set the report/delivery language (V29)

Versioning:
    V7: this file. The connect-Telegram flow (V7b) is what populates
        User.telegram_chat_id; until a user links Telegram, enabling that
        channel here is rejected with 422.
    V29: GET also returns the user's language; PUT /api/users/{id}/language.
"""

import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

import asyncio

from app.db.base import get_db, SessionLocal
from app.db.models import User, DeliveryPreference, Report
from app.schemas.delivery import DeliveryPreferenceRequest, DeliveryPreferenceResponse
from app.api.deps import require_owner
from app.delivery.alerts import evaluate_for_user, _fetch_market
from app.delivery.change_digest import compute_change_digest

logger = logging.getLogger(__name__)

router = APIRouter()


def _email_set(user: User) -> bool:
    return bool(user.email and user.email.strip())


def _telegram_connected(user: User) -> bool:
    return bool(user.telegram_chat_id and user.telegram_chat_id.strip())


@router.get(
    "/api/delivery-preferences/{user_id}",
    summary="Fetch a user's delivery preferences + channel availability",
)
def get_delivery_preferences(
    user_id: str,
    db: Session = Depends(get_db),
    _owner: str = Depends(require_owner),
) -> dict:
    """Return the stored preference (or null if never configured) alongside
    which channels are *usable* for this user.

    Shaped dict, not a response_model (pattern #38): the payload joins the
    DeliveryPreference row with two derived booleans off the User row, so the
    settings UI can both populate the form and gate the channel checkboxes in
    one request. 404 only if the user itself doesn't exist.
    """
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No user found for user_id '{user_id}'.",
        )

    pref = user.delivery_preference
    return {
        "user_id": user_id,
        "email_set": _email_set(user),
        "telegram_connected": _telegram_connected(user),
        "language": user.language or "en",
        "preference": (
            DeliveryPreferenceResponse.model_validate(pref).model_dump(mode="json")
            if pref is not None
            else None
        ),
    }


@router.put(
    "/api/delivery-preferences/{user_id}",
    response_model=DeliveryPreferenceResponse,
    summary="Create or replace a user's delivery preferences",
)
def upsert_delivery_preferences(
    user_id: str,
    payload: DeliveryPreferenceRequest,
    db: Session = Depends(get_db),
    _owner: str = Depends(require_owner),
) -> DeliveryPreference:
    """Upsert the preference row after checking the channel addresses exist.

    Pydantic validated the body's internal consistency before we got here.
    What's left is the cross-entity rule: you can't enable a channel you have
    no address for. We reject that with 422 rather than silently storing a
    preference that could never deliver.

    Upsert is read-then-write in one transaction, same shape (and same benign
    single-user race window) as api/portfolio.py.
    """
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No user found for user_id '{user_id}'.",
        )

    # Cross-entity gate: a checked channel needs a usable address.
    if payload.deliver_email and not _email_set(user):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot enable email delivery: this user has no email address on file.",
        )
    if payload.deliver_telegram and not _telegram_connected(user):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Cannot enable Telegram delivery: connect Telegram for this user first.",
        )

    pref = user.delivery_preference
    if pref is None:
        pref = DeliveryPreference(user_id=user_id)
        db.add(pref)

    # Full-replace every field from the validated payload.
    pref.deliver_telegram = payload.deliver_telegram
    pref.deliver_email = payload.deliver_email
    pref.cadence = payload.cadence
    pref.interval_days = payload.interval_days
    pref.weekday = payload.weekday
    pref.send_time_local = payload.send_time_local
    pref.timezone = payload.timezone
    pref.enabled = payload.enabled
    pref.digest_mode = payload.digest_mode  # V23
    pref.brief_weekday = payload.brief_weekday  # V31
    # Threshold alerts (V18). alert_state is owned by the evaluator and is never
    # touched here — a prefs save changes the rules, not the cooldown heartbeat.
    pref.alerts_enabled = payload.alerts_enabled
    pref.alert_price_move_pct = payload.alert_price_move_pct
    pref.alert_portfolio_move_pct = payload.alert_portfolio_move_pct
    pref.alert_concentration_pct = payload.alert_concentration_pct
    pref.alert_cooldown_hours = payload.alert_cooldown_hours

    db.commit()
    db.refresh(pref)  # pull the server-side updated_at
    return pref


@router.get(
    "/api/alerts/preview/{user_id}",
    summary="Preview which threshold alerts would fire right now (no send)",
)
async def preview_alerts(
    user_id: str,
    _owner: str = Depends(require_owner),
) -> dict:
    """Dry-run the alert rules against live prices and return what WOULD fire.

    async because it awaits the (thread-pooled) market fetch. Ignores the master
    switch and the cooldown so the settings "Preview alerts" button always shows
    the current truth — it never sends and never mutates alert_state.
    """
    return await evaluate_for_user(user_id, dry_run=True)


@router.get(
    "/api/digest/preview/{user_id}",
    summary="Preview the 'what changed' digest against the last report (no send)",
)
async def preview_digest(
    user_id: str,
    _owner: str = Depends(require_owner),
) -> dict:
    """Dry-run the V23 change digest so the settings UI can show what the next
    'changes_only' send would contain. Needs a prior report as the baseline."""
    db = SessionLocal()
    try:
        user = db.get(User, user_id)
        if user is None or user.portfolio is None:
            return {"available": False, "reason": "No portfolio on file."}
        holdings = dict(user.portfolio.assets)
        latest = (
            db.query(Report)
            .filter(Report.user_id == user_id)
            .order_by(Report.generated_at.desc())
            .first()
        )
        prev = dict(latest.raw_result) if latest else None
        prev_at = latest.generated_at if latest else None
    finally:
        db.close()

    if not prev:
        return {
            "available": False,
            "reason": "No prior report yet — generate one to set the baseline.",
        }
    market = await asyncio.to_thread(_fetch_market, holdings)
    digest = compute_change_digest(
        holdings=holdings, prev_report=prev, prev_generated_at=prev_at, market=market
    )
    return {"available": True, "digest": digest}


# ─── Language (V29) ───────────────────────────────────────────────────


class LanguageRequest(BaseModel):
    """Body for PUT /api/users/{user_id}/language."""

    language: Literal["en", "he"]


@router.put(
    "/api/users/{user_id}/language",
    summary="Set the language for reports and deliveries",
)
def set_language(
    user_id: str,
    payload: LanguageRequest,
    db: Session = Depends(get_db),
    _owner: str = Depends(require_owner),
) -> dict:
    """Store the user's language. The next report (manual or scheduled) uses it."""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No user found for user_id '{user_id}'.",
        )
    user.language = payload.language
    db.commit()
    return {"user_id": user_id, "language": user.language}
