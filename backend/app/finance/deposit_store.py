"""
V43: reading and writing the monthly pension deposit rows (PensionDeposit),
and running the missing-deposit check over a household.

An import replaces the rows of the salary months the file covers and keeps
older months from earlier imports, since the clearing-house file only lists
deposits since the start of the year.
"""

from __future__ import annotations

import logging
from datetime import date

from app.db.deposit_models import PensionDeposit
from app.finance import missing_deposits

logger = logging.getLogger(__name__)


def _row_dict(r: PensionDeposit) -> dict:
    return {
        "salary_month": r.salary_month,
        "value_date": r.value_date,
        "amount_ils": r.amount_ils,
        "depositor": r.depositor,
        "component": r.component,
        "salary_ils": r.salary_ils,
    }


def replace_deposits(db, account_id: int, rows: list[dict]) -> int:
    """Store `rows` for the account, replacing the salary months they cover."""
    rows = [r for r in rows if r.get("amount_ils") is not None]
    covered = {missing_deposits.salary_month_of(r) for r in rows} - {None}
    for old in db.query(PensionDeposit).filter(PensionDeposit.account_id == account_id).all():
        if missing_deposits.salary_month_of(_row_dict(old)) in covered:
            db.delete(old)
    for r in rows:
        if missing_deposits.salary_month_of(r) is None:
            continue
        db.add(
            PensionDeposit(
                account_id=account_id,
                salary_month=r.get("salary_month"),
                value_date=r.get("value_date"),
                amount_ils=float(r["amount_ils"]),
                depositor=(str(r["depositor"])[:4] if r.get("depositor") is not None else None),
                component=(str(r["component"])[:4] if r.get("component") is not None else None),
                salary_ils=r.get("salary_ils"),
            )
        )
    db.flush()
    return len(rows)


def deposits_by_account(db, account_ids: list[int]) -> dict[int, list[dict]]:
    if not account_ids:
        return {}
    out: dict[int, list[dict]] = {}
    for r in db.query(PensionDeposit).filter(PensionDeposit.account_id.in_(account_ids)).all():
        out.setdefault(r.account_id, []).append(_row_dict(r))
    return out


def household_check(db, h: dict, today: date) -> dict:
    """{accounts: [per-account months], findings: [...]} for the page and reminders."""
    accounts = [a for a in h["accounts"] if a.get("kind") in missing_deposits.CHECKED_KINDS]
    deps = deposits_by_account(db, [a["id"] for a in accounts])
    summaries, findings = [], []
    for a in accounts:
        rows = deps.get(a["id"])
        if not rows:
            continue
        summaries.append(missing_deposits.account_summary(a, rows, today))
        findings += missing_deposits.check_account(a, rows, today)
    return {"accounts": summaries, "findings": findings, "checked_on": missing_deposits.CHECKED_ON.isoformat()}


def deposit_reminders(db, h: dict, today: date) -> list[dict]:
    keys = ("key", "member_id", "kind", "title_he", "body_he", "title_en", "body_en", "source_url")
    return [{k: f.get(k) for k in keys} for f in household_check(db, h, today)["findings"]]
