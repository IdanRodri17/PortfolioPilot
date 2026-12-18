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

V42: every source is gathered by collect_reminders (also used by the finance
page and the digests), the money calendar is one more source, and the nudge
engine (app/finance/nudges.py) decides what goes out: snoozed and dismissed
reminders stay quiet, at most `weekly_cap` go out in 7 days (deadlines within
a week always do) and a deadline gets one last call 3 days before.
"""

import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from app.core.config import get_settings
from app.db.base import SessionLocal
from app.db.finance_models import HouseholdMember
from app.db.models import User
from app.finance import deposit_store, forgotten_store, goals_store, logic, money_calendar, networth_store, nudge_store, nudges
from app.finance.render import render_reminders_email, render_reminders_telegram
from app.tools.email_sender import send_email
from app.tools.push_sender import send_push_to_user
from app.tools.telegram_sender import send_telegram_message

logger = logging.getLogger(__name__)
_TZ = ZoneInfo("Asia/Jerusalem")
SEND_HOURS = (9, 21)


def _subject(lang: str | None) -> str:
    return "PortfolioPilot · תזכורות כספים" if lang == "he" else "PortfolioPilot · household finance reminders"


def push_text(due: list[dict], lang: str | None) -> tuple[str, str]:
    """V51: title and one line for the push notification about due reminders."""
    he = lang == "he"
    first = due[0].get("title_he" if he else "title_en") or due[0].get("title_he") or ""
    if len(due) > 1:
        first += f" (ועוד {len(due) - 1})" if he else f" (+{len(due) - 1} more)"
    return ("תזכורת מהבית" if he else "Household reminder"), first


def collect_reminders(db, owner: str, h: dict, today) -> list[dict]:
    """V42: every reminder source in one list (the job, the page and the
    digests all read this, so they agree)."""
    from app.api.finance import live_usd_ils  # avoid an import cycle at module load

    reminders = logic.compute_reminders(h["members"], h["accounts"], h["policies"], h["tax_years"], today)
    reminders += _goal_reminders(db, owner, h, today, live_usd_ils)
    reminders += _tax_reminders(db, h, today)
    reminders += _forgotten_reminders(db, h, today)  # V40: yearly הר הכסף check
    reminders += _child_fund_reminders(db, owner, today)  # V41
    reminders += _calendar_reminders(db, owner, h, today)  # V42
    reminders += _deposit_reminders(db, owner, h, today)  # V43
    reminders += _fee_reminders(db, owner, h, today)  # V44
    reminders += _job_refund_reminders(db, owner, h, today)  # V45
    reminders += _cash_reminders(db, owner, h, today)  # V46
    reminders += _reserve_benefit_reminders(db, owner, h, today)  # V47
    reminders += _bank_fee_reminders(db, owner, h, today)  # V48
    return reminders


async def run_for_household(owner: str, now: datetime | None = None) -> dict:
    from app.api.finance import load_household  # avoid an import cycle at module load

    now = now or datetime.now(_TZ)
    today = now.date()
    db = SessionLocal()
    try:
        h = load_household(db, owner)
        members = h["members_orm"]
        reminders = collect_reminders(db, owner, h, today)
        state = {m.id: dict(m.reminder_state or {}) for m in members}
        if members:
            state[None] = state[members[0].id]  # household-level reminders live on the first member
        eng = nudge_store.engine_state(members)
        due, held = nudges.pick_to_send(reminders, state, eng, now)
        if not due:
            return {"due": 0, "sent": {}, "held_by_cap": len(held)}
        recipients = [db.get(User, m.linked_user_id) for m in members if m.linked_user_id]
        base_url = get_settings().public_app_base_url
        sent: dict[str, dict] = {}
        any_ok = False
        for user in [u for u in recipients if u is not None]:
            lang = user.language or "en"
            channels: dict[str, str] = {}
            # V51: push goes to anyone who turned it on in Settings, even with
            # no Telegram/email delivery set up.
            try:
                pushed = await asyncio.to_thread(
                    send_push_to_user, user.id, *push_text(due, lang), "/finance", "reminders"
                )
                if pushed:
                    channels["push"] = pushed
                    any_ok = any_ok or pushed == "sent"
            except Exception as exc:  # noqa: BLE001
                logger.warning("finance reminders: push failed for %s — %s", user.id, exc)
                channels["push"] = f"failed: {exc}"
            pref = user.delivery_preference
            if pref is None or not pref.enabled:
                if channels:
                    sent[user.id] = channels
                continue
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
            eng = nudges.prune(nudges.record_sent(nudge_store.engine_state(members), len(due), now),
                               {r["key"] for r in reminders}, today)
            nudge_store.save_engine_state(members, eng)
            db.commit()
        return {"due": len(due), "sent": sent, "keys": [r["key"] for r in due], "held_by_cap": len(held)}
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


def _forgotten_reminders(db, h: dict, today) -> list[dict]:
    try:
        return forgotten_store.reminders_for(db, h, today)
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("forgotten money reminders failed")
        return []


def _calendar_reminders(db, owner: str, h: dict, today) -> list[dict]:
    """V42: the fixed dates of the money year that apply to this household."""
    try:
        return money_calendar.calendar_reminders(today, nudge_store.calendar_context(db, owner, h))
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("calendar reminders failed for %s", owner)
        return []


def _deposit_reminders(db, owner: str, h: dict, today) -> list[dict]:
    """V43: missing or short pension deposits, and an employee share under 7%."""
    try:
        return deposit_store.deposit_reminders(db, h, today)
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("deposit reminders failed for %s", owner)
        return []


def _fee_reminders(db, owner: str, h: dict, today) -> list[dict]:
    """V44: fees clearly above similar funds, or a return after fees that trails them."""
    from app.finance import fund_fees

    try:
        out = []
        for c in fund_fees.compare_accounts(db, h["accounts"]):
            out += fund_fees.fee_reminders(c, today)
        return out
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("fee reminders failed for %s", owner)
        return []


def _job_refund_reminders(db, owner: str, h: dict, today) -> list[dict]:
    """V45: National Insurance refund / coordination with two employers or more."""
    from app.finance import job_refund_store

    try:
        return job_refund_store.job_refund_reminders(db, h, today)
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("job refund reminders failed for %s", owner)
        return []


def _cash_reminders(db, owner: str, h: dict, today) -> list[dict]:
    """V46: money above the household's buffer sitting in the current account."""
    from app.api.cash import load
    from app.finance import idle_cash

    try:
        mid = h["members"][0]["id"] if h["members"] else None
        return idle_cash.reminders(idle_cash.check(load(db, owner), today), mid, today)
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("cash reminders failed for %s", owner)
        return []


def _reserve_benefit_reminders(db, owner: str, h: dict, today) -> list[dict]:
    """V47: arnona discount for reservists, once a year until a request is marked."""
    from app.api.reserve_benefits import reserve_benefit_reminders

    try:
        return reserve_benefit_reminders(db, h, today)
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("reserve benefit reminders failed for %s", owner)
        return []


def _bank_fee_reminders(db, owner: str, h: dict, today) -> list[dict]:
    """V48: fees above the reform caps, and a look at the first statement after July 2027."""
    from app.api.bank_fees import load
    from app.finance import bank_fees

    try:
        mid = h["members"][0]["id"] if h["members"] else None
        return bank_fees.reminders(bank_fees.check(load(db, owner), today), mid, today)
    except Exception:  # noqa: BLE001 — the other reminders still go out
        db.rollback()
        logger.exception("bank fee reminders failed for %s", owner)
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
