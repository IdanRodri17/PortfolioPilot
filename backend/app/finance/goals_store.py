"""V39: savings goals — DB boundary.

Loads goals, works out how much went into the household's portfolios this
month (from portfolio snapshots, so buys/sells are told apart from market
moves), and attaches progress from the pure logic in goals.py.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.db.finance_models import SavingsGoal
from app.db.models import PortfolioSnapshot
from app.delivery.change_digest import compute_change_digest
from app.delivery.snapshots import latest_snapshot
from app.finance import goals as goal_logic

logger = logging.getLogger(__name__)
_TZ = ZoneInfo("Asia/Jerusalem")

GOAL_FIELDS = (
    "id", "name", "target_ils", "target_date", "counts", "monthly_deposit_ils",
    "deposit_day", "expected_return_pct",
)


def goal_dicts(db: Session, owner: str) -> list[dict]:
    rows = (
        db.query(SavingsGoal)
        .filter(SavingsGoal.owner_user_id == owner)
        .order_by(SavingsGoal.id)
        .all()
    )
    return [{f: getattr(g, f) for f in GOAL_FIELDS} for g in rows]


def _snapshot_at_or_before(db: Session, user_id: str, when: datetime) -> dict | None:
    row = (
        db.query(PortfolioSnapshot)
        .filter(PortfolioSnapshot.user_id == user_id, PortfolioSnapshot.taken_at <= when)
        .order_by(PortfolioSnapshot.taken_at.desc(), PortfolioSnapshot.id.desc())
        .first()
    )
    if row is None:
        return None
    return {"taken_at": row.taken_at, "holdings": dict(row.holdings or {}),
            "prices": dict(row.prices or {}), "total_usd": row.total_usd}


def month_deposits_usd(db: Session, user_ids: list[str], today: date) -> float | None:
    """Money put into (or, if negative, taken out of) these users' portfolios
    since the start of this month, in USD, judged by snapshots. None when no
    portfolio has snapshots on both sides of the month start."""
    start = datetime.combine(today.replace(day=1), time.min, tzinfo=_TZ)
    total, known = 0.0, False
    for uid in user_ids:
        before = _snapshot_at_or_before(db, uid, start)
        now = latest_snapshot(db, uid)
        if not before or not now or now["taken_at"] is None:
            continue
        taken = now["taken_at"] if now["taken_at"].tzinfo else now["taken_at"].replace(tzinfo=_TZ)
        if taken <= start:
            continue
        d = compute_change_digest(
            holdings=now["holdings"],
            prev_report=None,
            prev_generated_at=None,
            market={s: {"price": p} for s, p in now["prices"].items()},
            prev_snapshot=before,
        )
        if d.get("flows_usd") is not None:
            total += d["flows_usd"]
            known = True
    return round(total, 2) if known else None


def goals_with_progress(
    db: Session, owner: str, household: dict, networth: dict, today: date
) -> list[dict]:
    goals = goal_dicts(db, owner)
    if not goals:
        return []
    deposited_ils = None
    if any(g.get("monthly_deposit_ils") for g in goals) and networth.get("usd_ils"):
        users = sorted({m.linked_user_id for m in household["members_orm"] if m.linked_user_id})
        flows = month_deposits_usd(db, users, today)
        if flows is not None:
            deposited_ils = round(flows * networth["usd_ils"], 2)
    for g in goals:
        g["progress"] = goal_logic.goal_progress(g, networth["parts"], today)
        g["deposited_ils"] = deposited_ils if "portfolio" in (g.get("counts") or []) else None
    return goals


def goal_reminders(goals: list[dict], today: date) -> list[dict]:
    out = []
    for g in goals:
        r = goal_logic.deposit_reminder(g, g.get("deposited_ils"), today)
        if r:
            out.append(r)
    return out
