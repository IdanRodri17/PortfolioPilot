"""V38: gathers prices and dollar rates for the gains-tax estimate (boundary).

The math is pure, in gains_tax.py. This fetches what it needs: current USD
prices (unless the caller already has them), the live USD/ILS rate, and the
rate on each buy date (cached per date by price_on).
"""

from __future__ import annotations

import logging
from datetime import date

from app.finance.gains_tax import estimate_gains_tax
from app.tools.stock_data import fx_rate_is_live, price_on, usd_ils_rate

logger = logging.getLogger(__name__)


def _buy_rates(cost_dates: dict) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for sym, d in (cost_dates or {}).items():
        if sym.upper().endswith(".TA"):
            continue  # shekel assets don't need the dollar rate
        try:
            day = d if isinstance(d, date) else date.fromisoformat(str(d))
            out[sym] = price_on("ILS=X", day)
        except Exception:  # noqa: BLE001 — no rate just means no shekel cap
            out[sym] = None
    return out


def gains_tax_for(
    holdings: dict[str, float],
    cost_basis: dict[str, float],
    cost_dates: dict | None,
    market: dict[str, dict] | None = None,
    usd_ils: float | None = None,
) -> dict | None:
    """The estimate, or None when there's no live dollar rate or no prices."""
    if usd_ils is None:
        usd_ils = usd_ils_rate() if fx_rate_is_live() else None
    if not usd_ils:
        return None
    if market is None:
        from app.delivery.alerts import _fetch_market

        market = _fetch_market(holdings)
    values = {
        s: float(q) * float(market[s]["price"])
        for s, q in holdings.items()
        if s in market and market[s].get("price")
    }
    if not values:
        return None
    return estimate_gains_tax(
        holdings=holdings,
        values_usd=values,
        cost_basis=cost_basis or {},
        cost_dates=cost_dates or {},
        usd_ils=usd_ils,
        fx_on=_buy_rates({s: d for s, d in (cost_dates or {}).items() if s in holdings}),
    )
