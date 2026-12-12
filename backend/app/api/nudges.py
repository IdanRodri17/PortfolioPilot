"""
V42: proactive nudges and the money calendar.

    GET  /api/finance/nudges            open + hidden reminders, calendar for a year
    POST /api/finance/nudges/snooze     {key, days}: hide until then, then remind again
    POST /api/finance/nudges/dismiss    {key}: hide for good (done / not relevant)
    POST /api/finance/nudges/restore    {key}: undo snooze or dismiss
    PUT  /api/finance/nudges/settings   {weekly_cap}: most reminders by message per 7 days

Its own router so it doesn't grow app/api/finance.py. Access rules are the
finance page's: the owner and any linked member act on the whole household.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_user
from app.api.finance import _ctx, load_household, today_local
from app.db.base import get_db
from app.finance import nudge_store, nudges
from app.finance.reminders import collect_reminders

router = APIRouter(prefix="/api/finance/nudges", tags=["finance"])


class KeyIn(BaseModel):
    key: str = Field(min_length=1, max_length=200)


class SnoozeIn(KeyIn):
    days: int = Field(ge=1, le=nudges.SNOOZE_MAX_DAYS)


class SettingsIn(BaseModel):
    weekly_cap: int = Field(ge=1, le=20)


def _load(db: Session, user_id: str):
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    if not h["members_orm"]:
        raise HTTPException(status_code=404, detail="No household yet.")
    return owner, h


def _known_key(db: Session, owner: str, h: dict, key: str) -> None:
    keys = {r["key"] for r in collect_reminders(db, owner, h, today_local())}
    st = nudge_store.engine_state(h["members_orm"])
    if key not in keys and key not in st["snoozed"] and key not in st["dismissed"]:
        raise HTTPException(status_code=404, detail="Unknown reminder.")


@router.get("")
def get_nudges(db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner = _ctx(db, user_id)
    h = load_household(db, owner)
    today = today_local()
    return {**nudge_store.household_nudges(db, owner, h, today), "today": today}


@router.post("/snooze")
def snooze(body: SnoozeIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner, h = _load(db, user_id)
    _known_key(db, owner, h, body.key)
    until = today_local() + timedelta(days=body.days)
    members = h["members_orm"]
    nudge_store.save_engine_state(members, nudges.snooze(nudge_store.engine_state(members), body.key, until))
    nudge_store.forget_sent(members, body.key)  # so it goes out again after the snooze
    db.commit()
    return {"key": body.key, "snoozed_until": until}


@router.post("/dismiss")
def dismiss(body: KeyIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner, h = _load(db, user_id)
    _known_key(db, owner, h, body.key)
    members = h["members_orm"]
    st = nudges.dismiss(nudge_store.engine_state(members), body.key, datetime.now().astimezone())
    nudge_store.save_engine_state(members, st)
    db.commit()
    return {"key": body.key, "dismissed": True}


@router.post("/restore")
def restore(body: KeyIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner, h = _load(db, user_id)
    members = h["members_orm"]
    nudge_store.save_engine_state(members, nudges.restore(nudge_store.engine_state(members), body.key))
    db.commit()
    return {"key": body.key, "restored": True}


@router.put("/settings")
def put_settings(body: SettingsIn, db: Session = Depends(get_db), user_id: str = Depends(require_user)) -> dict:
    owner, h = _load(db, user_id)
    members = h["members_orm"]
    st = nudge_store.engine_state(members)
    st["weekly_cap"] = body.weekly_cap
    nudge_store.save_engine_state(members, st)
    db.commit()
    return {"weekly_cap": body.weekly_cap}
