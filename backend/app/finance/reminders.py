"""
Household finance reminder job (V32).

Rides the existing in-process scheduler tick (main.py). Each tick, between
09:00 and 21:00 Asia/Jerusalem, it computes every household's reminders with
the pure logic, drops the ones already sent (member.reminder_state), and sends
the rest as ONE Telegram / email message per linked login, in that login's
language, over the channels its DeliveryPreference has on.

A reminder's key is marked sent only after at least one channel delivered it,
so a household with no channel set up sees reminders on the dashboard and gets
them by message once a channel is connected.
"""

import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.db.base import SessionLocal
from app.db.finance_models import HouseholdMember
from app.db.models import User
from app.finance import forgotten_store, goals_store, logic, networth_store
from app.finance.render import render_reminders_email, render_reminders_telegram
from app.tools.email_sender import send_email
from app.tools.telegram_sender import send_telegram_message

logger = logging.getLogger(__name__)
_TZ = ZoneInfo("Asia/Jerusalem")
SEND_HOURS = (9, 21)


def _subject(lang: str | None) -> str:
    return "PortfolioPilot · תזכורות כספים" if lang == "he" else "PortfolioPilot · household finance reminders"


async def run_for_household(owner: str, now: datetime | None = None) -> dict:
    from app.api.finance import live_usd_ils, load_household  # avoid an import cycle at module load

    now = now or datetime.now(_TZ)
    today = now.date()
    db = SessionLocal()
    try:
        h = load_household(db, owner)
        members = h["members_orm"]
        reminders = logic.compute_reminders(h["members"], h["accounts"], h["policies"], h["tax_years"], today)
        reminders += _goal_reminders(db, owner, h, today, live_usd_ils)
        reminders += _tax_reminders(db, h, today)
        reminders += forgotten_store.reminders_for(db, h, today)  # V40: yearly הר הכסף check
        reminders += _child_fund_reminders(db, owner, today)  # V41
        state = {m.id: dict(m.reminder_state or {}) for m in members}
        if members:
            state[None] = state[members[0].id]  # household-level reminders live on the first member
        due = logic.due_reminders(reminders, state)
        if not due:
            return {"due": 0, "sent": {}}
        recipients = [db.get(User, m.linked_user_id) for m in members if m.linked_user_id]
        base_url = get_settings().public_app_base_url
        sent: dict[str, dict] = {}
        any_ok = False
        for user in [u for u in recipients if u is not None]:
            pref = user.delivery_preference
            if pref is None or not pref.enabled:
                continue
            lang = user.language or "en"
            channels: dict[str, str] = {}
            if pref.deliver_telegram and user.telegram_chat_id:
                try:
                    await asyncio.to_thread(
                        send_telegram_message, user.telegram_chat_id, render_reminders_telegram(due, base_url, lang)
                    )
                    channels["telegram"] = "sent"
                    any_ok = True
                except Exception as exc:  # noqa: BLE001
                    logger.warning("finance reminders: telegram failed for %s — %s", user.id, exc)
                    channels["telegram"] = f"failed: {exc}"
            if pref.deliver_email and user.email:
                try:
                    await asyncio.to_thread(send_email, user.email, _subject(lang), render_reminders_email(due, base_url, lang))
                    channels["email"] = "sent"
                    any_ok = True
                except Exception as exc:  # noqa: BLE001
                    logger.warning("finance reminders: email failed for %s — %s", user.id, exc)
                    channels["email"] = f"failed: {exc}"
            sent[user.id] = channels
        if any_ok:
            stamp = now.isoformat()
            by_id = {m.id: m for m in members}
            for r in due:
                m = by_id.get(r["member_id"]) or (members[0] if members else None)
                if m is None:
                    continue
                st = dict(m.reminder_state or {})
                st[r["key"]] = stamp
                m.reminder_state = st  # reassign so SQLAlchemy sees the change
            db.commit()
        return {"due": len(due), "sent": sent, "keys": [r["key"] for r in due]}
    finally:
        db.close()


def _goal_reminders(db, owner: str, h: dict, today, rate_fn) -> list[dict]:
    """V39: the monthly deposit nudge for each savings goal with a plan."""
    try:
        if not goals_store.goal_dicts(db, owner):
            return []
        nw = networth_store.household_networth(db, owner, h, rate_fn(), today, record=False)
        goals = goals_store.goals_with_progress(db, owner, h, nw["networth"], today)
        return goals_store.goal_reminders(goals, today)
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("goal reminders failed for %s", owner)
        return []


def _tax_reminders(db, h: dict, today) -> list[dict]:
    """V40: credit points that may be missing, the December checklist and
    reserve grants that need a form."""
    try:
        from app.finance import tax_store

        return tax_store.tax_reminders(db, h, today)
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("tax credit reminders failed")
        return []


def _child_fund_reminders(db, owner: str, today) -> list[dict]:
    """V41: once per comparison period, when a child's fund trails its peers clearly."""
    from app.db.child_models import ChildSaving
    from app.finance import child_fund_compare, child_savings

    try:
        rows = db.query(ChildSaving).filter(
            ChildSaving.owner_user_id == owner, ChildSaving.fund_id.isnot(None), ChildSaving.held_at != "bank"
        ).all()
        if not rows:
            return []
        compared = child_fund_compare.compare_for(db, sorted({c.fund_id for c in rows}))
        out = []
        for c in rows:
            if child_savings.age_years(c.birth_date, today) >= 21:
                continue
            child = {"id": c.id, "name": c.name, "compare_every_months": c.compare_every_months}
            r = child_fund_compare.compare_reminder(child, compared[c.fund_id], today)
            if r:
                out.append(r)
        return out
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("child fund reminders failed for %s", owner)
        return []


async def evaluate_finance_reminders_due() -> dict:
    now = datetime.now(_TZ)
    if not (SEND_HOURS[0] <= now.hour < SEND_HOURS[1]):
        return {"skipped": "quiet hours"}
    db = SessionLocal()
    try:
        owners = [o for (o,) in db.query(HouseholdMember.owner_user_id).distinct().all()]
    finally:
        db.close()
    results = {}
    for owner in owners:
        try:
            results[owner] = await run_for_household(owner, now)
        except Exception:  # noqa: BLE001 — one household can't sink the batch
            logger.exception("finance reminders failed for %s", owner)
    return results
