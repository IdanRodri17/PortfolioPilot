"""
DB glue for the nudge engine and the money calendar (V42).

The engine's state (snoozed, dismissed, the send log, the weekly cap) is
household-level: it lives in the FIRST member's reminder_state under
nudges.ENGINE_KEY, next to the existing per-reminder sent stamps.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.finance import money_calendar, nudges

logger = logging.getLogger(__name__)

CALENDAR_DAYS = 365


def engine_state(members_orm: list) -> dict:
    if not members_orm:
        return nudges.empty_state()
    return nudges.normalize_state((members_orm[0].reminder_state or {}).get(nudges.ENGINE_KEY))


def save_engine_state(members_orm: list, st: dict) -> None:
    if not members_orm:
        return
    m = members_orm[0]
    raw = dict(m.reminder_state or {})
    raw[nudges.ENGINE_KEY] = st
    m.reminder_state = raw  # reassign so SQLAlchemy sees the change


def forget_sent(members_orm: list, key: str) -> None:
    """Drop a reminder's sent stamps (and its last call), so a snoozed or
    restored reminder can go out again."""
    for m in members_orm:
        raw = dict(m.reminder_state or {})
        if key in raw or f"{key}:last" in raw:
            raw.pop(key, None)
            raw.pop(f"{key}:last", None)
            m.reminder_state = raw


def calendar_context(db: Session, owner: str, h: dict) -> dict:
    """What the household has, so the calendar only shows dates that apply."""
    from app.db.child_models import ChildSaving
    from app.db.tax_models import ReserveServiceYear

    ids = [m["id"] for m in h["members"]]
    has_children = db.query(ChildSaving.id).filter(ChildSaving.owner_user_id == owner).first() is not None
    reserve_years: set[int] = set()
    if ids:
        for (y, days) in db.query(ReserveServiceYear.year, ReserveServiceYear.days_total).filter(
            ReserveServiceYear.member_id.in_(ids)
        ):
            if days:
                reserve_years.add(y)
    return {
        "has_pension": any(a["kind"] in ("pension", "managers_insurance") for a in h["accounts"]),
        "has_child_savings": has_children,
        "reserve_years": reserve_years,
    }


def household_nudges(db: Session, owner: str, h: dict, today: date) -> dict:
    """Everything the finance page shows: open and hidden reminders and the
    calendar for the next year."""
    from app.finance.reminders import collect_reminders

    reminders = collect_reminders(db, owner, h, today)
    st = engine_state(h["members_orm"])
    shown, hidden = nudges.split_visible(reminders, st, today)
    ctx = calendar_context(db, owner, h)
    return {
        "open": shown,
        "hidden": hidden,
        "calendar": money_calendar.events_between(today, today + timedelta(days=CALENDAR_DAYS), ctx),
        "weekly_cap": st["weekly_cap"],
        "checked_on": money_calendar.CHECKED_ON,
    }


def digest_lines_for_user(user_id: str, kind: str, lang: str | None) -> list[str]:
    """Deadline lines for the pulse, brief or monthly summary. [] on any
    failure, so a digest never fails over this."""
    from app.api.finance import household_owner, load_household, today_local
    from app.db.base import SessionLocal

    db = SessionLocal()
    try:
        owner = household_owner(db, user_id)
        h = load_household(db, owner)
        if not h["members"]:
            return []
        today = today_local()
        from app.finance.reminders import collect_reminders

        shown, _ = nudges.split_visible(collect_reminders(db, owner, h, today), engine_state(h["members_orm"]), today)
        return nudges.digest_lines(shown, kind, lang)
    except Exception as exc:  # noqa: BLE001
        logger.warning("digest: nudge lines failed for %s — %s", user_id, exc)
        return []
    finally:
        db.close()
