"""Household finance lines for the weekly brief (V33).

Kept out of the digest graph on purpose: these numbers come straight from the
user's imported files, are computed in plain Python, and never reach the LLM.
"""

import logging

from app.db.base import SessionLocal
from app.finance import logic
from app.finance.render import finance_brief_lines

logger = logging.getLogger(__name__)


def finance_lines_for_user(user_id: str, lang: str | None) -> list[str]:
    """Plain-text lines for this user's household, or [] if there's nothing.

    Read-only: it never creates a household row. Any failure is logged and
    returns [] so the brief still goes out.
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
        reminders = logic.compute_reminders(
            h["members"], h["accounts"], h["policies"], h["tax_years"], today
        )
        return finance_brief_lines(summary, flags, reminders, lang)
    except Exception as exc:  # noqa: BLE001 — the brief must not fail on this
        logger.warning("brief: finance lines failed for %s — %s", user_id, exc)
        return []
    finally:
        db.close()
