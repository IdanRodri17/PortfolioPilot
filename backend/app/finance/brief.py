"""Household finance lines for the weekly brief (V33).

Kept out of the digest graph on purpose: these numbers come straight from the
user's imported files, are computed in plain Python, and never reach the LLM.
"""

import logging

from app.db.base import SessionLocal
from app.finance import goals as goal_logic
from app.finance import forgotten_store, goals_store, logic, networth, networth_store
from app.finance.render import finance_brief_lines

logger = logging.getLogger(__name__)


def finance_lines_for_user(
    user_id: str,
    lang: str | None,
    portfolio_usd: float | None = None,
    usd_ils: float | None = None,
    include_goals: bool = False,
) -> list[str]:
    """Plain-text lines for this user's household, or [] if there's nothing.

    V36: opens with "all of the household's money" (portfolio + savings). The
    brief passes the portfolio value it has just priced and its dollar rate, so
    that line matches the numbers above it.

    It never creates a household row (it only records today's net-worth point).
    Any failure is logged and returns [] so the brief still goes out.
    """
    from app.api.finance import household_owner, load_household, today_local

    db = SessionLocal()
    try:
        owner = household_owner(db, user_id)
        h = load_household(db, owner)
        if not h["members"]:
            return []
        today = today_local()
        summary = logic.summarize(h["members"], h["accounts"], h["policies"])
        flags = logic.compute_flags(h["accounts"], h["policies"], today)
        # V42: reminders now have their own "money deadlines" section in the
        # digest (app/finance/nudge_store.py), so they aren't repeated here.
        lines = finance_brief_lines(summary, flags, [], lang)
        lines += forgotten_store.brief_lines_for(db, h, today, lang)  # V40
        try:
            live = {user_id: portfolio_usd} if portfolio_usd else None
            nw = networth_store.household_networth(db, owner, h, usd_ils, today, live=live)
            goal_part: list[str] = []
            if include_goals:
                # V39: the monthly summary says where each savings goal stands.
                goals = goals_store.goals_with_progress(db, owner, h, nw["networth"], today)
                goal_part = goal_logic.goal_lines(goals, lang, nw["networth"]["portfolio_missing_fx"])
            return networth.networth_lines(nw["networth"], nw["change"], lang) + goal_part + lines
        except Exception as exc:  # noqa: BLE001 — keep the savings lines anyway
            db.rollback()
            logger.warning("brief: networth line failed for %s — %s", user_id, exc)
            return lines
    except Exception as exc:  # noqa: BLE001 — the brief must not fail on this
        logger.warning("brief: finance lines failed for %s — %s", user_id, exc)
        return []
    finally:
        db.close()
