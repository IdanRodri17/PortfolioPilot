"""V36: "all of the household's money" — portfolio + long-term savings. Pure.

One number the household can follow over time, split into what can be used
today (liquid) and what is locked until retirement or a date:

- liquid: the investment portfolio, study funds (קרן השתלמות) past their
  six-year mark, and investment provident funds (גמל להשקעה);
- locked: pensions, regular provident funds (גמל), managers' insurance, study
  funds before their six-year mark, and anything of kind "other".

Savings use the V34 estimate (last import rolled forward with the official
monthly returns) when there is one, and the imported balance otherwise.
The portfolio comes in dollars and is converted at the given USD/ILS rate.
"""

from __future__ import annotations

from datetime import date

from app.finance.logic import HISHTALMUT_LIQUID_YEARS, _add_years

PART_ORDER = (
    "portfolio",
    "pension",
    "hishtalmut_liquid",
    "hishtalmut_locked",
    "gemel",
    "gemel_invest",
    "managers_insurance",
    "other",
)
LIQUID_PARTS = {"portfolio", "hishtalmut_liquid", "gemel_invest"}

PART_LABELS = {
    "portfolio": {"he": "תיק ההשקעות", "en": "Investment portfolio"},
    "pension": {"he": "פנסיה", "en": "Pension"},
    "hishtalmut_liquid": {"he": "קרן השתלמות (נזילה)", "en": "Study fund (liquid)"},
    "hishtalmut_locked": {"he": "קרן השתלמות (עוד לא נזילה)", "en": "Study fund (not yet liquid)"},
    "gemel": {"he": "קופת גמל", "en": "Provident fund"},
    "gemel_invest": {"he": "גמל להשקעה", "en": "Investment provident fund"},
    "managers_insurance": {"he": "ביטוח מנהלים", "en": "Managers' insurance"},
    "other": {"he": "אחר", "en": "Other"},
}


def account_value(a: dict) -> float:
    est = a.get("estimate")
    if est and est.get("estimated_balance_ils") is not None:
        return float(est["estimated_balance_ils"])
    return float(a.get("balance_ils") or 0.0)


def account_part(a: dict, today: date) -> str:
    kind = a.get("kind")
    if kind == "hishtalmut":
        opened = a.get("opened_date")
        if opened and _add_years(opened, HISHTALMUT_LIQUID_YEARS) <= today:
            return "hishtalmut_liquid"
        return "hishtalmut_locked"
    if kind in ("pension", "gemel", "gemel_invest", "managers_insurance"):
        return kind
    return "other"


def dedupe_portfolios(portfolios: list[dict]) -> list[dict]:
    """Drop a portfolio whose holdings exactly match one already counted.

    Idan and Ravid hold one joint portfolio; if both enter it in their own
    user, it must still count once. Each kept entry lists who shares it.
    """
    kept: list[dict] = []
    for p in portfolios:
        key = tuple(sorted((s, round(float(q), 6)) for s, q in (p.get("holdings") or {}).items()))
        twin = next((k for k in kept if k["_key"] == key and key), None)
        if twin is not None:
            twin["owners"].append(p.get("owner"))
            continue
        kept.append({**p, "_key": key, "owners": [p.get("owner")]})
    for k in kept:
        k.pop("_key")
    return kept


def compute_networth(
    accounts: list[dict], portfolios: list[dict], usd_ils: float | None, today: date
) -> dict:
    """Totals and parts in shekels.

    `portfolios`: [{owner, holdings, total_usd, as_of (date|None), live (bool)}].
    With no usable rate the portfolio is left out and `portfolio_missing_fx` is set.
    """
    parts = {k: 0.0 for k in PART_ORDER}
    savings_as_of: date | None = None
    for a in accounts:
        val = account_value(a)
        if not val:
            continue
        parts[account_part(a, today)] += val
        est = a.get("estimate")
        d = (est or {}).get("estimate_as_of") or a.get("balance_date")
        if d and (savings_as_of is None or d < savings_as_of):
            savings_as_of = d
    kept = dedupe_portfolios([p for p in portfolios if p.get("total_usd")])
    missing_fx = bool(kept) and not usd_ils
    portfolio_as_of: date | None = None
    if usd_ils:
        for p in kept:
            parts["portfolio"] += float(p["total_usd"]) * usd_ils
            d = p.get("as_of")
            if d and (portfolio_as_of is None or d < portfolio_as_of):
                portfolio_as_of = d
    parts = {k: round(v, 2) for k, v in parts.items()}
    total = round(sum(parts.values()), 2)
    liquid = round(sum(v for k, v in parts.items() if k in LIQUID_PARTS), 2)
    savings = round(total - parts["portfolio"], 2)
    return {
        "as_of": today,
        "total_ils": total,
        "liquid_ils": liquid,
        "locked_ils": round(total - liquid, 2),
        "portfolio_ils": parts["portfolio"],
        "savings_ils": savings,
        "parts": parts,
        "usd_ils": usd_ils,
        "portfolio_missing_fx": missing_fx,
        "portfolio_as_of": portfolio_as_of,
        "savings_as_of": savings_as_of,
        "portfolios": [
            {"owners": p["owners"], "total_usd": p["total_usd"], "as_of": p.get("as_of"), "live": bool(p.get("live"))}
            for p in kept
        ],
    }


def change_since(current: dict, earlier: dict | None) -> dict | None:
    """Change against an earlier stored point ({as_of, total_ils, ...}), or None."""
    if not earlier or not earlier.get("total_ils"):
        return None
    diff = current["total_ils"] - earlier["total_ils"]
    return {
        "since": earlier["as_of"],
        "change_ils": round(diff, 2),
        "change_pct": round(diff / earlier["total_ils"] * 100, 2),
    }


def _ils(v: float) -> str:
    return f"₪{v:,.0f}"


def networth_lines(nw: dict, change: dict | None, lang: str | None) -> list[str]:
    """Lines for the weekly brief. Empty when there are no savings (then the
    total is just the portfolio, which the brief already shows)."""
    if not nw or not nw.get("savings_ils"):
        return []
    he = lang == "he"
    if he:
        line = f"כל הכסף של הבית: {_ils(nw['total_ils'])}"
        if nw["portfolio_ils"]:
            line += f" (תיק {_ils(nw['portfolio_ils'])} · חסכונות {_ils(nw['savings_ils'])})"
        out = [line + ".", f"מזה זמין היום: {_ils(nw['liquid_ils'])}."]
        if change:
            sign = "+" if change["change_ils"] >= 0 else "-"
            out.append(f"מאז {change['since']:%d.%m}: {sign}{_ils(abs(change['change_ils']))}.")
        if nw.get("portfolio_missing_fx"):
            out.append("התיק לא נכלל כי שער הדולר לא היה זמין.")
    else:
        line = f"All of the household's money: {_ils(nw['total_ils'])}"
        if nw["portfolio_ils"]:
            line += f" (portfolio {_ils(nw['portfolio_ils'])} · savings {_ils(nw['savings_ils'])})"
        out = [line + ".", f"Available today: {_ils(nw['liquid_ils'])}."]
        if change:
            sign = "+" if change["change_ils"] >= 0 else "-"
            out.append(f"Since {change['since']:%d.%m}: {sign}{_ils(abs(change['change_ils']))}.")
        if nw.get("portfolio_missing_fx"):
            out.append("The portfolio is left out: no live dollar rate.")
    return out
