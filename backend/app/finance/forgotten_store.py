"""DB glue for the forgotten-money scan (V40): load checks, run the scan."""

import logging
from datetime import date

from sqlalchemy.orm import Session

from app.db.forgotten_models import ForgottenMoneyCheck
from app.finance import forgotten

logger = logging.getLogger(__name__)

CHECK_FIELDS = ("member_id", "year", "checked_on", "sources", "found_amount_ils", "note")


def check_dicts(db: Session, member_ids: list[int]) -> list[dict]:
    if not member_ids:
        return []
    rows = db.query(ForgottenMoneyCheck).filter(ForgottenMoneyCheck.member_id.in_(member_ids)).all()
    return [{f: getattr(r, f) for f in CHECK_FIELDS} for r in rows]


def scan_household(db: Session, h: dict, today: date) -> dict:
    """h = app.api.finance.load_household(...)."""
    checks = check_dicts(db, [m["id"] for m in h["members"]])
    return forgotten.scan(h["members"], h["accounts"], checks, today)


def reminders_for(db: Session, h: dict, today: date) -> list[dict]:
    """The yearly check reminder; [] on any failure so other reminders still go out."""
    try:
        checks = check_dicts(db, [m["id"] for m in h["members"]])
        return forgotten.check_reminders(h["members"], checks, today)
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("forgotten-money reminders failed")
        return []


def brief_lines_for(db: Session, h: dict, today: date, lang: str | None) -> list[str]:
    try:
        return forgotten.brief_lines(scan_household(db, h, today), lang, today)
    except Exception:  # noqa: BLE001 — the brief must not fail on this
        db.rollback()
        logger.exception("forgotten-money brief lines failed")
        return []
