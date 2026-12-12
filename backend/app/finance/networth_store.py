"""V36: loading and storing the household's net worth (DB boundary).

The math is pure, in networth.py. This module gathers its inputs (savings
accounts via load_household, each linked login's portfolio value) and keeps
one NetWorthPoint per household per day.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.db.finance_models import NetWorthPoint
from app.db.models import User
from app.delivery.snapshots import latest_snapshot
from app.finance import networth

logger = logging.getLogger(__name__)

# The month-over-month change compares with a point 28–45 days old.
CHANGE_MIN_DAYS = 28
CHANGE_MAX_DAYS = 45


def _portfolios(db: Session, members_orm, live: dict[str, float] | None) -> list[dict]:
    """One entry per linked login that has a portfolio.

    `live` overrides the stored snapshot value for a user ({user_id: total_usd}),
    e.g. the brief passes the value it has just priced.
    """
    out = []
    seen: set[str] = set()
    for m in members_orm:
        uid = m.linked_user_id
        if not uid or uid in seen:
            continue
        seen.add(uid)
        user = db.get(User, uid)
        if user is None or user.portfolio is None:
            continue
        holdings = {s: float(q) for s, q in dict(user.portfolio.assets or {}).items()}
        if live and uid in live:
            out.append({"owner": m.display_name, "holdings": holdings, "total_usd": live[uid],
                        "as_of": None, "live": True})
            continue
        snap = latest_snapshot(db, uid)
        if snap and snap.get("total_usd"):
            taken = snap["taken_at"]
            out.append({"owner": m.display_name, "holdings": holdings, "total_usd": snap["total_usd"],
                        "as_of": taken.date() if taken else None, "live": False})
    return out


def earlier_point(db: Session, owner: str, today: date) -> dict | None:
    row = (
        db.query(NetWorthPoint)
        .filter(
            NetWorthPoint.owner_user_id == owner,
            NetWorthPoint.as_of <= today - timedelta(days=CHANGE_MIN_DAYS),
            NetWorthPoint.as_of >= today - timedelta(days=CHANGE_MAX_DAYS),
        )
        .order_by(NetWorthPoint.as_of.desc())
        .first()
    )
    if row is None:
        return None
    return {"as_of": row.as_of, "total_ils": row.total_ils, "liquid_ils": row.liquid_ils}


def history(db: Session, owner: str, days: int = 400) -> list[dict]:
    rows = (
        db.query(NetWorthPoint)
        .filter(NetWorthPoint.owner_user_id == owner,
                NetWorthPoint.as_of >= date.today() - timedelta(days=days))
        .order_by(NetWorthPoint.as_of)
        .all()
    )
    return [{"as_of": r.as_of, "total_ils": r.total_ils, "liquid_ils": r.liquid_ils} for r in rows]


def record_point(db: Session, owner: str, nw: dict) -> None:
    """Upsert today's point. Skipped when the portfolio had to be left out (no
    dollar rate): a total without it would look like a drop next month."""
    if nw.get("portfolio_missing_fx") or not nw.get("total_ils"):
        return
    try:
        row = (
            db.query(NetWorthPoint)
            .filter(NetWorthPoint.owner_user_id == owner, NetWorthPoint.as_of == nw["as_of"])
            .first()
        )
        if row is None:
            row = NetWorthPoint(owner_user_id=owner, as_of=nw["as_of"])
            db.add(row)
        row.total_ils = nw["total_ils"]
        row.liquid_ils = nw["liquid_ils"]
        row.portfolio_ils = nw["portfolio_ils"]
        row.savings_ils = nw["savings_ils"]
        row.parts = dict(nw["parts"])
        db.commit()
    except Exception:  # noqa: BLE001 — never fail a page or a brief over this
        db.rollback()
        logger.exception("networth point write failed for %s", owner)


def household_networth(
    db: Session,
    owner: str,
    household: dict,
    usd_ils: float | None,
    today: date,
    live: dict[str, float] | None = None,
    record: bool = True,
) -> dict:
    """{networth, change} for a household already loaded with load_household."""
    portfolios = _portfolios(db, household["members_orm"], live)
    nw = networth.compute_networth(household["accounts"], portfolios, usd_ils, today)
    change = networth.change_since(nw, earlier_point(db, owner, today))
    if record:
        record_point(db, owner, nw)
    return {"networth": nw, "change": change}
