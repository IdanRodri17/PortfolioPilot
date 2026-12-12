"""V38: what selling the whole portfolio today would cost in capital-gains tax.

An estimate for planning, not a tax calculation. Israeli rules, simplified:

- Rate 25% on the real gain (individuals, not a substantial shareholder).
  Surtax (מס יסף) above the yearly threshold is not included.
- Gains and losses in the same year offset each other, so the tax is on the
  net gain of the whole portfolio.
- Dollar assets (US stocks and ETFs, crypto): the real gain is the gain in
  dollars converted at today's rate (the "dollar method"). When the buy date
  is known, it is also capped at the gain in shekels at the buy-day rate, so a
  falling dollar isn't taxed as a gain, and a loss is never bigger than either.
- Shekel assets (TASE stocks and Israeli funds): the nominal shekel gain.
  The real gain removes inflation (CPI) since the buy date, which this doesn't
  do, so the number is an upper bound.
- Israeli funds and accounts at Israeli banks withhold the tax at sale; the
  number here is what would be withheld or paid, not an extra cost.

Inputs are plain values; prices and rates are fetched by the caller. Pure.
"""

from __future__ import annotations

from datetime import date

TAX_RATE = 0.25


def _is_ils(symbol: str) -> bool:
    return symbol.upper().endswith(".TA")


def estimate_gains_tax(
    *,
    holdings: dict[str, float],
    values_usd: dict[str, float],
    cost_basis: dict[str, float],
    cost_dates: dict[str, str | date] | None,
    usd_ils: float,
    fx_on: dict[str, float | None] | None = None,
) -> dict:
    """Per-holding taxable gain and the portfolio's total tax.

    values_usd: {symbol: current value of the whole holding in USD}.
    cost_basis: {symbol: buy price per unit, native currency (₪ for .TA)}.
    fx_on: {symbol: USD/ILS rate on that holding's buy date} where known.
    """
    fx_on = fx_on or {}
    cost_dates = cost_dates or {}
    rows: list[dict] = []
    missing_cost: list[str] = []
    for sym, qty in holdings.items():
        value_usd = values_usd.get(sym)
        if value_usd is None:
            continue
        buy = cost_basis.get(sym)
        if not buy or buy <= 0:
            missing_cost.append(sym)
            continue
        value_ils = value_usd * usd_ils
        row = {"symbol": sym, "value_ils": round(value_ils, 2), "buy_date": cost_dates.get(sym)}
        if _is_ils(sym):
            cost_ils = buy * qty
            gain = value_ils - cost_ils
            row.update(method="ils", cost_ils=round(cost_ils, 2), nominal_gain_ils=round(gain, 2),
                       taxable_ils=round(gain, 2), upper_bound=gain > 0)
        else:
            cost_usd = buy * qty
            gain_usd = value_usd - cost_usd
            real = gain_usd * usd_ils
            fx_buy = fx_on.get(sym)
            nominal = value_ils - cost_usd * fx_buy if fx_buy else None
            if nominal is None:
                taxable = real
            elif gain_usd >= 0:
                taxable = max(0.0, min(real, nominal))
            else:
                taxable = min(0.0, max(real, nominal))
            row.update(
                method="usd",
                cost_ils=round(cost_usd * (fx_buy or usd_ils), 2),
                gain_usd=round(gain_usd, 2),
                nominal_gain_ils=round(nominal, 2) if nominal is not None else None,
                taxable_ils=round(taxable, 2),
                upper_bound=False,
                capped_by_shekel=nominal is not None and gain_usd >= 0 and nominal < real,
            )
        rows.append(row)

    gains = sum(r["taxable_ils"] for r in rows if r["taxable_ils"] > 0)
    losses = sum(r["taxable_ils"] for r in rows if r["taxable_ils"] < 0)
    net = gains + losses
    tax = max(0.0, net) * TAX_RATE
    value = sum(r["value_ils"] for r in rows)
    return {
        "rate": TAX_RATE,
        "usd_ils": usd_ils,
        "rows": sorted(rows, key=lambda r: r["taxable_ils"], reverse=True),
        "gains_ils": round(gains, 2),
        "losses_ils": round(losses, 2),
        "net_gain_ils": round(net, 2),
        "tax_ils": round(tax, 2),
        "value_ils": round(value, 2),
        "after_tax_ils": round(value - tax, 2),
        "carry_loss_ils": round(-net, 2) if net < 0 else 0.0,
        "missing_cost": sorted(missing_cost),
        "missing_date": sorted(
            r["symbol"] for r in rows if r["method"] == "usd" and r.get("nominal_gain_ils") is None
        ),
        "any_upper_bound": any(r["upper_bound"] for r in rows),
    }


def _ils(v: float) -> str:
    return f"₪{v:,.0f}"


def tax_lines(est: dict | None, lang: str | None) -> list[str]:
    """Lines for the monthly summary. Empty when no holding has a buy price."""
    if not est or not est["rows"]:
        return []
    he = lang == "he"
    out: list[str] = []
    if est["tax_ils"] > 0:
        out.append(
            f"אם מוכרים הכל היום: מס של כ-{_ils(est['tax_ils'])} (25% מרווח של {_ils(est['net_gain_ils'])}). "
            f"נשאר {_ils(est['after_tax_ils'])}."
            if he else
            f"Selling everything today: about {_ils(est['tax_ils'])} in tax (25% of a {_ils(est['net_gain_ils'])} gain). "
            f"{_ils(est['after_tax_ils'])} left."
        )
    elif est["carry_loss_ils"] > 0:
        out.append(
            f"אם מוכרים הכל היום אין מס: יש הפסד של {_ils(est['carry_loss_ils'])} שאפשר לקזז מרווחים אחרים השנה."
            if he else
            f"Selling everything today means no tax: a {_ils(est['carry_loss_ils'])} loss that can offset other gains this year."
        )
    else:
        out.append("אם מוכרים הכל היום אין מס." if he else "Selling everything today means no tax.")
    if est["missing_cost"]:
        syms = ", ".join(est["missing_cost"])
        out.append(f"בלי מחיר קנייה ולכן לא בחישוב: {syms}." if he else f"No buy price, so left out: {syms}.")
    if est["any_upper_bound"]:
        out.append(
            "בנכסים בשקלים זה הרווח הנומינלי, בלי ניכוי אינפלציה, אז המס בפועל נמוך יותר."
            if he else
            "Shekel assets use the nominal gain without the inflation deduction, so the real tax is lower."
        )
    return out
