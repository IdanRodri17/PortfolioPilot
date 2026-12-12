"""Portfolio snapshots: the baseline the what-changed digest diffs against (V28).

DB I/O lives here, at the boundary (pattern #7); the diff itself stays pure in
change_digest.py. Writing a snapshot is best-effort everywhere it's called: a
failed write must never stop a report or a digest from being delivered.
"""

from __future__ import annotations

import logging

from app.db.base import SessionLocal
from app.db.models import PortfolioSnapshot

logger = logging.getLogger(__name__)


def snapshot_values(holdings: dict[str, float], market: dict[str, dict]) -> dict:
    """{holdings, prices, total_usd} from holdings + USD market data (pure)."""
    prices = {
        sym: float(market[sym]["price"])
        for sym in holdings
        if sym in market and market[sym].get("price")
    }
    total = sum(float(holdings[sym]) * prices[sym] for sym in prices)
    return {
        "holdings": {sym: float(q) for sym, q in holdings.items()},
        "prices": prices,
        "total_usd": round(total, 2),
    }


def save_snapshot(
    user_id: str, holdings: dict[str, float], market: dict[str, dict], source: str
) -> None:
    """Persist one snapshot. Skips (and logs) when nothing could be priced, so a
    market-data outage never becomes a $0 baseline that the next digest diffs
    against."""
    values = snapshot_values(holdings, market)
    if not values["prices"]:
        logger.warning("snapshot skipped for %s: no holdings could be priced", user_id)
        return
    db = SessionLocal()
    try:
        db.add(PortfolioSnapshot(user_id=user_id, source=source, **values))
        db.commit()
    except Exception:  # noqa: BLE001 — never sink a delivery over a snapshot
        db.rollback()
        logger.exception("snapshot write failed for %s", user_id)
    finally:
        db.close()


def latest_snapshot(db, user_id: str) -> dict | None:
    """The newest snapshot as a plain dict, read with the caller's session."""
    row = (
        db.query(PortfolioSnapshot)
        .filter(PortfolioSnapshot.user_id == user_id)
        .order_by(PortfolioSnapshot.taken_at.desc(), PortfolioSnapshot.id.desc())
        .first()
    )
    if row is None:
        return None
    return {
        "taken_at": row.taken_at,
        "holdings": dict(row.holdings or {}),
        "prices": dict(row.prices or {}),
        "total_usd": row.total_usd,
    }


def snapshot_before(db, user_id: str, before, not_older_than=None) -> dict | None:
    """The newest snapshot taken before `before` (and, if given, not before
    `not_older_than`), as a plain dict. V31: the pulse diffs against
    "yesterday" even if something was sent earlier today, and the weekly brief
    against a snapshot from about a week ago."""
    q = db.query(PortfolioSnapshot).filter(
        PortfolioSnapshot.user_id == user_id, PortfolioSnapshot.taken_at < before
    )
    if not_older_than is not None:
        q = q.filter(PortfolioSnapshot.taken_at >= not_older_than)
    row = q.order_by(PortfolioSnapshot.taken_at.desc(), PortfolioSnapshot.id.desc()).first()
    if row is None:
        return None
    return {
        "taken_at": row.taken_at,
        "holdings": dict(row.holdings or {}),
        "prices": dict(row.prices or {}),
        "total_usd": row.total_usd,
    }
